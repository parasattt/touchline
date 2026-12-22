"""Adapter S1 (Option 2 Primary): ESPN Public Soccer JSON API.

Provides 2023/24–2026/27 schedules, venues, formations, lineups, player appearances/stats,
boxscore team stats, and real minute-level match events (goals, subs, cards).
Does NOT supply xG (team-level xG comes exclusively from football-data.co.uk HxG/AxG).
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime, timedelta
from typing import Any

from touchline.adapters.base import (
    CachedHttpClient,
    RawAppearance,
    RawClubMeta,
    RawFixture,
    RawMatchDetail,
    RawMatchEvent,
    RawTeamBoxscore,
)
from touchline.config import COMPETITIONS_BY_ID, CURRENT_SEASON, Settings, season_to_start_year

logger = logging.getLogger(__name__)
BASE_URL = "https://site.api.espn.com/apis/site/v2/sports/soccer"


def scoreboard_ttl_seconds(ymd: str, season_id: str, now_utc: datetime) -> float | None:
    """Return disk-cache TTL for an ESPN scoreboard date (YYYYMMDD).

    - Historical seasons and dates strictly older than 2 UTC days are immutable (``None``).
    - Active matchday window (2 days ago through tomorrow UTC) uses a 10-min TTL so
      late-night fixtures crossing UTC midnight and live results always refresh cleanly.
    - Future current-season dates use a 6-hour TTL to pick up schedule/kickoff changes.
    """
    if season_id != CURRENT_SEASON:
        return None
    immutable_cutoff = (now_utc - timedelta(days=2)).strftime("%Y%m%d")
    if ymd < immutable_cutoff:
        return None
    active_horizon = (now_utc + timedelta(days=1)).strftime("%Y%m%d")
    if ymd <= active_horizon:
        return 600.0
    return 3600.0 * 6


def parse_espn_clock(display_value: str | None) -> tuple[int, int]:
    """Parse ESPN clock strings like \"45'+2'\", \"78'\", \"90'+4'\" -> (minute, added)."""
    if not display_value:
        return 0, 0
    s = display_value.strip().replace("'", "")
    m = re.match(r"^(\d+)(?:\+(\d+))?$", s)
    if not m:
        return 0, 0
    return int(m.group(1)), int(m.group(2) or 0)


def _normalize_position(pos_abbr: str | None) -> str | None:
    if not pos_abbr:
        return None
    p = pos_abbr.upper().strip()
    if p in {"SUB", "BENCH", "RES", "SUBSTITUTE"}:
        return None
    if p in {"G", "GK"}:
        return "GK"
    if any(k in p for k in ("D", "B", "CB", "LB", "RB", "WB")):
        return "DF"
    if any(k in p for k in ("M", "AM", "DM", "CM", "LM", "RM")):
        return "MF"
    if any(k in p for k in ("F", "W", "ST", "CF", "FW", "S", "A")):
        return "FW"
    return p[:4]


def _stat_int(stats: dict[str, float], key: str) -> int:
    val = stats.get(key)
    return int(round(val)) if val is not None else 0


def _opt_int(stats: dict[str, str], key: str) -> int | None:
    raw = stats.get(key)
    if raw is None or raw == "":
        return None
    try:
        return int(round(float(raw)))
    except ValueError:
        return None


def _opt_float(stats: dict[str, str], key: str) -> float | None:
    raw = stats.get(key)
    if raw is None or raw == "":
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _map_espn_status(status_obj: dict[str, Any]) -> str:
    st_type = status_obj.get("type") or {}
    name = str(st_type.get("name") or "")
    state = str(st_type.get("state") or "")
    if st_type.get("completed") or name in {
        "STATUS_FULL_TIME",
        "STATUS_FINAL",
        "STATUS_FINAL_AET",
        "STATUS_FINAL_PEN",
    }:
        return "FINISHED"
    if "POSTPONED" in name:
        return "POSTPONED"
    if "CANCELED" in name or "CANCELLED" in name:
        return "CANCELLED"
    if state == "in":
        return "IN_PLAY"
    return "TIMED" if state == "pre" else "SCHEDULED"


def _map_espn_event_type(raw_type: str, raw_text: str, scoring_play: bool) -> str | None:
    t = raw_type.lower().strip()
    txt = raw_text.lower()
    if "substitution" in t:
        return "substitution"
    if "red-card" in t or "red card" in txt:
        return "red_card"
    if "yellow-card" in t or "yellow card" in txt:
        return "yellow_card"
    if "own-goal" in t or "own goal" in txt:
        return "own_goal"
    if "penalty---scored" in t or ("penalty" in t and scoring_play):
        return "penalty_goal"
    if scoring_play or t.startswith("goal"):
        return "goal"
    return None


def parse_espn_summary(source_match_id: str, payload: dict[str, Any]) -> RawMatchDetail:
    """Parse an ESPN match summary JSON payload into appearances, events, and boxscore."""
    game_info = payload.get("gameInfo") or {}
    venue_obj = game_info.get("venue") or {}
    venue = venue_obj.get("fullName") or venue_obj.get("shortName")
    officials = game_info.get("officials") or []
    referee = (
        officials[0].get("displayName") if officials and isinstance(officials[0], dict) else None
    )

    # Parse real match events (goals, penalties, own goals, cards, substitutions)
    events: list[RawMatchEvent] = []
    sub_in_minute_by_player: dict[str, int] = {}
    sub_out_minute_by_player: dict[str, int] = {}
    red_minute_by_player: dict[str, int] = {}

    for idx, ke in enumerate(payload.get("keyEvents") or []):
        if not isinstance(ke, dict):
            continue
        type_obj = ke.get("type") or {}
        ev_type = _map_espn_event_type(
            str(type_obj.get("type") or ""),
            str(type_obj.get("text") or ""),
            bool(ke.get("scoringPlay")),
        )
        if ev_type is None:
            continue
        minute, added = parse_espn_clock((ke.get("clock") or {}).get("displayValue"))
        team_obj = ke.get("team") or {}
        team_name = team_obj.get("displayName")
        participants = ke.get("participants") or []
        p1_ath = (
            participants[0].get("athlete")
            if len(participants) >= 1 and isinstance(participants[0], dict)
            else {}
        )
        p2_ath = (
            participants[1].get("athlete")
            if len(participants) >= 2 and isinstance(participants[1], dict)
            else {}
        )
        p1_id = str(p1_ath["id"]) if isinstance(p1_ath, dict) and p1_ath.get("id") else None
        p2_id = str(p2_ath["id"]) if isinstance(p2_ath, dict) and p2_ath.get("id") else None
        p1_name = p1_ath.get("displayName") if isinstance(p1_ath, dict) else None
        p2_name = p2_ath.get("displayName") if isinstance(p2_ath, dict) else None

        if ev_type == "substitution":
            if p1_id:
                sub_in_minute_by_player[p1_id] = minute
            if p2_id:
                sub_out_minute_by_player[p2_id] = minute
        elif ev_type == "red_card" and p1_id:
            red_minute_by_player[p1_id] = minute

        ev_id = str(ke.get("id") or f"espn-{source_match_id}-{idx}")
        events.append(
            RawMatchEvent(
                source_event_id=ev_id,
                minute=minute,
                minute_added=added,
                event_type=ev_type,
                team_name=team_name,
                player_name=p1_name,
                player_source_id=p1_id,
                related_player_name=p2_name,
                related_player_source_id=p2_id,
                detail=str(ke.get("text") or type_obj.get("text") or "").strip() or None,
            )
        )

    # Parse rosters (formations + starting XI + bench + minutes)
    rosters = payload.get("rosters") or []
    home_formation: str | None = None
    away_formation: str | None = None
    appearances: list[RawAppearance] = []
    has_starters = False

    for roster_side in rosters:
        if not isinstance(roster_side, dict):
            continue
        is_home = roster_side.get("homeAway") == "home"
        formation = roster_side.get("formation")
        if is_home and formation:
            home_formation = str(formation)
        elif not is_home and formation:
            away_formation = str(formation)

        team_obj = roster_side.get("team") or {}
        team_name = str(team_obj.get("displayName") or "")
        team_source_id = str(team_obj["id"]) if team_obj.get("id") is not None else None

        for entry in roster_side.get("roster") or []:
            if not isinstance(entry, dict):
                continue
            athlete = entry.get("athlete") or {}
            pid = str(athlete.get("id") or "")
            pname = str(athlete.get("displayName") or athlete.get("fullName") or "").strip()
            if not pid or not pname:
                continue

            starter = bool(entry.get("starter"))
            if starter:
                has_starters = True
            subbed_in = bool(entry.get("subbedIn"))
            subbed_out = bool(entry.get("subbedOut"))

            # Determine sub-in / sub-out minutes from keyEvents or entry.plays
            play_sub_mins: list[int] = []
            play_red_min: int | None = None
            for pl in entry.get("plays") or []:
                if not isinstance(pl, dict):
                    continue
                pm, _ = parse_espn_clock((pl.get("clock") or {}).get("displayValue"))
                if pl.get("substitution") and pm > 0:
                    play_sub_mins.append(pm)
                if pl.get("redCard") and pm > 0:
                    play_red_min = pm

            minute_in: int | None = None
            minute_out: int | None = None
            minutes_played = 0

            if starter:
                minute_in = 0
                if subbed_out:
                    minute_out = sub_out_minute_by_player.get(pid) or (
                        play_sub_mins[-1] if play_sub_mins else 75
                    )
                elif pid in red_minute_by_player or play_red_min is not None:
                    minute_out = red_minute_by_player.get(pid) or play_red_min or 90
                else:
                    minute_out = 90
                minutes_played = max(1, min(90, minute_out - minute_in))
            elif subbed_in:
                minute_in = sub_in_minute_by_player.get(pid) or (
                    play_sub_mins[0] if play_sub_mins else 70
                )
                if subbed_out:
                    minute_out = sub_out_minute_by_player.get(pid) or (
                        play_sub_mins[-1] if len(play_sub_mins) > 1 else 90
                    )
                elif pid in red_minute_by_player or play_red_min is not None:
                    minute_out = red_minute_by_player.get(pid) or play_red_min or 90
                else:
                    minute_out = 90
                minutes_played = max(1, min(90, minute_out - minute_in))

            stat_map: dict[str, float] = {}
            for s in entry.get("stats") or []:
                if isinstance(s, dict) and s.get("name") and s.get("value") is not None:
                    try:
                        stat_map[str(s["name"])] = float(s["value"])
                    except (TypeError, ValueError):
                        continue

            jersey_raw = entry.get("jersey")
            jersey = (
                int(jersey_raw) if isinstance(jersey_raw, str) and jersey_raw.isdigit() else None
            )
            fp_raw = entry.get("formationPlace")
            fp = (
                int(fp_raw)
                if isinstance(fp_raw, str) and fp_raw.isdigit()
                else (fp_raw if isinstance(fp_raw, int) else None)
            )
            pos_abbr = (entry.get("position") or {}).get("abbreviation")

            appearances.append(
                RawAppearance(
                    source_player_id=pid,
                    player_name=pname,
                    team_name=team_name,
                    team_source_id=team_source_id,
                    is_home=is_home,
                    position=_normalize_position(pos_abbr),
                    jersey_number=jersey,
                    formation_place=fp,
                    started=starter,
                    in_squad=True,
                    minute_in=minute_in,
                    minute_out=minute_out,
                    minutes_played=minutes_played,
                    goals=_stat_int(stat_map, "totalGoals"),
                    assists=_stat_int(stat_map, "goalAssists"),
                    shots=_stat_int(stat_map, "totalShots"),
                    shots_on_target=_stat_int(stat_map, "shotsOnTarget"),
                    yellow_cards=_stat_int(stat_map, "yellowCards"),
                    red_cards=_stat_int(stat_map, "redCards"),
                    fouls_committed=_stat_int(stat_map, "foulsCommitted"),
                    fouls_suffered=_stat_int(stat_map, "foulsSuffered"),
                    saves=_stat_int(stat_map, "saves"),
                    goals_conceded=_stat_int(stat_map, "goalsConceded"),
                )
            )

    # Parse team boxscore stats (never includes xG)
    boxscores: list[RawTeamBoxscore] = []
    for tb in (payload.get("boxscore") or {}).get("teams") or []:
        if not isinstance(tb, dict):
            continue
        is_home = tb.get("homeAway") == "home"
        t_name = str((tb.get("team") or {}).get("displayName") or "")
        s_map = {
            str(s.get("name")): str(s.get("displayValue", ""))
            for s in tb.get("statistics") or []
            if isinstance(s, dict) and s.get("name")
        }
        boxscores.append(
            RawTeamBoxscore(
                is_home=is_home,
                team_name=t_name,
                shots=_opt_int(s_map, "totalShots"),
                shots_on_target=_opt_int(s_map, "shotsOnTarget"),
                possession_pct=_opt_float(s_map, "possessionPct"),
                passes_total=_opt_int(s_map, "totalPasses"),
                passes_accurate=_opt_int(s_map, "accuratePasses"),
                corners=_opt_int(s_map, "wonCorners"),
                fouls=_opt_int(s_map, "foulsCommitted"),
                yellow_cards=_opt_int(s_map, "yellowCards"),
                red_cards=_opt_int(s_map, "redCards"),
                tackles=_opt_int(s_map, "effectiveTackles") or _opt_int(s_map, "totalTackles"),
                interceptions=_opt_int(s_map, "interceptions"),
                clearances=_opt_int(s_map, "effectiveClearance")
                or _opt_int(s_map, "totalClearance"),
                saves=_opt_int(s_map, "saves"),
            )
        )

    return RawMatchDetail(
        source="espn",
        source_match_id=source_match_id,
        venue=venue,
        referee=referee,
        home_formation=home_formation,
        away_formation=away_formation,
        lineup_status="confirmed" if has_starters else "unavailable",
        boxscores=boxscores,
        appearances=appearances,
        events=events,
    )


class EspnAdapter:
    """ESPN Public Soccer API adapter with disk caching and polite concurrency."""

    source_name = "espn"

    def __init__(self, settings: Settings, max_workers: int = 4) -> None:
        self._max_workers = max_workers
        self._http = CachedHttpClient(
            cache_dir=settings.raw_cache_dir,
            source_name=self.source_name,
            user_agent=settings.user_agent,
            min_interval_seconds=0.12,
        )

    def close(self) -> None:
        self._http.close()

    def fetch_clubs(self, competition_id: str, season_id: str) -> list[RawClubMeta]:
        comp = COMPETITIONS_BY_ID[competition_id]
        if not comp.espn_slug:
            return []
        ttl = 3600.0 * 24 if season_id == CURRENT_SEASON else None
        data = self._http.get_json(
            f"{BASE_URL}/{comp.espn_slug}/teams",
            params={"limit": 100},
            cache_key=f"teams_{comp.espn_slug}_{season_id}",
            ttl_seconds=ttl,
        )
        if not isinstance(data, dict):
            return []
        raw_teams = data.get("sports", [{}])[0].get("leagues", [{}])[0].get("teams", [])
        clubs: list[RawClubMeta] = []
        for item in raw_teams:
            t = item.get("team") or {}
            color = t.get("color")
            hex_color = f"#{color}" if isinstance(color, str) and len(color) == 6 else None
            logos = t.get("logos") or []
            crest = logos[0].get("href") if logos and isinstance(logos[0], dict) else None
            clubs.append(
                RawClubMeta(
                    source=self.source_name,
                    source_club_id=str(t["id"]),
                    name=str(t.get("displayName") or ""),
                    short_name=t.get("shortDisplayName"),
                    tla=t.get("abbreviation"),
                    competition_id=competition_id,
                    primary_color=hex_color,
                    crest_url=crest,
                )
            )
        return clubs

    def _parse_scoreboard_events(
        self,
        day_data: dict[str, Any],
        *,
        competition_id: str,
        competition_type: str,
        season_id: str,
        expected_season_year: int | None = None,
    ) -> list[RawFixture]:
        fixtures: list[RawFixture] = []
        for ev in day_data.get("events") or []:
            if expected_season_year is not None:
                ev_year = (ev.get("season") or {}).get("year")
                if ev_year != expected_season_year:
                    continue
            comps = ev.get("competitions") or []
            if not comps:
                continue
            c0 = comps[0]
            competitors = c0.get("competitors") or []
            home = next((x for x in competitors if x.get("homeAway") == "home"), None)
            away = next((x for x in competitors if x.get("homeAway") == "away"), None)
            if not home or not away:
                continue
            home_name = str((home.get("team") or {}).get("displayName") or "").strip()
            away_name = str((away.get("team") or {}).get("displayName") or "").strip()
            if (
                not home_name
                or not away_name
                or home_name.upper() == "TBD"
                or away_name.upper() == "TBD"
            ):
                continue
            kickoff = str(ev.get("date") or "")
            if len(kickoff) < 10:
                continue
            if kickoff.endswith("Z") and len(kickoff) == 17:
                kickoff = kickoff[:-1] + ":00Z"
            status = _map_espn_status(c0.get("status") or ev.get("status") or {})
            h_score_raw = home.get("score")
            a_score_raw = away.get("score")
            h_goals = (
                int(h_score_raw)
                if status in {"FINISHED", "IN_PLAY"} and str(h_score_raw).isdigit()
                else None
            )
            a_goals = (
                int(a_score_raw)
                if status in {"FINISHED", "IN_PLAY"} and str(a_score_raw).isdigit()
                else None
            )
            venue = (c0.get("venue") or {}).get("fullName")
            fixtures.append(
                RawFixture(
                    source=self.source_name,
                    source_match_id=str(ev["id"]),
                    competition_id=competition_id,
                    competition_type=competition_type,
                    season_id=season_id,
                    matchweek=None,
                    kickoff_utc=kickoff,
                    match_date=kickoff[:10],
                    status=status,
                    home_team=home_name,
                    away_team=away_name,
                    home_team_source_id=str((home.get("team") or {}).get("id") or "") or None,
                    away_team_source_id=str((away.get("team") or {}).get("id") or "") or None,
                    home_goals=h_goals,
                    away_goals=a_goals,
                    venue=venue,
                )
            )
        return fixtures

    def fetch_fixtures(self, competition_id: str, season_id: str) -> list[RawFixture]:
        """Fetch full-season fixture calendar via ESPN scoreboard endpoints."""
        comp = COMPETITIONS_BY_ID[competition_id]
        if not comp.espn_slug:
            return []
        start_yr = season_to_start_year(season_id)

        # UEFA cups return round-structured calendars; annual ?dates=YYYY&limit=500 across
        # both start_yr and start_yr+1 captures every league-phase & knockout fixture cleanly.
        if comp.competition_type == "european_cup":
            ttl = 600.0 if season_id == CURRENT_SEASON else None
            by_id: dict[str, RawFixture] = {}
            for cal_year in (start_yr, start_yr + 1):
                year_data = self._http.get_json(
                    f"{BASE_URL}/{comp.espn_slug}/scoreboard",
                    params={"dates": str(cal_year), "limit": 500},
                    cache_key=f"sb_year_{comp.espn_slug}_{season_id}_{cal_year}",
                    ttl_seconds=ttl,
                )
                if not isinstance(year_data, dict):
                    continue
                for fx in self._parse_scoreboard_events(
                    year_data,
                    competition_id=competition_id,
                    competition_type=comp.competition_type,
                    season_id=season_id,
                    expected_season_year=start_yr,
                ):
                    by_id[fx.source_match_id] = fx
            return sorted(by_id.values(), key=lambda f: (f.kickoff_utc, f.source_match_id))

        cal_probe_date = f"{start_yr}0815"
        cal_ttl = 3600.0 * 6 if season_id == CURRENT_SEASON else None
        cal_data = self._http.get_json(
            f"{BASE_URL}/{comp.espn_slug}/scoreboard",
            params={"dates": cal_probe_date},
            cache_key=f"calendar_{comp.espn_slug}_{season_id}",
            ttl_seconds=cal_ttl,
        )
        if not isinstance(cal_data, dict):
            return []
        leagues_arr = cal_data.get("leagues") or []
        calendar_iso: list[str] = leagues_arr[0].get("calendar", []) if leagues_arr else []
        match_dates = sorted(
            {d[:10].replace("-", "") for d in calendar_iso if isinstance(d, str) and len(d) >= 10}
        )
        if not match_dates:
            logger.warning("[espn] Empty calendar for %s %s", competition_id, season_id)
            return []

        now_utc = datetime.now(UTC)

        def _fetch_date(ymd: str) -> list[RawFixture]:
            ttl = scoreboard_ttl_seconds(ymd, season_id, now_utc)
            day_data = self._http.get_json(
                f"{BASE_URL}/{comp.espn_slug}/scoreboard",
                params={"dates": ymd},
                cache_key=f"sb_{comp.espn_slug}_{ymd}",
                ttl_seconds=ttl,
            )
            if not isinstance(day_data, dict):
                return []
            return self._parse_scoreboard_events(
                day_data,
                competition_id=competition_id,
                competition_type=comp.competition_type,
                season_id=season_id,
            )

        by_id_dom: dict[str, RawFixture] = {}
        with ThreadPoolExecutor(max_workers=self._max_workers) as pool:
            futs = [pool.submit(_fetch_date, d) for d in match_dates]
            for fut in as_completed(futs):
                for fx in fut.result():
                    by_id_dom[fx.source_match_id] = fx
        return sorted(by_id_dom.values(), key=lambda f: (f.kickoff_utc, f.source_match_id))

    def fetch_match_detail(
        self, competition_id: str, source_match_id: str, *, is_completed: bool
    ) -> RawMatchDetail | None:
        comp = COMPETITIONS_BY_ID[competition_id]
        if not comp.espn_slug:
            return None
        ttl = None if is_completed else 300.0
        payload = self._http.get_json(
            f"{BASE_URL}/{comp.espn_slug}/summary",
            params={"event": source_match_id},
            cache_key=f"summary_{comp.espn_slug}_{source_match_id}",
            ttl_seconds=ttl,
        )
        if not isinstance(payload, dict):
            return None
        return parse_espn_summary(source_match_id, payload)
