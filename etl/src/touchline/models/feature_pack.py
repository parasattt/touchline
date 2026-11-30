"""Match Feature Pack assembler grounding Phase 3 predictions and LLM narratives.

Assembles all leak-free, strictly verified pre-match inputs for a fixture into one
canonical, deterministic, SHA-256-hashed ``MatchFeaturePack``:
- League table position, points, last-5 form, recent goals & single-provider xG,
  home/away split PPG, rest days, coach, pre-match Tier 1+2 Elo, H2H history.
- Active injuries/suspensions/card risks with explicit ``confirmed`` vs ``estimated`` flags.
- Statistical baseline output (Dixon-Coles hybrid probabilities, top-5 scorelines, xG).
- Confirmed or Probable Starting XIs with pitch ``(line, slot)`` and Form Ratings (0–10).
- Coherent predicted scorer & minute scenario matching ``predicted_score``.
- Explicit ``data_gaps`` list. Never reads ``match_odds_offline`` or invents data.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from typing import Any, Literal

from touchline.config import (
    COMPETITIONS_BY_ID,
    TOP5_COMPETITIONS,
    previous_season_id,
    season_to_start_year,
)
from touchline.db.store import TouchlineStore, normalize_coach_name
from touchline.models.confidence import (
    classify_confidence_tier,
    compute_scoreline_entropy,
    resolve_predicted_score_probability,
)
from touchline.models.dixon_coles import MatchPrediction, TouchlineDixonColesModel
from touchline.models.form_rating import AppearanceRecord, PlayerFormRating
from touchline.models.probable_xi import (
    LineupStatus,
    ProbableLineup,
    build_confirmed_lineup,
    build_probable_xi,
    load_club_history_and_absences_from_store,
)
from touchline.models.scorer_allocator import (
    ATTACKER_LINE_COLS,
    ClubGoalTimingProfile,
    GoalEventTiming,
    MatchScenario,
    ScorerCandidate,
    allocate_match_scenario,
    compute_club_goal_timing_profile,
)


@dataclass(frozen=True)
class TeamAbsenceNote:
    """Grounded absence/caution entry surfaced to downstream narratives."""

    player_id: str
    player_name: str
    category: str  # 'injury' | 'suspension' | 'card_risk' | 'absence_unexplained'
    status_flag: str  # 'confirmed' | 'estimated'
    reason: str


@dataclass(frozen=True)
class PriorSeasonSummary:
    """Tier-tagged prior-season context emitted ONLY early in a season (``played < 10``)."""

    season_id: str
    competition_code: str
    tier: int  # 1 = Top-5 top flight, 2 = second tier
    promoted: bool  # True when promoted from lower tier into current Tier-1 competition
    played: int
    ppg: float
    goals_for_avg: float
    goals_against_avg: float


RECENT_MATCHES_LIMIT = 10
RECENT_MATCH_COLS: tuple[str, ...] = (
    "date",
    "opp",
    "venue",
    "gf",
    "ga",
    "xg_f",
    "xg_a",
    "rest_d",
)


@dataclass(frozen=True)
class RecentLeagueMatch:
    """Single strictly pre-match league result (last 10 per club) for grounded LLM context."""

    match_date: str
    opponent: str
    venue: Literal["H", "A"]
    goals_for: int
    goals_against: int
    xg_for: float | None
    xg_against: float | None
    rest_days: int | None

    def to_compact_row(self) -> list[Any]:
        """Compact 8-element positional row aligned with ``RECENT_MATCH_COLS``."""
        return [
            self.match_date,
            self.opponent,
            self.venue,
            self.goals_for,
            self.goals_against,
            self.xg_for,
            self.xg_against,
            self.rest_days,
        ]


@dataclass(frozen=True)
class TeamFeatureSummary:
    """Pre-match form, standings, Elo, rest, and availability summary for one side."""

    club_id: str
    club_name: str
    short_name: str
    league_position: int | None
    played: int
    points: int
    goal_difference: int
    last_5_form: tuple[str, ...]  # Most recent first ('W' | 'D' | 'L')
    recent_goals_for_avg: float | None
    recent_goals_against_avg: float | None
    recent_xg_for_avg: float | None  # Single-provider football_data_co_uk only; else None
    recent_xg_against_avg: float | None
    venue_split_ppg: float | None  # Home PPG for home side; away PPG for away side
    elo_rating: float | None
    rest_days: int | None
    coach_name: str | None
    absences: tuple[TeamAbsenceNote, ...]
    prior_season_summary: PriorSeasonSummary | None = None
    coach_start_date: str | None = None
    coach_tenure_days: int | None = None
    coach_matches_in_charge: int | None = None
    coach_source: str | None = None
    recent_managerial_change: bool | None = None
    goal_timing_profile: ClubGoalTimingProfile | None = None
    recent_matches: tuple[RecentLeagueMatch, ...] = ()


@dataclass(frozen=True)
class HeadToHeadSummary:
    """Recent league head-to-head record within the recency window before ``as_of_date``."""

    meetings_count: int
    home_club_wins: int
    draws: int
    away_club_wins: int
    last_meeting_date: str | None
    last_meeting_score: str | None
    last_meeting_season: str | None = None


@dataclass(frozen=True)
class ClubPredictionMiss:
    """Single recent missed prediction record for grounded LLM post-mortem calibration."""

    match_date: str
    opponent_name: str
    venue_side: str  # 'home' | 'away'
    predicted_score: str
    actual_score: str
    rps: float


@dataclass(frozen=True)
class ClubPredictionFeedback:
    """Leak-free per-club evaluation feedback computed strictly on ``match_date < as_of_date``."""

    club_id: str
    evaluated_matches: int
    outcome_hits: int
    exact_score_hits: int
    avg_rps: float | None
    mean_goal_error: float | None  # mean(predicted_club_goals - actual_club_goals)
    recent_misses: tuple[ClubPredictionMiss, ...]


@dataclass(frozen=True)
class PredictionFeedbackSummary:
    """Global + per-club post-mortem evaluation summary passed into the LLM prompt."""

    global_evaluated_count: int
    global_outcome_hit_rate: float
    global_avg_rps: float
    home_club_feedback: ClubPredictionFeedback
    away_club_feedback: ClubPredictionFeedback


RefreshWindow = Literal["pre_24h", "t24h", "t1h"]


def compute_refresh_window(
    kickoff_utc: str | None,
    *,
    now_utc: datetime | None = None,
) -> RefreshWindow:
    """Bucket time-to-kickoff into coarse cache windows (``pre_24h``, ``t24h``, ``t1h``).

    Ensures frequent matchday crons (every 20-30 min) do NOT invalidate ``inputs_hash``
    when lineup/injury inputs are unchanged, while triggering deterministic refreshes
    at the T-24h and T-1h pre-match milestones.
    """
    if now_utc is None or not kickoff_utc:
        return "pre_24h"
    raw = kickoff_utc.strip()
    if raw.endswith("T00:00:00Z"):
        # Date-only midnight sentinel (exact kickoff unknown): bucket by calendar days
        try:
            k_date = date.fromisoformat(raw[:10])
        except ValueError:
            return "pre_24h"
        now_date = now_utc.astimezone(UTC).date()
        delta_days = (k_date - now_date).days
        if delta_days <= 0:
            return "t1h"
        if delta_days == 1:
            return "t24h"
        return "pre_24h"

    try:
        kickoff_dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if kickoff_dt.tzinfo is None:
            kickoff_dt = kickoff_dt.replace(tzinfo=UTC)
    except ValueError:
        return "pre_24h"

    now_aware = now_utc.replace(tzinfo=UTC) if now_utc.tzinfo is None else now_utc.astimezone(UTC)
    hours_to_kickoff = (kickoff_dt - now_aware).total_seconds() / 3600.0
    if hours_to_kickoff <= 1.5:
        return "t1h"
    if hours_to_kickoff <= 24.0:
        return "t24h"
    return "pre_24h"


@dataclass(frozen=True)
class MatchFeaturePack:
    """Complete leak-free feature pack + baseline + coherent scenario for one match."""

    match_id: str
    competition_id: str
    competition_code: str
    competition_name: str
    season_id: str
    matchweek: int | None
    kickoff_utc: str
    match_date: str
    venue: str | None
    as_of_date: str
    home: TeamFeatureSummary
    away: TeamFeatureSummary
    head_to_head: HeadToHeadSummary
    baseline: dict[str, Any]
    lineup_status: LineupStatus | None
    home_lineup: ProbableLineup | None
    away_lineup: ProbableLineup | None
    scenario: MatchScenario
    data_gaps: tuple[str, ...]
    inputs_hash: str
    prediction_feedback: PredictionFeedbackSummary | None = None
    refresh_window: RefreshWindow = "pre_24h"

    def to_cache_key_dict(self) -> dict[str, Any]:
        """Serialize strictly stable match inputs for ``inputs_hash`` cost-guard caching.

        Excludes volatile fields (run timestamps, ``as_of_date``, and unrelated global
        league-wide evaluation counters) so repeated matchday cron runs produce identical
        hashes unless lineup/injury/club inputs change or the fixture enters the T-24h /
        T-1h milestone window.
        """
        prompt_dict = self.to_llm_prompt_dict()
        # Replace global cross-league evaluation counters with club-scoped feedback only
        # so an unrelated match finishing elsewhere does not bust cache for all fixtures.
        if self.prediction_feedback is not None and (
            self.prediction_feedback.home_club_feedback.evaluated_matches > 0
            or self.prediction_feedback.away_club_feedback.evaluated_matches > 0
        ):
            prompt_dict["recent_prediction_feedback"] = {
                "home_club_feedback": asdict(self.prediction_feedback.home_club_feedback),
                "away_club_feedback": asdict(self.prediction_feedback.away_club_feedback),
            }
        else:
            prompt_dict["recent_prediction_feedback"] = None
        prompt_dict["refresh_window"] = self.refresh_window
        return prompt_dict

    def to_llm_prompt_dict(self) -> dict[str, Any]:
        """Serialize strictly grounded facts for Phase 3 LLM prompt generation (zero odds)."""
        home_dict = asdict(self.home)
        if self.home.prior_season_summary is None:
            home_dict.pop("prior_season_summary", None)
        home_dict.pop("goal_timing_profile", None)
        if self.home.goal_timing_profile is not None:
            home_dict["goal_timing_profile"] = self.home.goal_timing_profile.to_prompt_dict()
        home_dict["recent_matches"] = [m.to_compact_row() for m in self.home.recent_matches]
        away_dict = asdict(self.away)
        if self.away.prior_season_summary is None:
            away_dict.pop("prior_season_summary", None)
        away_dict.pop("goal_timing_profile", None)
        if self.away.goal_timing_profile is not None:
            away_dict["goal_timing_profile"] = self.away.goal_timing_profile.to_prompt_dict()
        away_dict["recent_matches"] = [m.to_compact_row() for m in self.away.recent_matches]
        return {
            "match": {
                "match_id": self.match_id,
                "competition_code": self.competition_code,
                "competition_name": self.competition_name,
                "season_id": self.season_id,
                "matchweek": self.matchweek,
                "kickoff_utc": self.kickoff_utc,
                "venue": self.venue,
            },
            "recent_matches_cols": list(RECENT_MATCH_COLS),
            "home": home_dict,
            "away": away_dict,
            "head_to_head": asdict(self.head_to_head),
            "baseline": self.baseline,
            "lineup_status": self.lineup_status,
            "lineups": {
                "home": self.home_lineup.to_contract_dict() if self.home_lineup else None,
                "away": self.away_lineup.to_contract_dict() if self.away_lineup else None,
            },
            "predicted_scorers": [e.to_contract_dict() for e in self.scenario.events],
            "attacker_l5_cols": list(ATTACKER_LINE_COLS),
            "top_scorer_candidates": {
                "home": _serialize_top_scorer_candidates(
                    self.scenario.home_candidates, self.home_lineup
                ),
                "away": _serialize_top_scorer_candidates(
                    self.scenario.away_candidates, self.away_lineup
                ),
            },
            "recent_prediction_feedback": (
                asdict(self.prediction_feedback) if self.prediction_feedback else None
            ),
            "data_gaps": list(self.data_gaps),
        }


def _serialize_top_scorer_candidates(
    candidates: Sequence[ScorerCandidate],
    lineup: ProbableLineup | None,
    *,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Serialize top-5 attacking candidates with compact last-5 lines & starter deduplication.

    Omits redundant ``position`` and ``form_rating`` on starters already present in ``lineups``
    to minimize net prompt token growth while keeping ``player_id`` and ``player_name`` explicit.
    """
    lineup_ids = {p.player_id for p in lineup.players} if lineup is not None else set()
    rows: list[dict[str, Any]] = []
    for c in candidates[:limit]:
        entry: dict[str, Any] = {
            "player_id": c.player_id,
            "player_name": c.player_name,
            "is_starter": c.is_starter,
            "anytime_goal_prob": c.anytime_goal_prob,
        }
        if not (c.is_starter and c.player_id in lineup_ids):
            entry["position"] = c.position
            entry["form_rating"] = c.form_rating
        l5_rows = [ln.to_compact_row() for ln in c.recent_lines]
        if l5_rows:
            entry["l5_sum"] = [
                sum(r[0] for r in l5_rows),
                sum(r[1] for r in l5_rows),
                sum(r[2] for r in l5_rows),
                sum(r[3] for r in l5_rows),
                sum(r[4] for r in l5_rows),
            ]
        entry["l5"] = l5_rows
        rows.append(entry)
    return rows


def compute_inputs_hash(payload: dict[str, Any]) -> str:
    """Compute stable SHA-256 hex digest of a feature pack payload for cache keying."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


EARLY_SEASON_PRIOR_SUMMARY_MAX_PLAYED = 10
H2H_RECENCY_WINDOW_YEARS = 5


def resolve_player_history_seasons(
    store: TouchlineStore,
    *,
    season_id: str,
    as_of_date: str,
    min_current_matches: int = 5,
) -> tuple[str, ...]:
    """Return season IDs for player appearances & goal timings, adding prior season early on.

    When Top-5 clubs have completed fewer than ``min_current_matches`` league matches on
    average before ``as_of_date`` (MW1–MW4), includes ``previous_season_id(season_id)`` so
    returning clubs retain Probable XI, Form Rating, and goal-timing continuity.
    Once the current season reaches ``min_current_matches`` rounds, returns ``(season_id,)``.
    """
    comp_ids = tuple(c.competition_id for c in TOP5_COMPETITIONS)
    placeholders = ",".join("?" for _ in comp_ids)
    row = store.conn.execute(
        f"""
        SELECT COUNT(*) AS n_matches
        FROM matches
        WHERE competition_id IN ({placeholders})
          AND season_id = ?
          AND status = 'FINISHED'
          AND match_date < ?
          AND home_goals IS NOT NULL
          AND away_goals IS NOT NULL
        """,
        (*comp_ids, season_id, as_of_date),
    ).fetchone()
    finished_matches = int(row["n_matches"]) if row else 0
    # 96 clubs => ~48 matches per matchweek across Top-5 leagues
    avg_club_played = (2.0 * finished_matches) / 96.0
    if avg_club_played < float(min_current_matches):
        return (previous_season_id(season_id), season_id)
    return (season_id,)


def _build_prior_season_summary(
    store: TouchlineStore,
    *,
    club_id: str,
    current_competition_id: str,
    current_season_id: str,
    as_of_date: str,
) -> PriorSeasonSummary | None:
    """Summarize the club's immediately preceding season strictly before ``as_of_date``.

    Never blends Tier-2 promoted goals into current-season Tier-1 stats; tags ``tier``
    and ``promoted`` explicitly so the LLM understands the level of prior-season form.
    """
    prev_season = previous_season_id(current_season_id)
    rows = store.conn.execute(
        """
        SELECT competition_id, home_club_id, away_club_id, home_goals, away_goals
        FROM matches
        WHERE season_id = ?
          AND status = 'FINISHED'
          AND match_date < ?
          AND (home_club_id = ? OR away_club_id = ?)
          AND home_goals IS NOT NULL
          AND away_goals IS NOT NULL
        """,
        (prev_season, as_of_date, club_id, club_id),
    ).fetchall()
    if not rows:
        return None

    by_comp: dict[str, list[Any]] = defaultdict(list)
    for r in rows:
        cid = str(r["competition_id"])
        if cid in COMPETITIONS_BY_ID:
            by_comp[cid].append(r)
    if not by_comp:
        return None

    primary_cid, comp_rows = max(by_comp.items(), key=lambda kv: (len(kv[1]), kv[0]))
    comp_cfg = COMPETITIONS_BY_ID[primary_cid]
    cur_cfg = COMPETITIONS_BY_ID.get(current_competition_id)
    cur_tier = cur_cfg.tier if cur_cfg is not None else 1

    played = len(comp_rows)
    pts = 0
    gf_tot = 0
    ga_tot = 0
    for r in comp_rows:
        was_home = str(r["home_club_id"]) == club_id
        gf = int(r["home_goals"]) if was_home else int(r["away_goals"])
        ga = int(r["away_goals"]) if was_home else int(r["home_goals"])
        gf_tot += gf
        ga_tot += ga
        if gf > ga:
            pts += 3
        elif gf == ga:
            pts += 1

    return PriorSeasonSummary(
        season_id=prev_season,
        competition_code=comp_cfg.code,
        tier=comp_cfg.tier,
        promoted=comp_cfg.tier > cur_tier,
        played=played,
        ppg=round(pts / played, 2),
        goals_for_avg=round(gf_tot / played, 2),
        goals_against_avg=round(ga_tot / played, 2),
    )


def _compute_standings_as_of(
    store: TouchlineStore,
    *,
    competition_id: str,
    season_id: str,
    as_of_date: str,
) -> dict[str, tuple[int, int, int, int]]:
    """Return ``club_id -> (rank, played, points, gd)`` strictly from matches ``< as_of_date``."""
    rows = store.conn.execute(
        """
        SELECT home_club_id, away_club_id, home_goals, away_goals
        FROM matches
        WHERE competition_id = ?
          AND season_id = ?
          AND status = 'FINISHED'
          AND match_date < ?
          AND home_goals IS NOT NULL
          AND away_goals IS NOT NULL
        """,
        (competition_id, season_id, as_of_date),
    ).fetchall()

    stats: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0])  # played, pts, gf, ga
    for r in rows:
        h, a = str(r["home_club_id"]), str(r["away_club_id"])
        hg, ag = int(r["home_goals"]), int(r["away_goals"])
        stats[h][0] += 1
        stats[a][0] += 1
        stats[h][2] += hg
        stats[h][3] += ag
        stats[a][2] += ag
        stats[a][3] += hg
        if hg > ag:
            stats[h][1] += 3
        elif ag > hg:
            stats[a][1] += 3
        else:
            stats[h][1] += 1
            stats[a][1] += 1

    ordered = sorted(
        stats.items(),
        key=lambda item: (-item[1][1], -(item[1][2] - item[1][3]), -item[1][2], item[0]),
    )
    return {
        cid: (rank, vals[0], vals[1], vals[2] - vals[3])
        for rank, (cid, vals) in enumerate(ordered, start=1)
    }


def _latest_elo_before(store: TouchlineStore, *, club_id: str, as_of_date: str) -> float | None:
    row = store.conn.execute(
        """
        SELECT elo
        FROM club_elo_daily
        WHERE club_id = ? AND rating_date <= ?
        ORDER BY rating_date DESC
        LIMIT 1
        """,
        (club_id, as_of_date),
    ).fetchone()
    return round(float(row["elo"]), 1) if row is not None else None


def _resolve_active_coach_tenure(
    store: TouchlineStore,
    *,
    club_id: str,
    competition_id: str,
    season_id: str,
    as_of_date: str,
) -> tuple[str | None, str | None, int | None, int | None, str | None, bool | None]:
    """Return ``(name, start_date, tenure_days, matches_in_charge, source, recent_change)``.

    Enforces strict data hygiene:
    - Prefers live ``football_data_org`` rows over historical Transfermarkt snapshots.
    - When ``football_data_org`` omits ``contract.start`` for a continuing manager, carries
      forward the verified ``start_date`` from a matching-name row for the same club.
    - Never emits stale pre-2025/26 Transfermarkt rows (relegated clubs or managers who
      subsequently moved to another club) as active managers.
    - Sets ``recent_managerial_change`` ONLY when live ``football_data_org`` is active and
      tenure/handover evidence is verified; otherwise emits ``None`` (never guesses).
    """
    rows = store.conn.execute(
        """
        SELECT coach_id, name, start_date, end_date, source, updated_at
        FROM coaches
        WHERE club_id = ? AND end_date IS NULL
        ORDER BY CASE WHEN source = 'football_data_org' THEN 0 ELSE 1 END, updated_at DESC
        """,
        (club_id,),
    ).fetchall()
    if not rows:
        return None, None, None, None, None, None

    primary = rows[0]
    coach_name = str(primary["name"]).strip()
    coach_source = str(primary["source"])
    start_date: str | None = (
        str(primary["start_date"])[:10] if primary["start_date"] is not None else None
    )
    norm_name = normalize_coach_name(coach_name)

    if coach_source == "football_data_org":
        # Carry forward verified start_date from a same-club matching-name historical row
        if start_date is None:
            hist_match = store.conn.execute(
                """
                SELECT name, start_date
                FROM coaches
                WHERE club_id = ? AND start_date IS NOT NULL
                ORDER BY updated_at DESC
                """,
                (club_id,),
            ).fetchall()
            for hm in hist_match:
                if normalize_coach_name(str(hm["name"])) == norm_name:
                    start_date = str(hm["start_date"])[:10]
                    break
    else:
        # Historical fallback: suppress managers who moved to another club (live or newer start)
        other_active = store.conn.execute(
            """
            SELECT club_id, name, start_date, source
            FROM coaches
            WHERE club_id != ? AND end_date IS NULL
            """,
            (club_id,),
        ).fetchall()
        for other in other_active:
            if normalize_coach_name(str(other["name"])) != norm_name:
                continue
            other_src = str(other["source"])
            other_start = str(other["start_date"])[:10] if other["start_date"] is not None else ""
            if other_src == "football_data_org" or (
                other_start and other_start > (start_date or "")
            ):
                return None, None, None, None, None, None

        # Suppress stale Transfermarkt rows if club did NOT play Tier 1 in prev season
        cur_start_yr = season_to_start_year(season_id)
        prev_season = f"{cur_start_yr - 1}-{str(cur_start_yr)[-2:]}"
        prev_t1_row = store.conn.execute(
            """
            SELECT COUNT(*) AS n
            FROM matches m
            JOIN competitions c ON c.competition_id = m.competition_id
            WHERE m.season_id = ?
              AND c.tier = 1
              AND m.status = 'FINISHED'
              AND (m.home_club_id = ? OR m.away_club_id = ?)
            """,
            (prev_season, club_id, club_id),
        ).fetchone()
        has_any_prev = store.conn.execute(
            "SELECT COUNT(*) AS n FROM matches WHERE season_id = ?",
            (prev_season,),
        ).fetchone()
        if (
            has_any_prev is not None
            and int(has_any_prev["n"]) > 0
            and (prev_t1_row is None or int(prev_t1_row["n"]) == 0)
            and (start_date is None or start_date < f"{cur_start_yr - 1}-07-01")
        ):
            return None, None, None, None, None, None

    tenure_days: int | None = None
    matches_in_charge: int | None = None
    if start_date is not None:
        try:
            s_dt = date.fromisoformat(start_date)
            a_dt = date.fromisoformat(as_of_date)
            if s_dt <= a_dt:
                tenure_days = (a_dt - s_dt).days
                m_row = store.conn.execute(
                    """
                    SELECT COUNT(*) AS n
                    FROM matches
                    WHERE competition_id = ?
                      AND season_id = ?
                      AND status = 'FINISHED'
                      AND match_date >= ?
                      AND match_date < ?
                      AND (home_club_id = ? OR away_club_id = ?)
                    """,
                    (competition_id, season_id, start_date, as_of_date, club_id, club_id),
                ).fetchone()
                matches_in_charge = int(m_row["n"]) if m_row is not None else 0
        except ValueError:
            start_date = None

    recent_change: bool | None = None
    if coach_source == "football_data_org":
        season_start = f"{season_to_start_year(season_id)}-07-01"
        closed_live = store.conn.execute(
            """
            SELECT name, end_date
            FROM coaches
            WHERE club_id = ?
              AND source = 'football_data_org'
              AND end_date IS NOT NULL
              AND end_date >= ?
              AND end_date <= ?
            """,
            (club_id, season_start, as_of_date),
        ).fetchall()
        in_season_handover = any(
            normalize_coach_name(str(r["name"])) != norm_name for r in closed_live
        )
        if tenure_days is not None:
            recent_change = bool(
                tenure_days <= 60
                or (
                    matches_in_charge is not None
                    and matches_in_charge <= 5
                    and (
                        in_season_handover
                        or (start_date is not None and start_date >= season_start)
                    )
                )
            )
        elif in_season_handover:
            recent_change = True

    return (
        coach_name,
        start_date,
        tenure_days,
        matches_in_charge,
        coach_source,
        recent_change,
    )


def _build_team_summary(
    store: TouchlineStore,
    *,
    club_id: str,
    competition_id: str,
    season_id: str,
    is_home_fixture: bool,
    match_date: str,
    as_of_date: str,
    standings: Mapping[str, tuple[int, int, int, int]],
    goal_timings: Sequence[GoalEventTiming] = (),
) -> TeamFeatureSummary:
    c_row = store.conn.execute(
        "SELECT canonical_name, short_name FROM clubs WHERE club_id = ?",
        (club_id,),
    ).fetchone()
    cname = str(c_row["canonical_name"]) if c_row else club_id
    sname = str(c_row["short_name"]) if c_row else club_id

    rank_info = standings.get(club_id)
    league_pos = rank_info[0] if rank_info else None
    played = rank_info[1] if rank_info else 0
    points = rank_info[2] if rank_info else 0
    gd = rank_info[3] if rank_info else 0

    recent_rows = store.conn.execute(
        """
        SELECT m.match_id, m.match_date, m.home_club_id, m.away_club_id,
               m.home_goals, m.away_goals,
               COALESCE(opp_c.short_name, opp_c.canonical_name) AS opponent_name,
               mts_f.xg AS xg_for, mts_f.xg_source AS xg_src_f,
               mts_a.xg AS xg_ag, mts_a.xg_source AS xg_src_a
        FROM matches m
        LEFT JOIN clubs opp_c
          ON opp_c.club_id = CASE
              WHEN m.home_club_id = ? THEN m.away_club_id
              ELSE m.home_club_id
          END
        LEFT JOIN match_team_stats mts_f
          ON mts_f.match_id = m.match_id AND mts_f.club_id = ?
        LEFT JOIN match_team_stats mts_a
          ON mts_a.match_id = m.match_id AND mts_a.club_id != ?
        WHERE m.competition_id = ?
          AND m.season_id = ?
          AND m.status = 'FINISHED'
          AND m.match_date < ?
          AND (m.home_club_id = ? OR m.away_club_id = ?)
          AND m.home_goals IS NOT NULL
          AND m.away_goals IS NOT NULL
        ORDER BY m.match_date DESC, m.kickoff_utc DESC
        """,
        (club_id, club_id, club_id, competition_id, season_id, as_of_date, club_id, club_id),
    ).fetchall()

    form_list: list[str] = []
    gf_vals: list[int] = []
    ga_vals: list[int] = []
    xg_f_vals: list[float] = []
    xg_a_vals: list[float] = []
    xg_sources: set[str] = set()
    split_pts: list[int] = []
    recent_match_log: list[RecentLeagueMatch] = []

    for idx, r in enumerate(recent_rows):
        was_home = str(r["home_club_id"]) == club_id
        gf = int(r["home_goals"]) if was_home else int(r["away_goals"])
        ga = int(r["away_goals"]) if was_home else int(r["home_goals"])
        pts = 3 if gf > ga else (1 if gf == ga else 0)
        if was_home == is_home_fixture:
            split_pts.append(pts)
        has_both_xg = r["xg_for"] is not None and r["xg_ag"] is not None
        if idx < RECENT_MATCHES_LIMIT:
            if r["xg_for"] is not None and r["xg_src_f"]:
                xg_sources.add(str(r["xg_src_f"]))
            if r["xg_ag"] is not None and r["xg_src_a"]:
                xg_sources.add(str(r["xg_src_a"]))
            inter_rest: int | None = None
            if idx + 1 < len(recent_rows):
                cur_m_dt = date.fromisoformat(str(r["match_date"]))
                prev_m_dt = date.fromisoformat(str(recent_rows[idx + 1]["match_date"]))
                inter_rest = max(0, (cur_m_dt - prev_m_dt).days)
            opp_fallback = str(r["away_club_id"]) if was_home else str(r["home_club_id"])
            opp_label = str(r["opponent_name"]) if r["opponent_name"] else opp_fallback
            recent_match_log.append(
                RecentLeagueMatch(
                    match_date=str(r["match_date"]),
                    opponent=opp_label,
                    venue="H" if was_home else "A",
                    goals_for=gf,
                    goals_against=ga,
                    xg_for=round(float(r["xg_for"]), 2) if has_both_xg else None,
                    xg_against=round(float(r["xg_ag"]), 2) if has_both_xg else None,
                    rest_days=inter_rest,
                )
            )
        if idx < 5:
            form_list.append("W" if gf > ga else ("D" if gf == ga else "L"))
            gf_vals.append(gf)
            ga_vals.append(ga)
            if has_both_xg:
                xg_f_vals.append(float(r["xg_for"]))
                xg_a_vals.append(float(r["xg_ag"]))

    if len(xg_sources) > 1:
        raise ValueError(f"Mixed xG providers detected for {club_id}: {sorted(xg_sources)}")

    rest_days: int | None = None
    if recent_rows:
        last_dt = date.fromisoformat(str(recent_rows[0]["match_date"]))
        cur_dt = date.fromisoformat(match_date)
        rest_days = max(0, (cur_dt - last_dt).days)

    (
        coach_name,
        coach_start_date,
        coach_tenure_days,
        coach_matches_in_charge,
        coach_source,
        recent_managerial_change,
    ) = _resolve_active_coach_tenure(
        store,
        club_id=club_id,
        competition_id=competition_id,
        season_id=season_id,
        as_of_date=as_of_date,
    )

    inj_rows = store.conn.execute(
        """
        SELECT player_id, player_name, category, status_flag, reason
        FROM injuries
        WHERE club_id = ? AND player_id IS NOT NULL
        ORDER BY category, player_name
        """,
        (club_id,),
    ).fetchall()
    absence_notes = tuple(
        TeamAbsenceNote(
            player_id=str(r["player_id"]),
            player_name=str(r["player_name"]),
            category=str(r["category"]),
            status_flag=str(r["status_flag"]),
            reason=str(r["reason"]),
        )
        for r in inj_rows
    )

    prior_summary = (
        _build_prior_season_summary(
            store,
            club_id=club_id,
            current_competition_id=competition_id,
            current_season_id=season_id,
            as_of_date=as_of_date,
        )
        if played < EARLY_SEASON_PRIOR_SUMMARY_MAX_PLAYED
        else None
    )
    recent_match_ids = [str(r["match_id"]) for r in recent_rows[:10]]
    goal_timing_profile = compute_club_goal_timing_profile(
        goal_timings,
        club_id=club_id,
        as_of_date=as_of_date,
        season_id=season_id,
        competition_id=competition_id,
        recent_match_ids=recent_match_ids,
    )

    return TeamFeatureSummary(
        club_id=club_id,
        club_name=cname,
        short_name=sname,
        league_position=league_pos,
        played=played,
        points=points,
        goal_difference=gd,
        last_5_form=tuple(form_list),
        recent_goals_for_avg=round(sum(gf_vals) / len(gf_vals), 2) if gf_vals else None,
        recent_goals_against_avg=round(sum(ga_vals) / len(ga_vals), 2) if ga_vals else None,
        recent_xg_for_avg=round(sum(xg_f_vals) / len(xg_f_vals), 2) if xg_f_vals else None,
        recent_xg_against_avg=round(sum(xg_a_vals) / len(xg_a_vals), 2) if xg_a_vals else None,
        venue_split_ppg=round(sum(split_pts) / len(split_pts), 2) if split_pts else None,
        elo_rating=_latest_elo_before(store, club_id=club_id, as_of_date=as_of_date),
        rest_days=rest_days,
        coach_name=coach_name,
        absences=absence_notes,
        prior_season_summary=prior_summary,
        coach_start_date=coach_start_date,
        coach_tenure_days=coach_tenure_days,
        coach_matches_in_charge=coach_matches_in_charge,
        coach_source=coach_source,
        recent_managerial_change=recent_managerial_change,
        goal_timing_profile=goal_timing_profile,
        recent_matches=tuple(recent_match_log),
    )


def _build_h2h_summary(
    store: TouchlineStore,
    *,
    home_club_id: str,
    away_club_id: str,
    as_of_date: str,
    max_age_years: int = H2H_RECENCY_WINDOW_YEARS,
) -> HeadToHeadSummary:
    as_of_dt = date.fromisoformat(as_of_date)
    cutoff_date = date(
        as_of_dt.year - max_age_years, as_of_dt.month, min(as_of_dt.day, 28)
    ).isoformat()
    rows = store.conn.execute(
        """
        SELECT match_date, season_id, home_club_id, away_club_id, home_goals, away_goals
        FROM matches
        WHERE status = 'FINISHED'
          AND match_date >= ?
          AND match_date < ?
          AND home_goals IS NOT NULL
          AND away_goals IS NOT NULL
          AND (
            (home_club_id = ? AND away_club_id = ?)
            OR (home_club_id = ? AND away_club_id = ?)
          )
        ORDER BY match_date DESC
        LIMIT 5
        """,
        (cutoff_date, as_of_date, home_club_id, away_club_id, away_club_id, home_club_id),
    ).fetchall()
    if not rows:
        return HeadToHeadSummary(0, 0, 0, 0, None, None, None)

    h_wins = 0
    draws = 0
    a_wins = 0
    for r in rows:
        hg, ag = int(r["home_goals"]), int(r["away_goals"])
        if hg == ag:
            draws += 1
        elif (str(r["home_club_id"]) == home_club_id and hg > ag) or (
            str(r["away_club_id"]) == home_club_id and ag > hg
        ):
            h_wins += 1
        else:
            a_wins += 1

    latest = rows[0]
    last_score = f"{latest['home_goals']}-{latest['away_goals']}"
    return HeadToHeadSummary(
        meetings_count=len(rows),
        home_club_wins=h_wins,
        draws=draws,
        away_club_wins=a_wins,
        last_meeting_date=str(latest["match_date"]),
        last_meeting_score=last_score,
        last_meeting_season=str(latest["season_id"]) if latest["season_id"] else None,
    )


def _build_club_prediction_feedback(
    store: TouchlineStore,
    *,
    club_id: str,
    as_of_date: str,
    limit: int = 5,
) -> ClubPredictionFeedback:
    rows = store.conn.execute(
        """
        SELECT m.match_date, m.home_club_id, m.away_club_id, m.home_goals, m.away_goals,
               ch.short_name AS home_name, ca.short_name AS away_name,
               e.outcome_hit, e.exact_score_hit, e.rps, p.payload_json
        FROM evaluations e
        JOIN predictions p ON p.prediction_id = e.prediction_id
        JOIN matches m ON m.match_id = e.match_id
        LEFT JOIN clubs ch ON ch.club_id = m.home_club_id
        LEFT JOIN clubs ca ON ca.club_id = m.away_club_id
        WHERE m.status = 'FINISHED'
          AND m.match_date < ?
          AND (m.home_club_id = ? OR m.away_club_id = ?)
          AND m.home_goals IS NOT NULL
          AND m.away_goals IS NOT NULL
        ORDER BY m.match_date DESC, e.evaluated_at DESC
        LIMIT ?
        """,
        (as_of_date, club_id, club_id, limit),
    ).fetchall()
    if not rows:
        return ClubPredictionFeedback(
            club_id=club_id,
            evaluated_matches=0,
            outcome_hits=0,
            exact_score_hits=0,
            avg_rps=None,
            mean_goal_error=None,
            recent_misses=(),
        )

    hits = 0
    exact_hits = 0
    rps_vals: list[float] = []
    goal_errors: list[float] = []
    misses: list[ClubPredictionMiss] = []

    for r in rows:
        env = json.loads(str(r["payload_json"]))
        ps = (env.get("output") or {}).get("predicted_score") or {}
        ph, pa = int(ps.get("home", 0)), int(ps.get("away", 0))
        ah, aa = int(r["home_goals"]), int(r["away_goals"])
        is_home = str(r["home_club_id"]) == club_id
        club_pred_g = ph if is_home else pa
        club_act_g = ah if is_home else aa
        goal_errors.append(float(club_pred_g - club_act_g))

        o_hit = bool(int(r["outcome_hit"]))
        e_hit = bool(int(r["exact_score_hit"]))
        if o_hit:
            hits += 1
        if e_hit:
            exact_hits += 1
        rps_v = round(float(r["rps"]), 4)
        rps_vals.append(rps_v)

        if not o_hit and len(misses) < 3:
            opp = (
                str(r["away_name"] or r["away_club_id"])
                if is_home
                else str(r["home_name"] or r["home_club_id"])
            )
            misses.append(
                ClubPredictionMiss(
                    match_date=str(r["match_date"]),
                    opponent_name=opp,
                    venue_side="home" if is_home else "away",
                    predicted_score=f"{ph}-{pa}",
                    actual_score=f"{ah}-{aa}",
                    rps=rps_v,
                )
            )

    n = len(rows)
    return ClubPredictionFeedback(
        club_id=club_id,
        evaluated_matches=n,
        outcome_hits=hits,
        exact_score_hits=exact_hits,
        avg_rps=round(sum(rps_vals) / n, 4),
        mean_goal_error=round(sum(goal_errors) / n, 2),
        recent_misses=tuple(misses),
    )


def _build_prediction_feedback(
    store: TouchlineStore,
    *,
    home_club_id: str,
    away_club_id: str,
    as_of_date: str,
) -> PredictionFeedbackSummary | None:
    """Summarize leak-free past prediction misses & bias strictly on ``match_date < as_of_date``."""
    agg = store.conn.execute(
        """
        SELECT COUNT(*) AS n, AVG(e.outcome_hit) AS hit_rate, AVG(e.rps) AS avg_rps
        FROM evaluations e
        JOIN matches m ON m.match_id = e.match_id
        WHERE m.status = 'FINISHED'
          AND m.match_date < ?
        """,
        (as_of_date,),
    ).fetchone()
    if agg is None or int(agg["n"]) == 0:
        return None
    home_fb = _build_club_prediction_feedback(store, club_id=home_club_id, as_of_date=as_of_date)
    away_fb = _build_club_prediction_feedback(store, club_id=away_club_id, as_of_date=as_of_date)
    return PredictionFeedbackSummary(
        global_evaluated_count=int(agg["n"]),
        global_outcome_hit_rate=round(float(agg["hit_rate"]), 4),
        global_avg_rps=round(float(agg["avg_rps"]), 4),
        home_club_feedback=home_fb,
        away_club_feedback=away_fb,
    )


def build_match_feature_pack(
    store: TouchlineStore,
    *,
    match_id: str,
    baseline_model: TouchlineDixonColesModel | None = None,
    baseline_prediction: MatchPrediction | None = None,
    all_appearances: Sequence[AppearanceRecord],
    form_ratings: Mapping[str, PlayerFormRating],
    goal_timings: Sequence[GoalEventTiming],
    as_of_date: str | None = None,
    now_utc: datetime | None = None,
) -> MatchFeaturePack:
    """Assemble the complete, leak-free ``MatchFeaturePack`` for a single match."""
    m_row = store.conn.execute(
        """
        SELECT match_id, competition_id, season_id, matchweek, kickoff_utc,
               match_date, venue, home_club_id, away_club_id,
               home_formation, away_formation, lineup_status
        FROM matches
        WHERE match_id = ?
        """,
        (match_id,),
    ).fetchone()
    if m_row is None:
        raise ValueError(f"Match not found in store: {match_id}")

    comp_id = str(m_row["competition_id"])
    comp = COMPETITIONS_BY_ID[comp_id]
    season_id = str(m_row["season_id"])
    match_date = str(m_row["match_date"])
    eff_as_of = as_of_date or match_date
    home_id = str(m_row["home_club_id"])
    away_id = str(m_row["away_club_id"])

    standings = _compute_standings_as_of(
        store, competition_id=comp_id, season_id=season_id, as_of_date=eff_as_of
    )
    home_sum = _build_team_summary(
        store,
        club_id=home_id,
        competition_id=comp_id,
        season_id=season_id,
        is_home_fixture=True,
        match_date=match_date,
        as_of_date=eff_as_of,
        standings=standings,
        goal_timings=goal_timings,
    )
    away_sum = _build_team_summary(
        store,
        club_id=away_id,
        competition_id=comp_id,
        season_id=season_id,
        is_home_fixture=False,
        match_date=match_date,
        as_of_date=eff_as_of,
        standings=standings,
        goal_timings=goal_timings,
    )
    h2h = _build_h2h_summary(
        store, home_club_id=home_id, away_club_id=away_id, as_of_date=eff_as_of
    )
    pred_feedback = _build_prediction_feedback(
        store, home_club_id=home_id, away_club_id=away_id, as_of_date=eff_as_of
    )

    if baseline_prediction is not None:
        pred = baseline_prediction
    elif baseline_model is not None:
        pred = baseline_model.predict(
            home_id, away_id, home_elo=home_sum.elo_rating, away_elo=away_sum.elo_rating
        )
    else:
        raise ValueError("Either baseline_model or baseline_prediction must be provided")

    # Resolve confirmed vs probable lineups
    home_apps = [a for a in all_appearances if a.club_id == home_id]
    away_apps = [a for a in all_appearances if a.club_id == away_id]
    home_hist, home_abs = load_club_history_and_absences_from_store(
        store, club_id=home_id, as_of_date=eff_as_of
    )
    away_hist, away_abs = load_club_history_and_absences_from_store(
        store, club_id=away_id, as_of_date=eff_as_of
    )

    home_lineup: ProbableLineup | None = None
    away_lineup: ProbableLineup | None = None
    if str(m_row["lineup_status"]) == "confirmed":
        h_conf = [a for a in home_apps if a.match_id == match_id and a.started]
        a_conf = [a for a in away_apps if a.match_id == match_id and a.started]
        home_lineup = build_confirmed_lineup(
            club_id=home_id,
            formation=str(m_row["home_formation"]) if m_row["home_formation"] else None,
            confirmed_starters=h_conf,
            form_ratings=form_ratings,
        )
        away_lineup = build_confirmed_lineup(
            club_id=away_id,
            formation=str(m_row["away_formation"]) if m_row["away_formation"] else None,
            confirmed_starters=a_conf,
            form_ratings=form_ratings,
        )

    if home_lineup is None:
        home_lineup = build_probable_xi(
            club_id=home_id,
            match_history=home_hist,
            club_appearances=home_apps,
            absences=home_abs,
            form_ratings=form_ratings,
            as_of_date=eff_as_of,
            current_season=season_id,
        )
    if away_lineup is None:
        away_lineup = build_probable_xi(
            club_id=away_id,
            match_history=away_hist,
            club_appearances=away_apps,
            absences=away_abs,
            form_ratings=form_ratings,
            as_of_date=eff_as_of,
            current_season=season_id,
        )

    lineup_status: LineupStatus | None
    if home_lineup is None and away_lineup is None:
        lineup_status = None
    elif (
        home_lineup is not None
        and away_lineup is not None
        and home_lineup.lineup_status == "confirmed"
        and away_lineup.lineup_status == "confirmed"
    ):
        lineup_status = "confirmed"
    else:
        lineup_status = "probable"

    scenario = allocate_match_scenario(
        match_id=match_id,
        home_club_id=home_id,
        away_club_id=away_id,
        competition_id=comp_id,
        predicted_score=pred.predicted_score,
        home_expected_goals=pred.home_xg,
        away_expected_goals=pred.away_xg,
        home_lineup=home_lineup,
        away_lineup=away_lineup,
        home_appearances=home_apps,
        away_appearances=away_apps,
        home_absences=home_abs,
        away_absences=away_abs,
        form_ratings=form_ratings,
        goal_timings=goal_timings,
        as_of_date=eff_as_of,
    )

    # Confidence = max outcome probability + deterministic backtest-calibrated tier
    confidence = round(
        max(
            pred.probabilities.home_win,
            pred.probabilities.draw,
            pred.probabilities.away_win,
        ),
        4,
    )
    top_scorelines_payload = [
        {"score": {"home": s[0], "away": s[1]}, "probability": round(p, 6)}
        for s, p in pred.top_scorelines
    ]
    scoreline_entropy = round(
        compute_scoreline_entropy(pred.score_grid, top_scorelines=pred.top_scorelines), 4
    )
    confidence_tier = classify_confidence_tier(
        pred.probabilities, scoreline_entropy=scoreline_entropy
    )
    predicted_score_probability = resolve_predicted_score_probability(
        pred.predicted_score,
        top_scorelines_payload,
        score_grid=pred.score_grid,
    )
    baseline_dict: dict[str, Any] = {
        "model_name": pred.model_name,
        "predicted_score": {
            "home": pred.predicted_score[0],
            "away": pred.predicted_score[1],
        },
        "predicted_score_probability": predicted_score_probability,
        "probabilities": {
            "home_win": round(pred.probabilities.home_win, 6),
            "draw": round(pred.probabilities.draw, 6),
            "away_win": round(pred.probabilities.away_win, 6),
        },
        "top_scorelines": top_scorelines_payload,
        "expected_goals": {
            "home": round(pred.home_xg, 3),
            "away": round(pred.away_xg, 3),
        },
        "confidence": confidence,
        "confidence_tier": confidence_tier,
        "scoreline_entropy": scoreline_entropy,
        "xg_source_used": pred.xg_source_used,
        "dc_weight_used": round(pred.dc_weight_used, 4),
        "xg_weight_used": round(pred.xg_weight_used, 4),
    }

    # Explicit v1 Option-2 data gaps (matches contracts/match.schema.json enum)
    gaps: list[str] = ["shot_xg", "player_xg", "player_xa", "injuries", "suspensions"]
    if home_sum.recent_xg_for_avg is None or away_sum.recent_xg_for_avg is None:
        gaps.append("team_xg")
    if home_lineup is None or away_lineup is None:
        gaps.append("lineups")
    if home_sum.played == 0 or away_sum.played == 0:
        gaps.append("historical_form")
    if home_sum.league_position is None or away_sum.league_position is None:
        gaps.append("standings")
    if scenario.unavailable_sides or not any(g.match_date < eff_as_of for g in goal_timings):
        gaps.append("events")

    # Assemble deterministic inputs_hash over stable pre-match facts (excluding volatile fields)
    refresh_window = compute_refresh_window(str(m_row["kickoff_utc"]), now_utc=now_utc)
    temp_pack = MatchFeaturePack(
        match_id=match_id,
        competition_id=comp_id,
        competition_code=comp.code,
        competition_name=comp.name,
        season_id=season_id,
        matchweek=int(m_row["matchweek"]) if m_row["matchweek"] is not None else None,
        kickoff_utc=str(m_row["kickoff_utc"]),
        match_date=match_date,
        venue=str(m_row["venue"]) if m_row["venue"] else None,
        as_of_date=eff_as_of,
        home=home_sum,
        away=away_sum,
        head_to_head=h2h,
        baseline=baseline_dict,
        lineup_status=lineup_status,
        home_lineup=home_lineup,
        away_lineup=away_lineup,
        scenario=scenario,
        data_gaps=tuple(gaps),
        inputs_hash="",
        prediction_feedback=pred_feedback,
        refresh_window=refresh_window,
    )
    digest = compute_inputs_hash(temp_pack.to_cache_key_dict())

    return MatchFeaturePack(
        match_id=temp_pack.match_id,
        competition_id=temp_pack.competition_id,
        competition_code=temp_pack.competition_code,
        competition_name=temp_pack.competition_name,
        season_id=temp_pack.season_id,
        matchweek=temp_pack.matchweek,
        kickoff_utc=temp_pack.kickoff_utc,
        match_date=temp_pack.match_date,
        venue=temp_pack.venue,
        as_of_date=temp_pack.as_of_date,
        home=temp_pack.home,
        away=temp_pack.away,
        head_to_head=temp_pack.head_to_head,
        baseline=temp_pack.baseline,
        lineup_status=temp_pack.lineup_status,
        home_lineup=temp_pack.home_lineup,
        away_lineup=temp_pack.away_lineup,
        scenario=temp_pack.scenario,
        data_gaps=temp_pack.data_gaps,
        inputs_hash=digest,
        prediction_feedback=pred_feedback,
        refresh_window=refresh_window,
    )
