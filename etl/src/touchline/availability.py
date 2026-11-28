"""Inferred player availability & card-suspension estimator (explicitly flagged 'estimated').

Official injury feeds are an explicit v1 data gap (API-Football free tier locks out 2026/27).
This module infers:
1. Red-card suspension risk: player sent off in club's most recent completed league match.
2. Yellow-card accumulation risk: player at or 1 card below the league suspension threshold.
3. Unexplained recent squad absence: regular starter (>= 50% starts in matches [-8:-2], >= 3 starts)
   completely absent from the club's last 2 consecutive completed league matchday squads.

All generated rows carry status_flag='estimated' and source='inferred_squad_cards'.
"""

from __future__ import annotations

from dataclasses import dataclass

from touchline.config import COMPETITIONS_BY_ID, CURRENT_SEASON
from touchline.db.store import TouchlineStore

INFERRED_SOURCE = "inferred_squad_cards"


@dataclass(frozen=True)
class InferredAvailability:
    injury_id: str
    club_id: str
    player_id: str
    player_name: str
    category: str  # 'suspension' | 'card_risk' | 'absence_unexplained'
    reason: str
    status_flag: str  # Always 'estimated'
    as_of_date: str


def infer_club_availability(
    store: TouchlineStore,
    *,
    club_id: str,
    competition_id: str,
    season_id: str = CURRENT_SEASON,
    as_of_date: str = "2026-11-28",
) -> list[InferredAvailability]:
    """Infer suspensions, yellow-card accumulation risk, and regular-starter absences."""
    comp = COMPETITIONS_BY_ID[competition_id]
    yellow_threshold = comp.yellow_suspension_threshold

    recent_matches = store.conn.execute(
        """
        SELECT match_id, match_date
        FROM matches
        WHERE competition_id = ?
          AND season_id = ?
          AND status = 'FINISHED'
          AND (home_club_id = ? OR away_club_id = ?)
        ORDER BY match_date ASC, kickoff_utc ASC
        """,
        (competition_id, season_id, club_id, club_id),
    ).fetchall()

    if not recent_matches:
        return []

    match_ids = [str(r["match_id"]) for r in recent_matches]
    latest_match_id = match_ids[-1]

    # Fetch all appearances for this club in this season
    placeholders = ",".join("?" for _ in match_ids)
    app_rows = store.conn.execute(
        f"""
        SELECT a.match_id, a.player_id, p.canonical_name AS player_name,
               a.started, a.in_squad, a.yellow_cards, a.red_cards
        FROM appearances a
        JOIN players p ON p.player_id = a.player_id
        WHERE a.club_id = ? AND a.match_id IN ({placeholders})
        """,
        [club_id, *match_ids],
    ).fetchall()

    if not app_rows:
        return []

    player_names: dict[str, str] = {}
    season_yellows: dict[str, int] = {}
    red_in_latest: set[str] = set()
    squad_by_match: dict[str, set[str]] = {mid: set() for mid in match_ids}
    started_by_match: dict[str, set[str]] = {mid: set() for mid in match_ids}

    for row in app_rows:
        mid = str(row["match_id"])
        pid = str(row["player_id"])
        player_names[pid] = str(row["player_name"])
        season_yellows[pid] = season_yellows.get(pid, 0) + int(row["yellow_cards"])
        if int(row["in_squad"]) == 1:
            squad_by_match[mid].add(pid)
        if int(row["started"]) == 1:
            started_by_match[mid].add(pid)
        if mid == latest_match_id and int(row["red_cards"]) > 0:
            red_in_latest.add(pid)

    findings: list[InferredAvailability] = []

    # 1. Red card in most recent league match -> estimated suspension
    for pid in sorted(red_in_latest):
        findings.append(
            InferredAvailability(
                injury_id=f"est-red-{season_id}-{club_id}-{pid}",
                club_id=club_id,
                player_id=pid,
                player_name=player_names[pid],
                category="suspension",
                reason="Estimated suspension: red card in most recent league match.",
                status_flag="estimated",
                as_of_date=as_of_date,
            )
        )

    # 2. Yellow-card accumulation threshold reached (or 1 away for risk tracking)
    for pid, y_count in sorted(season_yellows.items()):
        if y_count >= yellow_threshold and y_count % yellow_threshold == 0:
            # Check if the threshold card occurred in the latest match -> likely suspended now
            latest_y = store.conn.execute(
                "SELECT yellow_cards FROM appearances WHERE match_id = ? AND player_id = ?",
                (latest_match_id, pid),
            ).fetchone()
            if latest_y and int(latest_y["yellow_cards"]) > 0:
                findings.append(
                    InferredAvailability(
                        injury_id=f"est-yaccum-{season_id}-{club_id}-{pid}",
                        club_id=club_id,
                        player_id=pid,
                        player_name=player_names[pid],
                        category="suspension",
                        reason=(
                            f"Estimated suspension: reached {y_count} league yellow cards "
                            f"(threshold {yellow_threshold})."
                        ),
                        status_flag="estimated",
                        as_of_date=as_of_date,
                    )
                )
        elif y_count % yellow_threshold == yellow_threshold - 1:
            findings.append(
                InferredAvailability(
                    injury_id=f"est-yrisk-{season_id}-{club_id}-{pid}",
                    club_id=club_id,
                    player_id=pid,
                    player_name=player_names[pid],
                    category="card_risk",
                    reason=(
                        f"Estimated caution risk: {y_count} league yellow cards "
                        f"(1 away from {yellow_threshold}-card threshold)."
                    ),
                    status_flag="estimated",
                    as_of_date=as_of_date,
                )
            )

    # 3. Regular starter missing last 2 consecutive matchday squads (when both squads have data)
    if len(match_ids) >= 5:
        last_two = match_ids[-2:]
        if all(len(squad_by_match[mid]) >= 11 for mid in last_two):
            prior_window = match_ids[max(0, len(match_ids) - 8) : -2]
            prior_with_data = [mid for mid in prior_window if len(started_by_match[mid]) >= 11]
            if len(prior_with_data) >= 3:
                start_counts: dict[str, int] = {}
                for mid in prior_with_data:
                    for pid in started_by_match[mid]:
                        start_counts[pid] = start_counts.get(pid, 0) + 1
                min_starts = max(3, int(round(0.5 * len(prior_with_data))))
                for pid, sc in sorted(start_counts.items()):
                    if sc >= min_starts and all(pid not in squad_by_match[m] for m in last_two):
                        findings.append(
                            InferredAvailability(
                                injury_id=f"est-abs-{season_id}-{club_id}-{pid}",
                                club_id=club_id,
                                player_id=pid,
                                player_name=player_names[pid],
                                category="absence_unexplained",
                                reason=(
                                    f"Estimated unavailable: started {sc}/{len(prior_with_data)} "
                                    "prior matches, absent from last 2 matchday squads."
                                ),
                                status_flag="estimated",
                                as_of_date=as_of_date,
                            )
                        )

    return findings


def refresh_inferred_availability(
    store: TouchlineStore, *, season_id: str = CURRENT_SEASON, as_of_date: str = "2026-11-28"
) -> int:
    """Recompute all inferred availability entries for active 2026/27 Top-5 clubs."""
    clubs = store.conn.execute(
        """
        SELECT club_id, primary_competition_id
        FROM clubs
        WHERE is_active_v1 = 1 AND primary_competition_id IS NOT NULL
        """
    ).fetchall()

    all_findings: list[InferredAvailability] = []
    for row in clubs:
        all_findings.extend(
            infer_club_availability(
                store,
                club_id=str(row["club_id"]),
                competition_id=str(row["primary_competition_id"]),
                season_id=season_id,
                as_of_date=as_of_date,
            )
        )

    with store.transaction():
        store.conn.execute("DELETE FROM injuries WHERE source = ?", (INFERRED_SOURCE,))
        for f in all_findings:
            store.upsert_injury(
                injury_id=f.injury_id,
                club_id=f.club_id,
                player_id=f.player_id,
                player_name=f.player_name,
                category=f.category,
                reason=f.reason,
                status_flag=f.status_flag,
                expected_return=None,
                as_of_date=f.as_of_date,
                source=INFERRED_SOURCE,
            )
    return len(all_findings)
