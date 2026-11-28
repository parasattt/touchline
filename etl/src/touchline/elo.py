"""Chronological internal Club Elo engine (Tier 1 + Tier 2 divisions, leak-free).

Includes top-5 domestic leagues (E0, SP1, D1, I1, F1) and their second divisions
(E1, SP2, D2, I2, F2) so promoted clubs enter the top flight with earned ratings.
K-factor, home advantage, and inter-season reversion are parameterized for Phase 2 tuning.
"""

from __future__ import annotations

from dataclasses import dataclass

from touchline.config import COMPETITIONS_BY_ID
from touchline.db.store import TouchlineStore


@dataclass(frozen=True)
class EloConfig:
    """Tunable Elo hyperparameters (baseline defaults tuned further in Phase 2 backtest)."""

    k_factor: float = 20.0
    home_advantage: float = 65.0
    tier1_init: float = 1550.0
    tier2_init: float = 1350.0
    season_reversion: float = 0.20
    scale_divisor: float = 400.0
    use_goal_diff_multiplier: bool = True
    version: str = "internal_v1"


@dataclass(frozen=True)
class EloMatchInput:
    match_id: str
    competition_id: str
    tier: int
    season_id: str
    match_date: str
    home_club_id: str
    away_club_id: str
    home_goals: int
    away_goals: int


def goal_diff_multiplier(goal_diff: int) -> float:
    """ClubElo / World Football Elo margin-of-victory multiplier."""
    gd = abs(goal_diff)
    if gd <= 1:
        return 1.0
    if gd == 2:
        return 1.5
    return (11.0 + gd) / 8.0


def expected_home_score(home_elo: float, away_elo: float, config: EloConfig) -> float:
    diff = (home_elo + config.home_advantage) - away_elo
    return float(1.0 / (1.0 + 10.0 ** (-diff / config.scale_divisor)))


def compute_chronological_elo(
    matches: list[EloMatchInput],
    *,
    config: EloConfig = EloConfig(),
    as_of_date: str | None = None,
) -> tuple[dict[str, float], list[tuple[str, str, float, str | None, int, str]]]:
    """Run strictly chronological, leak-free Elo updates across all provided matches.

    Returns:
        - latest_ratings: mapping of club_id -> latest post-match Elo
        - daily_rows: tuples (club_id, rating_date, pre_match_elo, competition_id,
          matches_played_before, elo_version) suitable for `club_elo_daily`.
    """
    ordered = sorted(matches, key=lambda m: (m.match_date, m.match_id))

    ratings: dict[str, float] = {}
    last_season: dict[str, str] = {}
    last_comp: dict[str, str] = {}
    played_count: dict[str, int] = {}
    # Deduplicate (club_id, rating_date) keeping the pre-match rating entering that date
    daily_snapshots: dict[tuple[str, str], tuple[float, str | None, int]] = {}

    def _ensure_club(club_id: str, tier: int, season_id: str, comp_id: str) -> float:
        anchor = config.tier1_init if tier == 1 else config.tier2_init
        if club_id not in ratings:
            ratings[club_id] = anchor
            last_season[club_id] = season_id
            last_comp[club_id] = comp_id
            played_count[club_id] = 0
            return ratings[club_id]
        if last_season[club_id] != season_id:
            # Inter-season mean reversion toward the club's new division anchor
            ratings[club_id] = (1.0 - config.season_reversion) * ratings[
                club_id
            ] + config.season_reversion * anchor
            last_season[club_id] = season_id
        last_comp[club_id] = comp_id
        return ratings[club_id]

    for m in ordered:
        h_elo = _ensure_club(m.home_club_id, m.tier, m.season_id, m.competition_id)
        a_elo = _ensure_club(m.away_club_id, m.tier, m.season_id, m.competition_id)

        # Record LEAK-FREE pre-match Elo for match_date
        daily_snapshots.setdefault(
            (m.home_club_id, m.match_date),
            (round(h_elo, 2), m.competition_id, played_count[m.home_club_id]),
        )
        daily_snapshots.setdefault(
            (m.away_club_id, m.match_date),
            (round(a_elo, 2), m.competition_id, played_count[m.away_club_id]),
        )

        # Actual score (1 win, 0.5 draw, 0 loss)
        if m.home_goals > m.away_goals:
            actual_h = 1.0
        elif m.home_goals == m.away_goals:
            actual_h = 0.5
        else:
            actual_h = 0.0

        exp_h = expected_home_score(h_elo, a_elo, config)
        mult = (
            goal_diff_multiplier(m.home_goals - m.away_goals)
            if config.use_goal_diff_multiplier
            else 1.0
        )
        delta = config.k_factor * mult * (actual_h - exp_h)

        ratings[m.home_club_id] = h_elo + delta
        ratings[m.away_club_id] = a_elo - delta
        played_count[m.home_club_id] += 1
        played_count[m.away_club_id] += 1

    # Snapshot latest post-match ratings as of `as_of_date` for upcoming fixtures
    if as_of_date:
        for club_id, elo_val in ratings.items():
            daily_snapshots[(club_id, as_of_date)] = (
                round(elo_val, 2),
                last_comp.get(club_id),
                played_count.get(club_id, 0),
            )

    rows = [
        (club_id, r_date, elo_val, comp_id, played_n, config.version)
        for (club_id, r_date), (elo_val, comp_id, played_n) in sorted(daily_snapshots.items())
    ]
    return ratings, rows


def rebuild_elo_in_store(
    store: TouchlineStore,
    *,
    config: EloConfig = EloConfig(),
    as_of_date: str = "2026-11-28",
) -> int:
    """Compute chronological Tier 1 + Tier 2 Elo from SQLite matches and persist daily ratings."""
    db_rows = store.conn.execute(
        """
        SELECT match_id, competition_id, season_id, match_date,
               home_club_id, away_club_id, home_goals, away_goals
        FROM matches
        WHERE status = 'FINISHED'
          AND home_goals IS NOT NULL
          AND away_goals IS NOT NULL
        ORDER BY match_date ASC, kickoff_utc ASC, match_id ASC
        """
    ).fetchall()

    inputs: list[EloMatchInput] = []
    for r in db_rows:
        comp = COMPETITIONS_BY_ID.get(str(r["competition_id"]))
        tier = comp.tier if comp else 1
        inputs.append(
            EloMatchInput(
                match_id=str(r["match_id"]),
                competition_id=str(r["competition_id"]),
                tier=tier,
                season_id=str(r["season_id"]),
                match_date=str(r["match_date"]),
                home_club_id=str(r["home_club_id"]),
                away_club_id=str(r["away_club_id"]),
                home_goals=int(r["home_goals"]),
                away_goals=int(r["away_goals"]),
            )
        )

    _, daily_rows = compute_chronological_elo(inputs, config=config, as_of_date=as_of_date)
    with store.transaction():
        store.conn.execute("DELETE FROM club_elo_daily WHERE elo_version = ?", (config.version,))
        store.upsert_elo_batch(daily_rows)
    return len(daily_rows)
