"""Position-peer z-score Form Rating (0-10) over recent league appearances.

Computes a transparent, leak-free, minutes- and recency-weighted player Form Rating
strictly from observable ESPN appearance and match records (Option 2 default — no
invented player xG/xA). See ``docs/form-rating.md`` for the complete specification.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np

from touchline.db.store import TouchlineStore

PositionGroup = Literal["GK", "DF", "MF", "FW"]
VALID_POSITIONS: tuple[PositionGroup, ...] = ("GK", "DF", "MF", "FW")


@dataclass(frozen=True)
class FormRatingConfig:
    """Hyperparameters for the position-peer z-score Form Rating (0-10)."""

    window_appearances: int = 10
    recency_decay: float = 0.85
    prior_season_decay: float = 0.60
    shrinkage_minutes: float = 270.0  # Empirical Bayes prior strength (3 full 90-min games)
    min_peer_minutes: float = 180.0  # Minimum raw minutes to define peer cohort mean/std
    z_clip: float = 3.0
    center_rating: float = 6.50
    rating_scale: float = 0.95
    min_rating: float = 0.0
    max_rating: float = 10.0


@dataclass(frozen=True)
class AppearanceRecord:
    """Single historical league match appearance for a player."""

    match_id: str
    match_date: str  # YYYY-MM-DD
    player_id: str
    player_name: str
    club_id: str
    position: str | None
    primary_position: str | None
    formation_place: int | None
    started: bool
    minutes_played: int
    goals: int
    assists: int
    shots: int
    shots_on_target: int
    yellow_cards: int
    red_cards: int
    fouls_committed: int
    fouls_suffered: int
    saves: int
    goals_conceded: int
    team_goals_for: int
    team_goals_against: int
    season_id: str | None = None


@dataclass(frozen=True)
class PlayerFormRating:
    """Computed position-peer Form Rating and diagnostics for a single player."""

    player_id: str
    player_name: str
    club_id: str
    position: PositionGroup
    form_rating: float | None  # None if 0 played minutes in window (never invented)
    appearances_used: int
    raw_minutes: int
    effective_minutes: float
    shrinkage_factor: float
    raw_composite_z: float | None
    standardized_z: float | None


# Position-specific metric weights (sum of absolute weights == 1.0 per position).
# Positive weights reward higher values; negative weights reward lower values.
POSITION_WEIGHTS: dict[PositionGroup, dict[str, float]] = {
    "GK": {
        "saves_p90": 0.30,
        "save_pct": 0.25,
        "gk_conceded_p90": -0.25,
        "clean_sheet_rate": 0.15,
        "discipline_p90": -0.05,
    },
    "DF": {
        "team_conceded_p90": -0.30,
        "clean_sheet_rate": 0.20,
        "team_gd_p90": 0.20,
        "goal_contrib_p90": 0.12,
        "sot_p90": 0.05,
        "fouls_suffered_p90": 0.05,
        "discipline_p90": -0.08,
    },
    "MF": {
        "goals_p90": 0.22,
        "assists_p90": 0.22,
        "sot_p90": 0.14,
        "shots_p90": 0.08,
        "fouls_suffered_p90": 0.10,
        "team_gd_p90": 0.16,
        "discipline_p90": -0.08,
    },
    "FW": {
        "goals_p90": 0.36,
        "assists_p90": 0.18,
        "sot_p90": 0.18,
        "shots_p90": 0.10,
        "fouls_suffered_p90": 0.06,
        "team_gd_p90": 0.08,
        "discipline_p90": -0.04,
    },
}


def resolve_player_position(records: Sequence[AppearanceRecord]) -> PositionGroup:
    """Resolve a player's true position group, prioritizing started appearances.

    Prioritizing ``started=True`` records prevents historical bench-sub position tags
    (e.g. ESPN ``SUB``) from misclassifying midfielders or forwards as defenders.
    """
    started_counts: Counter[PositionGroup] = Counter()
    for r in records:
        if r.started:
            if r.formation_place == 1 or r.position == "GK":
                started_counts["GK"] += 1
            elif r.position in VALID_POSITIONS:
                started_counts[r.position] += 1
    if started_counts:
        return started_counts.most_common(1)[0][0]

    # Fallback for bench-only players: GK if saves recorded, else primary/appearance position
    if any(r.saves > 0 for r in records):
        return "GK"
    for r in reversed(records):
        if r.primary_position in VALID_POSITIONS:
            return r.primary_position
    for r in reversed(records):
        if r.position in VALID_POSITIONS:
            return r.position
    return "MF"


def _compute_player_metrics(
    window: Sequence[AppearanceRecord],
    *,
    decay: float,
    current_season: str | None = None,
    prior_season_decay: float = 0.60,
) -> tuple[dict[str, float], float, int]:
    """Compute recency- and minutes-weighted per-90 features over a player's last <=10 games.

    ``window`` must be ordered most-recent first and contain only rows with ``minutes_played > 0``.
    Prior-season rows (when ``current_season`` is known and ``r.season_id != current_season``)
    are additionally decayed by ``prior_season_decay`` so early-season carryover shrinks
    smoothly toward the position prior as current-season minutes accumulate.
    Returns ``(metrics_dict, effective_minutes, raw_minutes)``.
    """
    rec_weights = [
        (decay**i)
        * (
            prior_season_decay
            if (
                current_season is not None
                and r.season_id is not None
                and r.season_id != current_season
            )
            else 1.0
        )
        for i, r in enumerate(window)
    ]
    raw_minutes = sum(r.minutes_played for r in window)
    eff_minutes = sum(w * r.minutes_played for w, r in zip(rec_weights, window, strict=True))
    eff_90s = eff_minutes / 90.0
    if eff_90s <= 0.0:
        return {}, 0.0, 0

    def _p90(values: Sequence[float]) -> float:
        num = sum(w * v for w, v in zip(rec_weights, values, strict=True))
        return num / eff_90s

    goals_p90 = _p90([float(r.goals) for r in window])
    assists_p90 = _p90([float(r.assists) for r in window])
    shots_p90 = _p90([float(r.shots) for r in window])
    sot_p90 = _p90([float(r.shots_on_target) for r in window])
    fouls_suffered_p90 = _p90([float(r.fouls_suffered) for r in window])
    saves_p90 = _p90([float(r.saves) for r in window])

    # For GK conceded, use player's goals_conceded if recorded, else team_goals_against scaled
    gk_conceded_vals = [
        float(r.goals_conceded)
        if (r.goals_conceded > 0 or r.team_goals_against == 0)
        else float(r.team_goals_against) * (r.minutes_played / 90.0)
        for r in window
    ]
    gk_conceded_p90 = _p90(gk_conceded_vals)

    # Save percentage (recency-weighted saves / shots faced); neutral 0.70 when 0 shots faced
    w_saves = sum(w * r.saves for w, r in zip(rec_weights, window, strict=True))
    w_conc = sum(w * gc for w, gc in zip(rec_weights, gk_conceded_vals, strict=True))
    save_pct = (w_saves / (w_saves + w_conc)) if (w_saves + w_conc) > 0.0 else 0.70

    # Team goals conceded and goal diff prorated to player's minutes share
    team_conceded_p90 = _p90(
        [float(r.team_goals_against) * (r.minutes_played / 90.0) for r in window]
    )
    team_gd_p90 = _p90(
        [float(r.team_goals_for - r.team_goals_against) * (r.minutes_played / 90.0) for r in window]
    )

    # Clean-sheet share weighted by recency * minutes (crediting clean sheets on >=45 min apps)
    cs_num = sum(
        w
        * r.minutes_played
        * (1.0 if (r.team_goals_against == 0 and r.minutes_played >= 45) else 0.0)
        for w, r in zip(rec_weights, window, strict=True)
    )
    clean_sheet_rate = cs_num / eff_minutes

    discipline_p90 = _p90([float(r.yellow_cards + 3 * r.red_cards) for r in window])

    metrics = {
        "goals_p90": goals_p90,
        "assists_p90": assists_p90,
        "goal_contrib_p90": goals_p90 + assists_p90,
        "shots_p90": shots_p90,
        "sot_p90": sot_p90,
        "fouls_suffered_p90": fouls_suffered_p90,
        "saves_p90": saves_p90,
        "save_pct": save_pct,
        "gk_conceded_p90": gk_conceded_p90,
        "team_conceded_p90": team_conceded_p90,
        "team_gd_p90": team_gd_p90,
        "clean_sheet_rate": clean_sheet_rate,
        "discipline_p90": discipline_p90,
    }
    return metrics, eff_minutes, raw_minutes


def compute_form_ratings(
    appearances: Sequence[AppearanceRecord],
    *,
    as_of_date: str | None = None,
    current_season: str | None = None,
    config: FormRatingConfig = FormRatingConfig(),
) -> dict[str, PlayerFormRating]:
    """Compute leak-free position-peer Form Ratings (0-10) for all players in ``appearances``.

    If ``as_of_date`` is given, appearances with ``match_date >= as_of_date`` are strictly
    excluded (zero temporal leakage). When ``current_season`` is given (or multiple
    ``season_id`` values are present), prior-season appearances are decayed cleanly via
    ``config.prior_season_decay``.
    """
    filtered = [a for a in appearances if as_of_date is None or a.match_date < as_of_date]
    eff_season = current_season
    if eff_season is None:
        tagged = [a.season_id for a in filtered if a.season_id is not None]
        if len(set(tagged)) > 1:
            eff_season = max(tagged)

    by_player: dict[str, list[AppearanceRecord]] = defaultdict(list)
    for rec in filtered:
        by_player[rec.player_id].append(rec)

    # Sort each player's history chronologically, determine position, and extract <=10 played window
    player_meta: dict[str, tuple[str, str, PositionGroup]] = {}
    player_features: dict[str, tuple[dict[str, float], float, int, int]] = {}
    cohort_metrics: dict[PositionGroup, dict[str, list[float]]] = {
        pos: defaultdict(list) for pos in VALID_POSITIONS
    }

    for pid, recs in by_player.items():
        recs.sort(key=lambda r: (r.match_date, r.match_id))
        pos = resolve_player_position(recs)
        latest = recs[-1]
        player_meta[pid] = (latest.player_name, latest.club_id, pos)

        played = [r for r in recs if r.minutes_played > 0]
        if not played:
            player_features[pid] = ({}, 0.0, 0, 0)
            continue

        # Most recent `window_appearances` played matches, ordered newest first
        window = list(reversed(played[-config.window_appearances :]))
        feats, eff_min, raw_min = _compute_player_metrics(
            window,
            decay=config.recency_decay,
            current_season=eff_season,
            prior_season_decay=config.prior_season_decay,
        )
        player_features[pid] = (feats, eff_min, raw_min, len(window))

        if raw_min >= config.min_peer_minutes:
            for metric_name in POSITION_WEIGHTS[pos]:
                cohort_metrics[pos][metric_name].append(feats[metric_name])

    # Compute robust peer mean/std per (position, metric) using 2nd-98th percentile winsorization
    peer_stats: dict[PositionGroup, dict[str, tuple[float, float]]] = {
        pos: {} for pos in VALID_POSITIONS
    }
    for pos in VALID_POSITIONS:
        for metric_name in POSITION_WEIGHTS[pos]:
            vals = cohort_metrics[pos].get(metric_name, [])
            if len(vals) < 3:
                # Fallback to all played players in that position for tiny cohorts (e.g. unit tests)
                vals = [
                    feats[metric_name]
                    for pid, (feats, _, raw_m, _) in player_features.items()
                    if raw_m > 0 and player_meta[pid][2] == pos and metric_name in feats
                ]
            if len(vals) >= 2:
                arr = np.asarray(vals, dtype=np.float64)
                lo = float(np.percentile(arr, 2))
                hi = float(np.percentile(arr, 98))
                clipped = np.clip(arr, lo, hi)
                mean_v = float(np.mean(clipped))
                std_v = float(np.std(clipped, ddof=0))
                peer_stats[pos][metric_name] = (mean_v, max(std_v, 1e-4))
            elif len(vals) == 1:
                peer_stats[pos][metric_name] = (float(vals[0]), 1.0)
            else:
                peer_stats[pos][metric_name] = (0.0, 1.0)

    # First pass: raw weighted z-score composite per player + cohort composite dispersion
    raw_composites: dict[str, float | None] = {}
    cohort_comp_vals: dict[PositionGroup, list[float]] = {pos: [] for pos in VALID_POSITIONS}

    for pid, (feats, _, raw_min, app_n) in player_features.items():
        if app_n == 0 or not feats:
            raw_composites[pid] = None
            continue
        pos = player_meta[pid][2]
        z_sum = 0.0
        for metric_name, weight in POSITION_WEIGHTS[pos].items():
            mean_v, std_v = peer_stats[pos][metric_name]
            z = (feats[metric_name] - mean_v) / std_v
            z_clipped = max(-config.z_clip, min(config.z_clip, z))
            z_sum += weight * z_clipped
        raw_composites[pid] = z_sum
        if raw_min >= config.min_peer_minutes:
            cohort_comp_vals[pos].append(z_sum)

    comp_std_by_pos: dict[PositionGroup, float] = {}
    for pos in VALID_POSITIONS:
        vals = cohort_comp_vals[pos]
        if len(vals) < 3:
            vals = [
                z
                for pid, z in raw_composites.items()
                if z is not None and player_meta[pid][2] == pos
            ]
        if len(vals) >= 2:
            s = float(np.std(np.asarray(vals, dtype=np.float64), ddof=0))
            comp_std_by_pos[pos] = max(s, 0.25)
        else:
            comp_std_by_pos[pos] = 0.65

    # Second pass: Empirical Bayes shrinkage + bounded mapping to [0.0, 10.0]
    ratings: dict[str, PlayerFormRating] = {}
    for pid, (pname, cid, pos) in player_meta.items():
        _, eff_min, raw_min, app_n = player_features[pid]
        z_raw = raw_composites[pid]
        if z_raw is None or eff_min <= 0.0:
            ratings[pid] = PlayerFormRating(
                player_id=pid,
                player_name=pname,
                club_id=cid,
                position=pos,
                form_rating=None,
                appearances_used=0,
                raw_minutes=0,
                effective_minutes=0.0,
                shrinkage_factor=0.0,
                raw_composite_z=None,
                standardized_z=None,
            )
            continue

        shrink = eff_min / (eff_min + config.shrinkage_minutes)
        z_std = z_raw / comp_std_by_pos[pos]
        z_final = shrink * z_std
        raw_score = config.center_rating + config.rating_scale * z_final
        clamped = max(config.min_rating, min(config.max_rating, raw_score))
        rating = round(clamped, 2)
        if not math.isfinite(rating):
            rating = config.center_rating

        ratings[pid] = PlayerFormRating(
            player_id=pid,
            player_name=pname,
            club_id=cid,
            position=pos,
            form_rating=rating,
            appearances_used=app_n,
            raw_minutes=raw_min,
            effective_minutes=round(eff_min, 2),
            shrinkage_factor=round(shrink, 4),
            raw_composite_z=round(z_raw, 4),
            standardized_z=round(z_std, 4),
        )

    return ratings


def load_appearances_from_store(
    store: TouchlineStore,
    *,
    as_of_date: str | None = None,
    season_ids: Sequence[str] | None = None,
) -> list[AppearanceRecord]:
    """Load finished league player appearances joined with match team scores from SQLite."""
    sql = """
        SELECT a.match_id, m.match_date, m.season_id, a.player_id, p.canonical_name AS player_name,
               a.club_id, a.position, p.primary_position, a.formation_place,
               a.started, a.minutes_played, a.goals, a.assists,
               a.shots, a.shots_on_target, a.yellow_cards, a.red_cards,
               a.fouls_committed, a.fouls_suffered, a.saves, a.goals_conceded,
               CASE WHEN a.club_id = m.home_club_id THEN m.home_goals
                    ELSE m.away_goals END AS team_gf,
               CASE WHEN a.club_id = m.home_club_id THEN m.away_goals
                    ELSE m.home_goals END AS team_ga
        FROM appearances a
        JOIN matches m ON m.match_id = a.match_id
        JOIN players p ON p.player_id = a.player_id
        WHERE m.status = 'FINISHED'
          AND m.home_goals IS NOT NULL
          AND m.away_goals IS NOT NULL
    """
    params: list[str] = []
    if as_of_date is not None:
        sql += " AND m.match_date < ?"
        params.append(as_of_date)
    if season_ids:
        placeholders = ",".join("?" for _ in season_ids)
        sql += f" AND m.season_id IN ({placeholders})"
        params.extend(season_ids)
    sql += " ORDER BY m.match_date ASC, m.kickoff_utc ASC, a.match_id ASC"

    rows = store.conn.execute(sql, params).fetchall()
    return [
        AppearanceRecord(
            match_id=str(r["match_id"]),
            match_date=str(r["match_date"]),
            player_id=str(r["player_id"]),
            player_name=str(r["player_name"]),
            club_id=str(r["club_id"]),
            position=str(r["position"]) if r["position"] is not None else None,
            primary_position=(
                str(r["primary_position"]) if r["primary_position"] is not None else None
            ),
            formation_place=(
                int(r["formation_place"]) if r["formation_place"] is not None else None
            ),
            started=bool(int(r["started"])),
            minutes_played=int(r["minutes_played"]),
            goals=int(r["goals"]),
            assists=int(r["assists"]),
            shots=int(r["shots"]),
            shots_on_target=int(r["shots_on_target"]),
            yellow_cards=int(r["yellow_cards"]),
            red_cards=int(r["red_cards"]),
            fouls_committed=int(r["fouls_committed"]),
            fouls_suffered=int(r["fouls_suffered"]),
            saves=int(r["saves"]),
            goals_conceded=int(r["goals_conceded"]),
            team_goals_for=int(r["team_gf"]),
            team_goals_against=int(r["team_ga"]),
            season_id=str(r["season_id"]) if r["season_id"] is not None else None,
        )
        for r in rows
    ]
