"""Unit tests for scorer/minute allocation and MatchFeaturePack assembly."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest
from touchline.db.store import TouchlineStore
from touchline.models.dixon_coles import MatchPrediction
from touchline.models.feature_pack import build_match_feature_pack
from touchline.models.form_rating import AppearanceRecord, compute_form_ratings
from touchline.models.metrics import OutcomeProbs
from touchline.models.probable_xi import AbsenceRecord, ClubMatchHistory, build_probable_xi
from touchline.models.scorer_allocator import (
    GoalEventTiming,
    allocate_match_scenario,
    build_scorer_candidates,
    compute_minute_bucket_profile,
    effective_minute_to_contract,
)
from touchline.reconciliation.matcher import EntityReconciler


def _club_squad_apps(
    club_id: str,
    *,
    star_goals_per_match: int = 2,
    n_matches: int = 5,
) -> tuple[list[ClubMatchHistory], list[AppearanceRecord]]:
    squad = [
        (f"{club_id}-gk", f"{club_id} GK", "GK", 1, True),
        (f"{club_id}-lb", f"{club_id} LB", "DF", 3, True),
        (f"{club_id}-lcb", f"{club_id} LCB", "DF", 6, True),
        (f"{club_id}-rcb", f"{club_id} RCB", "DF", 5, True),
        (f"{club_id}-rb", f"{club_id} RB", "DF", 2, True),
        (f"{club_id}-ldm", f"{club_id} LDM", "MF", 8, True),
        (f"{club_id}-rdm", f"{club_id} RDM", "MF", 4, True),
        (f"{club_id}-lw", f"{club_id} LW", "MF", 11, True),
        (f"{club_id}-cam", f"{club_id} CAM", "MF", 10, True),
        (f"{club_id}-rw", f"{club_id} RW", "MF", 7, True),
        (f"{club_id}-st", f"{club_id} Striker", "FW", 9, True),
        (f"{club_id}-sub-fw", f"{club_id} SuperSub", "FW", 9, False),
        (f"{club_id}-sub-mf", f"{club_id} BenchMF", "MF", 10, False),
    ]
    history: list[ClubMatchHistory] = []
    apps: list[AppearanceRecord] = []
    for i in range(n_matches):
        dt = (date(2026, 9, 5) + timedelta(days=7 * i)).isoformat()
        mid = f"{club_id}-m-{i}"
        history.append(ClubMatchHistory(match_id=mid, match_date=dt, formation="4-2-3-1"))
        for pid, name, pos, fp, starter in squad:
            is_st = pid.endswith("-st")
            is_cam = pid.endswith("-cam")
            is_sub_fw = pid.endswith("-sub-fw")
            apps.append(
                AppearanceRecord(
                    match_id=mid,
                    match_date=dt,
                    player_id=pid,
                    player_name=name,
                    club_id=club_id,
                    position=pos,
                    primary_position=pos,
                    formation_place=fp if starter else None,
                    started=starter,
                    minutes_played=90 if starter else 22,
                    goals=star_goals_per_match if is_st else (1 if is_cam and i % 2 == 0 else 0),
                    assists=1 if is_cam else 0,
                    shots=5 if is_st else (3 if is_cam or is_sub_fw else 1 if pos == "MF" else 0),
                    shots_on_target=3 if is_st else (2 if is_cam or is_sub_fw else 0),
                    yellow_cards=0,
                    red_cards=0,
                    fouls_committed=1,
                    fouls_suffered=1,
                    saves=3 if pos == "GK" else 0,
                    goals_conceded=1 if pos == "GK" else 0,
                    team_goals_for=2,
                    team_goals_against=1,
                )
            )
    return history, apps


def test_effective_minute_to_contract_boundaries() -> None:
    assert effective_minute_to_contract(1) == (1, None)
    assert effective_minute_to_contract(45) == (45, None)
    assert effective_minute_to_contract(90) == (90, None)
    assert effective_minute_to_contract(91) == (90, 1)
    assert effective_minute_to_contract(95) == (90, 5)
    assert effective_minute_to_contract(120) == (90, 5)


def test_minute_bucket_profile_shrinkage_and_non_leakage() -> None:
    # 30 late goals (85') before cutoff + 50 early goals (5') ON/AFTER cutoff (must be ignored!)
    events = [
        GoalEventTiming("eng-premier-league", "2026-10-01", "arsenal", "chelsea", 85, 0)
        for _ in range(30)
    ] + [
        GoalEventTiming("eng-premier-league", "2026-11-28", "arsenal", "chelsea", 5, 0)
        for _ in range(50)
    ]
    buckets = compute_minute_bucket_profile(
        events,
        competition_id="eng-premier-league",
        scoring_club_id="arsenal",
        conceding_club_id="chelsea",
        as_of_date="2026-11-28",
    )
    assert sum(buckets) == pytest.approx(1.0, abs=1e-9)
    # Late bucket (index 5: 76-95) must strongly dominate early bucket (index 0: 1-15)
    assert buckets[5] > 0.35
    assert buckets[5] > buckets[0] * 2.0


@pytest.mark.parametrize("score", [(0, 0), (1, 0), (2, 1), (3, 2), (4, 0)])
def test_allocator_coherence_across_scorelines_and_determinism(score: tuple[int, int]) -> None:
    h_hist, h_apps = _club_squad_apps("arsenal", star_goals_per_match=2)
    a_hist, a_apps = _club_squad_apps("chelsea", star_goals_per_match=1)
    all_apps = h_apps + a_apps
    ratings = compute_form_ratings(all_apps, as_of_date="2026-11-28")

    h_xi = build_probable_xi(
        club_id="arsenal",
        match_history=h_hist,
        club_appearances=h_apps,
        absences=[],
        form_ratings=ratings,
        as_of_date="2026-11-28",
    )
    a_xi = build_probable_xi(
        club_id="chelsea",
        match_history=a_hist,
        club_appearances=a_apps,
        absences=[],
        form_ratings=ratings,
        as_of_date="2026-11-28",
    )

    s1 = allocate_match_scenario(
        match_id="PL_2026-2027_arsenal_vs_chelsea",
        home_club_id="arsenal",
        away_club_id="chelsea",
        competition_id="eng-premier-league",
        predicted_score=score,
        home_expected_goals=1.95,
        away_expected_goals=1.10,
        home_lineup=h_xi,
        away_lineup=a_xi,
        home_appearances=h_apps,
        away_appearances=a_apps,
        home_absences=[],
        away_absences=[],
        form_ratings=ratings,
        goal_timings=[],
        as_of_date="2026-11-28",
    )
    s2 = allocate_match_scenario(
        match_id="PL_2026-2027_arsenal_vs_chelsea",
        home_club_id="arsenal",
        away_club_id="chelsea",
        competition_id="eng-premier-league",
        predicted_score=score,
        home_expected_goals=1.95,
        away_expected_goals=1.10,
        home_lineup=h_xi,
        away_lineup=a_xi,
        home_appearances=h_apps,
        away_appearances=a_apps,
        home_absences=[],
        away_absences=[],
        form_ratings=ratings,
        goal_timings=[],
        as_of_date="2026-11-28",
    )

    s1.verify_coherence()
    assert s1.events == s2.events  # Deterministic given match_id + score
    assert sum(1 for e in s1.events if e.team == "home") == score[0]
    assert sum(1 for e in s1.events if e.team == "away") == score[1]
    assert all(e.position != "GK" for e in s1.events)
    assert all(1 <= e.effective_minute <= 95 for e in s1.events)
    assert all(1 <= e.minute <= 90 for e in s1.events)
    # Any player scoring multiple goals must have non-increasing confidence chronologically
    last_conf_by_player: dict[str, float] = {}
    for ev in s1.events:
        if ev.player_id in last_conf_by_player:
            assert ev.confidence <= last_conf_by_player[ev.player_id]
        last_conf_by_player[ev.player_id] = ev.confidence


def test_suspended_striker_excluded_and_bench_sub_late_window() -> None:
    h_hist, h_apps = _club_squad_apps("arsenal", star_goals_per_match=3)
    ratings = compute_form_ratings(h_apps, as_of_date="2026-11-28")
    absences = [AbsenceRecord("arsenal", "arsenal-st", "suspension", "estimated")]

    h_xi = build_probable_xi(
        club_id="arsenal",
        match_history=h_hist,
        club_appearances=h_apps,
        absences=absences,
        form_ratings=ratings,
        as_of_date="2026-11-28",
    )
    cands = build_scorer_candidates(
        club_id="arsenal",
        team_expected_goals=2.1,
        lineup=h_xi,
        club_appearances=h_apps,
        absences=absences,
        form_ratings=ratings,
        as_of_date="2026-11-28",
    )
    cand_ids = {c.player_id for c in cands}
    assert "arsenal-st" not in cand_ids
    assert sum(c.expected_goal_share for c in cands) == pytest.approx(1.0, abs=1e-2)

    bench_cands = [c for c in cands if not c.is_starter]
    assert bench_cands
    for bc in bench_cands:
        assert bc.active_window[0] >= 55
        assert bc.active_window[1] == 95


def test_match_feature_pack_end_to_end_and_no_odds_leak(tmp_path: Path) -> None:
    store = TouchlineStore(tmp_path / "fp.sqlite")
    store.init_schema()
    rec = EntityReconciler(store)
    rec.seed_canonical_clubs()

    # Seed two completed PL matches + one upcoming fixture + offline odds (must NEVER leak)
    with store.transaction():
        store.upsert_match(
            match_id="eng-premier-league:2026-27:arsenal:vs:chelsea",
            competition_id="eng-premier-league",
            competition_type="league",
            season_id="2026-27",
            matchweek=1,
            kickoff_utc="2026-11-01T15:00:00Z",
            match_date="2026-11-01",
            status="FINISHED",
            home_club_id="arsenal",
            away_club_id="chelsea",
            home_goals=2,
            away_goals=0,
            venue="Emirates Stadium",
            home_formation="4-2-3-1",
            away_formation="4-2-3-1",
        )
        store.upsert_match_team_stats(
            match_id="eng-premier-league:2026-27:arsenal:vs:chelsea",
            club_id="arsenal",
            is_home=True,
            stats_source="football_data_co_uk",
            xg=1.92,
            xg_source="football_data_co_uk",
        )
        store.upsert_match_team_stats(
            match_id="eng-premier-league:2026-27:arsenal:vs:chelsea",
            club_id="chelsea",
            is_home=False,
            stats_source="football_data_co_uk",
            xg=0.64,
            xg_source="football_data_co_uk",
        )
        store.upsert_match(
            match_id="eng-premier-league:2026-27:chelsea:vs:arsenal",
            competition_id="eng-premier-league",
            competition_type="league",
            season_id="2026-27",
            matchweek=13,
            kickoff_utc="2026-11-29T16:30:00Z",
            match_date="2026-11-29",
            status="SCHEDULED",
            home_club_id="chelsea",
            away_club_id="arsenal",
            venue="Stamford Bridge",
        )
        store.upsert_offline_odds(
            match_id="eng-premier-league:2026-27:chelsea:vs:arsenal",
            avg_home_odds=2.8,
            avg_draw_odds=3.3,
            avg_away_odds=2.4,
            avg_close_home_odds=2.9,
            avg_close_draw_odds=3.2,
            avg_close_away_odds=2.35,
            avg_over25_odds=1.85,
            avg_under25_odds=1.95,
            source="football_data_co_uk",
        )
        store.upsert_elo_batch(
            [
                ("arsenal", "2026-11-28", 1740.0, "eng-premier-league", 12, "internal_v2"),
                ("chelsea", "2026-11-28", 1660.0, "eng-premier-league", 12, "internal_v2"),
            ]
        )

    _, h_apps = _club_squad_apps("chelsea", n_matches=4)
    _, a_apps = _club_squad_apps("arsenal", n_matches=4)
    all_apps = h_apps + a_apps
    ratings = compute_form_ratings(all_apps, as_of_date="2026-11-29")

    # Provide a deterministic baseline MatchPrediction directly
    pred = MatchPrediction(
        home_club_id="chelsea",
        away_club_id="arsenal",
        probabilities=OutcomeProbs(0.32, 0.27, 0.41),
        home_xg=1.18,
        away_xg=1.52,
        predicted_score=(1, 2),
        top_scorelines=(((1, 2), 0.11), ((1, 1), 0.10)),
        score_grid=((0.0,),),
        rho=-0.04,
        model_name="touchline_hybrid_dc",
        xg_source_used="football_data_co_uk",
        dc_weight_used=0.65,
        xg_weight_used=0.35,
    )

    pack = build_match_feature_pack(
        store,
        match_id="eng-premier-league:2026-27:chelsea:vs:arsenal",
        baseline_prediction=pred,
        all_appearances=all_apps,
        form_ratings=ratings,
        goal_timings=[],
        as_of_date="2026-11-29",
    )
    pack.scenario.verify_coherence()
    assert pack.home.club_id == "chelsea"
    assert pack.away.club_id == "arsenal"
    assert pack.away.league_position == 1
    assert pack.home.recent_xg_for_avg == pytest.approx(0.64)
    assert pack.away.recent_xg_for_avg == pytest.approx(1.92)
    assert pack.head_to_head.meetings_count == 1
    assert pack.head_to_head.away_club_wins == 1
    assert len(pack.inputs_hash) == 64

    prompt_json = str(pack.to_llm_prompt_dict()).lower()
    assert "odds" not in prompt_json
    assert "2.35" not in prompt_json

    store.close()
