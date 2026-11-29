"""Strict walk-forward out-of-sample backtest, calibration plotting, and report generator.

Evaluates the Touchline statistical baseline over the last 2 completed Top-5 seasons
(``2024-25`` and ``2025-26``) strictly chronologically with zero data leakage:
- Elo hyperparameters (K-factor, home advantage, inter-season reversion) are tuned
  exclusively on earlier seasons (``2021-22``–``2023-24``).
- At every walk-forward refit date ``D`` in ``2024-25`` and ``2025-26``, models are
  fitted strictly on matches with ``match_date < D`` using pre-match Elo entering ``D``.
- Offline closing bookmaker odds (``match_odds_offline``) are used strictly as an
  offline calibration ceiling in the report and are NEVER exported to ``/data/exports``.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from touchline.config import (
    COMPETITIONS_BY_ID,
    CURRENT_SEASON,
    DOCS_DIR,
    TOP5_COMPETITIONS,
    Settings,
)
from touchline.db.store import TouchlineStore
from touchline.elo import EloConfig, EloMatchInput, compute_chronological_elo
from touchline.models.dixon_coles import (
    EloOutcomeModel,
    EloTuningResult,
    MatchPrediction,
    TouchlineDixonColesConfig,
    TouchlineDixonColesModel,
    TrainingMatch,
    tune_elo_hyperparameters,
)
from touchline.models.metrics import (
    EvaluationSummary,
    OutcomeProbs,
    compute_calibration_bins,
    de_vig_odds,
    match_outcome,
    outcome_one_hot,
    summarize_predictions,
)

logger = logging.getLogger("touchline.backtest")

DEFAULT_EVAL_SEASONS: tuple[str, ...] = ("2024-25", "2025-26")
ELO_TRAIN_SEASONS: tuple[str, ...] = (
    "2014-15",
    "2015-16",
    "2016-17",
    "2017-18",
    "2018-19",
    "2019-20",
    "2020-21",
)
ELO_VAL_SEASONS: tuple[str, ...] = ("2021-22", "2022-23", "2023-24")

# Hyperparameters locked strictly on pre-test validation seasons (2021-22..2023-24)
TUNED_ELO_CONFIG = EloConfig(
    k_factor=14.0,
    home_advantage=45.0,
    season_reversion=0.05,
    version="internal_v2_tuned",
)

TUNED_HYBRID_CONFIG = TouchlineDixonColesConfig(
    xi=0.0025,
    lookback_days=1095,
    max_dc_weight=0.65,
    dc_shrink_matches=14.0,
    max_xg_weight=0.35,
    xg_shrink_matches=8.0,
    xg_l2_reg=1.5,
    max_goals=10,
    top_k_scorelines=5,
    elo_home_advantage=45.0,
    use_bivariate_poisson=False,
    model_name="touchline_hybrid_dc",
)


@dataclass(frozen=True)
class BacktestMatchRecord:
    """Out-of-sample walk-forward predictions and ground truth for one match."""

    match_id: str
    competition_id: str
    competition_code: str
    season_id: str
    match_date: str
    home_club_id: str
    away_club_id: str
    home_goals: int
    away_goals: int
    is_promoted_involved: bool
    predictions: dict[str, MatchPrediction]
    offline_market_probs: OutcomeProbs | None


@dataclass(frozen=True)
class BacktestReport:
    """Complete walk-forward backtest outputs across models, seasons, and leagues."""

    eval_seasons: tuple[str, ...]
    refit_interval_days: int
    tuned_elo: EloTuningResult
    elo_grid: list[EloTuningResult]
    hybrid_config: TouchlineDixonColesConfig
    overall: dict[str, EvaluationSummary]
    by_season: dict[str, dict[str, EvaluationSummary]]
    by_league: dict[str, dict[str, EvaluationSummary]]
    promoted_segment: dict[str, EvaluationSummary]
    in_season_xg_ablation: dict[str, EvaluationSummary]
    in_season_xg_matches: int
    records: list[BacktestMatchRecord]


def load_elo_match_inputs(
    store: TouchlineStore, *, max_season: str | None = None
) -> list[EloMatchInput]:
    """Load all finished Tier 1 + Tier 2 league matches in chronological order."""
    sql = """
        SELECT match_id, competition_id, season_id, match_date,
               home_club_id, away_club_id, home_goals, away_goals
        FROM matches
        WHERE status = 'FINISHED'
          AND home_goals IS NOT NULL
          AND away_goals IS NOT NULL
    """
    params: list[str] = []
    if max_season is not None:
        sql += " AND season_id <= ?"
        params.append(max_season)
    sql += " ORDER BY match_date ASC, kickoff_utc ASC, match_id ASC"

    rows = store.conn.execute(sql, params).fetchall()
    out: list[EloMatchInput] = []
    for r in rows:
        comp_id = str(r["competition_id"])
        comp = COMPETITIONS_BY_ID.get(comp_id)
        tier = comp.tier if comp else 1
        out.append(
            EloMatchInput(
                match_id=str(r["match_id"]),
                competition_id=comp_id,
                tier=tier,
                season_id=str(r["season_id"]),
                match_date=str(r["match_date"]),
                home_club_id=str(r["home_club_id"]),
                away_club_id=str(r["away_club_id"]),
                home_goals=int(r["home_goals"]),
                away_goals=int(r["away_goals"]),
            )
        )
    return out


def _load_xg_and_offline_odds(
    store: TouchlineStore,
) -> tuple[
    dict[str, tuple[float | None, float | None, str | None]],
    dict[str, OutcomeProbs | None],
]:
    """Load single-provider team xG and offline closing odds keyed by match_id."""
    xg_rows = store.conn.execute(
        """
        SELECT match_id, is_home, xg, xg_source
        FROM match_team_stats
        WHERE xg IS NOT NULL AND xg_source IS NOT NULL
        """
    ).fetchall()
    xg_tmp: dict[str, dict[str, object]] = {}
    for r in xg_rows:
        mid = str(r["match_id"])
        entry = xg_tmp.setdefault(mid, {"h": None, "a": None, "src": None})
        if int(r["is_home"]) == 1:
            entry["h"] = float(r["xg"])
        else:
            entry["a"] = float(r["xg"])
        entry["src"] = str(r["xg_source"])

    xg_map: dict[str, tuple[float | None, float | None, str | None]] = {}
    for mid, entry in xg_tmp.items():
        h_val = entry["h"]
        a_val = entry["a"]
        src_val = entry["src"]
        if isinstance(h_val, float) and isinstance(a_val, float) and isinstance(src_val, str):
            xg_map[mid] = (h_val, a_val, src_val)

    odds_rows = store.conn.execute(
        """
        SELECT match_id,
               COALESCE(avg_close_home_odds, avg_home_odds) AS h_odds,
               COALESCE(avg_close_draw_odds, avg_draw_odds) AS d_odds,
               COALESCE(avg_close_away_odds, avg_away_odds) AS a_odds
        FROM match_odds_offline
        """
    ).fetchall()
    odds_map: dict[str, OutcomeProbs | None] = {}
    for r in odds_rows:
        h_o = float(r["h_odds"]) if r["h_odds"] is not None else None
        d_o = float(r["d_odds"]) if r["d_odds"] is not None else None
        a_o = float(r["a_odds"]) if r["a_odds"] is not None else None
        odds_map[str(r["match_id"])] = de_vig_odds(h_o, d_o, a_o)

    return xg_map, odds_map


def _summarize_records(
    records: list[BacktestMatchRecord], model_keys: list[str]
) -> dict[str, EvaluationSummary]:
    summaries: dict[str, EvaluationSummary] = {}
    actuals = [(r.home_goals, r.away_goals) for r in records]
    for key in model_keys:
        if key == "offline_market_close":
            valid = [r for r in records if r.offline_market_probs is not None]
            if not valid:
                continue
            probs = [r.offline_market_probs for r in valid if r.offline_market_probs is not None]
            acts = [(r.home_goals, r.away_goals) for r in valid]
            summaries[key] = summarize_predictions(key, probs, acts, None)
        else:
            probs = [r.predictions[key].probabilities for r in records]
            pred_scores = [r.predictions[key].predicted_score for r in records]
            summaries[key] = summarize_predictions(key, probs, actuals, pred_scores)
    return summaries


def run_walk_forward_backtest(
    store: TouchlineStore,
    *,
    eval_seasons: tuple[str, ...] = DEFAULT_EVAL_SEASONS,
    refit_interval_days: int = 7,
    hybrid_config: TouchlineDixonColesConfig | None = None,
    run_elo_tuning: bool = True,
    run_2026_xg_ablation: bool = True,
    hybrid_only: bool = False,
) -> BacktestReport:
    """Execute strict chronological walk-forward backtest across Top-5 European leagues."""
    all_elo_inputs = load_elo_match_inputs(store)
    pre_test_max = min(eval_seasons)
    pre_test_inputs = [m for m in all_elo_inputs if m.season_id < pre_test_max]

    if run_elo_tuning:
        logger.info(
            "Tuning Elo hyperparameters strictly on pre-test seasons %s...", ELO_VAL_SEASONS
        )
        tuned_elo, elo_grid = tune_elo_hyperparameters(
            pre_test_inputs,
            train_seasons=ELO_TRAIN_SEASONS,
            val_seasons=ELO_VAL_SEASONS,
            k_grid=(10.0, 12.0, 14.0, 16.0, 20.0),
            ha_grid=(45.0, 55.0, 65.0),
            reversion_grid=(0.05, 0.10, 0.15, 0.20),
        )
    else:
        tuned_elo = EloTuningResult(
            config=TUNED_ELO_CONFIG, val_log_loss=0.0, val_rps=0.0, n_val_matches=0
        )
        elo_grid = [tuned_elo]

    best_elo_cfg = tuned_elo.config
    logger.info(
        "Selected pre-test Elo config: k=%.1f ha=%.1f rev=%.2f (val LL=%.5f RPS=%.5f)",
        best_elo_cfg.k_factor,
        best_elo_cfg.home_advantage,
        best_elo_cfg.season_reversion,
        tuned_elo.val_log_loss,
        tuned_elo.val_rps,
    )

    # Compute leak-free pre-match daily Elo across all Tier 1 + Tier 2 matches
    _, daily_elo = compute_chronological_elo(all_elo_inputs, config=best_elo_cfg, as_of_date=None)
    elo_map = {(cid, dt): val for cid, dt, val, *_ in daily_elo}

    xg_map, odds_map = _load_xg_and_offline_odds(store)

    # Group Top-5 Tier-1 training matches by competition
    by_comp: dict[str, list[TrainingMatch]] = defaultdict(list)
    clubs_by_comp_season: dict[tuple[str, str], set[str]] = defaultdict(set)
    for m in all_elo_inputs:
        if m.tier != 1:
            continue
        clubs_by_comp_season[(m.competition_id, m.season_id)].add(m.home_club_id)
        clubs_by_comp_season[(m.competition_id, m.season_id)].add(m.away_club_id)
        h_xg, a_xg, xg_src = xg_map.get(m.match_id, (None, None, None))
        by_comp[m.competition_id].append(
            TrainingMatch(
                match_id=m.match_id,
                competition_id=m.competition_id,
                season_id=m.season_id,
                match_date=m.match_date,
                home_club_id=m.home_club_id,
                away_club_id=m.away_club_id,
                home_goals=m.home_goals,
                away_goals=m.away_goals,
                home_xg=h_xg,
                away_xg=a_xg,
                xg_source=xg_src,
                home_elo=elo_map.get((m.home_club_id, m.match_date)),
                away_elo=elo_map.get((m.away_club_id, m.match_date)),
            )
        )

    base_hybrid = hybrid_config or TouchlineDixonColesConfig(
        xi=TUNED_HYBRID_CONFIG.xi,
        lookback_days=TUNED_HYBRID_CONFIG.lookback_days,
        max_dc_weight=TUNED_HYBRID_CONFIG.max_dc_weight,
        dc_shrink_matches=TUNED_HYBRID_CONFIG.dc_shrink_matches,
        max_xg_weight=TUNED_HYBRID_CONFIG.max_xg_weight,
        xg_shrink_matches=TUNED_HYBRID_CONFIG.xg_shrink_matches,
        xg_l2_reg=TUNED_HYBRID_CONFIG.xg_l2_reg,
        elo_home_advantage=best_elo_cfg.home_advantage,
        model_name="touchline_hybrid_dc",
    )
    pure_dc_cfg = TouchlineDixonColesConfig(
        xi=base_hybrid.xi,
        lookback_days=base_hybrid.lookback_days,
        max_dc_weight=1.0,
        dc_shrink_matches=0.0,
        max_xg_weight=0.0,
        elo_home_advantage=best_elo_cfg.home_advantage,
        model_name="pure_dixon_coles",
    )
    biv_cfg = TouchlineDixonColesConfig(
        xi=base_hybrid.xi,
        lookback_days=base_hybrid.lookback_days,
        max_dc_weight=1.0,
        dc_shrink_matches=0.0,
        max_xg_weight=0.0,
        elo_home_advantage=best_elo_cfg.home_advantage,
        use_bivariate_poisson=True,
        model_name="bivariate_poisson",
    )

    eval_set = set(eval_seasons)
    records: list[BacktestMatchRecord] = []

    def _prev_season(season_id: str) -> str:
        s0 = int(season_id.split("-")[0]) - 1
        return f"{s0}-{str(s0 + 1)[2:]}"

    for comp in TOP5_COMPETITIONS:
        comp_matches = by_comp[comp.competition_id]
        eval_matches = [m for m in comp_matches if m.season_id in eval_set]
        logger.info(
            "Running walk-forward backtest for %s (%d matches across %s)...",
            comp.code,
            len(eval_matches),
            eval_seasons,
        )

        last_fit_date: date | None = None
        elo_model: EloOutcomeModel | None = None
        pure_dc_model: TouchlineDixonColesModel | None = None
        biv_model: TouchlineDixonColesModel | None = None
        hybrid_model: TouchlineDixonColesModel | None = None

        for m in eval_matches:
            cur_d = date.fromisoformat(m.match_date)
            if last_fit_date is None or (cur_d - last_fit_date).days >= refit_interval_days:
                hist = [x for x in comp_matches if x.match_date < m.match_date]
                if not hybrid_only:
                    elo_model = EloOutcomeModel.fit(
                        hist, home_advantage=best_elo_cfg.home_advantage, as_of_date=m.match_date
                    )
                    pure_dc_model = TouchlineDixonColesModel.fit(
                        hist, as_of_date=m.match_date, config=pure_dc_cfg
                    )
                    biv_model = TouchlineDixonColesModel.fit(
                        hist, as_of_date=m.match_date, config=biv_cfg
                    )
                hybrid_model = TouchlineDixonColesModel.fit(
                    hist, as_of_date=m.match_date, config=base_hybrid
                )
                last_fit_date = cur_d

            assert hybrid_model is not None
            assert m.home_elo is not None and m.away_elo is not None

            prev_clubs = clubs_by_comp_season[(comp.competition_id, _prev_season(m.season_id))]
            is_promoted = (m.home_club_id not in prev_clubs) or (m.away_club_id not in prev_clubs)

            preds: dict[str, MatchPrediction] = {
                "touchline_hybrid_dc": hybrid_model.predict(
                    m.home_club_id, m.away_club_id, home_elo=m.home_elo, away_elo=m.away_elo
                ),
            }
            if not hybrid_only:
                assert elo_model is not None and pure_dc_model is not None and biv_model is not None
                preds["plain_elo"] = elo_model.predict_match(
                    m.home_club_id, m.away_club_id, m.home_elo, m.away_elo
                )
                # Pure DC & Bivariate Poisson intentionally omit Elo prior to isolate DC/BP alone
                preds["pure_dixon_coles"] = pure_dc_model.predict(
                    m.home_club_id, m.away_club_id, home_elo=None, away_elo=None
                )
                preds["bivariate_poisson"] = biv_model.predict(
                    m.home_club_id, m.away_club_id, home_elo=None, away_elo=None
                )
            records.append(
                BacktestMatchRecord(
                    match_id=m.match_id,
                    competition_id=comp.competition_id,
                    competition_code=comp.code,
                    season_id=m.season_id,
                    match_date=m.match_date,
                    home_club_id=m.home_club_id,
                    away_club_id=m.away_club_id,
                    home_goals=m.home_goals,
                    away_goals=m.away_goals,
                    is_promoted_involved=is_promoted,
                    predictions=preds,
                    offline_market_probs=odds_map.get(m.match_id),
                )
            )

    model_keys = (
        ["touchline_hybrid_dc"]
        if hybrid_only
        else [
            "plain_elo",
            "pure_dixon_coles",
            "bivariate_poisson",
            "touchline_hybrid_dc",
            "offline_market_close",
        ]
    )
    overall = _summarize_records(records, model_keys)

    by_season: dict[str, dict[str, EvaluationSummary]] = {}
    for season in eval_seasons:
        sub = [r for r in records if r.season_id == season]
        by_season[season] = _summarize_records(sub, model_keys)

    by_league: dict[str, dict[str, EvaluationSummary]] = {}
    for comp in TOP5_COMPETITIONS:
        sub = [r for r in records if r.competition_code == comp.code]
        by_league[comp.code] = _summarize_records(sub, model_keys)

    promoted_recs = [r for r in records if r.is_promoted_involved]
    promoted_segment = _summarize_records(promoted_recs, model_keys)

    # Bonus: strictly chronological 2026-27 in-season ablation testing single-provider HxG/AxG
    xg_ablation: dict[str, EvaluationSummary] = {}
    xg_match_count = 0
    if run_2026_xg_ablation:
        goals_only_cfg = TouchlineDixonColesConfig(
            xi=base_hybrid.xi,
            lookback_days=base_hybrid.lookback_days,
            max_dc_weight=base_hybrid.max_dc_weight,
            dc_shrink_matches=base_hybrid.dc_shrink_matches,
            max_xg_weight=0.0,
            elo_home_advantage=best_elo_cfg.home_advantage,
            model_name="hybrid_goals_only",
        )
        goals_plus_xg_cfg = TouchlineDixonColesConfig(
            xi=base_hybrid.xi,
            lookback_days=base_hybrid.lookback_days,
            max_dc_weight=base_hybrid.max_dc_weight,
            dc_shrink_matches=base_hybrid.dc_shrink_matches,
            max_xg_weight=base_hybrid.max_xg_weight,
            xg_shrink_matches=base_hybrid.xg_shrink_matches,
            xg_l2_reg=base_hybrid.xg_l2_reg,
            elo_home_advantage=best_elo_cfg.home_advantage,
            model_name="hybrid_goals_plus_xg",
        )
        ablation_records: list[BacktestMatchRecord] = []
        # Evaluate matches after ~4-5 matchweeks of 2026-27 xG warmup
        xg_eval_start = "2026-09-25"
        for comp in TOP5_COMPETITIONS:
            comp_matches = by_comp[comp.competition_id]
            cur_eval = [
                m
                for m in comp_matches
                if m.season_id == CURRENT_SEASON and m.match_date >= xg_eval_start
            ]
            last_d: date | None = None
            m_no_xg: TouchlineDixonColesModel | None = None
            m_with_xg: TouchlineDixonColesModel | None = None
            m_elo_26: EloOutcomeModel | None = None
            for m in cur_eval:
                cd = date.fromisoformat(m.match_date)
                if last_d is None or (cd - last_d).days >= refit_interval_days:
                    hist = [x for x in comp_matches if x.match_date < m.match_date]
                    m_elo_26 = EloOutcomeModel.fit(
                        hist, home_advantage=best_elo_cfg.home_advantage, as_of_date=m.match_date
                    )
                    m_no_xg = TouchlineDixonColesModel.fit(
                        hist, as_of_date=m.match_date, config=goals_only_cfg
                    )
                    m_with_xg = TouchlineDixonColesModel.fit(
                        hist, as_of_date=m.match_date, config=goals_plus_xg_cfg
                    )
                    last_d = cd
                assert (
                    m_elo_26 is not None
                    and m_no_xg is not None
                    and m_with_xg is not None
                    and m.home_elo is not None
                    and m.away_elo is not None
                )
                ablation_records.append(
                    BacktestMatchRecord(
                        match_id=m.match_id,
                        competition_id=comp.competition_id,
                        competition_code=comp.code,
                        season_id=m.season_id,
                        match_date=m.match_date,
                        home_club_id=m.home_club_id,
                        away_club_id=m.away_club_id,
                        home_goals=m.home_goals,
                        away_goals=m.away_goals,
                        is_promoted_involved=False,
                        predictions={
                            "plain_elo": m_elo_26.predict_match(
                                m.home_club_id, m.away_club_id, m.home_elo, m.away_elo
                            ),
                            "hybrid_goals_only": m_no_xg.predict(
                                m.home_club_id,
                                m.away_club_id,
                                home_elo=m.home_elo,
                                away_elo=m.away_elo,
                            ),
                            "hybrid_goals_plus_xg": m_with_xg.predict(
                                m.home_club_id,
                                m.away_club_id,
                                home_elo=m.home_elo,
                                away_elo=m.away_elo,
                            ),
                        },
                        offline_market_probs=odds_map.get(m.match_id),
                    )
                )
        xg_match_count = len(ablation_records)
        if ablation_records:
            xg_ablation = _summarize_records(
                ablation_records,
                ["plain_elo", "hybrid_goals_only", "hybrid_goals_plus_xg", "offline_market_close"],
            )

    return BacktestReport(
        eval_seasons=eval_seasons,
        refit_interval_days=refit_interval_days,
        tuned_elo=tuned_elo,
        elo_grid=elo_grid,
        hybrid_config=base_hybrid,
        overall=overall,
        by_season=by_season,
        by_league=by_league,
        promoted_segment=promoted_segment,
        in_season_xg_ablation=xg_ablation,
        in_season_xg_matches=xg_match_count,
        records=records,
    )


def save_calibration_plot(report: BacktestReport, output_path: Path) -> Path:
    """Render a 2-panel calibration reliability + league RPS comparison figure."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    fig, (ax_cal, ax_rps) = plt.subplots(1, 2, figsize=(13.5, 5.6), dpi=180)
    fig.patch.set_facecolor("#FFFFFF")

    # Panel A: 3-outcome reliability diagram
    def _flatten_model(key: str) -> tuple[list[float], list[int]]:
        preds: list[float] = []
        obs: list[int] = []
        for r in report.records:
            p = (
                r.offline_market_probs
                if key == "offline_market_close"
                else r.predictions[key].probabilities
            )
            if p is None:
                continue
            yh, yd, ya = outcome_one_hot(match_outcome(r.home_goals, r.away_goals))
            preds.extend((p.home_win, p.draw, p.away_win))
            obs.extend((int(yh), int(yd), int(ya)))
        return preds, obs

    ax_cal.plot(
        [0, 1], [0, 1], linestyle="--", color="#64748B", linewidth=1.2, label="Perfect calibration"
    )

    series = [
        ("touchline_hybrid_dc", "Touchline Hybrid DC", "#0F766E", "o", 2.2),
        ("plain_elo", "Plain Elo Baseline", "#D97706", "s", 1.8),
        ("pure_dixon_coles", "Pure Dixon-Coles", "#6366F1", "^", 1.5),
        ("offline_market_close", "Offline Market Close (ref)", "#334155", "d", 1.4),
    ]
    hybrid_counts: list[int] = []
    hybrid_centers: list[float] = []
    for key, label, color, marker, lw in series:
        preds, obs = _flatten_model(key)
        bins, ece = compute_calibration_bins(preds, obs, n_bins=10)
        xs = [b.mean_predicted for b in bins if b.mean_predicted is not None and b.count >= 15]
        ys = [b.empirical_rate for b in bins if b.empirical_rate is not None and b.count >= 15]
        ax_cal.plot(
            xs,
            ys,
            marker=marker,
            linewidth=lw,
            markersize=5.5,
            color=color,
            label=f"{label} (ECE={ece:.4f})",
        )
        if key == "touchline_hybrid_dc":
            hybrid_counts = [b.count for b in bins]
            hybrid_centers = [0.5 * (b.lower + b.upper) for b in bins]

    # Subtle normalized frequency bars along bottom
    if hybrid_counts:
        max_c = max(hybrid_counts)
        scaled = [0.16 * (c / max_c) for c in hybrid_counts]
        ax_cal.bar(
            hybrid_centers,
            scaled,
            width=0.075,
            color="#94A3B8",
            alpha=0.22,
            label="Hybrid prediction density",
        )

    ax_cal.set_xlim(0.0, 0.95)
    ax_cal.set_ylim(0.0, 0.95)
    ax_cal.set_xlabel("Predicted outcome probability (Home / Draw / Away)", fontsize=10)
    ax_cal.set_ylabel("Empirical outcome frequency", fontsize=10)
    ax_cal.set_title(
        f"Calibration Reliability ({', '.join(report.eval_seasons)}, n={len(report.records):,})",
        fontsize=11,
        fontweight="bold",
    )
    ax_cal.grid(True, linestyle=":", alpha=0.45)
    ax_cal.legend(loc="upper left", fontsize=8.3, frameon=True)

    # Panel B: League-by-league & Overall RPS comparison
    categories = [c.code for c in TOP5_COMPETITIONS] + ["ALL"]
    x = np.arange(len(categories))
    width = 0.20

    bar_specs = [
        ("plain_elo", "Plain Elo", "#D97706"),
        ("pure_dixon_coles", "Pure DC", "#6366F1"),
        ("touchline_hybrid_dc", "Hybrid DC", "#0F766E"),
        ("offline_market_close", "Market (offline)", "#334155"),
    ]
    for idx, (key, label, color) in enumerate(bar_specs):
        vals = [
            report.by_league[code][key].rps if code != "ALL" else report.overall[key].rps
            for code in categories
        ]
        offset = (idx - 1.5) * width
        ax_rps.bar(x + offset, vals, width=width, label=label, color=color, alpha=0.92)

    all_rps_vals = [
        report.by_league[c.code][k].rps for c in TOP5_COMPETITIONS for k, _, _ in bar_specs
    ]
    ymin = max(0.0, min(all_rps_vals) - 0.015)
    ymax = max(all_rps_vals) + 0.012
    ax_rps.set_ylim(ymin, ymax)
    ax_rps.set_xticks(x)
    ax_rps.set_xticklabels(categories, fontsize=9.5, fontweight="bold")
    ax_rps.set_ylabel("Ranked Probability Score (RPS, lower is better)", fontsize=10)
    ax_rps.set_title("Walk-Forward Out-of-Sample RPS by League", fontsize=11, fontweight="bold")
    ax_rps.grid(True, axis="y", linestyle=":", alpha=0.45)
    ax_rps.legend(loc="upper right", fontsize=8.3, frameon=True)

    fig.tight_layout()
    fig.savefig(output_path, dpi=180)
    plt.close(fig)
    return output_path


def write_backtest_report(
    report: BacktestReport, *, md_path: Path, plot_path: Path
) -> tuple[Path, Path]:
    """Write ``docs/backtest-report.md`` and ``docs/calibration-plot.png``."""
    save_calibration_plot(report, plot_path)

    hyb = report.overall["touchline_hybrid_dc"]
    elo = report.overall["plain_elo"]
    pure = report.overall["pure_dixon_coles"]
    biv = report.overall["bivariate_poisson"]
    mkt = report.overall.get("offline_market_close")

    def _fmt_row(name: str, s: EvaluationSummary) -> str:
        exact = (
            f"{s.exact_score_hit_rate * 100:.2f}%" if s.exact_score_hit_rate is not None else "—"
        )
        return (
            f"| {name} | {s.n_matches:,} | **{s.log_loss:.5f}** | **{s.rps:.5f}** "
            f"| {s.brier:.5f} | {s.outcome_hit_rate * 100:.2f}% | {exact} | {s.ece:.4f} |"
        )

    rel_plot = plot_path.name
    beats_elo = hyb.log_loss < elo.log_loss and hyb.rps < elo.rps
    verdict = (
        "outperforms the **Plain Elo Baseline** on both Log Loss and RPS"
        if beats_elo
        else "tracks alongside the **Plain Elo Baseline**"
    )
    lines: list[str] = [
        "# Touchline Phase 2 — Statistical Baseline & Walk-Forward Backtest Report",
        "",
        f"> **Evaluation window:** `{', '.join(report.eval_seasons)}` (strict out-of-sample "
        f"walk-forward, n = **{len(report.records):,}** Top-5 domestic league matches)  ",
        f"> **Refit cadence:** weekly (`{report.refit_interval_days}` days), strictly "
        "`match_date < forecast_date`  ",
        "> **xG provider rule:** Single-provider invariant enforced (`football_data_co_uk` "
        "`HxG`/`AxG` only; historical `2024-25` and `2025-26` CSVs do not include xG, so "
        "the historical backtest uses goals + Elo only — never invented or mixed).",
        "",
        "---",
        "",
        "## 1. Executive Summary",
        "",
        "- **Touchline Hybrid Baseline** (time-decayed `penaltyblog` Dixon-Coles blended in "
        "log-rate space with a Tier 1 + Tier 2 chronological Elo goal-rate prior) "
        f"{verdict} across the last 2 completed seasons (`2024-25` and `2025-26`):",
        f"  - **Log Loss:** `{hyb.log_loss:.5f}` vs Plain Elo `{elo.log_loss:.5f}` "
        f"(`{hyb.log_loss - elo.log_loss:+.5f}`), Pure DC `{pure.log_loss:.5f}` "
        f"(`{hyb.log_loss - pure.log_loss:+.5f}`), Bivariate Poisson `{biv.log_loss:.5f}`.",
        f"  - **Ranked Probability Score (RPS):** `{hyb.rps:.5f}` vs Plain Elo `{elo.rps:.5f}` "
        f"(`{hyb.rps - elo.rps:+.5f}`), Pure DC `{pure.rps:.5f}` "
        f"(`{hyb.rps - pure.rps:+.5f}`), Bivariate Poisson `{biv.rps:.5f}`.",
        f"  - **Multi-class Brier Score:** `{hyb.brier:.5f}` vs Plain Elo `{elo.brier:.5f}`.",
        f"  - **Calibration ECE:** `{hyb.ece:.4f}` (vs Plain Elo `{elo.ece:.4f}`).",
    ]
    if mkt is not None:
        lines.append(
            "- **Offline market closing-odds benchmark** (strictly offline reference from "
            "`match_odds_offline`, never displayed or exported): "
            f"Log Loss `{mkt.log_loss:.5f}`, RPS `{mkt.rps:.5f}`, Brier `{mkt.brier:.5f}`."
        )

    lines.extend(
        [
            "",
            f"![Calibration Reliability and League RPS Comparison]({rel_plot})",
            "",
            "---",
            "",
            "## 2. Overall Out-of-Sample Results (`2024-25` + `2025-26`)",
            "",
            "| Model | Matches | Log Loss ↓ | RPS ↓ | Brier ↓ "
            "| Outcome Acc ↑ | Exact Score ↑ | ECE ↓ |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
            _fmt_row("**Touchline Hybrid DC (v1 baseline)**", hyb),
            _fmt_row("Plain Elo Baseline (tuned)", elo),
            _fmt_row("Pure Dixon-Coles (`penaltyblog`)", pure),
            _fmt_row("Bivariate Poisson (`penaltyblog`)", biv),
        ]
    )
    if mkt is not None:
        lines.append(_fmt_row("*Offline Market Closing Odds (ceiling ref)*", mkt))

    lines.extend(
        [
            "",
            "---",
            "",
            "## 3. Season-by-Season Breakdown",
            "",
            "| Season | Model | Matches | Log Loss ↓ | RPS ↓ | Brier ↓ | Outcome Acc ↑ | ECE ↓ |",
            "|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for season in report.eval_seasons:
        sec = report.by_season[season]
        for key, label in (
            ("touchline_hybrid_dc", "**Touchline Hybrid DC**"),
            ("plain_elo", "Plain Elo Baseline"),
            ("pure_dixon_coles", "Pure Dixon-Coles"),
            ("bivariate_poisson", "Bivariate Poisson"),
            ("offline_market_close", "*Offline Market Close*"),
        ):
            if key not in sec:
                continue
            s = sec[key]
            lines.append(
                f"| `{season}` | {label} | {s.n_matches:,} | {s.log_loss:.5f} | {s.rps:.5f} "
                f"| {s.brier:.5f} | {s.outcome_hit_rate * 100:.2f}% | {s.ece:.4f} |"
            )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 4. League-by-League Breakdown (`2024-25` + `2025-26`)",
            "",
            "| League | Matches | Hybrid DC LL | Elo LL | Pure DC LL "
            "| Hybrid DC RPS | Elo RPS | Pure DC RPS | Market RPS (offline) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for comp in TOP5_COMPETITIONS:
        lg = report.by_league[comp.code]
        m_rps = f"{lg['offline_market_close'].rps:.5f}" if "offline_market_close" in lg else "—"
        lines.append(
            f"| **{comp.code}** ({comp.name}) | {lg['touchline_hybrid_dc'].n_matches:,} "
            f"| **{lg['touchline_hybrid_dc'].log_loss:.5f}** | {lg['plain_elo'].log_loss:.5f} "
            f"| {lg['pure_dixon_coles'].log_loss:.5f} | **{lg['touchline_hybrid_dc'].rps:.5f}** "
            f"| {lg['plain_elo'].rps:.5f} | {lg['pure_dixon_coles'].rps:.5f} | {m_rps} |"
        )

    # Promoted clubs segment
    p_hyb = report.promoted_segment["touchline_hybrid_dc"]
    p_elo = report.promoted_segment["plain_elo"]
    p_pure = report.promoted_segment["pure_dixon_coles"]
    lines.extend(
        [
            "",
            "---",
            "",
            "## 5. Promoted-Club Cold-Start Segment",
            "",
            "Matches involving at least one newly promoted club (not in the prior Tier-1 season): "
            f"**n = {p_hyb.n_matches:,}**. Because our Elo engine runs chronologically across both "
            "Tier 1 (`E0, SP1, D1, I1, F1`) and Tier 2 (`E1, SP2, D2, I2, F2`), promoted clubs "
            "enter the top flight with earned ratings rather than league-average cold starts:",
            "",
            "| Model | Matches | Log Loss ↓ | RPS ↓ | Brier ↓ | ECE ↓ |",
            "|---|---:|---:|---:|---:|---:|",
            f"| **Touchline Hybrid DC** | {p_hyb.n_matches:,} | **{p_hyb.log_loss:.5f}** "
            f"| **{p_hyb.rps:.5f}** | {p_hyb.brier:.5f} | {p_hyb.ece:.4f} |",
            f"| Plain Elo Baseline (Tier 1+2) | {p_elo.n_matches:,} | {p_elo.log_loss:.5f} "
            f"| {p_elo.rps:.5f} | {p_elo.brier:.5f} | {p_elo.ece:.4f} |",
            f"| Pure Dixon-Coles (no Tier-2 prior) | {p_pure.n_matches:,} "
            f"| {p_pure.log_loss:.5f} | {p_pure.rps:.5f} | {p_pure.brier:.5f} | {p_pure.ece:.4f} |",
        ]
    )

    # Pre-test Elo hyperparameter tuning summary
    best_cfg = report.tuned_elo.config
    lines.extend(
        [
            "",
            "---",
            "",
            "## 6. Pre-Test Elo Hyperparameter Tuning (`2021-22`–`2023-24`, Zero Test Leakage)",
            "",
            "Chronological Tier 1 + Tier 2 Elo warm-up began in `2010-11`; ordered-logit W/D/L "
            "mapping was fit on `2014-15`–`2020-21` and hyperparameters were selected exclusively "
            f"on `2021-22`–`2023-24` (n = `{report.tuned_elo.n_val_matches:,}` Tier-1 matches, "
            "strictly before `2024-25` and `2025-26`):",
            "",
            f"- **Selected Elo config:** `k_factor = {best_cfg.k_factor}`, "
            f"`home_advantage = {best_cfg.home_advantage}`, "
            f"`season_reversion = {best_cfg.season_reversion}`.",
            f"- **Selected Hybrid DC config:** `xi = {report.hybrid_config.xi}` "
            f"(~{round(0.693147 / report.hybrid_config.xi)} day half-life), "
            f"`lookback_days = {report.hybrid_config.lookback_days}`, "
            f"`max_dc_weight = {report.hybrid_config.max_dc_weight}`, "
            f"`dc_shrink_matches = {report.hybrid_config.dc_shrink_matches}`, "
            f"`max_xg_weight = {report.hybrid_config.max_xg_weight}` "
            "(when single-provider xG exists).",
            "",
            "| Rank | K-factor | Home Adv | Season Reversion "
            "| Val Log Loss (`2021-24`) ↓ | Val RPS (`2021-24`) ↓ |",
            "|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for idx, res in enumerate(report.elo_grid[:6], start=1):
        lines.append(
            f"| {idx} | {res.config.k_factor:.1f} | {res.config.home_advantage:.1f} "
            f"| {res.config.season_reversion:.2f} | {res.val_log_loss:.5f} | {res.val_rps:.5f} |"
        )
    # Also show old Phase 1 default if present in grid
    default_rows = [
        r
        for r in report.elo_grid
        if r.config.k_factor == 20.0
        and r.config.home_advantage == 65.0
        and abs(r.config.season_reversion - 0.20) < 1e-6
    ]
    if default_rows:
        d_row = default_rows[0]
        lines.append(
            "| *Phase 1 default* | 20.0 | 65.0 | 0.20 "
            f"| {d_row.val_log_loss:.5f} | {d_row.val_rps:.5f} |"
        )

    # 2026-27 single-provider xG ablation
    if report.in_season_xg_ablation:
        xg_g = report.in_season_xg_ablation["hybrid_goals_only"]
        xg_x = report.in_season_xg_ablation["hybrid_goals_plus_xg"]
        xg_e = report.in_season_xg_ablation["plain_elo"]
        xg_m = report.in_season_xg_ablation.get("offline_market_close")
        lines.extend(
            [
                "",
                "---",
                "",
                "## 7. Live `2026-27` Single-Provider xG Ablation "
                "(`football_data_co_uk` `HxG`/`AxG`)",
                "",
                "Starting in `2026-27`, `football-data.co.uk` Top-5 CSVs provide Opta-aligned "
                "`HxG`/`AxG` (verified against FotMob xG with MAE 0.026 in `docs/data-sources.md`)"
                ". Because `penaltyblog.models.DixonColesGoalModel` truncates targets to integers "
                "internally, continuous team xG is modelled by `XgRateModel` (L2-regularized "
                "time-decayed quasi-Poisson MLE) and blended in log-rate space only when "
                "single-provider `xg_source` data exists. Strictly chronological walk-forward "
                "check on `2026-27` matches on/after `2026-09-25` "
                f"(n = **{report.in_season_xg_matches:,}** matches after initial xG warm-up):",
                "",
                "| Variant (`2026-27` in-season) | Matches | Log Loss ↓ | RPS ↓ "
                "| Brier ↓ | Outcome Acc ↑ |",
                "|---|---:|---:|---:|---:|---:|",
                f"| **Hybrid DC + `football_data_co_uk` xG** | {xg_x.n_matches:,} "
                f"| **{xg_x.log_loss:.5f}** | **{xg_x.rps:.5f}** | {xg_x.brier:.5f} "
                f"| {xg_x.outcome_hit_rate * 100:.2f}% |",
                f"| Hybrid DC (goals + Elo only) | {xg_g.n_matches:,} | {xg_g.log_loss:.5f} "
                f"| {xg_g.rps:.5f} | {xg_g.brier:.5f} | {xg_g.outcome_hit_rate * 100:.2f}% |",
                f"| Plain Elo Baseline | {xg_e.n_matches:,} | {xg_e.log_loss:.5f} "
                f"| {xg_e.rps:.5f} | {xg_e.brier:.5f} | {xg_e.outcome_hit_rate * 100:.2f}% |",
            ]
        )
        if xg_m is not None:
            lines.append(
                f"| *Offline Market Close (ref)* | {xg_m.n_matches:,} | {xg_m.log_loss:.5f} "
                f"| {xg_m.rps:.5f} | {xg_m.brier:.5f} | {xg_m.outcome_hit_rate * 100:.2f}% |"
            )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 8. Data Hygiene & Non-Export Guarantees",
            "",
            "- **Zero leakage:** `TouchlineDixonColesModel.fit`, `EloOutcomeModel.fit`, and "
            "`XgRateModel.fit` explicitly raise `ValueError` if any training match has "
            "`match_date >= as_of_date`.",
            "- **Single-provider xG invariant:** `validate_single_xg_source` raises `ValueError` "
            "if more than one `xg_source` appears in a feature set.",
            "- **Offline odds isolation:** Closing odds from `match_odds_offline` are computed "
            "strictly offline for this backtest report and are never written to `data/exports/` "
            "or shown on the site.",
            "",
        ]
    )

    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return md_path, plot_path


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    parser = argparse.ArgumentParser(description="Touchline Phase 2 Walk-Forward Backtest")
    parser.add_argument(
        "--refit-days", type=int, default=7, help="Refit interval in days (default: 7)"
    )
    parser.add_argument(
        "--write-docs", action="store_true", help="Write docs/backtest-report.md & calibration plot"
    )
    parser.add_argument(
        "--docs-dir", type=Path, default=DOCS_DIR, help="Output directory for backtest report"
    )
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    store = TouchlineStore(settings.db_path)
    try:
        report = run_walk_forward_backtest(
            store,
            eval_seasons=DEFAULT_EVAL_SEASONS,
            refit_interval_days=args.refit_days,
            run_elo_tuning=True,
            run_2026_xg_ablation=True,
        )
        for key, s in report.overall.items():
            acc = s.outcome_hit_rate * 100
            print(
                f"{key:22s} n={s.n_matches:4d} LL={s.log_loss:.5f} "
                f"RPS={s.rps:.5f} Brier={s.brier:.5f} Acc={acc:.2f}% ECE={s.ece:.4f}"
            )
        if args.write_docs:
            md_p, plot_p = write_backtest_report(
                report,
                md_path=args.docs_dir / "backtest-report.md",
                plot_path=args.docs_dir / "calibration-plot.png",
            )
            print(f"Wrote {md_p} and {plot_p}")
    finally:
        store.close()


if __name__ == "__main__":
    main(sys.argv[1:])
