"""Entity reconciliation engine for clubs, matches, and players + unmatched-entities reporting."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from touchline.config import COMPETITIONS_BY_ID
from touchline.db.store import TouchlineStore
from touchline.reconciliation.canonical_clubs import (
    AMBIGUOUS_ROOTS,
    CANONICAL_CLUBS,
    CANONICAL_CLUBS_BY_ID,
    normalize_text,
    strip_club_boilerplate,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UnmatchedClubRecord:
    source: str
    competition_id: str
    country_code: str
    raw_name: str
    normalized_name: str
    context: str


@dataclass(frozen=True)
class UnmatchedMatchRecord:
    source: str
    source_match_id: str
    competition_id: str
    season_id: str
    match_date: str
    home_team: str
    away_team: str
    reason: str


@dataclass
class ReconciliationReport:
    generated_at_utc: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    resolved_club_hits: int = 0
    resolved_tier2_dynamic_clubs: int = 0
    resolved_match_hits: int = 0
    unmatched_clubs: list[UnmatchedClubRecord] = field(default_factory=list)
    unmatched_matches: list[UnmatchedMatchRecord] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def record_unmatched_club(self, rec: UnmatchedClubRecord) -> None:
        if rec not in self.unmatched_clubs:
            self.unmatched_clubs.append(rec)
            logger.warning(
                "[reconcile] UNMATCHED CLUB source=%s comp=%s raw=%r (norm=%r) context=%s",
                rec.source,
                rec.competition_id,
                rec.raw_name,
                rec.normalized_name,
                rec.context,
            )

    def record_unmatched_match(self, rec: UnmatchedMatchRecord) -> None:
        self.unmatched_matches.append(rec)
        logger.warning(
            "[reconcile] UNMATCHED MATCH source=%s id=%s %s %s %s vs %s (%s)",
            rec.source,
            rec.source_match_id,
            rec.competition_id,
            rec.season_id,
            rec.home_team,
            rec.away_team,
            rec.reason,
        )

    @property
    def has_blocking_gaps(self) -> bool:
        return bool(self.unmatched_clubs or self.unmatched_matches)

    def to_dict(self) -> dict[str, Any]:
        return {
            "generated_at_utc": self.generated_at_utc,
            "resolved_club_hits": self.resolved_club_hits,
            "resolved_tier2_dynamic_clubs": self.resolved_tier2_dynamic_clubs,
            "resolved_match_hits": self.resolved_match_hits,
            "unmatched_club_count": len(self.unmatched_clubs),
            "unmatched_match_count": len(self.unmatched_matches),
            "unmatched_clubs": [r.__dict__ for r in self.unmatched_clubs],
            "unmatched_matches": [r.__dict__ for r in self.unmatched_matches],
            "warnings": self.warnings,
        }


def canonical_match_id(
    competition_id: str, season_id: str, home_club_id: str, away_club_id: str
) -> str:
    """Deterministic canonical match ID unique per league fixture in a season."""
    return f"{competition_id}:{season_id}:{home_club_id}:vs:{away_club_id}"


class EntityReconciler:
    """Country-scoped, anti-collision club, match, and player reconciler."""

    def __init__(self, store: TouchlineStore) -> None:
        self._store = store
        self.report = ReconciliationReport()
        # Lookup indexes: (country_code, normalized_alias) -> club_id
        self._exact_index: dict[tuple[str, str], str] = {}
        self._stripped_index: dict[tuple[str, str], str] = {}
        self._global_unique_index: dict[str, str | None] = {}
        self._build_indexes()

    def _build_indexes(self) -> None:
        for spec in CANONICAL_CLUBS:
            all_names = (spec.canonical_name, spec.short_name) + spec.aliases
            for raw in all_names:
                norm = normalize_text(raw)
                if not norm:
                    continue
                key = (spec.country_code, norm)
                if key in self._exact_index and self._exact_index[key] != spec.club_id:
                    raise ValueError(
                        f"Duplicate canonical alias collision for {key}: "
                        f"{self._exact_index[key]} vs {spec.club_id}"
                    )
                self._exact_index[key] = spec.club_id

                # Global exact lookup (mark None if ambiguous across countries, e.g. 'brest')
                if norm not in self._global_unique_index:
                    self._global_unique_index[norm] = spec.club_id
                elif self._global_unique_index[norm] != spec.club_id:
                    self._global_unique_index[norm] = None

                stripped = strip_club_boilerplate(norm)
                if stripped and stripped not in AMBIGUOUS_ROOTS:
                    skey = (spec.country_code, stripped)
                    if skey not in self._stripped_index:
                        self._stripped_index[skey] = spec.club_id
                    elif self._stripped_index[skey] != spec.club_id:
                        # Ambiguous after stripping -> remove from stripped index!
                        self._stripped_index[skey] = ""

    def seed_canonical_clubs(self) -> None:
        """Populate clubs and club_aliases tables idempotently from the canonical registry."""
        with self._store.transaction():
            for spec in CANONICAL_CLUBS:
                self._store.upsert_club(
                    club_id=spec.club_id,
                    canonical_name=spec.canonical_name,
                    short_name=spec.short_name,
                    tla=spec.tla,
                    country_code=spec.country_code,
                    primary_competition_id=spec.primary_competition_id,
                    primary_color=spec.primary_color,
                    is_active_v1=spec.is_active_v1,
                )
                # Source + canonical aliases
                for alias in (spec.canonical_name, spec.short_name) + spec.aliases:
                    norm = normalize_text(alias)
                    if norm:
                        self._store.upsert_club_alias(
                            club_id=spec.club_id,
                            alias=alias,
                            normalized_alias=norm,
                            alias_type="source",
                        )
                # TLA code alias (e.g. 'RMA', 'PSG', 'BVB')
                tla_norm = normalize_text(spec.tla)
                if tla_norm:
                    self._store.upsert_club_alias(
                        club_id=spec.club_id,
                        alias=spec.tla,
                        normalized_alias=tla_norm,
                        alias_type="code",
                    )
                # Fan search aliases (e.g. 'real', 'madrid', 'bayern', 'spurs')
                for salias in spec.search_aliases:
                    norm = normalize_text(salias)
                    if norm:
                        self._store.upsert_club_alias(
                            club_id=spec.club_id,
                            alias=salias,
                            normalized_alias=norm,
                            alias_type="search",
                        )

    def resolve_club_id(
        self,
        *,
        raw_name: str,
        competition_id: str,
        source: str,
        source_club_key: str | None = None,
        allow_create_tier2: bool = False,
        allow_create_european: bool = False,
        short_name: str | None = None,
        tla: str | None = None,
        primary_color: str | None = None,
        crest_url: str | None = None,
        mark_active_v1: bool = False,
        persist_mapping: bool = True,
        context: str = "",
    ) -> str | None:
        """Resolve an external club string to its canonical club_id without fuzzy collisions."""
        comp = COMPETITIONS_BY_ID[competition_id]
        country = comp.country_code
        source_key = source_club_key or f"{country}:{raw_name.strip()}"

        # 1. Existing persisted source mapping
        if persist_mapping:
            row = self._store.conn.execute(
                "SELECT club_id FROM club_source_map WHERE source = ? AND source_club_key = ?",
                (source, source_key),
            ).fetchone()
            if row is not None:
                self.report.resolved_club_hits += 1
                return str(row["club_id"])

        norm = normalize_text(raw_name)
        club_id: str | None = None

        # 2. Exact country-scoped canonical/alias lookup
        if (country, norm) in self._exact_index:
            club_id = self._exact_index[(country, norm)]

        # 2b. Pan-European (UEFA) global exact lookup across Top-5 canonical & persisted aliases
        if club_id is None and comp.competition_type == "european_cup" and norm:
            global_hit = self._global_unique_index.get(norm)
            if global_hit:
                club_id = global_hit
            else:
                alias_row = self._store.conn.execute(
                    """
                    SELECT c.club_id
                    FROM club_aliases ca
                    JOIN clubs c ON c.club_id = ca.club_id
                    WHERE ca.normalized_alias = ?
                    ORDER BY
                        c.is_active_v1 DESC,
                        CASE WHEN c.country_code != 'EUR' THEN 0 ELSE 1 END
                    LIMIT 1
                    """,
                    (norm,),
                ).fetchone()
                if alias_row is not None:
                    club_id = str(alias_row["club_id"])

        # 3. Safe boilerplate-stripped exact lookup (anti-collision guarded)
        if club_id is None and norm not in AMBIGUOUS_ROOTS:
            stripped = strip_club_boilerplate(norm)
            if stripped:
                cand = self._stripped_index.get((country, stripped))
                if cand:
                    club_id = cand

        # 4. Tier-2-only dynamic club creation for Elo history (never pollutes Tier 1)
        if club_id is None and allow_create_tier2 and comp.tier == 2 and norm:
            slug = norm.replace(" ", "-")
            club_id = f"t2-{country.lower()}-{slug}"
            auto_tla = "".join(w[0] for w in norm.split()[:3]).upper().ljust(3, "X")[:3]
            self._store.upsert_club(
                club_id=club_id,
                canonical_name=raw_name.strip(),
                short_name=raw_name.strip(),
                tla=auto_tla,
                country_code=country,
                primary_competition_id=competition_id,
                primary_color="#64748B",
                is_active_v1=False,
            )
            self._store.upsert_club_alias(
                club_id=club_id,
                alias=raw_name.strip(),
                normalized_alias=norm,
                alias_type="historical",
            )
            self._exact_index[(country, norm)] = club_id
            self.report.resolved_tier2_dynamic_clubs += 1

        # 4b. UEFA pan-European club creation for non-Top-5 participating clubs
        if (
            club_id is None
            and allow_create_european
            and comp.competition_type == "european_cup"
            and norm
        ):
            slug = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")
            if slug:
                club_id = slug
                clean_name = raw_name.strip()
                clean_short = (short_name or clean_name).strip()
                clean_tla = (
                    tla.strip().upper()[:4]
                    if tla and tla.strip()
                    else "".join(w[0] for w in norm.split()[:3]).upper().ljust(3, "X")[:3]
                )
                existing_club = self._store.conn.execute(
                    """
                    SELECT club_id, primary_competition_id, is_active_v1
                    FROM clubs
                    WHERE club_id = ?
                    """,
                    (club_id,),
                ).fetchone()
                if existing_club is None:
                    self._store.upsert_club(
                        club_id=club_id,
                        canonical_name=clean_name,
                        short_name=clean_short,
                        tla=clean_tla,
                        country_code="EUR",
                        primary_competition_id=competition_id,
                        primary_color=primary_color or "#475569",
                        crest_url=crest_url,
                        is_active_v1=mark_active_v1,
                    )
                elif mark_active_v1 and int(existing_club["is_active_v1"]) == 0:
                    self._store.conn.execute(
                        """
                        UPDATE clubs
                        SET is_active_v1 = 1,
                            primary_competition_id = COALESCE(primary_competition_id, ?),
                            primary_color = COALESCE(?, primary_color),
                            crest_url = COALESCE(?, crest_url)
                        WHERE club_id = ?
                        """,
                        (competition_id, primary_color, crest_url, club_id),
                    )
                for al in {clean_name, clean_short, clean_tla}:
                    al_norm = normalize_text(al)
                    if al_norm:
                        self._store.upsert_club_alias(
                            club_id=club_id,
                            alias=al,
                            normalized_alias=al_norm,
                            alias_type="source",
                        )
                self._exact_index[(country, norm)] = club_id

        if club_id is not None:
            if persist_mapping:
                self._store.upsert_club_source_map(
                    source=source,
                    source_club_key=source_key,
                    club_id=club_id,
                    source_name=raw_name.strip(),
                )
            self.report.resolved_club_hits += 1
            return club_id

        self.report.record_unmatched_club(
            UnmatchedClubRecord(
                source=source,
                competition_id=competition_id,
                country_code=country,
                raw_name=raw_name,
                normalized_name=norm,
                context=context,
            )
        )
        return None

    def resolve_or_create_player(
        self,
        *,
        source: str,
        source_player_id: str,
        player_name: str,
        club_id: str,
        position: str | None = None,
        jersey_number: int | None = None,
    ) -> str:
        """Resolve a player via source ID or (club_id, normalized_name), creating if new."""
        row = self._store.conn.execute(
            "SELECT player_id FROM player_source_map WHERE source = ? AND source_player_id = ?",
            (source, source_player_id),
        ).fetchone()
        if row is not None:
            pid = str(row["player_id"])
            self._store.upsert_player(
                player_id=pid,
                canonical_name=player_name.strip(),
                normalized_name=normalize_text(player_name),
                current_club_id=club_id,
                primary_position=position,
                jersey_number=jersey_number,
            )
            return pid

        norm = normalize_text(player_name)
        existing = self._store.conn.execute(
            "SELECT player_id FROM players WHERE current_club_id = ? AND normalized_name = ?",
            (club_id, norm),
        ).fetchone()
        pid = str(existing["player_id"]) if existing else f"{source}-{source_player_id}"
        self._store.upsert_player(
            player_id=pid,
            canonical_name=player_name.strip(),
            normalized_name=norm,
            current_club_id=club_id,
            primary_position=position,
            jersey_number=jersey_number,
        )
        self._store.upsert_player_source_map(
            source=source,
            source_player_id=source_player_id,
            player_id=pid,
            source_name=player_name.strip(),
        )
        return pid

    def audit_known_collision_traps(self) -> list[dict[str, Any]]:
        """Explicitly verify all Phase 0 collision traps resolve cleanly without cross-bleeding."""
        trap_cases: list[tuple[str, str, str, str]] = [
            # (label, competition_id, raw_name, expected_club_id)
            ("Paris FC (Ligue 1)", "fra-ligue-1", "Paris FC", "paris-fc"),
            ("Paris SG (FDCU)", "fra-ligue-1", "Paris SG", "paris-sg"),
            (
                "Paris Saint-Germain FC (openfootball)",
                "fra-ligue-1",
                "Paris Saint-Germain FC",
                "paris-sg",
            ),
            ("AC Milan (ESPN/openfootball)", "ita-serie-a", "AC Milan", "ac-milan"),
            ("Milan (FDCU)", "ita-serie-a", "Milan", "ac-milan"),
            (
                "FC Internazionale Milano (openfootball)",
                "ita-serie-a",
                "FC Internazionale Milano",
                "inter-milan",
            ),
            ("Internazionale (ESPN)", "ita-serie-a", "Internazionale", "inter-milan"),
            ("Inter (FDCU)", "ita-serie-a", "Inter", "inter-milan"),
            ("FC Cologne (ESPN exonym)", "ger-bundesliga", "FC Cologne", "fc-koln"),
            ("1. FC Köln (openfootball)", "ger-bundesliga", "1. FC Köln", "fc-koln"),
            ("FC Koln (FDCU)", "ger-bundesliga", "FC Koln", "fc-koln"),
            (
                "Deportivo A Coruña (FotMob Galician)",
                "esp-la-liga",
                "Deportivo A Coruña",
                "deportivo-la-coruna",
            ),
            ("La Coruna (FDCU)", "esp-la-liga", "La Coruna", "deportivo-la-coruna"),
            (
                "RC Deportivo La Coruña (openfootball)",
                "esp-la-liga",
                "RC Deportivo La Coruña",
                "deportivo-la-coruna",
            ),
            ("Deportivo (ESPN)", "esp-la-liga", "Deportivo", "deportivo-la-coruna"),
            (
                "Deportivo Alavés (distinct club!)",
                "esp-la-liga",
                "Deportivo Alavés",
                "deportivo-alaves",
            ),
            ("Alaves (FDCU)", "esp-la-liga", "Alaves", "deportivo-alaves"),
        ]
        results: list[dict[str, Any]] = []
        for label, comp_id, raw_name, expected in trap_cases:
            resolved = self.resolve_club_id(
                raw_name=raw_name,
                competition_id=comp_id,
                source="trap_audit",
                source_club_key=f"audit:{comp_id}:{raw_name}",
                persist_mapping=False,
                context="trap_audit",
            )
            results.append(
                {
                    "trap": label,
                    "raw_name": raw_name,
                    "expected_club_id": expected,
                    "resolved_club_id": resolved,
                    "canonical_name": CANONICAL_CLUBS_BY_ID[resolved].canonical_name
                    if resolved and resolved in CANONICAL_CLUBS_BY_ID
                    else None,
                    "passed": resolved == expected,
                }
            )
        return results

    def write_reports(self, docs_dir: Path, db_counts: dict[str, int]) -> tuple[Path, Path]:
        """Write Markdown and JSON reconciliation reports under /docs."""
        docs_dir.mkdir(parents=True, exist_ok=True)
        trap_audit = self.audit_known_collision_traps()
        payload = self.report.to_dict()
        payload["known_collision_traps_audit"] = trap_audit
        payload["database_table_counts"] = db_counts

        json_path = docs_dir / "reconciliation-report.json"
        json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

        lines = [
            "# Phase 1 Entity Reconciliation & Unmatched-Entities Report",
            "",
            f"- **Generated (UTC)**: `{self.report.generated_at_utc}`",
            f"- **Resolved club lookups**: `{self.report.resolved_club_hits}`",
            f"- **Dynamic Tier-2 Elo-only clubs**: `{self.report.resolved_tier2_dynamic_clubs}`",
            f"- **Resolved matches**: `{self.report.resolved_match_hits}`",
            f"- **Unmatched clubs (Tier 1 blocking)**: `{len(self.report.unmatched_clubs)}`",
            f"- **Unmatched matches (blocking)**: `{len(self.report.unmatched_matches)}`",
            "",
            "## Known Collision Traps Audit",
            "",
            "| Case | Input String | Expected Canonical ID | Resolved ID | Status |",
            "|---|---|---|---|---|",
        ]
        for row in trap_audit:
            mark = "PASS" if row["passed"] else "FAIL"
            lines.append(
                f"| {row['trap']} | `{row['raw_name']}` | `{row['expected_club_id']}` "
                f"| `{row['resolved_club_id']}` | **{mark}** |"
            )

        lines.extend(["", "## Unmatched Clubs", ""])
        if not self.report.unmatched_clubs:
            lines.append("None (0 unmatched clubs across all Tier-1 sources and seasons).")
        else:
            lines.append("| Source | Competition | Raw Name | Normalized | Context |")
            lines.append("|---|---|---|---|---|")
            for uc in self.report.unmatched_clubs:
                lines.append(
                    f"| `{uc.source}` | `{uc.competition_id}` | `{uc.raw_name}` "
                    f"| `{uc.normalized_name}` | `{uc.context}` |"
                )

        lines.extend(["", "## Unmatched Matches", ""])
        if not self.report.unmatched_matches:
            lines.append("None (0 unmatched league matches).")
        else:
            lines.append("| Source | Match ID | Competition | Season | Date | Fixture | Reason |")
            lines.append("|---|---|---|---|---|---|---|")
            for um in self.report.unmatched_matches[:50]:
                lines.append(
                    f"| `{um.source}` | `{um.source_match_id}` | `{um.competition_id}` "
                    f"| `{um.season_id}` | `{um.match_date}` | {um.home_team} vs {um.away_team} "
                    f"| {um.reason} |"
                )

        lines.extend(["", "## Database Row Counts", "", "| Table | Rows |", "|---|---:|"])
        for tbl, cnt in db_counts.items():
            lines.append(f"| `{tbl}` | {cnt:,} |")

        md_path = docs_dir / "reconciliation-report.md"
        md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return md_path, json_path
