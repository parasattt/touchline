"""Typed SQLite warehouse store with idempotent upserts and integrity invariants."""

from __future__ import annotations

import sqlite3
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from touchline.config import ALL_COMPETITIONS, CURRENT_SEASON, ELO_WARMUP_SEASONS


def normalize_coach_name(name: str) -> str:
    """Normalize a manager name for accent- and case-insensitive matching."""
    decomposed = unicodedata.normalize("NFKD", name)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(ascii_only.lower().split())


SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


class TouchlineStore:
    """Normalized SQLite warehouse with WAL mode, foreign keys, and idempotent upserts."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode = WAL;")
        self._conn.execute("PRAGMA synchronous = NORMAL;")
        self._conn.execute("PRAGMA foreign_keys = ON;")

    @property
    def conn(self) -> sqlite3.Connection:
        return self._conn

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> TouchlineStore:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        try:
            yield self._conn
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    def init_schema(self) -> None:
        sql = SCHEMA_PATH.read_text(encoding="utf-8")
        self._conn.executescript(sql)
        self.seed_competitions_and_seasons()

    def seed_competitions_and_seasons(self) -> None:
        with self.transaction():
            for comp in ALL_COMPETITIONS:
                self._conn.execute(
                    """
                    INSERT INTO competitions (
                        competition_id, code, name, country, country_code,
                        competition_type, tier, is_public_v1
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(competition_id) DO UPDATE SET
                        name = excluded.name,
                        country = excluded.country,
                        country_code = excluded.country_code,
                        competition_type = excluded.competition_type,
                        tier = excluded.tier,
                        is_public_v1 = excluded.is_public_v1
                    """,
                    (
                        comp.competition_id,
                        comp.code,
                        comp.name,
                        comp.country,
                        comp.country_code,
                        comp.competition_type,
                        comp.tier,
                        1 if comp.tier == 1 else 0,
                    ),
                )
            for season_id in ELO_WARMUP_SEASONS:
                start_yr = int(season_id.split("-")[0])
                end_yr = start_yr + 1
                self._conn.execute(
                    """
                    INSERT INTO seasons (season_id, start_year, end_year, is_current)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(season_id) DO UPDATE SET
                        is_current = excluded.is_current
                    """,
                    (season_id, start_yr, end_yr, 1 if season_id == CURRENT_SEASON else 0),
                )

    def upsert_club(
        self,
        *,
        club_id: str,
        canonical_name: str,
        short_name: str,
        tla: str,
        country_code: str,
        primary_competition_id: str | None = None,
        primary_color: str | None = None,
        venue_name: str | None = None,
        crest_url: str | None = None,
        is_active_v1: bool = False,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO clubs (
                club_id, canonical_name, short_name, tla, country_code,
                primary_competition_id, primary_color, venue_name, crest_url, is_active_v1
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(club_id) DO UPDATE SET
                canonical_name = excluded.canonical_name,
                short_name = excluded.short_name,
                tla = excluded.tla,
                primary_competition_id = COALESCE(excluded.primary_competition_id, clubs.primary_competition_id),
                primary_color = COALESCE(excluded.primary_color, clubs.primary_color),
                venue_name = COALESCE(excluded.venue_name, clubs.venue_name),
                crest_url = COALESCE(excluded.crest_url, clubs.crest_url),
                is_active_v1 = MAX(clubs.is_active_v1, excluded.is_active_v1)
            """,
            (
                club_id,
                canonical_name,
                short_name,
                tla,
                country_code,
                primary_competition_id,
                primary_color,
                venue_name,
                crest_url,
                1 if is_active_v1 else 0,
            ),
        )

    def upsert_club_alias(
        self,
        *,
        club_id: str,
        alias: str,
        normalized_alias: str,
        alias_type: str = "search",
    ) -> None:
        self._conn.execute(
            """
            INSERT OR IGNORE INTO club_aliases (club_id, alias, normalized_alias, alias_type)
            VALUES (?, ?, ?, ?)
            """,
            (club_id, alias, normalized_alias, alias_type),
        )

    def upsert_club_source_map(
        self,
        *,
        source: str,
        source_club_key: str,
        club_id: str,
        source_name: str,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO club_source_map (source, source_club_key, club_id, source_name)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(source, source_club_key) DO UPDATE SET
                club_id = excluded.club_id,
                source_name = excluded.source_name
            """,
            (source, source_club_key, club_id, source_name),
        )

    def upsert_match(
        self,
        *,
        match_id: str,
        competition_id: str,
        competition_type: str,
        season_id: str,
        matchweek: int | None,
        kickoff_utc: str,
        match_date: str,
        status: str,
        home_club_id: str,
        away_club_id: str,
        home_goals: int | None = None,
        away_goals: int | None = None,
        ht_home_goals: int | None = None,
        ht_away_goals: int | None = None,
        venue: str | None = None,
        referee: str | None = None,
        home_formation: str | None = None,
        away_formation: str | None = None,
        lineup_status: str = "unavailable",
    ) -> None:
        now = datetime.now(UTC).isoformat()
        self._conn.execute(
            """
            INSERT INTO matches (
                match_id, competition_id, competition_type, season_id, matchweek,
                kickoff_utc, match_date, status, home_club_id, away_club_id,
                home_goals, away_goals, ht_home_goals, ht_away_goals,
                venue, referee, home_formation, away_formation, lineup_status, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(match_id) DO UPDATE SET
                matchweek = COALESCE(excluded.matchweek, matches.matchweek),
                kickoff_utc = CASE
                    WHEN excluded.kickoff_utc NOT LIKE '%T00:00:00Z' THEN excluded.kickoff_utc
                    ELSE matches.kickoff_utc
                END,
                match_date = excluded.match_date,
                status = CASE
                    WHEN matches.status = 'FINISHED' AND excluded.status != 'FINISHED' THEN matches.status
                    ELSE excluded.status
                END,
                home_goals = COALESCE(excluded.home_goals, matches.home_goals),
                away_goals = COALESCE(excluded.away_goals, matches.away_goals),
                ht_home_goals = COALESCE(excluded.ht_home_goals, matches.ht_home_goals),
                ht_away_goals = COALESCE(excluded.ht_away_goals, matches.ht_away_goals),
                venue = COALESCE(excluded.venue, matches.venue),
                referee = COALESCE(excluded.referee, matches.referee),
                home_formation = COALESCE(excluded.home_formation, matches.home_formation),
                away_formation = COALESCE(excluded.away_formation, matches.away_formation),
                lineup_status = CASE
                    WHEN excluded.lineup_status = 'confirmed' THEN 'confirmed'
                    WHEN matches.lineup_status = 'confirmed' THEN 'confirmed'
                    WHEN excluded.lineup_status = 'probable' THEN 'probable'
                    ELSE matches.lineup_status
                END,
                updated_at = excluded.updated_at
            """,
            (
                match_id,
                competition_id,
                competition_type,
                season_id,
                matchweek,
                kickoff_utc,
                match_date,
                status,
                home_club_id,
                away_club_id,
                home_goals,
                away_goals,
                ht_home_goals,
                ht_away_goals,
                venue,
                referee,
                home_formation,
                away_formation,
                lineup_status,
                now,
            ),
        )

    def upsert_match_source_map(self, *, source: str, source_match_id: str, match_id: str) -> None:
        self._conn.execute(
            """
            INSERT INTO match_source_map (source, source_match_id, match_id)
            VALUES (?, ?, ?)
            ON CONFLICT(source, source_match_id) DO UPDATE SET
                match_id = excluded.match_id
            """,
            (source, source_match_id, match_id),
        )

    def upsert_match_team_stats(
        self,
        *,
        match_id: str,
        club_id: str,
        is_home: bool,
        stats_source: str,
        xg: float | None = None,
        xg_source: str | None = None,
        shots: int | None = None,
        shots_on_target: int | None = None,
        possession_pct: float | None = None,
        passes_total: int | None = None,
        passes_accurate: int | None = None,
        ppda: float | None = None,
        corners: int | None = None,
        fouls: int | None = None,
        yellow_cards: int | None = None,
        red_cards: int | None = None,
        tackles: int | None = None,
        interceptions: int | None = None,
        clearances: int | None = None,
        saves: int | None = None,
    ) -> None:
        if xg is not None and not xg_source:
            raise ValueError("xg_source must be specified whenever xg is non-null")
        # Enforce non-mixing invariant: never overwrite existing xG from a different provider.
        existing = self._conn.execute(
            "SELECT xg_source FROM match_team_stats WHERE match_id = ? AND club_id = ?",
            (match_id, club_id),
        ).fetchone()
        if (
            existing is not None
            and existing["xg_source"] is not None
            and xg_source is not None
            and existing["xg_source"] != xg_source
        ):
            raise ValueError(
                f"Refusing to mix xG providers on match={match_id}, club={club_id}: "
                f"existing={existing['xg_source']} vs incoming={xg_source}"
            )

        self._conn.execute(
            """
            INSERT INTO match_team_stats (
                match_id, club_id, is_home, xg, xg_source, shots, shots_on_target,
                possession_pct, passes_total, passes_accurate, ppda, corners, fouls,
                yellow_cards, red_cards, tackles, interceptions, clearances, saves, stats_source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(match_id, club_id) DO UPDATE SET
                xg = COALESCE(excluded.xg, match_team_stats.xg),
                xg_source = COALESCE(excluded.xg_source, match_team_stats.xg_source),
                shots = COALESCE(excluded.shots, match_team_stats.shots),
                shots_on_target = COALESCE(excluded.shots_on_target, match_team_stats.shots_on_target),
                possession_pct = COALESCE(excluded.possession_pct, match_team_stats.possession_pct),
                passes_total = COALESCE(excluded.passes_total, match_team_stats.passes_total),
                passes_accurate = COALESCE(excluded.passes_accurate, match_team_stats.passes_accurate),
                ppda = COALESCE(excluded.ppda, match_team_stats.ppda),
                corners = COALESCE(excluded.corners, match_team_stats.corners),
                fouls = COALESCE(excluded.fouls, match_team_stats.fouls),
                yellow_cards = COALESCE(excluded.yellow_cards, match_team_stats.yellow_cards),
                red_cards = COALESCE(excluded.red_cards, match_team_stats.red_cards),
                tackles = COALESCE(excluded.tackles, match_team_stats.tackles),
                interceptions = COALESCE(excluded.interceptions, match_team_stats.interceptions),
                clearances = COALESCE(excluded.clearances, match_team_stats.clearances),
                saves = COALESCE(excluded.saves, match_team_stats.saves)
            """,
            (
                match_id,
                club_id,
                1 if is_home else 0,
                xg,
                xg_source,
                shots,
                shots_on_target,
                possession_pct,
                passes_total,
                passes_accurate,
                ppda,
                corners,
                fouls,
                yellow_cards,
                red_cards,
                tackles,
                interceptions,
                clearances,
                saves,
                stats_source,
            ),
        )

    def upsert_offline_odds(
        self,
        *,
        match_id: str,
        avg_home_odds: float | None,
        avg_draw_odds: float | None,
        avg_away_odds: float | None,
        avg_close_home_odds: float | None,
        avg_close_draw_odds: float | None,
        avg_close_away_odds: float | None,
        avg_over25_odds: float | None,
        avg_under25_odds: float | None,
        source: str,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO match_odds_offline (
                match_id, avg_home_odds, avg_draw_odds, avg_away_odds,
                avg_close_home_odds, avg_close_draw_odds, avg_close_away_odds,
                avg_over25_odds, avg_under25_odds, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(match_id) DO UPDATE SET
                avg_home_odds = COALESCE(excluded.avg_home_odds, match_odds_offline.avg_home_odds),
                avg_draw_odds = COALESCE(excluded.avg_draw_odds, match_odds_offline.avg_draw_odds),
                avg_away_odds = COALESCE(excluded.avg_away_odds, match_odds_offline.avg_away_odds),
                avg_close_home_odds = COALESCE(excluded.avg_close_home_odds, match_odds_offline.avg_close_home_odds),
                avg_close_draw_odds = COALESCE(excluded.avg_close_draw_odds, match_odds_offline.avg_close_draw_odds),
                avg_close_away_odds = COALESCE(excluded.avg_close_away_odds, match_odds_offline.avg_close_away_odds),
                avg_over25_odds = COALESCE(excluded.avg_over25_odds, match_odds_offline.avg_over25_odds),
                avg_under25_odds = COALESCE(excluded.avg_under25_odds, match_odds_offline.avg_under25_odds)
            """,
            (
                match_id,
                avg_home_odds,
                avg_draw_odds,
                avg_away_odds,
                avg_close_home_odds,
                avg_close_draw_odds,
                avg_close_away_odds,
                avg_over25_odds,
                avg_under25_odds,
                source,
            ),
        )

    def upsert_player(
        self,
        *,
        player_id: str,
        canonical_name: str,
        normalized_name: str,
        current_club_id: str | None = None,
        primary_position: str | None = None,
        jersey_number: int | None = None,
        nationality: str | None = None,
        birth_date: str | None = None,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO players (
                player_id, canonical_name, normalized_name, current_club_id,
                primary_position, jersey_number, nationality, birth_date
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(player_id) DO UPDATE SET
                canonical_name = excluded.canonical_name,
                normalized_name = excluded.normalized_name,
                current_club_id = COALESCE(excluded.current_club_id, players.current_club_id),
                primary_position = COALESCE(excluded.primary_position, players.primary_position),
                jersey_number = COALESCE(excluded.jersey_number, players.jersey_number),
                nationality = COALESCE(excluded.nationality, players.nationality),
                birth_date = COALESCE(excluded.birth_date, players.birth_date)
            """,
            (
                player_id,
                canonical_name,
                normalized_name,
                current_club_id,
                primary_position,
                jersey_number,
                nationality,
                birth_date,
            ),
        )

    def upsert_player_source_map(
        self, *, source: str, source_player_id: str, player_id: str, source_name: str
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO player_source_map (source, source_player_id, player_id, source_name)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(source, source_player_id) DO UPDATE SET
                player_id = excluded.player_id,
                source_name = excluded.source_name
            """,
            (source, source_player_id, player_id, source_name),
        )

    def upsert_appearance(
        self,
        *,
        match_id: str,
        player_id: str,
        club_id: str,
        position: str | None,
        formation_place: int | None,
        started: bool,
        in_squad: bool,
        minute_in: int | None,
        minute_out: int | None,
        minutes_played: int,
        goals: int,
        assists: int,
        shots: int,
        shots_on_target: int,
        yellow_cards: int,
        red_cards: int,
        fouls_committed: int,
        fouls_suffered: int,
        saves: int,
        goals_conceded: int,
        source: str,
        xg: float | None = None,
        xa: float | None = None,
        key_passes: int | None = None,
        xg_chain: float | None = None,
        xg_buildup: float | None = None,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO appearances (
                match_id, player_id, club_id, position, formation_place,
                started, in_squad, minute_in, minute_out, minutes_played,
                goals, assists, shots, shots_on_target, xg, xa, key_passes,
                xg_chain, xg_buildup, yellow_cards, red_cards, fouls_committed,
                fouls_suffered, saves, goals_conceded, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(match_id, player_id) DO UPDATE SET
                position = COALESCE(excluded.position, appearances.position),
                formation_place = COALESCE(excluded.formation_place, appearances.formation_place),
                started = excluded.started,
                in_squad = excluded.in_squad,
                minute_in = excluded.minute_in,
                minute_out = excluded.minute_out,
                minutes_played = excluded.minutes_played,
                goals = excluded.goals,
                assists = excluded.assists,
                shots = excluded.shots,
                shots_on_target = excluded.shots_on_target,
                xg = COALESCE(excluded.xg, appearances.xg),
                xa = COALESCE(excluded.xa, appearances.xa),
                key_passes = COALESCE(excluded.key_passes, appearances.key_passes),
                yellow_cards = excluded.yellow_cards,
                red_cards = excluded.red_cards,
                fouls_committed = excluded.fouls_committed,
                fouls_suffered = excluded.fouls_suffered,
                saves = excluded.saves,
                goals_conceded = excluded.goals_conceded,
                source = excluded.source
            """,
            (
                match_id,
                player_id,
                club_id,
                position,
                formation_place,
                1 if started else 0,
                1 if in_squad else 0,
                minute_in,
                minute_out,
                minutes_played,
                goals,
                assists,
                shots,
                shots_on_target,
                xg,
                xa,
                key_passes,
                xg_chain,
                xg_buildup,
                yellow_cards,
                red_cards,
                fouls_committed,
                fouls_suffered,
                saves,
                goals_conceded,
                source,
            ),
        )

    def upsert_match_event(
        self,
        *,
        event_id: str,
        match_id: str,
        club_id: str | None,
        minute: int,
        minute_added: int,
        event_type: str,
        player_id: str | None,
        player_name: str | None,
        related_player_id: str | None,
        related_player_name: str | None,
        detail: str | None,
        source: str,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO match_events (
                event_id, match_id, club_id, minute, minute_added, event_type,
                player_id, player_name, related_player_id, related_player_name, detail, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(event_id) DO UPDATE SET
                minute = excluded.minute,
                minute_added = excluded.minute_added,
                event_type = excluded.event_type,
                player_id = COALESCE(excluded.player_id, match_events.player_id),
                player_name = COALESCE(excluded.player_name, match_events.player_name),
                related_player_id = COALESCE(excluded.related_player_id, match_events.related_player_id),
                related_player_name = COALESCE(excluded.related_player_name, match_events.related_player_name),
                detail = excluded.detail
            """,
            (
                event_id,
                match_id,
                club_id,
                minute,
                minute_added,
                event_type,
                player_id,
                player_name,
                related_player_id,
                related_player_name,
                detail,
                source,
            ),
        )

    def upsert_coach(
        self,
        *,
        coach_id: str,
        club_id: str,
        name: str,
        nationality: str | None,
        start_date: str | None,
        end_date: str | None,
        source: str,
        close_previous_active: bool = False,
        transition_date: str | None = None,
    ) -> None:
        now = datetime.now(UTC).isoformat()
        eff_transition = transition_date or now[:10]
        eff_start = start_date
        norm_incoming = normalize_coach_name(name)

        if end_date is None and close_previous_active:
            active_rows = self._conn.execute(
                """
                SELECT coach_id, name, start_date, source
                FROM coaches
                WHERE club_id = ? AND end_date IS NULL
                """,
                (club_id,),
            ).fetchall()
            had_different_live_coach = False
            for row in active_rows:
                old_id = str(row["coach_id"])
                if old_id == coach_id:
                    continue
                old_norm = normalize_coach_name(str(row["name"]))
                old_src = str(row["source"])
                old_start = str(row["start_date"]) if row["start_date"] is not None else None
                if old_norm == norm_incoming:
                    # Same manager promoted from historical snapshot to live source:
                    # carry forward verified start_date and drop duplicate non-live row.
                    if eff_start is None and old_start is not None:
                        eff_start = old_start
                    if old_src != source:
                        self._conn.execute("DELETE FROM coaches WHERE coach_id = ?", (old_id,))
                else:
                    # Genuine managerial change at this club: close outgoing active row
                    if old_src == source:
                        had_different_live_coach = True
                    self._conn.execute(
                        "UPDATE coaches SET end_date = ?, updated_at = ? WHERE coach_id = ?",
                        (eff_transition, now, old_id),
                    )
            if eff_start is None and had_different_live_coach:
                # Live sync observed a mid-season manager handover; stamp transition date
                eff_start = eff_transition

            # Close stale active rows for the SAME manager at any OTHER club so a moved
            # manager never appears simultaneously active at two clubs.
            other_rows = self._conn.execute(
                """
                SELECT coach_id, name, source
                FROM coaches
                WHERE club_id != ? AND end_date IS NULL
                """,
                (club_id,),
            ).fetchall()
            for o_row in other_rows:
                if normalize_coach_name(str(o_row["name"])) == norm_incoming:
                    self._conn.execute(
                        "UPDATE coaches SET end_date = ?, updated_at = ? WHERE coach_id = ?",
                        (eff_transition, now, str(o_row["coach_id"])),
                    )

        self._conn.execute(
            """
            INSERT INTO coaches (coach_id, club_id, name, nationality, start_date, end_date, source, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(coach_id) DO UPDATE SET
                name = excluded.name,
                nationality = COALESCE(excluded.nationality, coaches.nationality),
                start_date = COALESCE(excluded.start_date, coaches.start_date),
                end_date = excluded.end_date,
                updated_at = excluded.updated_at
            """,
            (coach_id, club_id, name, nationality, eff_start, end_date, source, now),
        )

    def upsert_injury(
        self,
        *,
        injury_id: str,
        club_id: str,
        player_id: str | None,
        player_name: str,
        category: str,
        reason: str,
        status_flag: str,
        expected_return: str | None,
        as_of_date: str,
        source: str,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO injuries (
                injury_id, club_id, player_id, player_name, category,
                reason, status_flag, expected_return, as_of_date, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(injury_id) DO UPDATE SET
                reason = excluded.reason,
                status_flag = excluded.status_flag,
                expected_return = excluded.expected_return,
                as_of_date = excluded.as_of_date
            """,
            (
                injury_id,
                club_id,
                player_id,
                player_name,
                category,
                reason,
                status_flag,
                expected_return,
                as_of_date,
                source,
            ),
        )

    def upsert_elo_batch(
        self,
        rows: list[tuple[str, str, float, str | None, int, str]],
    ) -> None:
        self._conn.executemany(
            """
            INSERT INTO club_elo_daily (
                club_id, rating_date, elo, competition_id, matches_played, elo_version
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(club_id, rating_date, elo_version) DO UPDATE SET
                elo = excluded.elo,
                competition_id = excluded.competition_id,
                matches_played = excluded.matches_played
            """,
            rows,
        )

    def check_and_increment_api_budget(self, source: str, daily_limit: int) -> bool:
        """Atomically verify & increment daily API request budget (UTC date)."""
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        now = datetime.now(UTC).isoformat()
        row = self._conn.execute(
            "SELECT request_count FROM api_budget_usage WHERE source = ? AND usage_date = ?",
            (source, today),
        ).fetchone()
        current = int(row["request_count"]) if row else 0
        if current >= daily_limit:
            return False
        self._conn.execute(
            """
            INSERT INTO api_budget_usage (source, usage_date, request_count, daily_limit, updated_at)
            VALUES (?, ?, 1, ?, ?)
            ON CONFLICT(source, usage_date) DO UPDATE SET
                request_count = api_budget_usage.request_count + 1,
                updated_at = excluded.updated_at
            """,
            (source, today, daily_limit, now),
        )
        self._conn.commit()
        return True

    def record_source_health(self, source: str, status: str, detail: str) -> None:
        now = datetime.now(UTC).isoformat()
        self._conn.execute(
            "INSERT INTO source_health_checks (source, checked_at, status, detail) VALUES (?, ?, ?, ?)",
            (source, now, status, detail),
        )
        self._conn.commit()

    def get_cached_prediction(
        self,
        *,
        match_id: str,
        inputs_hash: str,
        lang: str,
        version: str = "v1",
    ) -> dict[str, Any] | None:
        """Look up a cached localized prediction by ``(match_id, inputs_hash, lang, version)``."""
        row = self._conn.execute(
            """
            SELECT prediction_id, match_id, version, generated_at, model,
                   prompt_version, inputs_hash, lang, payload_json
            FROM predictions
            WHERE match_id = ? AND inputs_hash = ? AND lang = ? AND version = ?
            LIMIT 1
            """,
            (match_id, inputs_hash, lang, version),
        ).fetchone()
        return dict(row) if row is not None else None

    def upsert_prediction(
        self,
        *,
        prediction_id: str,
        match_id: str,
        version: str,
        generated_at: str,
        model: str,
        prompt_version: str,
        inputs_hash: str,
        lang: str,
        payload_json: str,
    ) -> None:
        """Persist a validated localized prediction into the SQLite cache table."""
        self._conn.execute(
            """
            INSERT INTO predictions (
                prediction_id, match_id, version, generated_at, model,
                prompt_version, inputs_hash, lang, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(match_id, inputs_hash, lang, version) DO UPDATE SET
                generated_at = excluded.generated_at,
                model = excluded.model,
                prompt_version = excluded.prompt_version,
                payload_json = excluded.payload_json
            """,
            (
                prediction_id,
                match_id,
                version,
                generated_at,
                model,
                prompt_version,
                inputs_hash,
                lang,
                payload_json,
            ),
        )
        self._conn.commit()

    def get_latest_predictions_for_match(
        self, match_id: str, *, version: str = "v1"
    ) -> dict[str, dict[str, Any]]:
        """Return latest cached prediction row per language (``en``, ``kk``, ``ru``)."""
        rows = self._conn.execute(
            """
            SELECT prediction_id, match_id, version, generated_at, model,
                   prompt_version, inputs_hash, lang, payload_json
            FROM predictions
            WHERE match_id = ? AND version = ?
            ORDER BY generated_at DESC
            """,
            (match_id, version),
        ).fetchall()
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            lang = str(r["lang"])
            if lang not in out:
                out[lang] = dict(r)
        return out

    def upsert_evaluation(
        self,
        *,
        evaluation_id: str,
        prediction_id: str,
        match_id: str,
        outcome_hit: bool,
        exact_score_hit: bool,
        brier_score: float,
        rps: float,
        log_loss: float,
        evaluated_at: str,
    ) -> None:
        """Persist a post-match evaluation record idempotently."""
        self._conn.execute(
            """
            INSERT INTO evaluations (
                evaluation_id, prediction_id, match_id, outcome_hit,
                exact_score_hit, brier_score, rps, log_loss, evaluated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(prediction_id) DO UPDATE SET
                outcome_hit = excluded.outcome_hit,
                exact_score_hit = excluded.exact_score_hit,
                brier_score = excluded.brier_score,
                rps = excluded.rps,
                log_loss = excluded.log_loss,
                evaluated_at = excluded.evaluated_at
            """,
            (
                evaluation_id,
                prediction_id,
                match_id,
                1 if outcome_hit else 0,
                1 if exact_score_hit else 0,
                float(brier_score),
                float(rps),
                float(log_loss),
                evaluated_at,
            ),
        )
        self._conn.commit()

    def get_table_counts(self) -> dict[str, int]:
        tables = [
            "competitions",
            "seasons",
            "clubs",
            "club_aliases",
            "club_source_map",
            "players",
            "matches",
            "match_team_stats",
            "match_events",
            "appearances",
            "shots",
            "club_elo_daily",
            "coaches",
            "injuries",
            "match_odds_offline",
            "predictions",
            "evaluations",
        ]
        counts: dict[str, int] = {}
        for t in tables:
            row = self._conn.execute(f"SELECT COUNT(*) AS n FROM {t}").fetchone()
            counts[t] = int(row["n"]) if row else 0
        return counts

    def query_xg_sources_by_competition_season(self) -> list[dict[str, Any]]:
        """Audit helper verifying that no competition-season mixes xG providers."""
        rows = self._conn.execute(
            """
            SELECT m.competition_id, m.season_id, s.xg_source, COUNT(*) AS rows_n
            FROM match_team_stats s
            JOIN matches m ON m.match_id = s.match_id
            WHERE s.xg IS NOT NULL
            GROUP BY m.competition_id, m.season_id, s.xg_source
            ORDER BY m.competition_id, m.season_id
            """
        ).fetchall()
        return [dict(r) for r in rows]
