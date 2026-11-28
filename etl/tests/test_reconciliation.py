"""Entity reconciliation tests covering Phase 0 collision traps and fan search aliases."""

from __future__ import annotations

from pathlib import Path

import pytest
from touchline.db.store import TouchlineStore
from touchline.reconciliation.canonical_clubs import (
    CANONICAL_CLUBS,
    normalize_text,
    strip_club_boilerplate,
)
from touchline.reconciliation.matcher import EntityReconciler, canonical_match_id


@pytest.fixture()
def reconciler(tmp_path: Path) -> EntityReconciler:
    store = TouchlineStore(tmp_path / "reconcile.sqlite")
    store.init_schema()
    rec = EntityReconciler(store)
    rec.seed_canonical_clubs()
    return rec


def test_all_known_collision_traps_pass(reconciler: EntityReconciler) -> None:
    audit = reconciler.audit_known_collision_traps()
    assert len(audit) >= 15
    failures = [row for row in audit if not row["passed"]]
    assert not failures, f"Collision trap failures: {failures}"


def test_paris_fc_never_collides_with_psg(reconciler: EntityReconciler) -> None:
    pfc = reconciler.resolve_club_id(
        raw_name="Paris FC", competition_id="fra-ligue-1", source="test"
    )
    psg_1 = reconciler.resolve_club_id(
        raw_name="Paris SG", competition_id="fra-ligue-1", source="test"
    )
    psg_2 = reconciler.resolve_club_id(
        raw_name="Paris Saint-Germain FC", competition_id="fra-ligue-1", source="test"
    )
    assert pfc == "paris-fc"
    assert psg_1 == "paris-sg"
    assert psg_2 == "paris-sg"
    assert pfc != psg_1
    # Ambiguous bare "Paris" must NOT resolve to either club!
    bare = reconciler.resolve_club_id(
        raw_name="Paris", competition_id="fra-ligue-1", source="test", persist_mapping=False
    )
    assert bare is None


def test_ac_milan_never_collides_with_inter(reconciler: EntityReconciler) -> None:
    milan_1 = reconciler.resolve_club_id(
        raw_name="AC Milan", competition_id="ita-serie-a", source="test"
    )
    milan_2 = reconciler.resolve_club_id(
        raw_name="Milan", competition_id="ita-serie-a", source="test"
    )
    inter_1 = reconciler.resolve_club_id(
        raw_name="FC Internazionale Milano", competition_id="ita-serie-a", source="test"
    )
    inter_2 = reconciler.resolve_club_id(
        raw_name="Internazionale", competition_id="ita-serie-a", source="test"
    )
    inter_3 = reconciler.resolve_club_id(
        raw_name="Inter", competition_id="ita-serie-a", source="test"
    )
    assert milan_1 == milan_2 == "ac-milan"
    assert inter_1 == inter_2 == inter_3 == "inter-milan"
    assert milan_1 != inter_1


def test_fc_cologne_maps_to_1_fc_koln(reconciler: EntityReconciler) -> None:
    for variant in ("FC Cologne", "1. FC Köln", "FC Koln", "1. FC Cologne"):
        resolved = reconciler.resolve_club_id(
            raw_name=variant, competition_id="ger-bundesliga", source="test"
        )
        assert resolved == "fc-koln", f"Failed variant: {variant}"


def test_deportivo_la_coruna_vs_alaves(reconciler: EntityReconciler) -> None:
    for variant in ("Deportivo A Coruña", "La Coruna", "RC Deportivo La Coruña", "Deportivo"):
        resolved = reconciler.resolve_club_id(
            raw_name=variant, competition_id="esp-la-liga", source="test"
        )
        assert resolved == "deportivo-la-coruna", f"Failed variant: {variant}"
    for variant in ("Deportivo Alavés", "Alaves", "Alavés"):
        resolved = reconciler.resolve_club_id(
            raw_name=variant, competition_id="esp-la-liga", source="test"
        )
        assert resolved == "deportivo-alaves", f"Failed variant: {variant}"


def test_fan_search_aliases_seeded_for_top_clubs(reconciler: EntityReconciler) -> None:
    conn = reconciler._store.conn

    def search(q: str) -> set[str]:
        nq = normalize_text(q)
        rows = conn.execute(
            """
            SELECT DISTINCT c.club_id
            FROM club_aliases a
            JOIN clubs c ON c.club_id = a.club_id
            WHERE c.is_active_v1 = 1
              AND (a.normalized_alias = ? OR a.normalized_alias LIKE ?)
            """,
            (nq, f"%{nq}%"),
        ).fetchall()
        return {str(r["club_id"]) for r in rows}

    for q in ("real madrid", "madrid", "real", "RMA"):
        assert "real-madrid" in search(q), f"Query {q!r} did not find real-madrid"
    for q in ("Bayern", "Bayern München", "Bayern Munchen"):
        assert "bayern-munich" in search(q)
    for q in ("Man City", "Manchester City"):
        assert "manchester-city" in search(q)
    for q in ("PSG", "Paris Saint-Germain"):
        assert "paris-sg" in search(q)
    for q in ("Inter", "Internazionale"):
        assert "inter-milan" in search(q)


def test_unmatched_tier1_club_flagged_blocking_and_tier2_isolated(
    reconciler: EntityReconciler,
) -> None:
    assert strip_club_boilerplate("paris fc") == ""
    bad = reconciler.resolve_club_id(
        raw_name="Totally Unknown FC",
        competition_id="eng-premier-league",
        source="test",
        allow_create_tier2=False,
    )
    assert bad is None
    assert reconciler.report.has_blocking_gaps is True

    # Tier 2 allows dynamic registration without polluting is_active_v1
    t2 = reconciler.resolve_club_id(
        raw_name="Preston",
        competition_id="eng-championship",
        source="football_data_co_uk",
        allow_create_tier2=True,
    )
    assert t2 == "t2-eng-preston"
    row = reconciler._store.conn.execute(
        "SELECT is_active_v1 FROM clubs WHERE club_id = ?", (t2,)
    ).fetchone()
    assert row is not None and int(row["is_active_v1"]) == 0


def test_active_v1_club_counts_match_top5_leagues() -> None:
    by_comp: dict[str, int] = {}
    for c in CANONICAL_CLUBS:
        if c.is_active_v1 and c.primary_competition_id:
            by_comp[c.primary_competition_id] = by_comp.get(c.primary_competition_id, 0) + 1
    assert by_comp == {
        "eng-premier-league": 20,
        "esp-la-liga": 20,
        "ger-bundesliga": 18,
        "ita-serie-a": 20,
        "fra-ligue-1": 18,
    }
    assert (
        canonical_match_id("eng-premier-league", "2026-27", "arsenal", "coventry-city")
        == "eng-premier-league:2026-27:arsenal:vs:coventry-city"
    )
