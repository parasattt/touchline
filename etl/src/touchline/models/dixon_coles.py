"""Time-decayed Dixon-Coles baseline with Elo log-rate prior and single-provider xG blending.

Design invariants:
- Never mixes xG from different providers inside one feature/training set.
- Strictly leak-free: ``fit(..., as_of_date=...)`` rejects any training match with
  ``match_date >= as_of_date``.
- Handles newly promoted clubs gracefully by smoothly shrinking Dixon-Coles log-rates
  toward the Tier 1 + Tier 2 chronological Elo goal-rate prior as a function of
  effective time-decayed league sample size.
- Uses ``penaltyblog`` (MIT) for Dixon-Coles MLE, exponential time decay weights,
  optional Bivariate Poisson comparison, and exact Dixon-Coles probability grids.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd
import penaltyblog.models as pbm
from numpy.typing import NDArray
from scipy.optimize import minimize

from touchline.elo import EloConfig, EloMatchInput, compute_chronological_elo
from touchline.models.metrics import (
    OutcomeProbs,
    log_loss_single,
    match_outcome,
    normalize_probs,
    ranked_probability_score_single,
)

_MIN_LAMBDA = 0.15
_MAX_LAMBDA = 6.0

# Keep a draw scoreline mode (e.g. 1-1 / 0-0) only when draw is the top outcome OR the match
# is a genuine toss-up within 4 pp between home_win and away_win with >=25% draw probability.
DRAW_TOSSUP_MAX_GAP = 0.04
DRAW_TOSSUP_MIN_PROB = 0.25


@dataclass(frozen=True)
class TrainingMatch:
    """Single historical finished league match for model fitting or evaluation."""

    match_id: str
    competition_id: str
    season_id: str
    match_date: str  # YYYY-MM-DD
    home_club_id: str
    away_club_id: str
    home_goals: int
    away_goals: int
    home_xg: float | None = None
    away_xg: float | None = None
    xg_source: str | None = None
    home_elo: float | None = None
    away_elo: float | None = None


@dataclass(frozen=True)
class MatchPrediction:
    """Complete statistical baseline prediction for a single fixture."""

    home_club_id: str
    away_club_id: str
    probabilities: OutcomeProbs
    home_xg: float
    away_xg: float
    predicted_score: tuple[int, int]
    top_scorelines: tuple[tuple[tuple[int, int], float], ...]
    score_grid: tuple[tuple[float, ...], ...]
    rho: float
    model_name: str
    xg_source_used: str | None
    dc_weight_used: float
    xg_weight_used: float


def validate_single_xg_source(matches: Sequence[TrainingMatch]) -> str | None:
    """Enforce the non-mixing xG invariant across a training/feature set.

    Raises ``ValueError`` if more than one non-null ``xg_source`` appears among
    matches containing xG values.
    """
    providers: set[str] = set()
    for m in matches:
        has_xg = m.home_xg is not None or m.away_xg is not None
        if has_xg:
            if not m.xg_source:
                raise ValueError(
                    f"Match {m.match_id} has xG values without an explicit xg_source tag."
                )
            providers.add(m.xg_source)
    if len(providers) > 1:
        raise ValueError(
            f"Mixed xG providers forbidden in a single feature set: {sorted(providers)}"
        )
    return next(iter(providers)) if providers else None


def _assert_no_leakage(matches: Sequence[TrainingMatch], as_of_date: str | None) -> None:
    if as_of_date is None:
        return
    leaked = [m.match_id for m in matches if m.match_date >= as_of_date]
    if leaked:
        raise ValueError(
            f"Temporal leakage detected: {len(leaked)} training matches on/after "
            f"as_of_date={as_of_date} (first={leaked[0]})."
        )


def _safe_dixon_coles_rho(mu_h: float, mu_a: float, rho: float) -> float:
    """Clamp Dixon-Coles correlation ``rho`` strictly inside the positive-tau domain.

    Dixon & Coles (1997) require:
      1 - mu_h * mu_a * rho > 0,  1 + mu_a * rho > 0,  1 + mu_h * rho > 0,  1 - rho > 0.
    Clamping with a 0.95 safety margin prevents negative low-score probabilities on
    extreme mismatches while preserving fitted correlation on normal fixtures.
    """
    lower = max(-0.20, -0.95 / max(mu_h, mu_a, 1e-6))
    upper = min(0.10, 0.95 / max(mu_h * mu_a, 1e-6))
    if lower > upper:
        return 0.0
    return max(lower, min(upper, rho))


def select_outcome_aligned_scoreline(
    probabilities: OutcomeProbs,
    top_scorelines: Sequence[tuple[tuple[int, int], float]],
    *,
    draw_tossup_max_gap: float = DRAW_TOSSUP_MAX_GAP,
    draw_tossup_min_prob: float = DRAW_TOSSUP_MIN_PROB,
) -> tuple[int, int]:
    """Select the highest-probability scoreline in ``top_scorelines`` coherent with outcomes.

    In Poisson/Dixon-Coles grids, draw probability mass concentrates heavily on ``1-1`` while
    win mass splits across ``1-0``, ``2-0``, ``2-1``, etc., causing an unconstrained mode to
    predict ``1-1`` even when one side has a clear win probability edge. This selector:
    - Keeps a draw mode (``h == a``) when ``draw`` is the top outcome OR the match is a genuine
      coin-flip toss-up (``|home_win - away_win| <= draw_tossup_max_gap`` and
      ``draw >= draw_tossup_min_prob``).
    - Otherwise selects the highest-probability entry inside ``top_scorelines`` whose outcome
      matches ``argmax(home_win, draw, away_win)``, guaranteeing ``predicted_score`` stays inside
      ``top_scorelines`` while keeping ``top_scorelines`` strictly ordered by raw probability.
    """
    if not top_scorelines:
        raise ValueError("top_scorelines must be non-empty")

    mode_score = top_scorelines[0][0]
    if (
        mode_score[0] == mode_score[1]
        and abs(probabilities.home_win - probabilities.away_win) <= draw_tossup_max_gap
        and probabilities.draw >= draw_tossup_min_prob
    ):
        return mode_score

    best_p = max(probabilities.home_win, probabilities.draw, probabilities.away_win)
    if probabilities.home_win == best_p:
        target_outcome = "home_win"
    elif probabilities.away_win == best_p:
        target_outcome = "away_win"
    else:
        target_outcome = "draw"

    for sc, _ in top_scorelines:
        if match_outcome(sc[0], sc[1]) == target_outcome:
            return sc
    return mode_score


def _grid_to_prediction(
    grid: pbm.FootballProbabilityGrid,
    *,
    home_club_id: str,
    away_club_id: str,
    rho: float,
    model_name: str,
    xg_source_used: str | None,
    dc_weight_used: float,
    xg_weight_used: float,
    top_k: int = 5,
) -> MatchPrediction:
    """Convert a ``penaltyblog.models.FootballProbabilityGrid`` into a validated prediction."""
    raw_grid = np.asarray(grid.grid, dtype=np.float64)
    total = float(raw_grid.sum())
    if total <= 0.0 or not math.isfinite(total):
        raise ValueError("Invalid probability grid with non-positive mass")
    norm_grid = raw_grid / total

    max_h, max_a = norm_grid.shape
    h_idx = np.arange(max_h, dtype=np.float64)[:, None]
    a_idx = np.arange(max_a, dtype=np.float64)[None, :]
    home_xg = float(np.sum(norm_grid * h_idx))
    away_xg = float(np.sum(norm_grid * a_idx))

    home_win = float(np.sum(np.tril(norm_grid, k=-1)))
    draw = float(np.sum(np.diag(norm_grid)))
    away_win = float(np.sum(np.triu(norm_grid, k=1)))
    probs = normalize_probs(home_win, draw, away_win)
    probs.validate(tol=1e-9)

    scored: list[tuple[tuple[int, int], float]] = []
    for h in range(max_h):
        for a in range(max_a):
            scored.append(((h, a), float(norm_grid[h, a])))
    # Sort descending by probability; deterministic tie-break on lower total goals, then home goals
    scored.sort(key=lambda item: (-item[1], item[0][0] + item[0][1], item[0][0]))
    top = tuple(scored[:top_k])
    predicted_score = select_outcome_aligned_scoreline(probs, top)

    grid_tuple = tuple(tuple(float(v) for v in row) for row in norm_grid.tolist())
    return MatchPrediction(
        home_club_id=home_club_id,
        away_club_id=away_club_id,
        probabilities=probs,
        home_xg=home_xg,
        away_xg=away_xg,
        predicted_score=predicted_score,
        top_scorelines=top,
        score_grid=grid_tuple,
        rho=rho,
        model_name=model_name,
        xg_source_used=xg_source_used,
        dc_weight_used=dc_weight_used,
        xg_weight_used=xg_weight_used,
    )


class EloOutcomeModel:
    """Plain Elo baseline (ordered logit W/D/L) + Poisson Elo-to-goal-rate prior.

    Maps pre-match Elo difference ``d = (home_elo + home_advantage) - away_elo``
    to calibrated 3-way probabilities and expected goal rates ``(mu_h, mu_a)``.
    """

    def __init__(
        self,
        *,
        home_advantage: float = 55.0,
        c1: float = -0.55,
        c2: float = 0.55,
        beta: float = 0.0055,
        a_h: float = 0.35,
        b_h: float = 0.90,
        a_a: float = 0.10,
        b_a: float = 0.90,
        rho: float = -0.04,
    ) -> None:
        self.home_advantage = home_advantage
        self.c1 = c1
        self.c2 = c2
        self.beta = beta
        self.a_h = a_h
        self.b_h = b_h
        self.a_a = a_a
        self.b_a = b_a
        self.rho = rho

    @classmethod
    def fit(
        cls,
        matches: Sequence[TrainingMatch],
        *,
        home_advantage: float = 55.0,
        as_of_date: str | None = None,
    ) -> EloOutcomeModel:
        """Fit ordered-logit W/D/L and Poisson goal-rate parameters strictly on training data."""
        _assert_no_leakage(matches, as_of_date)
        valid = [m for m in matches if m.home_elo is not None and m.away_elo is not None]
        if len(valid) < 20:
            return cls(home_advantage=home_advantage)

        diffs = np.array(
            [
                (float(m.home_elo) + home_advantage) - float(m.away_elo)
                for m in valid
                if m.home_elo is not None and m.away_elo is not None
            ],
            dtype=np.float64,
        )
        outcomes = np.array(
            [
                2 if m.home_goals > m.away_goals else (1 if m.home_goals == m.away_goals else 0)
                for m in valid
            ],
            dtype=np.int64,
        )
        h_goals = np.array([float(m.home_goals) for m in valid], dtype=np.float64)
        a_goals = np.array([float(m.away_goals) for m in valid], dtype=np.float64)

        # 1. Ordered logit MLE: Away(0) < Draw(1) < Home(2)
        def _ord_nll(params: NDArray[np.float64]) -> float:
            c1, log_gap, beta = float(params[0]), float(params[1]), float(params[2])
            c2 = c1 + math.exp(max(-10.0, min(10.0, log_gap)))
            z1 = np.clip(c1 - beta * diffs, -30.0, 30.0)
            z2 = np.clip(c2 - beta * diffs, -30.0, 30.0)
            p_a = 1.0 / (1.0 + np.exp(-z1))
            p_ad = 1.0 / (1.0 + np.exp(-z2))
            p_d = np.clip(p_ad - p_a, 1e-12, 1.0)
            p_h = np.clip(1.0 - p_ad, 1e-12, 1.0)
            p_a = np.clip(p_a, 1e-12, 1.0)
            probs = np.column_stack([p_a, p_d, p_h])
            nll = -np.mean(np.log(probs[np.arange(len(outcomes)), outcomes]))
            # Mild L2 regularization for numerical stability on small samples
            return float(nll + 1e-6 * (c1 * c1 + log_gap * log_gap + beta * beta))

        ord_res = minimize(_ord_nll, x0=np.array([-0.5, 0.0, 0.005]), method="BFGS")
        c1 = float(ord_res.x[0])
        c2 = float(c1 + math.exp(max(-10.0, min(10.0, float(ord_res.x[1])))))
        beta = float(ord_res.x[2])

        # 2. Poisson log-linear goal-rate link on scaled Elo diff (d / 400)
        x = diffs / 400.0

        def _pois_nll(params: NDArray[np.float64], y: NDArray[np.float64], sign: float) -> float:
            a_p, b_p = float(params[0]), float(params[1])
            eta = np.clip(a_p + sign * b_p * x, -4.0, 3.0)
            mu = np.exp(eta)
            return float(np.mean(mu - y * eta) + 1e-4 * (b_p * b_p))

        mean_h = max(0.3, float(np.mean(h_goals)))
        mean_a = max(0.3, float(np.mean(a_goals)))
        res_h = minimize(_pois_nll, x0=np.array([math.log(mean_h), 0.9]), args=(h_goals, 1.0))
        res_a = minimize(_pois_nll, x0=np.array([math.log(mean_a), 0.9]), args=(a_goals, -1.0))

        return cls(
            home_advantage=home_advantage,
            c1=c1,
            c2=c2,
            beta=beta,
            a_h=float(res_h.x[0]),
            b_h=float(res_h.x[1]),
            a_a=float(res_a.x[0]),
            b_a=float(res_a.x[1]),
            rho=-0.04,
        )

    def predict_probs(self, home_elo: float, away_elo: float) -> OutcomeProbs:
        """Predict 3-way W/D/L probabilities via ordered logit on pre-match Elo."""
        diff = (home_elo + self.home_advantage) - away_elo
        z1 = max(-30.0, min(30.0, self.c1 - self.beta * diff))
        z2 = max(-30.0, min(30.0, self.c2 - self.beta * diff))
        p_a = 1.0 / (1.0 + math.exp(-z1))
        p_ad = 1.0 / (1.0 + math.exp(-z2))
        p_d = max(1e-9, p_ad - p_a)
        p_h = max(1e-9, 1.0 - p_ad)
        return normalize_probs(p_h, p_d, p_a)

    def predict_expected_goals(self, home_elo: float, away_elo: float) -> tuple[float, float]:
        """Predict expected goals ``(mu_h, mu_a)`` from pre-match Elo ratings."""
        x = ((home_elo + self.home_advantage) - away_elo) / 400.0
        mu_h = math.exp(max(-2.0, min(2.0, self.a_h + self.b_h * x)))
        mu_a = math.exp(max(-2.0, min(2.0, self.a_a - self.b_a * x)))
        return (
            max(_MIN_LAMBDA, min(_MAX_LAMBDA, mu_h)),
            max(_MIN_LAMBDA, min(_MAX_LAMBDA, mu_a)),
        )

    def predict_match(
        self,
        home_club_id: str,
        away_club_id: str,
        home_elo: float,
        away_elo: float,
        *,
        max_goals: int = 10,
        top_k: int = 5,
    ) -> MatchPrediction:
        """Full prediction using Plain Elo ordered-logit probabilities + Elo goal grid."""
        mu_h, mu_a = self.predict_expected_goals(home_elo, away_elo)
        grid = pbm.create_dixon_coles_grid(mu_h, mu_a, rho=self.rho, max_goals=max_goals)
        grid_pred = _grid_to_prediction(
            grid,
            home_club_id=home_club_id,
            away_club_id=away_club_id,
            rho=self.rho,
            model_name="plain_elo",
            xg_source_used=None,
            dc_weight_used=0.0,
            xg_weight_used=0.0,
            top_k=top_k,
        )
        # Use direct ordered-logit probabilities for the Plain Elo Baseline W/D/L head
        elo_probs = self.predict_probs(home_elo, away_elo)
        aligned_score = select_outcome_aligned_scoreline(elo_probs, grid_pred.top_scorelines)
        return MatchPrediction(
            home_club_id=grid_pred.home_club_id,
            away_club_id=grid_pred.away_club_id,
            probabilities=elo_probs,
            home_xg=grid_pred.home_xg,
            away_xg=grid_pred.away_xg,
            predicted_score=aligned_score,
            top_scorelines=grid_pred.top_scorelines,
            score_grid=grid_pred.score_grid,
            rho=grid_pred.rho,
            model_name="plain_elo",
            xg_source_used=None,
            dc_weight_used=0.0,
            xg_weight_used=0.0,
        )


@dataclass(frozen=True)
class EloTuningResult:
    """Single row of the pre-test Elo hyperparameter grid search."""

    config: EloConfig
    val_log_loss: float
    val_rps: float
    n_val_matches: int


def tune_elo_hyperparameters(
    all_matches: Sequence[EloMatchInput],
    *,
    train_seasons: tuple[str, ...],
    val_seasons: tuple[str, ...],
    k_grid: tuple[float, ...] = (10.0, 12.0, 14.0, 16.0, 20.0, 24.0),
    ha_grid: tuple[float, ...] = (45.0, 55.0, 65.0),
    reversion_grid: tuple[float, ...] = (0.05, 0.10, 0.15, 0.20),
) -> tuple[EloTuningResult, list[EloTuningResult]]:
    """Tune Elo (K-factor, home advantage, inter-season reversion) strictly on pre-test seasons.

    All matches passed in MUST end strictly before the out-of-sample backtest seasons.
    Evaluates Top-5 Tier-1 matches in ``val_seasons`` after fitting ordered-logit mapping
    on ``train_seasons``.
    """
    train_set = set(train_seasons)
    val_set = set(val_seasons)
    results: list[EloTuningResult] = []

    for k in k_grid:
        for ha in ha_grid:
            for rev in reversion_grid:
                cfg = EloConfig(
                    k_factor=k,
                    home_advantage=ha,
                    season_reversion=rev,
                    version=f"tuned_k{int(k)}_ha{int(ha)}_r{int(round(rev * 100))}",
                )
                _, daily = compute_chronological_elo(list(all_matches), config=cfg, as_of_date=None)
                elo_map = {(cid, dt): val for cid, dt, val, *_ in daily}

                tr_matches: list[TrainingMatch] = []
                va_matches: list[TrainingMatch] = []
                for m in all_matches:
                    if m.tier != 1:
                        continue
                    he = elo_map.get((m.home_club_id, m.match_date))
                    ae = elo_map.get((m.away_club_id, m.match_date))
                    if he is None or ae is None:
                        continue
                    tm = TrainingMatch(
                        match_id=m.match_id,
                        competition_id=m.competition_id,
                        season_id=m.season_id,
                        match_date=m.match_date,
                        home_club_id=m.home_club_id,
                        away_club_id=m.away_club_id,
                        home_goals=m.home_goals,
                        away_goals=m.away_goals,
                        home_elo=he,
                        away_elo=ae,
                    )
                    if m.season_id in train_set:
                        tr_matches.append(tm)
                    elif m.season_id in val_set:
                        va_matches.append(tm)

                elo_model = EloOutcomeModel.fit(tr_matches, home_advantage=ha)
                ll_sum = 0.0
                rps_sum = 0.0
                for m in va_matches:
                    assert m.home_elo is not None and m.away_elo is not None
                    probs = elo_model.predict_probs(m.home_elo, m.away_elo)
                    out = match_outcome(m.home_goals, m.away_goals)
                    ll_sum += log_loss_single(probs, out)
                    rps_sum += ranked_probability_score_single(probs, out)

                n_val = len(va_matches)
                results.append(
                    EloTuningResult(
                        config=cfg,
                        val_log_loss=ll_sum / n_val,
                        val_rps=rps_sum / n_val,
                        n_val_matches=n_val,
                    )
                )

    results.sort(key=lambda r: (r.val_log_loss, r.val_rps))
    return results[0], results


class XgRateModel:
    """L2-regularized time-decayed quasi-Poisson rate model on continuous single-provider xG.

    ``penaltyblog.models.DixonColesGoalModel`` casts goal inputs to ``int64`` internally, so
    continuous team xG is modelled separately with exact convex quasi-Poisson MLE and blended
    in log-rate space only when single-provider xG observations are available.
    """

    def __init__(
        self,
        *,
        xg_source: str,
        teams: list[str],
        attack: dict[str, float],
        defence: dict[str, float],
        intercept: float,
        home_adv: float,
        effective_matches: dict[str, float],
    ) -> None:
        self.xg_source = xg_source
        self.teams = teams
        self.attack = attack
        self.defence = defence
        self.intercept = intercept
        self.home_adv = home_adv
        self.effective_matches = effective_matches

    @classmethod
    def fit(
        cls,
        matches: Sequence[TrainingMatch],
        *,
        as_of_date: str,
        xi: float = 0.0018,
        l2_reg: float = 1.5,
        min_matches: int = 20,
    ) -> XgRateModel | None:
        """Fit continuous xG team ratings if a single provider has enough matches."""
        _assert_no_leakage(matches, as_of_date)
        provider = validate_single_xg_source(matches)
        if provider is None:
            return None

        xg_matches = [
            m
            for m in matches
            if m.home_xg is not None and m.away_xg is not None and m.xg_source == provider
        ]
        if len(xg_matches) < min_matches:
            return None

        teams = sorted({m.home_club_id for m in xg_matches} | {m.away_club_id for m in xg_matches})
        t_idx = {t: i for i, t in enumerate(teams)}
        n_t = len(teams)

        h_i = np.array([t_idx[m.home_club_id] for m in xg_matches], dtype=np.int64)
        a_i = np.array([t_idx[m.away_club_id] for m in xg_matches], dtype=np.int64)
        y_h = np.array([max(0.01, float(m.home_xg or 0.0)) for m in xg_matches], dtype=np.float64)
        y_a = np.array([max(0.01, float(m.away_xg or 0.0)) for m in xg_matches], dtype=np.float64)

        base_dt = pd.Timestamp(as_of_date)
        dates = pd.to_datetime([m.match_date for m in xg_matches])
        weights = np.asarray(
            pbm.dixon_coles_weights(dates, xi=xi, base_date=base_dt), dtype=np.float64
        )

        eff: dict[str, float] = {t: 0.0 for t in teams}
        for m, w in zip(xg_matches, weights, strict=True):
            eff[m.home_club_id] += float(w)
            eff[m.away_club_id] += float(w)

        def _obj_and_grad(theta: NDArray[np.float64]) -> tuple[float, NDArray[np.float64]]:
            atk = theta[:n_t]
            dfc = theta[n_t : 2 * n_t]
            intercept = float(theta[2 * n_t])
            home_adv = float(theta[2 * n_t + 1])

            eta_h = np.clip(intercept + home_adv + atk[h_i] + dfc[a_i], -3.0, 2.5)
            eta_a = np.clip(intercept + atk[a_i] + dfc[h_i], -3.0, 2.5)
            mu_h = np.exp(eta_h)
            mu_a = np.exp(eta_a)

            loss = float(
                np.sum(weights * (mu_h - y_h * eta_h + mu_a - y_a * eta_a))
                + 0.5 * l2_reg * float(np.sum(atk * atk) + np.sum(dfc * dfc))
            )

            res_h = weights * (mu_h - y_h)
            res_a = weights * (mu_a - y_a)

            g_atk = np.zeros(n_t, dtype=np.float64)
            g_dfc = np.zeros(n_t, dtype=np.float64)
            np.add.at(g_atk, h_i, res_h)
            np.add.at(g_atk, a_i, res_a)
            np.add.at(g_dfc, a_i, res_h)
            np.add.at(g_dfc, h_i, res_a)
            g_atk += l2_reg * atk
            g_dfc += l2_reg * dfc

            g_int = float(np.sum(res_h) + np.sum(res_a))
            g_ha = float(np.sum(res_h))
            grad = np.concatenate([g_atk, g_dfc, np.array([g_int, g_ha], dtype=np.float64)])
            return loss, grad

        x0 = np.zeros(2 * n_t + 2, dtype=np.float64)
        x0[2 * n_t] = math.log(max(0.3, float(np.mean(np.concatenate([y_h, y_a])))))
        x0[2 * n_t + 1] = 0.20

        res = minimize(_obj_and_grad, x0=x0, jac=True, method="L-BFGS-B")
        atk_arr = res.x[:n_t]
        dfc_arr = res.x[n_t : 2 * n_t]
        return cls(
            xg_source=provider,
            teams=teams,
            attack={t: float(atk_arr[i]) for i, t in enumerate(teams)},
            defence={t: float(dfc_arr[i]) for i, t in enumerate(teams)},
            intercept=float(res.x[2 * n_t]),
            home_adv=float(res.x[2 * n_t + 1]),
            effective_matches=eff,
        )

    def predict_expected_goals(
        self, home_club_id: str, away_club_id: str
    ) -> tuple[float, float, float] | None:
        """Return ``(xg_home, xg_away, min_effective_matches)`` or None if a club is unseen."""
        if home_club_id not in self.attack or away_club_id not in self.attack:
            return None
        eta_h = (
            self.intercept + self.home_adv + self.attack[home_club_id] + self.defence[away_club_id]
        )
        eta_a = self.intercept + self.attack[away_club_id] + self.defence[home_club_id]
        mu_h = max(_MIN_LAMBDA, min(_MAX_LAMBDA, math.exp(max(-2.0, min(2.0, eta_h)))))
        mu_a = max(_MIN_LAMBDA, min(_MAX_LAMBDA, math.exp(max(-2.0, min(2.0, eta_a)))))
        min_eff = min(
            self.effective_matches.get(home_club_id, 0.0),
            self.effective_matches.get(away_club_id, 0.0),
        )
        return mu_h, mu_a, min_eff


@dataclass(frozen=True)
class TouchlineDixonColesConfig:
    """Hyperparameters for the Touchline hybrid Dixon-Coles statistical baseline."""

    xi: float = 0.0018
    lookback_days: int = 1095
    max_dc_weight: float = 0.55
    dc_shrink_matches: float = 12.0
    max_xg_weight: float = 0.35
    xg_shrink_matches: float = 8.0
    xg_l2_reg: float = 1.5
    max_goals: int = 10
    top_k_scorelines: int = 5
    elo_home_advantage: float = 55.0
    use_bivariate_poisson: bool = False
    model_name: str = "touchline_hybrid_dc"


class TouchlineDixonColesModel:
    """Time-decayed Dixon-Coles (or Bivariate Poisson) model blended with Elo prior and xG."""

    def __init__(
        self,
        *,
        config: TouchlineDixonColesConfig,
        elo_model: EloOutcomeModel,
        goal_model: pbm.DixonColesGoalModel | pbm.BivariatePoissonGoalModel | None,
        xg_model: XgRateModel | None,
        dc_teams: set[str],
        effective_dc_matches: dict[str, float],
        league_avg_home_goals: float,
        league_avg_away_goals: float,
        fitted_rho: float,
        as_of_date: str,
    ) -> None:
        self.config = config
        self.elo_model = elo_model
        self.goal_model = goal_model
        self.xg_model = xg_model
        self.dc_teams = dc_teams
        self.effective_dc_matches = effective_dc_matches
        self.league_avg_home_goals = league_avg_home_goals
        self.league_avg_away_goals = league_avg_away_goals
        self.fitted_rho = fitted_rho
        self.as_of_date = as_of_date

    @classmethod
    def fit(
        cls,
        matches: Sequence[TrainingMatch],
        *,
        as_of_date: str,
        config: TouchlineDixonColesConfig = TouchlineDixonColesConfig(),
    ) -> TouchlineDixonColesModel:
        """Fit the hybrid model strictly on matches with ``match_date < as_of_date``."""
        _assert_no_leakage(matches, as_of_date)
        # Validate single-provider xG invariant across all input matches
        validate_single_xg_source(matches)

        elo_model = EloOutcomeModel.fit(
            matches, home_advantage=config.elo_home_advantage, as_of_date=as_of_date
        )

        ref_date = date.fromisoformat(as_of_date)
        cutoff = (ref_date - timedelta(days=config.lookback_days)).isoformat()
        window = [m for m in matches if m.match_date >= cutoff]

        if not window:
            return cls(
                config=config,
                elo_model=elo_model,
                goal_model=None,
                xg_model=None,
                dc_teams=set(),
                effective_dc_matches={},
                league_avg_home_goals=1.45,
                league_avg_away_goals=1.15,
                fitted_rho=-0.04,
                as_of_date=as_of_date,
            )

        avg_h = float(np.mean([m.home_goals for m in window]))
        avg_a = float(np.mean([m.away_goals for m in window]))

        # Fit penaltyblog Dixon-Coles or Bivariate Poisson with exponential time decay
        base_ts = pd.Timestamp(as_of_date)
        dates = pd.to_datetime([m.match_date for m in window])
        weights = np.asarray(
            pbm.dixon_coles_weights(dates, xi=config.xi, base_date=base_ts), dtype=np.float64
        )

        eff_dc: dict[str, float] = {}
        for m, w in zip(window, weights, strict=True):
            eff_dc[m.home_club_id] = eff_dc.get(m.home_club_id, 0.0) + float(w)
            eff_dc[m.away_club_id] = eff_dc.get(m.away_club_id, 0.0) + float(w)

        h_goals = np.array([m.home_goals for m in window], dtype=np.int64)
        a_goals = np.array([m.away_goals for m in window], dtype=np.int64)
        h_teams = [m.home_club_id for m in window]
        a_teams = [m.away_club_id for m in window]

        goal_model: pbm.DixonColesGoalModel | pbm.BivariatePoissonGoalModel | None = None
        fitted_rho = -0.04
        dc_teams: set[str] = set()
        if len(window) >= 30 and config.max_dc_weight > 0.0:
            if config.use_bivariate_poisson:
                bp = pbm.BivariatePoissonGoalModel(
                    h_goals, a_goals, h_teams, a_teams, weights=weights
                )
                bp.fit()
                goal_model = bp
                fitted_rho = -0.04
            else:
                dc = pbm.DixonColesGoalModel(h_goals, a_goals, h_teams, a_teams, weights=weights)
                dc.fit()
                goal_model = dc
                params = dc.get_params()
                raw_rho = float(params.get("rho", -0.04))
                # Clamp extreme small-sample rho estimates to sensible football range
                fitted_rho = max(-0.20, min(0.10, raw_rho))
            dc_teams = set(h_teams) | set(a_teams)

        xg_model: XgRateModel | None = None
        if config.max_xg_weight > 0.0:
            xg_model = XgRateModel.fit(
                window,
                as_of_date=as_of_date,
                xi=config.xi,
                l2_reg=config.xg_l2_reg,
            )

        return cls(
            config=config,
            elo_model=elo_model,
            goal_model=goal_model,
            xg_model=xg_model,
            dc_teams=dc_teams,
            effective_dc_matches=eff_dc,
            league_avg_home_goals=avg_h,
            league_avg_away_goals=avg_a,
            fitted_rho=fitted_rho,
            as_of_date=as_of_date,
        )

    def predict(
        self,
        home_club_id: str,
        away_club_id: str,
        *,
        home_elo: float | None = None,
        away_elo: float | None = None,
    ) -> MatchPrediction:
        """Predict match probabilities, expected goals, and scoreline grid."""
        cfg = self.config

        # 1. Pure Bivariate Poisson path (direct penaltyblog grid when max_dc_weight == 1.0)
        if (
            cfg.use_bivariate_poisson
            and isinstance(self.goal_model, pbm.BivariatePoissonGoalModel)
            and home_club_id in self.dc_teams
            and away_club_id in self.dc_teams
            and cfg.max_dc_weight >= 0.999
        ):
            bp_grid = self.goal_model.predict(
                home_club_id, away_club_id, max_goals=cfg.max_goals + 1, normalize=True
            )
            return _grid_to_prediction(
                bp_grid,
                home_club_id=home_club_id,
                away_club_id=away_club_id,
                rho=0.0,
                model_name=cfg.model_name,
                xg_source_used=None,
                dc_weight_used=1.0,
                xg_weight_used=0.0,
                top_k=cfg.top_k_scorelines,
            )

        # 2. Prior goal rates: Elo prior when Elo ratings exist, else league averages
        if home_elo is not None and away_elo is not None:
            prior_h, prior_a = self.elo_model.predict_expected_goals(home_elo, away_elo)
        else:
            prior_h, prior_a = self.league_avg_home_goals, self.league_avg_away_goals

        # 3. Dixon-Coles goal rates (if both clubs are present in DC window)
        dc_weight_used = 0.0
        log_h = math.log(prior_h)
        log_a = math.log(prior_a)

        if (
            self.goal_model is not None
            and home_club_id in self.dc_teams
            and away_club_id in self.dc_teams
            and cfg.max_dc_weight > 0.0
        ):
            if isinstance(self.goal_model, pbm.DixonColesGoalModel):
                params = self.goal_model.get_params()
                h_atk = float(params[f"attack_{home_club_id}"])
                a_atk = float(params[f"attack_{away_club_id}"])
                h_def = float(params[f"defence_{home_club_id}"])
                a_def = float(params[f"defence_{away_club_id}"])
                ha = float(params.get("home_advantage", 0.0))
                dc_h = max(_MIN_LAMBDA, min(_MAX_LAMBDA, math.exp(h_atk + a_def + ha)))
                dc_a = max(_MIN_LAMBDA, min(_MAX_LAMBDA, math.exp(a_atk + h_def)))
            else:
                dc_grid = self.goal_model.predict(
                    home_club_id, away_club_id, max_goals=cfg.max_goals + 1, normalize=True
                )
                dc_h = max(_MIN_LAMBDA, min(_MAX_LAMBDA, float(dc_grid.home_goal_expectation)))
                dc_a = max(_MIN_LAMBDA, min(_MAX_LAMBDA, float(dc_grid.away_goal_expectation)))

            min_eff = min(
                self.effective_dc_matches.get(home_club_id, 0.0),
                self.effective_dc_matches.get(away_club_id, 0.0),
            )
            if cfg.dc_shrink_matches <= 0.0:
                dc_weight_used = cfg.max_dc_weight
            else:
                dc_weight_used = cfg.max_dc_weight * min(1.0, min_eff / cfg.dc_shrink_matches)

            log_h = dc_weight_used * math.log(dc_h) + (1.0 - dc_weight_used) * log_h
            log_a = dc_weight_used * math.log(dc_a) + (1.0 - dc_weight_used) * log_a

        # 4. Single-provider continuous xG rate blend (active when xG exists, e.g. 2026-27)
        xg_weight_used = 0.0
        xg_source_used: str | None = None
        if self.xg_model is not None and cfg.max_xg_weight > 0.0:
            xg_est = self.xg_model.predict_expected_goals(home_club_id, away_club_id)
            if xg_est is not None:
                xg_h, xg_a, min_xg_eff = xg_est
                if cfg.xg_shrink_matches <= 0.0:
                    xg_weight_used = cfg.max_xg_weight
                else:
                    xg_weight_used = cfg.max_xg_weight * min(
                        1.0, min_xg_eff / cfg.xg_shrink_matches
                    )
                log_h = (1.0 - xg_weight_used) * log_h + xg_weight_used * math.log(xg_h)
                log_a = (1.0 - xg_weight_used) * log_a + xg_weight_used * math.log(xg_a)
                xg_source_used = self.xg_model.xg_source

        mu_h = max(_MIN_LAMBDA, min(_MAX_LAMBDA, math.exp(log_h)))
        mu_a = max(_MIN_LAMBDA, min(_MAX_LAMBDA, math.exp(log_a)))
        safe_rho = _safe_dixon_coles_rho(mu_h, mu_a, self.fitted_rho)

        final_grid = pbm.create_dixon_coles_grid(
            mu_h, mu_a, rho=safe_rho, max_goals=cfg.max_goals + 1
        )
        return _grid_to_prediction(
            final_grid,
            home_club_id=home_club_id,
            away_club_id=away_club_id,
            rho=safe_rho,
            model_name=cfg.model_name,
            xg_source_used=xg_source_used,
            dc_weight_used=dc_weight_used,
            xg_weight_used=xg_weight_used,
            top_k=cfg.top_k_scorelines,
        )
