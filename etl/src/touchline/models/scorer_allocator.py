"""Coherent scorer and goal-minute allocator grounded in recent player/team/league stats.

Distributes a team's baseline expected goals across its Probable/Confirmed XI plus key
eligible bench impact players using:
    (shrunk goal + shot threat per 90) * form_tilt * expected_minutes_share
and produces ONE coherent most-likely match scenario whose individual scorer entries
exactly match the baseline predicted scoreline, with realistic minutes sampled from
Empirical-Bayes team/opponent/league 15-minute goal buckets.

Contract alignment (`contracts/match.schema.json` + `contracts/definitions.json`):
- Effective goal minutes lie strictly in ``[1, 95]``.
- Contract ``minute`` lies in ``[1, 90]`` with ``added_time`` in ``[1, 5]`` for stoppage
  time (``91..95`` -> ``minute=90, added_time=1..5``) or ``None`` for regular time.
- Returned events are sorted strictly chronologically by ``(minute, added_time or 0)``.
"""

from __future__ import annotations

import hashlib
import math
import random
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from touchline.db.store import TouchlineStore
from touchline.models.form_rating import (
    AppearanceRecord,
    PlayerFormRating,
    PositionGroup,
    resolve_player_position,
)
from touchline.models.probable_xi import AbsenceRecord, ProbableLineup

Side = Literal["home", "away"]

# Six 15-minute buckets covering effective minutes 1..95
MINUTE_BUCKETS: tuple[tuple[int, int], ...] = (
    (1, 15),
    (16, 30),
    (31, 45),
    (46, 60),
    (61, 75),
    (76, 95),
)
MINUTE_BUCKET_LABELS: tuple[str, str, str, str, str, str] = (
    "1-15",
    "16-30",
    "31-45",
    "46-60",
    "61-75",
    "76-95",
)
MIN_GOALS_FOR_TIMING_FLAG = 8

# Empirical 2026/27 Top-5 league goal-timing prior across 1,724 observed league goals
DEFAULT_LEAGUE_MINUTE_BUCKETS: tuple[float, float, float, float, float, float] = (
    0.1224,
    0.1398,
    0.1630,
    0.1746,
    0.1642,
    0.2360,
)

# Position-level open-play + set-piece goal-rate priors (goals per 90)
POSITION_GOAL_RATE_PRIOR: dict[PositionGroup, float] = {
    "FW": 0.38,
    "MF": 0.14,
    "DF": 0.045,
    "GK": 0.0005,
}


@dataclass(frozen=True)
class GoalEventTiming:
    """Minimal observed goal timing record from ``match_events``."""

    competition_id: str
    match_date: str
    scoring_club_id: str
    conceding_club_id: str
    minute: int
    minute_added: int = 0
    match_id: str | None = None
    season_id: str | None = None

    @property
    def effective_minute(self) -> int:
        return max(1, min(95, self.minute + max(0, self.minute_added)))


@dataclass(frozen=True)
class ClubGoalTimingProfile:
    """Compact 15-minute scored/conceded bucket arrays (last 10 + season) and gated flags."""

    season_scored: tuple[int, int, int, int, int, int]
    season_conceded: tuple[int, int, int, int, int, int]
    last_10_scored: tuple[int, int, int, int, int, int]
    last_10_conceded: tuple[int, int, int, int, int, int]
    flags: tuple[str, ...]

    def to_prompt_dict(self) -> dict[str, Any]:
        """Compact JSON representation (~120 tokens/club) for LLM prompt grounding."""
        return {
            "buckets": list(MINUTE_BUCKET_LABELS),
            "last_10_scored": list(self.last_10_scored),
            "last_10_conceded": list(self.last_10_conceded),
            "season_scored": list(self.season_scored),
            "season_conceded": list(self.season_conceded),
            "flags": list(self.flags),
        }


@dataclass(frozen=True)
class PlayerRecentAppearanceLine:
    """Compact observable last-5 league appearance line (strictly ``match_date < as_of_date``)."""

    match_date: str
    minutes: int
    goals: int
    assists: int
    shots: int
    shots_on_target: int

    def to_compact_row(self) -> list[int]:
        """Compact 5-int row aligned with ``ATTACKER_LINE_COLS`` (zero invented xG/xA)."""
        return [self.minutes, self.goals, self.assists, self.shots, self.shots_on_target]


ATTACKER_RECENT_LINES_LIMIT = 5
ATTACKER_LINE_COLS: tuple[str, ...] = ("min", "g", "a", "sh", "sot")


@dataclass(frozen=True)
class ScorerCandidate:
    """Player candidate with expected goal share, active minute window, and anytime prob."""

    player_id: str
    player_name: str
    club_id: str
    position: PositionGroup
    is_starter: bool
    start_probability: float
    expected_minutes: float
    active_window: tuple[int, int]  # Inclusive effective minutes (1..95)
    goals_p90: float
    shots_p90: float
    sot_p90: float
    form_rating: float | None
    expected_goal_share: float
    expected_goals: float
    anytime_goal_prob: float
    recent_lines: tuple[PlayerRecentAppearanceLine, ...] = ()


@dataclass(frozen=True)
class PredictedGoalEvent:
    """Single coherent goal event in the predicted match scenario."""

    team: Side
    club_id: str
    player_id: str
    player_name: str
    position: PositionGroup
    is_bench_sub: bool
    minute: int  # 1..90 (contract-compliant)
    added_time: int | None  # None or 1..5 for stoppage time
    confidence: float  # (0, 1]

    @property
    def effective_minute(self) -> int:
        return self.minute + (self.added_time or 0)

    def to_contract_dict(self) -> dict[str, Any]:
        return {
            "player": {"id": self.player_id, "name": self.player_name},
            "team": self.team,
            "minute": self.minute,
            "added_time": self.added_time,
            "confidence": self.confidence,
        }


@dataclass(frozen=True)
class MatchScenario:
    """Complete coherent predicted goal scenario matching the baseline predicted scoreline."""

    match_id: str
    predicted_score: tuple[int, int]
    events: tuple[PredictedGoalEvent, ...]
    home_candidates: tuple[ScorerCandidate, ...]
    away_candidates: tuple[ScorerCandidate, ...]
    home_minute_buckets: tuple[float, float, float, float, float, float]
    away_minute_buckets: tuple[float, float, float, float, float, float]
    unavailable_sides: tuple[Side, ...] = ()

    def verify_coherence(self) -> None:
        """Raise ValueError if scenario events disagree with predicted score or minute bounds.

        If a side has zero eligible player candidates (e.g., MW1 or newly promoted Tier-2
        club without player history), that side is recorded in ``unavailable_sides`` and
        MUST emit zero events rather than inventing players.
        """
        h_expected, a_expected = self.predicted_score
        h_actual = sum(1 for e in self.events if e.team == "home")
        a_actual = sum(1 for e in self.events if e.team == "away")
        if "home" in self.unavailable_sides:
            if h_actual != 0:
                raise ValueError(
                    f"Unavailable home side must emit 0 scorer events (got {h_actual})"
                )
        elif h_actual != h_expected:
            raise ValueError(
                f"Scenario home goal count ({h_actual}) does not match "
                f"predicted score ({h_expected}-{a_expected})"
            )
        if "away" in self.unavailable_sides:
            if a_actual != 0:
                raise ValueError(
                    f"Unavailable away side must emit 0 scorer events (got {a_actual})"
                )
        elif a_actual != a_expected:
            raise ValueError(
                f"Scenario away goal count ({a_actual}) does not match "
                f"predicted score ({h_expected}-{a_expected})"
            )
        prev_key: tuple[int, int] = (-1, -1)
        for ev in self.events:
            eff = ev.effective_minute
            if not (1 <= eff <= 95):
                raise ValueError(f"Invalid effective minute {eff} (must be in 1..95)")
            if not (1 <= ev.minute <= 90):
                raise ValueError(f"Invalid contract minute {ev.minute} (must be in 1..90)")
            if ev.added_time is not None and ev.added_time < 0:
                raise ValueError(f"Invalid added_time {ev.added_time}")
            if not (0.0 <= ev.confidence <= 1.0):
                raise ValueError(f"Invalid event confidence {ev.confidence}")
            cur_key = (ev.minute, ev.added_time or 0)
            if cur_key < prev_key:
                raise ValueError("Predicted goal events are not chronologically sorted")
            prev_key = cur_key


@dataclass(frozen=True)
class ScorerAllocatorConfig:
    """Hyperparameters for scorer threat shares and 15-minute bucket allocation."""

    window_appearances: int = 10
    recency_decay: float = 0.85
    threat_prior_minutes: float = 270.0
    max_bench_candidates: int = 4
    team_bucket_prior_goals: float = 20.0
    league_bucket_prior_goals: float = 100.0
    min_same_player_gap_minutes: int = 8


def effective_minute_to_contract(effective_minute: int) -> tuple[int, int | None]:
    """Convert effective minute in [1, 95] to contract ``(minute [1..90], added_time)``."""
    clamped = max(1, min(95, int(effective_minute)))
    if clamped <= 90:
        return clamped, None
    return 90, clamped - 90


def _bucket_index(effective_minute: int) -> int:
    for idx, (lo, hi) in enumerate(MINUTE_BUCKETS):
        if lo <= effective_minute <= hi:
            return idx
    return len(MINUTE_BUCKETS) - 1


def _normalize_6(vals: Sequence[float]) -> tuple[float, float, float, float, float, float]:
    s = sum(max(0.0, float(v)) for v in vals)
    if s <= 0.0:
        return DEFAULT_LEAGUE_MINUTE_BUCKETS
    out = [max(0.0, float(v)) / s for v in vals]
    return (out[0], out[1], out[2], out[3], out[4], out[5])


def compute_minute_bucket_profile(
    goal_events: Sequence[GoalEventTiming],
    *,
    competition_id: str,
    scoring_club_id: str,
    conceding_club_id: str,
    as_of_date: str | None = None,
    config: ScorerAllocatorConfig = ScorerAllocatorConfig(),
) -> tuple[float, float, float, float, float, float]:
    """Compute Empirical-Bayes 15-minute goal timing probabilities for a matchup.

    Shrinks league timing toward the Top-5 empirical prior, then blends the attacking
    team's scoring buckets (50%) and opponent's conceding buckets (50%), each shrunk
    toward the league distribution. Strictly ignores events on/after ``as_of_date``.
    """
    league_counts = [0.0] * 6
    team_for_counts = [0.0] * 6
    opp_against_counts = [0.0] * 6

    for ev in goal_events:
        if as_of_date is not None and ev.match_date >= as_of_date:
            continue
        b_idx = _bucket_index(ev.effective_minute)
        if ev.competition_id == competition_id:
            league_counts[b_idx] += 1.0
        if ev.scoring_club_id == scoring_club_id:
            team_for_counts[b_idx] += 1.0
        if ev.conceding_club_id == conceding_club_id:
            opp_against_counts[b_idx] += 1.0

    # 1. League posterior shrunk toward Top-5 empirical prior
    n_lg = sum(league_counts)
    p0_lg = config.league_bucket_prior_goals
    league_probs = _normalize_6(
        [
            (league_counts[i] + p0_lg * DEFAULT_LEAGUE_MINUTE_BUCKETS[i]) / (n_lg + p0_lg)
            for i in range(6)
        ]
    )

    # 2. Team scoring & opponent conceding posteriors shrunk toward league posterior
    p0_tm = config.team_bucket_prior_goals
    n_for = sum(team_for_counts)
    n_ag = sum(opp_against_counts)
    for_probs = [(team_for_counts[i] + p0_tm * league_probs[i]) / (n_for + p0_tm) for i in range(6)]
    ag_probs = [
        (opp_against_counts[i] + p0_tm * league_probs[i]) / (n_ag + p0_tm) for i in range(6)
    ]
    return _normalize_6([0.5 * for_probs[i] + 0.5 * ag_probs[i] for i in range(6)])


def compute_club_goal_timing_profile(
    goal_events: Sequence[GoalEventTiming],
    *,
    club_id: str,
    as_of_date: str | None = None,
    season_id: str | None = None,
    competition_id: str | None = None,
    recent_match_ids: Sequence[str] | None = None,
    min_goals_for_flag: int = MIN_GOALS_FOR_TIMING_FLAG,
) -> ClubGoalTimingProfile:
    """Compute leak-free 15-minute scored/conceded buckets (last 10 + season) and gated flags.

    Strictly ignores events on/after ``as_of_date`` and scopes to ``season_id`` /
    ``competition_id`` when provided so prior-season events loaded for player history
    never bleed into current-season counts or MW1–MW4 flags. Emits timing flags ONLY when
    a club has at least ``min_goals_for_flag`` (>= 8 by default) observed goals and exceeds
    meaningful lift thresholds over the Top-5 league empirical baseline so small early-season
    samples (MW1–MW4) always emit ``flags=()``.
    """
    club_events = [
        ev
        for ev in goal_events
        if (as_of_date is None or ev.match_date < as_of_date)
        and (season_id is None or ev.season_id is None or ev.season_id == season_id)
        and (competition_id is None or ev.competition_id == competition_id)
        and (ev.scoring_club_id == club_id or ev.conceding_club_id == club_id)
    ]

    season_for = [0, 0, 0, 0, 0, 0]
    season_ag = [0, 0, 0, 0, 0, 0]
    last10_for = [0, 0, 0, 0, 0, 0]
    last10_ag = [0, 0, 0, 0, 0, 0]

    recent_id_set: set[str] | None = (
        set(recent_match_ids[:10]) if recent_match_ids is not None else None
    )
    fallback_recent_keys: set[tuple[str, str | None]] = set()
    if recent_id_set is None:
        ordered_keys = sorted(
            {(ev.match_date, ev.match_id) for ev in club_events},
            key=lambda k: (k[0], k[1] or ""),
            reverse=True,
        )
        fallback_recent_keys = set(ordered_keys[:10])

    for ev in club_events:
        b_idx = _bucket_index(ev.effective_minute)
        in_last10 = (
            (ev.match_id is not None and ev.match_id in recent_id_set)
            if recent_id_set is not None
            else ((ev.match_date, ev.match_id) in fallback_recent_keys)
        )
        if ev.scoring_club_id == club_id:
            season_for[b_idx] += 1
            if in_last10:
                last10_for[b_idx] += 1
        if ev.conceding_club_id == club_id:
            season_ag[b_idx] += 1
            if in_last10:
                last10_ag[b_idx] += 1

    flags: list[str] = []
    n_for = sum(season_for)
    if n_for >= min_goals_for_flag:
        if season_for[0] >= 3 and (season_for[0] / n_for) >= 1.5 * DEFAULT_LEAGUE_MINUTE_BUCKETS[0]:
            flags.append("fast_starter_1_15")
        if season_for[5] >= 4 and (season_for[5] / n_for) >= 1.5 * DEFAULT_LEAGUE_MINUTE_BUCKETS[5]:
            flags.append("late_scorer_76_95")
        second_half_for = sum(season_for[3:]) / n_for
        first_half_for = sum(season_for[:3]) / n_for
        if second_half_for >= 0.72:
            flags.append("second_half_heavy")
        elif first_half_for >= 1.5 * sum(DEFAULT_LEAGUE_MINUTE_BUCKETS[:3]):
            flags.append("first_half_heavy")

    n_ag = sum(season_ag)
    if n_ag >= min_goals_for_flag:
        if season_ag[0] >= 3 and (season_ag[0] / n_ag) >= 1.5 * DEFAULT_LEAGUE_MINUTE_BUCKETS[0]:
            flags.append("early_conceder_1_15")
        if season_ag[5] >= 4 and (season_ag[5] / n_ag) >= 1.5 * DEFAULT_LEAGUE_MINUTE_BUCKETS[5]:
            flags.append("late_conceder_76_95")
        if (sum(season_ag[3:]) / n_ag) >= 0.72:
            flags.append("second_half_vulnerable")

    return ClubGoalTimingProfile(
        season_scored=(
            season_for[0],
            season_for[1],
            season_for[2],
            season_for[3],
            season_for[4],
            season_for[5],
        ),
        season_conceded=(
            season_ag[0],
            season_ag[1],
            season_ag[2],
            season_ag[3],
            season_ag[4],
            season_ag[5],
        ),
        last_10_scored=(
            last10_for[0],
            last10_for[1],
            last10_for[2],
            last10_for[3],
            last10_for[4],
            last10_for[5],
        ),
        last_10_conceded=(
            last10_ag[0],
            last10_ag[1],
            last10_ag[2],
            last10_ag[3],
            last10_ag[4],
            last10_ag[5],
        ),
        flags=tuple(flags),
    )


def build_scorer_candidates(
    *,
    club_id: str,
    team_expected_goals: float,
    lineup: ProbableLineup | None,
    club_appearances: Sequence[AppearanceRecord],
    absences: Sequence[AbsenceRecord],
    form_ratings: Mapping[str, PlayerFormRating],
    opponent_defense_factor: float = 1.0,
    as_of_date: str | None = None,
    config: ScorerAllocatorConfig = ScorerAllocatorConfig(),
) -> list[ScorerCandidate]:
    """Rank Probable XI + key eligible bench candidates and compute expected goal shares.

    ``opponent_defense_factor`` adjusts positional threat slightly (>1.0 vs leaky defense,
    <1.0 vs tight defense) before normalizing shares onto ``team_expected_goals``.
    """
    filtered = [
        a
        for a in club_appearances
        if a.club_id == club_id and (as_of_date is None or a.match_date < as_of_date)
    ]
    by_player: dict[str, list[AppearanceRecord]] = defaultdict(list)
    for rec in filtered:
        by_player[rec.player_id].append(rec)
    for recs in by_player.values():
        recs.sort(key=lambda r: (r.match_date, r.match_id))

    # Excluded players (confirmed/estimated injury, suspension, or unexplained 2-match absence)
    excluded: set[str] = {
        ab.player_id
        for ab in absences
        if ab.club_id == club_id and ab.category in {"injury", "suspension", "absence_unexplained"}
    }

    starter_map = {p.player_id: p for p in lineup.players} if lineup is not None else {}

    # Build pool: all XI starters + top eligible bench players with recent minutes
    pool_ids: list[str] = list(starter_map.keys())
    bench_ranked: list[tuple[float, str]] = []
    for pid, recs in by_player.items():
        if pid in starter_map or pid in excluded:
            continue
        pos = form_ratings[pid].position if pid in form_ratings else resolve_player_position(recs)
        if pos == "GK":
            continue
        recent_played = [r for r in recs if r.minutes_played > 0][-config.window_appearances :]
        if not recent_played:
            continue
        recent_min = sum(r.minutes_played for r in recent_played)
        recent_goals = sum(r.goals for r in recent_played)
        recent_shots = sum(r.shots for r in recent_played)
        # Prioritize attacking impact subs (FW/MF with minutes + shots + goals)
        pos_boost = 1.35 if pos == "FW" else (1.10 if pos == "MF" else 0.70)
        bench_score = pos_boost * (recent_min / 90.0 + 1.5 * recent_goals + 0.25 * recent_shots)
        bench_ranked.append((bench_score, pid))

    bench_ranked.sort(key=lambda x: (-x[0], x[1]))
    for _, pid in bench_ranked[: config.max_bench_candidates]:
        pool_ids.append(pid)

    if not pool_ids:
        return []

    raw_entries: list[tuple[ScorerCandidate, float]] = []
    opp_adj = max(0.70, min(1.40, float(opponent_defense_factor)))

    for pid in pool_ids:
        recs = by_player.get(pid, [])
        starter_obj = starter_map.get(pid)
        is_starter = starter_obj is not None
        fr = form_ratings.get(pid)

        if starter_obj is not None:
            pname = starter_obj.player_name
            pos = starter_obj.position
            start_prob = starter_obj.start_probability
        elif recs:
            pname = recs[-1].player_name
            pos = fr.position if fr is not None else resolve_player_position(recs)
            start_prob = 0.0
        else:
            continue

        played = [r for r in recs if r.minutes_played > 0][-config.window_appearances :]
        played_newest = list(reversed(played))

        eff_min = 0.0
        w_goals = 0.0
        w_shots = 0.0
        w_sot = 0.0
        for idx, r in enumerate(played_newest):
            w = config.recency_decay**idx
            eff_min += w * r.minutes_played
            w_goals += w * r.goals
            w_shots += w * r.shots
            w_sot += w * r.shots_on_target

        eff_90s = eff_min / 90.0
        goals_p90 = (w_goals / eff_90s) if eff_90s > 0.0 else 0.0
        shots_p90 = (w_shots / eff_90s) if eff_90s > 0.0 else 0.0
        sot_p90 = (w_sot / eff_90s) if eff_90s > 0.0 else 0.0

        # Observable Option-2 goal threat per 90 (goals + shots on target + total shots)
        obs_threat_p90 = 0.50 * goals_p90 + 0.35 * (0.30 * sot_p90) + 0.15 * (0.11 * shots_p90)
        pos_prior = POSITION_GOAL_RATE_PRIOR[pos]
        prior_m = config.threat_prior_minutes
        shrunk_threat_p90 = (eff_min * obs_threat_p90 + prior_m * pos_prior) / (eff_min + prior_m)

        # Mild form rating tilt centered at 6.50
        rating_val = fr.form_rating if (fr is not None and fr.form_rating is not None) else None
        form_tilt = (
            max(0.85, min(1.20, 1.0 + 0.08 * (rating_val - 6.50)))
            if rating_val is not None
            else 1.0
        )

        # Expected minutes & active window on pitch
        if is_starter:
            starter_mins = [r.minutes_played for r in played if r.started]
            avg_start_min = sum(starter_mins) / len(starter_mins) if starter_mins else 82.0
            clamped_start_min = max(62.0, min(90.0, avg_start_min))
            exp_min = clamped_start_min * start_prob + 15.0 * (1.0 - start_prob)
            # Starters are eligible across the match up to their typical sub-out ceiling (+5)
            end_min = (
                95 if clamped_start_min >= 83.0 else min(95, int(round(clamped_start_min)) + 7)
            )
            window = (1, max(65, end_min))
        else:
            sub_mins = [r.minutes_played for r in played if not r.started]
            avg_sub_min = sum(sub_mins) / len(sub_mins) if sub_mins else 22.0
            clamped_sub = max(12.0, min(32.0, avg_sub_min))
            # Scale bench minutes by likelihood of being subbed on (~0.55–0.85)
            sub_appear_rate = min(0.85, max(0.40, len(played) / max(1, config.window_appearances)))
            exp_min = clamped_sub * sub_appear_rate
            typical_entry = max(55, min(80, 90 - int(round(clamped_sub))))
            window = (typical_entry, 95)

        # Attackers/midfielders benefit slightly more when facing a leaky opponent
        pos_opp_tilt = opp_adj if pos in {"FW", "MF"} else (0.5 + 0.5 * opp_adj)
        raw_weight = shrunk_threat_p90 * form_tilt * (exp_min / 90.0) * pos_opp_tilt
        if pos == "GK":
            raw_weight *= 0.01

        recent_lines = tuple(
            PlayerRecentAppearanceLine(
                match_date=r.match_date,
                minutes=r.minutes_played,
                goals=r.goals,
                assists=r.assists,
                shots=r.shots,
                shots_on_target=r.shots_on_target,
            )
            for r in played_newest[:ATTACKER_RECENT_LINES_LIMIT]
        )
        placeholder = ScorerCandidate(
            player_id=pid,
            player_name=pname,
            club_id=club_id,
            position=pos,
            is_starter=is_starter,
            start_probability=round(start_prob, 3),
            expected_minutes=round(exp_min, 1),
            active_window=window,
            goals_p90=round(goals_p90, 3),
            shots_p90=round(shots_p90, 3),
            sot_p90=round(sot_p90, 3),
            form_rating=rating_val,
            expected_goal_share=0.0,
            expected_goals=0.0,
            anytime_goal_prob=0.0,
            recent_lines=recent_lines,
        )
        raw_entries.append((placeholder, max(1e-6, raw_weight)))

    total_w = sum(w for _, w in raw_entries)
    lam_team = max(0.0, float(team_expected_goals))
    candidates: list[ScorerCandidate] = []
    for cand, w in raw_entries:
        share = w / total_w
        lam_p = lam_team * share
        anytime = 1.0 - math.exp(-lam_p)
        candidates.append(
            ScorerCandidate(
                player_id=cand.player_id,
                player_name=cand.player_name,
                club_id=cand.club_id,
                position=cand.position,
                is_starter=cand.is_starter,
                start_probability=cand.start_probability,
                expected_minutes=cand.expected_minutes,
                active_window=cand.active_window,
                goals_p90=cand.goals_p90,
                shots_p90=cand.shots_p90,
                sot_p90=cand.sot_p90,
                form_rating=cand.form_rating,
                expected_goal_share=round(share, 4),
                expected_goals=round(lam_p, 4),
                anytime_goal_prob=round(max(0.0, min(1.0, anytime)), 4),
                recent_lines=cand.recent_lines,
            )
        )

    candidates.sort(key=lambda c: (-c.expected_goal_share, c.player_id))
    return candidates


def _select_map_scorers(
    candidates: Sequence[ScorerCandidate], n_goals: int
) -> list[ScorerCandidate]:
    """Select the exact MAP multiset of ``n_goals`` scorers under independent Poisson lambdas.

    Maximizes ``prod_k (lambda_k^{c_k} / c_k!)`` subject to ``sum_k c_k == n_goals``.
    Because ``log(lambda^c / c!)`` is concave in ``c``, greedy selection by highest
    marginal ratio ``lambda_i / (count_i + 1)`` is mathematically globally optimal!
    """
    if n_goals <= 0 or not candidates:
        return []
    # Never pick a goalkeeper if any outfield candidate exists
    outfield = [c for c in candidates if c.position != "GK"]
    pool = outfield if outfield else list(candidates)

    counts: dict[str, int] = {c.player_id: 0 for c in pool}
    selected: list[ScorerCandidate] = []
    for _ in range(n_goals):
        best = max(
            pool,
            key=lambda c: (
                max(c.expected_goal_share, 1e-6) / (counts[c.player_id] + 1),
                c.is_starter,
                c.player_id,
            ),
        )
        counts[best.player_id] += 1
        selected.append(best)
    return selected


def _sample_goal_minute(
    rng: random.Random,
    *,
    buckets: tuple[float, float, float, float, float, float],
    active_window: tuple[int, int],
    used_minutes: set[int],
    player_used_minutes: Sequence[int],
    min_player_gap: int,
) -> int:
    """Sample a realistic effective minute in ``[1, 95]`` from 15-minute buckets."""
    win_lo, win_hi = max(1, active_window[0]), min(95, active_window[1])
    if win_lo > win_hi:
        win_lo, win_hi = 1, 95

    # Intersect each 15-minute bucket with the player's active pitch window
    weighted_ranges: list[tuple[int, int, float]] = []
    for (b_lo, b_hi), prob in zip(MINUTE_BUCKETS, buckets, strict=True):
        lo = max(b_lo, win_lo)
        hi = min(b_hi, win_hi)
        if lo <= hi:
            overlap_frac = (hi - lo + 1) / (b_hi - b_lo + 1)
            weighted_ranges.append((lo, hi, max(1e-6, prob * overlap_frac)))

    if not weighted_ranges:
        weighted_ranges = [(win_lo, win_hi, 1.0)]

    def _pick_once() -> int:
        total = sum(w for _, _, w in weighted_ranges)
        r = rng.random() * total
        acc = 0.0
        chosen_lo, chosen_hi = weighted_ranges[-1][0], weighted_ranges[-1][1]
        for lo, hi, w in weighted_ranges:
            acc += w
            if r <= acc:
                chosen_lo, chosen_hi = lo, hi
                break
        return rng.randint(chosen_lo, chosen_hi)

    # Try up to 40 draws to avoid exact minute collisions and keep braces spaced nicely
    best_minute = _pick_once()
    for _ in range(40):
        cand = _pick_once()
        same_player_ok = all(abs(cand - pm) >= min_player_gap for pm in player_used_minutes)
        if cand not in used_minutes and same_player_ok:
            return cand
        if cand not in used_minutes:
            best_minute = cand
    return best_minute


def allocate_match_scenario(
    *,
    match_id: str,
    home_club_id: str,
    away_club_id: str,
    competition_id: str,
    predicted_score: tuple[int, int],
    home_expected_goals: float,
    away_expected_goals: float,
    home_lineup: ProbableLineup | None,
    away_lineup: ProbableLineup | None,
    home_appearances: Sequence[AppearanceRecord],
    away_appearances: Sequence[AppearanceRecord],
    home_absences: Sequence[AbsenceRecord],
    away_absences: Sequence[AbsenceRecord],
    form_ratings: Mapping[str, PlayerFormRating],
    goal_timings: Sequence[GoalEventTiming],
    as_of_date: str | None = None,
    config: ScorerAllocatorConfig = ScorerAllocatorConfig(),
) -> MatchScenario:
    """Produce one coherent predicted match scenario matching ``predicted_score``."""
    h_goals, a_goals = int(predicted_score[0]), int(predicted_score[1])
    if h_goals < 0 or a_goals < 0:
        raise ValueError(f"Predicted score goals must be non-negative: {predicted_score}")

    league_avg_team_goals = 1.35
    home_opp_factor = max(0.75, min(1.35, home_expected_goals / league_avg_team_goals))
    away_opp_factor = max(0.75, min(1.35, away_expected_goals / league_avg_team_goals))

    home_candidates = build_scorer_candidates(
        club_id=home_club_id,
        team_expected_goals=home_expected_goals,
        lineup=home_lineup,
        club_appearances=home_appearances,
        absences=home_absences,
        form_ratings=form_ratings,
        opponent_defense_factor=home_opp_factor,
        as_of_date=as_of_date,
        config=config,
    )
    away_candidates = build_scorer_candidates(
        club_id=away_club_id,
        team_expected_goals=away_expected_goals,
        lineup=away_lineup,
        club_appearances=away_appearances,
        absences=away_absences,
        form_ratings=form_ratings,
        opponent_defense_factor=away_opp_factor,
        as_of_date=as_of_date,
        config=config,
    )

    home_buckets = compute_minute_bucket_profile(
        goal_timings,
        competition_id=competition_id,
        scoring_club_id=home_club_id,
        conceding_club_id=away_club_id,
        as_of_date=as_of_date,
        config=config,
    )
    away_buckets = compute_minute_bucket_profile(
        goal_timings,
        competition_id=competition_id,
        scoring_club_id=away_club_id,
        conceding_club_id=home_club_id,
        as_of_date=as_of_date,
        config=config,
    )

    # Deterministic seed keyed by match_id + predicted score -> reproducible across runs
    seed_bytes = hashlib.sha256(f"{match_id}:{h_goals}-{a_goals}".encode()).digest()
    rng = random.Random(int.from_bytes(seed_bytes[:8], "big"))

    used_minutes: set[int] = set()
    player_minutes: dict[str, list[int]] = defaultdict(list)
    events: list[PredictedGoalEvent] = []
    unavailable_sides: list[Side] = []

    def _allocate_side(
        side: Side,
        club_id: str,
        n_goals: int,
        cands: Sequence[ScorerCandidate],
        buckets: tuple[float, float, float, float, float, float],
    ) -> None:
        if n_goals <= 0:
            return
        if not cands:
            # Never invent players on MW1 or for newly promoted clubs lacking appearance history
            unavailable_sides.append(side)
            return
        chosen = _select_map_scorers(cands, n_goals)
        if len(chosen) != n_goals:
            unavailable_sides.append(side)
            return
        drawn_by_cand: list[tuple[ScorerCandidate, int]] = []
        for cand in chosen:
            eff_min = _sample_goal_minute(
                rng,
                buckets=buckets,
                active_window=cand.active_window,
                used_minutes=used_minutes,
                player_used_minutes=player_minutes[cand.player_id],
                min_player_gap=config.min_same_player_gap_minutes,
            )
            used_minutes.add(eff_min)
            player_minutes[cand.player_id].append(eff_min)
            drawn_by_cand.append((cand, eff_min))

        # Assign k=1,2,... confidence strictly in chronological order per player
        drawn_by_cand.sort(key=lambda pair: (pair[1], pair[0].player_id))
        occ_count: dict[str, int] = defaultdict(int)
        for cand, eff_min in drawn_by_cand:
            occ_count[cand.player_id] += 1
            c_min, c_add = effective_minute_to_contract(eff_min)
            # Confidence reflects player's Poisson goal probability (strictly lower for 2nd goal)
            k = occ_count[cand.player_id]
            lam = max(0.02, cand.expected_goals)
            p_at_least_k = 1.0 - sum(
                math.exp(-lam) * (lam**j) / math.factorial(j) for j in range(k)
            )
            conf = round(max(0.02, min(0.95, p_at_least_k)), 3)
            events.append(
                PredictedGoalEvent(
                    team=side,
                    club_id=club_id,
                    player_id=cand.player_id,
                    player_name=cand.player_name,
                    position=cand.position,
                    is_bench_sub=not cand.is_starter,
                    minute=c_min,
                    added_time=c_add,
                    confidence=conf,
                )
            )

    _allocate_side("home", home_club_id, h_goals, home_candidates, home_buckets)
    _allocate_side("away", away_club_id, a_goals, away_candidates, away_buckets)

    events.sort(key=lambda e: (e.minute, e.added_time or 0, e.team, e.player_id))

    scenario = MatchScenario(
        match_id=match_id,
        predicted_score=(h_goals, a_goals),
        events=tuple(events),
        home_candidates=tuple(home_candidates),
        away_candidates=tuple(away_candidates),
        home_minute_buckets=home_buckets,
        away_minute_buckets=away_buckets,
        unavailable_sides=tuple(unavailable_sides),
    )
    scenario.verify_coherence()
    return scenario


def load_goal_timings_from_store(
    store: TouchlineStore,
    *,
    as_of_date: str | None = None,
    season_ids: Sequence[str] | None = None,
) -> list[GoalEventTiming]:
    """Load observed goal timings from ``match_events`` strictly before ``as_of_date``."""
    sql = """
        SELECT m.match_id, m.competition_id, m.season_id, m.match_date,
               m.home_club_id, m.away_club_id,
               e.club_id, e.event_type, e.minute, e.minute_added
        FROM match_events e
        JOIN matches m ON m.match_id = e.match_id
        WHERE m.status = 'FINISHED'
          AND e.event_type IN ('goal', 'penalty_goal', 'own_goal')
          AND e.club_id IS NOT NULL
    """
    params: list[str] = []
    if as_of_date is not None:
        sql += " AND m.match_date < ?"
        params.append(as_of_date)
    if season_ids:
        placeholders = ",".join("?" for _ in season_ids)
        sql += f" AND m.season_id IN ({placeholders})"
        params.extend(season_ids)
    sql += " ORDER BY m.match_date ASC, e.minute ASC"

    rows = store.conn.execute(sql, params).fetchall()
    out: list[GoalEventTiming] = []
    for r in rows:
        h_id = str(r["home_club_id"])
        a_id = str(r["away_club_id"])
        ev_club = str(r["club_id"])
        # ESPN tags own goals under the beneficiary/scoring club in match_events
        if ev_club == h_id:
            scoring, conceding = h_id, a_id
        elif ev_club == a_id:
            scoring, conceding = a_id, h_id
        else:
            continue
        out.append(
            GoalEventTiming(
                competition_id=str(r["competition_id"]),
                match_date=str(r["match_date"]),
                scoring_club_id=scoring,
                conceding_club_id=conceding,
                minute=int(r["minute"]),
                minute_added=int(r["minute_added"]),
                match_id=str(r["match_id"]),
                season_id=str(r["season_id"]),
            )
        )
    return out
