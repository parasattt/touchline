"""Static JSON exporter producing contract-validated v1 files under data/exports/."""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from touchline.config import (
    COMPETITIONS_BY_ID,
    CURRENT_SEASON,
    DATA_DIR,
    HISTORY_SEASONS,
    PRIMARY_COMPETITIONS,
)
from touchline.db.store import TouchlineStore
from touchline.models.evaluate import (
    build_accuracy_payload,
    build_exported_predictions_map,
    build_prediction_vs_actual_map,
    evaluate_finished_predictions,
)
from touchline.models.model_card import build_or_load_model_card

logger = logging.getLogger(__name__)
DEFAULT_EXPORTS_DIR = DATA_DIR / "exports"

_CONTRACT_STATUS_MAP = {
    "SCHEDULED": "scheduled",
    "TIMED": "scheduled",
    "IN_PLAY": "live",
    "FINISHED": "finished",
    "POSTPONED": "postponed",
    "CANCELLED": "cancelled",
}


def season_to_contract(season_id: str) -> str:
    """Convert internal '2026-27' -> contract '2026-2027'."""
    parts = season_id.split("-")
    if len(parts) == 2 and len(parts[0]) == 4 and len(parts[1]) == 2:
        start = int(parts[0])
        return f"{start}-{start + 1}"
    return season_id


def sanitize_contract_id(raw: str) -> str:
    """Ensure an identifier strictly satisfies contracts/definitions.json#/$defs/id."""
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", raw).strip("_")
    if not cleaned or not cleaned[0].isalnum():
        cleaned = f"id_{cleaned}"
    return cleaned[:128]


def export_match_id(
    comp_code: str,
    season_id: str,
    home_club_id: str,
    away_club_id: str,
    *,
    suffix: str = "",
) -> str:
    """Deterministic URL- and contract-safe match ID."""
    tail = f"_{suffix}" if suffix else ""
    return sanitize_contract_id(
        f"{comp_code}_{season_to_contract(season_id)}_{home_club_id}_vs_{away_club_id}{tail}"
    )


def normalize_hex_color(color: str | None) -> str:
    """Normalize color to 6-digit #RRGGBB hex string."""
    if not color:
        return "#334155"
    c = color.strip()
    if not c.startswith("#"):
        c = f"#{c}"
    if re.fullmatch(r"#[0-9A-Fa-f]{6}", c):
        return c.upper()
    if re.fullmatch(r"#[0-9A-Fa-f]{3}", c):
        return f"#{c[1] * 2}{c[2] * 2}{c[3] * 2}".upper()
    return "#334155"


def _format_utc(ts: str | None) -> str | None:
    if not ts:
        return None
    s = ts.strip()
    if s.endswith("T00:00:00Z"):
        # Midnight sentinel indicates date-only historical source with no exact kickoff time
        return None
    if s.endswith("+00:00"):
        s = s[:-6] + "Z"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z", s):
        return s
    return None


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _compute_standings(
    matches: list[dict[str, Any]],
    club_ids: list[str],
    as_of: str,
) -> dict[str, dict[str, Any]]:
    stats: dict[str, dict[str, int]] = {
        cid: {"played": 0, "wins": 0, "draws": 0, "losses": 0, "gf": 0, "ga": 0, "pts": 0}
        for cid in club_ids
    }
    for m in matches:
        if m["status"] != "finished" or m["result"] is None:
            continue
        h_id = m["home"]["id"]
        a_id = m["away"]["id"]
        hg = int(m["result"]["home"])
        ag = int(m["result"]["away"])
        if h_id not in stats or a_id not in stats:
            continue
        stats[h_id]["played"] += 1
        stats[a_id]["played"] += 1
        stats[h_id]["gf"] += hg
        stats[h_id]["ga"] += ag
        stats[a_id]["gf"] += ag
        stats[a_id]["ga"] += hg
        if hg > ag:
            stats[h_id]["wins"] += 1
            stats[h_id]["pts"] += 3
            stats[a_id]["losses"] += 1
        elif hg == ag:
            stats[h_id]["draws"] += 1
            stats[h_id]["pts"] += 1
            stats[a_id]["draws"] += 1
            stats[a_id]["pts"] += 1
        else:
            stats[a_id]["wins"] += 1
            stats[a_id]["pts"] += 3
            stats[h_id]["losses"] += 1

    ranked = sorted(
        stats.items(),
        key=lambda kv: (
            -kv[1]["pts"],
            -(kv[1]["gf"] - kv[1]["ga"]),
            -kv[1]["gf"],
            kv[0],
        ),
    )
    out: dict[str, dict[str, Any]] = {}
    for rank_idx, (cid, st) in enumerate(ranked, start=1):
        out[cid] = {
            "as_of": as_of,
            "rank": rank_idx,
            "played": st["played"],
            "wins": st["wins"],
            "draws": st["draws"],
            "losses": st["losses"],
            "goals_for": st["gf"],
            "goals_against": st["ga"],
            "points": st["pts"],
        }
    return out


def _derive_matchweeks(raw_matches: list[dict[str, Any]]) -> dict[str, int]:
    """Ensure every match has a deterministic >=1 matchweek integer for contract compliance."""
    club_counts: dict[str, int] = defaultdict(int)
    resolved: dict[str, int] = {}
    for row in sorted(raw_matches, key=lambda r: (str(r["match_date"]), str(r["match_id"]))):
        mid = str(row["match_id"])
        mw = row["matchweek"]
        h_id = str(row["home_club_id"])
        a_id = str(row["away_club_id"])
        club_counts[h_id] += 1
        club_counts[a_id] += 1
        if mw is not None and int(mw) >= 1:
            resolved[mid] = int(mw)
        else:
            resolved[mid] = max(1, min(club_counts[h_id], club_counts[a_id]))
    return resolved


def export_static_site(
    store: TouchlineStore,
    exports_dir: Path = DEFAULT_EXPORTS_DIR,
    *,
    current_season: str = CURRENT_SEASON,
    matchweek_seasons: tuple[str, ...] = HISTORY_SEASONS,
    match_detail_seasons: tuple[str, ...] = (CURRENT_SEASON,),
    generated_at: str | None = None,
    model_card: dict[str, Any] | None = None,
) -> dict[str, int]:
    """Export static JSON files to `exports_dir` conforming to `/contracts/*.schema.json`."""
    now_utc = generated_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    exports_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, int] = {
        "meta": 0,
        "clubs_index": 0,
        "clubs": 0,
        "matchweeks": 0,
        "matches": 0,
        "accuracy": 0,
        "model_card": 0,
    }

    # 1. Load all clubs & aliases
    club_rows = store.conn.execute(
        """
        SELECT club_id, canonical_name, short_name, tla, primary_competition_id,
               primary_color, is_active_v1
        FROM clubs
        """
    ).fetchall()
    alias_rows = store.conn.execute(
        "SELECT club_id, alias FROM club_aliases ORDER BY alias_id ASC"
    ).fetchall()
    aliases_by_club: dict[str, list[str]] = defaultdict(list)
    seen_alias: dict[str, set[str]] = defaultdict(set)
    for ar in alias_rows:
        cid = str(ar["club_id"])
        al = str(ar["alias"]).strip()
        if al and al not in seen_alias[cid]:
            seen_alias[cid].add(al)
            aliases_by_club[cid].append(al)

    club_ref_by_id: dict[str, dict[str, Any]] = {}
    club_profile_by_id: dict[str, dict[str, Any]] = {}
    active_clubs_by_comp: dict[str, list[str]] = defaultdict(list)

    for cr in club_rows:
        cid = str(cr["club_id"])
        comp_id = cr["primary_competition_id"]
        comp_cfg = COMPETITIONS_BY_ID.get(str(comp_id)) if comp_id else None
        color = normalize_hex_color(cr["primary_color"])
        ref = {
            "id": cid,
            "slug": cid,
            "name": str(cr["canonical_name"]),
            "short_name": str(cr["short_name"]),
            "primary_color": color,
        }
        club_ref_by_id[cid] = ref
        if int(cr["is_active_v1"]) == 1 and comp_cfg and comp_cfg.tier == 1:
            active_clubs_by_comp[comp_cfg.competition_id].append(cid)
            club_profile_by_id[cid] = {
                **ref,
                "league": comp_cfg.code,
                "aliases": aliases_by_club.get(cid, [str(cr["tla"])]),
            }

    # 1b. Score any finished matches that have cached predictions, then load predictions/evaluations
    evaluate_finished_predictions(store, evaluated_at=now_utc)
    predictions_by_db_match, model_version, prompt_version = build_exported_predictions_map(store)
    pva_by_db_match = build_prediction_vs_actual_map(store)

    # 2. Export meta.json
    latest_fdcu = store.conn.execute(
        """
        SELECT MAX(m.match_date) AS dt
        FROM matches m JOIN match_team_stats s ON s.match_id = m.match_id
        WHERE s.xg_source = 'football_data_co_uk'
        """
    ).fetchone()
    latest_espn = store.conn.execute(
        "SELECT MAX(m.match_date) AS dt "
        "FROM matches m JOIN appearances a ON a.match_id = m.match_id"
    ).fetchone()
    has_fdorg = store.conn.execute(
        "SELECT 1 FROM match_source_map WHERE source = 'football_data_org' LIMIT 1"
    ).fetchone()

    meta_payload = {
        "schema_version": 1,
        "generated_at": now_utc,
        "freshness": {
            "football_data_co_uk": {
                "status": "current" if latest_fdcu and latest_fdcu["dt"] else "unavailable",
                "last_success_at": now_utc if latest_fdcu and latest_fdcu["dt"] else None,
                "data_as_of": f"{latest_fdcu['dt']}T23:59:59Z"
                if latest_fdcu and latest_fdcu["dt"]
                else None,
            },
            "espn": {
                "status": "current" if latest_espn and latest_espn["dt"] else "unavailable",
                "last_success_at": now_utc if latest_espn and latest_espn["dt"] else None,
                "data_as_of": f"{latest_espn['dt']}T23:59:59Z"
                if latest_espn and latest_espn["dt"]
                else None,
            },
            "football_data_org": {
                "status": "current" if has_fdorg else "unavailable",
                "last_success_at": now_utc if has_fdorg else None,
                "data_as_of": now_utc if has_fdorg else None,
            },
            "shot_feed": {
                "status": "unavailable",
                "last_success_at": None,
                "data_as_of": None,
            },
            "elo_engine": {
                "status": "current",
                "last_success_at": now_utc,
                "data_as_of": now_utc,
            },
        },
        "model_version": model_version,
        "prompt_version": prompt_version,
    }
    _write_json(exports_dir / "meta.json", meta_payload)
    written["meta"] = 1

    # 3. Export clubs-index.json
    sorted_profiles = sorted(club_profile_by_id.values(), key=lambda p: (p["league"], p["name"]))
    _write_json(
        exports_dir / "clubs-index.json",
        {"schema_version": 1, "clubs": sorted_profiles},
    )
    written["clubs_index"] = 1

    # 4. Preload inferred injuries/suspensions per club
    injuries_by_club: dict[str, list[dict[str, Any]]] = defaultdict(list)
    suspensions_by_club: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ir in store.conn.execute(
        """
        SELECT club_id, player_id, player_name, category
        FROM injuries
        WHERE player_id IS NOT NULL
        ORDER BY player_name ASC
        """
    ).fetchall():
        entry = {
            "id": sanitize_contract_id(str(ir["player_id"])),
            "name": str(ir["player_name"]),
        }
        cat = str(ir["category"])
        cid = str(ir["club_id"])
        if cat in {"suspension"}:
            suspensions_by_club[cid].append(entry)
        elif cat in {"injury", "absence_unexplained"}:
            injuries_by_club[cid].append(entry)

    # 5. Export matchweeks + collect current-season fixtures for club & match pages
    current_fixtures_by_comp: dict[str, list[dict[str, Any]]] = defaultdict(list)
    current_matches_by_club: dict[str, list[dict[str, Any]]] = defaultdict(list)
    current_match_meta: dict[str, dict[str, Any]] = {}

    for comp in PRIMARY_COMPETITIONS:
        for season_id in matchweek_seasons:
            raw_rows = [
                dict(r)
                for r in store.conn.execute(
                    """
                    SELECT match_id, competition_id, season_id, matchweek, kickoff_utc, match_date,
                           status, home_club_id, away_club_id, home_goals, away_goals, venue
                    FROM matches
                    WHERE competition_id = ? AND season_id = ?
                    ORDER BY match_date ASC, kickoff_utc ASC, match_id ASC
                    """,
                    (comp.competition_id, season_id),
                ).fetchall()
            ]
            if not raw_rows:
                continue
            mw_map = _derive_matchweeks(raw_rows)
            contract_season = season_to_contract(season_id)
            by_mw: dict[int, list[dict[str, Any]]] = defaultdict(list)

            for r in raw_rows:
                h_id = str(r["home_club_id"])
                a_id = str(r["away_club_id"])
                if h_id == a_id or h_id not in club_ref_by_id or a_id not in club_ref_by_id:
                    continue
                status = _CONTRACT_STATUS_MAP.get(str(r["status"]), "scheduled")
                if status == "finished" and (r["home_goals"] is None or r["away_goals"] is None):
                    status = "scheduled"
                result = (
                    {"home": int(r["home_goals"]), "away": int(r["away_goals"])}
                    if status == "finished"
                    else None
                )
                db_mid_str = str(r["match_id"])
                ko_suffix = "ko" if db_mid_str.endswith(":ko") else ""
                mid_export = export_match_id(comp.code, season_id, h_id, a_id, suffix=ko_suffix)
                mw = mw_map[db_mid_str]
                fixture = {
                    "id": mid_export,
                    "competition_id": comp.code,
                    "competition_type": comp.competition_type,
                    "season": contract_season,
                    "matchweek": mw,
                    "status": status,
                    "kickoff_utc": _format_utc(r["kickoff_utc"]),
                    "venue": str(r["venue"]).strip() if r["venue"] else None,
                    "home": club_ref_by_id[h_id],
                    "away": club_ref_by_id[a_id],
                    "result": result,
                }
                by_mw[mw].append(fixture)

                if season_id == current_season:
                    current_fixtures_by_comp[comp.competition_id].append(fixture)
                    current_matches_by_club[h_id].append(fixture)
                    current_matches_by_club[a_id].append(fixture)
                if season_id in match_detail_seasons:
                    current_match_meta[db_mid_str] = {
                        "fixture": fixture,
                        "home_id": h_id,
                        "away_id": a_id,
                    }

            for mw, fixtures in sorted(by_mw.items()):
                _write_json(
                    exports_dir / "league" / comp.code / contract_season / f"matchweek-{mw}.json",
                    {
                        "schema_version": 1,
                        "competition_id": comp.code,
                        "competition_type": comp.competition_type,
                        "season": contract_season,
                        "matchweek": mw,
                        "matches": fixtures,
                    },
                )
                written["matchweeks"] += 1

    # 6. Export club/{slug}.json for all active 2026/27 clubs (Top-5 + participating UEFA clubs)
    contract_cur_season = season_to_contract(current_season)
    for comp in PRIMARY_COMPETITIONS:
        comp_clubs = active_clubs_by_comp.get(comp.competition_id, [])
        comp_fixtures = current_fixtures_by_comp.get(comp.competition_id, [])
        # Include all clubs participating in the competition for accurate 36-club UEFA standings
        standings_clubs = list(
            dict.fromkeys(
                comp_clubs
                + [
                    cid
                    for f in comp_fixtures
                    for cid in (str(f["home"]["id"]), str(f["away"]["id"]))
                ]
            )
        )
        standings = _compute_standings(comp_fixtures, standings_clubs, now_utc)
        for cid in comp_clubs:
            club_fixtures = current_matches_by_club.get(cid, [])
            finished = sorted(
                [f for f in club_fixtures if f["status"] == "finished" and f["result"] is not None],
                key=lambda f: (f["kickoff_utc"] or "", f["matchweek"], f["id"]),
                reverse=True,
            )
            last_5: list[str] = []
            for f in finished[:5]:
                is_home = f["home"]["id"] == cid
                gf = f["result"]["home"] if is_home else f["result"]["away"]
                ga = f["result"]["away"] if is_home else f["result"]["home"]
                last_5.append("W" if gf > ga else ("D" if gf == ga else "L"))

            upcoming = sorted(
                [f for f in club_fixtures if f["status"] in {"scheduled", "postponed"}],
                key=lambda f: (
                    f["kickoff_utc"] is None,
                    f["kickoff_utc"] or "",
                    f["matchweek"],
                    f["id"],
                ),
            )[:3]

            db_id_by_export_id: dict[str, str] = {
                str(meta["fixture"]["id"]): db_mid for db_mid, meta in current_match_meta.items()
            }
            next_entries: list[dict[str, Any]] = []
            for f in upcoming:
                db_mid = db_id_by_export_id.get(str(f["id"]))
                pred_obj = predictions_by_db_match.get(db_mid) if db_mid else None
                preview: dict[str, Any] | None = None
                if pred_obj is not None:
                    preview = {
                        "predicted_score": pred_obj["predicted_score"],
                        "probabilities": pred_obj["probabilities"],
                        "confidence": pred_obj["confidence"],
                    }
                next_entries.append({"fixture": f, "prediction_preview": preview})

            club_payload = {
                "schema_version": 1,
                "profile": club_profile_by_id[cid],
                "season": contract_cur_season,
                "standing": standings.get(cid),
                "last_5_form": last_5,
                "next_fixtures": next_entries,
                "recent_results": finished,
            }
            _write_json(exports_dir / "club" / f"{cid}.json", club_payload)
            written["clubs"] += 1

    # 7. Export match/{id}.json for detail seasons (2026-27)
    for db_match_id, info in current_match_meta.items():
        fixture = info["fixture"]
        h_id = info["home_id"]
        a_id = info["away_id"]

        # Load real ESPN match events
        ev_rows = store.conn.execute(
            """
            SELECT club_id, minute, minute_added, event_type,
                   player_id, player_name, related_player_id, related_player_name
            FROM match_events
            WHERE match_id = ?
            ORDER BY minute ASC, minute_added ASC, event_id ASC
            """,
            (db_match_id,),
        ).fetchall()

        contract_events: list[dict[str, Any]] = []
        for er in ev_rows:
            ev_club = str(er["club_id"]) if er["club_id"] else None
            if ev_club == h_id:
                side = "home"
            elif ev_club == a_id:
                side = "away"
            else:
                continue
            raw_min = max(0, int(er["minute"]))
            raw_add = max(0, int(er["minute_added"]))
            if raw_min > 90:
                minute = 90
                added_time: int | None = (raw_min - 90) + raw_add
            else:
                minute = raw_min
                added_time = raw_add if raw_add > 0 else None

            p1 = (
                {
                    "id": sanitize_contract_id(str(er["player_id"])),
                    "name": str(er["player_name"]).strip(),
                }
                if er["player_id"] and er["player_name"] and str(er["player_name"]).strip()
                else None
            )
            p2 = (
                {
                    "id": sanitize_contract_id(str(er["related_player_id"])),
                    "name": str(er["related_player_name"]).strip(),
                }
                if er["related_player_id"]
                and er["related_player_name"]
                and str(er["related_player_name"]).strip()
                else None
            )
            et = str(er["event_type"])
            if et in {"goal", "penalty_goal", "own_goal"}:
                gtype = (
                    "penalty"
                    if et == "penalty_goal"
                    else ("own_goal" if et == "own_goal" else "regular")
                )
                contract_events.append(
                    {
                        "type": "goal",
                        "team": side,
                        "minute": minute,
                        "added_time": added_time,
                        "player": p1,
                        "goal_type": gtype,
                    }
                )
            elif et in {"yellow_card", "red_card"}:
                contract_events.append(
                    {
                        "type": "card",
                        "team": side,
                        "minute": minute,
                        "added_time": added_time,
                        "player": p1,
                        "card": "red" if et == "red_card" else "yellow",
                    }
                )
            elif et == "substitution":
                contract_events.append(
                    {
                        "type": "substitution",
                        "team": side,
                        "minute": minute,
                        "added_time": added_time,
                        "player_in": p1,
                        "player_out": p2,
                    }
                )

        if fixture["status"] == "finished" and contract_events:
            events_block: dict[str, Any] = {"availability": "available", "values": contract_events}
        elif fixture["status"] == "finished":
            events_block = {"availability": "partial", "values": []}
        else:
            events_block = {"availability": "unavailable", "values": None}

        # Deduplicated inferred injuries/suspensions for this matchup
        inj_vals = [{"player": p, "team": "home"} for p in injuries_by_club.get(h_id, [])] + [
            {"player": p, "team": "away"} for p in injuries_by_club.get(a_id, [])
        ]
        susp_vals = [{"player": p, "team": "home"} for p in suspensions_by_club.get(h_id, [])] + [
            {"player": p, "team": "away"} for p in suspensions_by_club.get(a_id, [])
        ]

        pred_block = predictions_by_db_match.get(db_match_id)
        pva_block: dict[str, Any] | None = None
        if fixture["status"] == "finished" and pred_block is not None:
            pva_block = pva_by_db_match.get(db_match_id)
            if pva_block is None:
                # Contract invariant: finished match with prediction requires evaluation
                pred_block = None

        match_payload = {
            "schema_version": 1,
            "schema_minor_version": 1,
            **fixture,
            "events": events_block,
            "observations": {
                "shot_xg": {"availability": "unavailable", "values": None},
                "player_xg": {"availability": "unavailable", "values": None},
                "player_xa": {"availability": "unavailable", "values": None},
                "injuries": {"availability": "estimated", "values": inj_vals},
                "suspensions": {"availability": "estimated", "values": susp_vals},
            },
            "prediction": pred_block,
            "prediction_vs_actual": pva_block,
        }
        _write_json(exports_dir / "match" / f"{fixture['id']}.json", match_payload)
        written["matches"] += 1

    # 8. Export accuracy.json from evaluations table
    accuracy_payload = build_accuracy_payload(store, generated_at=now_utc)
    _write_json(exports_dir / "accuracy.json", accuracy_payload)
    written["accuracy"] = 1

    # 9. Export model-card.json when walk-forward backtest data is available (zero odds)
    resolved_card = (
        model_card
        if model_card is not None
        else build_or_load_model_card(store, generated_at=now_utc)
    )
    if resolved_card is not None:
        _write_json(exports_dir / "model-card.json", resolved_card)
        written["model_card"] = 1

    logger.info("Exported static JSON artifacts to %s: %s", exports_dir, written)
    return written
