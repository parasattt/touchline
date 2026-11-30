"""Unit tests for scorer/minute allocation and MatchFeaturePack assembly."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest
from touchline.db.store import TouchlineStore
from touchline.models.dixon_coles import MatchPrediction
from touchline.models.feature_pack import (
    build_match_feature_pack,
    resolve_player_history_seasons,
)
from touchline.models.form_rating import AppearanceRecord, compute_form_ratings
from touchline.models.metrics import OutcomeProbs
from touchline.models.probable_xi import AbsenceRecord, ClubMatchHistory, build_probable_xi
from touchline.models.scorer_allocator import (
    GoalEventTiming,
    allocate_match_scenario,
    build_scorer_candidates,
    compute_club_goal_timing_profile,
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

    prompt_dict = pack.to_llm_prompt_dict()
    assert "goal_timing_profile" in prompt_dict["home"]
    assert "goal_timing_profile" in prompt_dict["away"]
    assert prompt_dict["home"]["goal_timing_profile"]["buckets"] == [
        "1-15",
        "16-30",
        "31-45",
        "46-60",
        "61-75",
        "76-95",
    ]
    assert prompt_dict["home"]["goal_timing_profile"]["flags"] == []
    prompt_json = str(prompt_dict).lower()
    assert "odds" not in prompt_json
    assert "2.35" not in prompt_json

    store.close()


def test_mw1_zero_appearances_promoted_club_and_h2h_recency_guard(tmp_path: Path) -> None:
    """MW1 never crashes with 0 appearances; promoted clubs get tier-tagged prior_season_summary."""
    import json

    from jsonschema import Draft202012Validator, FormatChecker
    from referencing import Registry, Resource
    from touchline.config import REPO_ROOT
    from touchline.llm.fallback import build_deterministic_fallback
    from touchline.llm.schemas import LlmValidationError, validate_llm_output_against_feature_pack
    from touchline.llm.service import generate_trilingual_prediction

    store = TouchlineStore(tmp_path / "mw1.sqlite")
    store.init_schema()
    EntityReconciler(store).seed_canonical_clubs()

    with store.transaction():
        # Prior season (2025-26): Arsenal in Tier 1 (PL), Coventry City in Tier 2 (E1)
        store.upsert_match(
            match_id="eng-premier-league:2025-26:arsenal:vs:chelsea",
            competition_id="eng-premier-league",
            competition_type="league",
            season_id="2025-26",
            matchweek=38,
            kickoff_utc="2026-05-17T15:00:00Z",
            match_date="2026-05-17",
            status="FINISHED",
            home_club_id="arsenal",
            away_club_id="chelsea",
            home_goals=3,
            away_goals=1,
        )
        store.upsert_match(
            match_id="eng-championship:2025-26:coventry-city:vs:hull-city",
            competition_id="eng-championship",
            competition_type="league",
            season_id="2025-26",
            matchweek=46,
            kickoff_utc="2026-05-03T12:30:00Z",
            match_date="2026-05-03",
            status="FINISHED",
            home_club_id="coventry-city",
            away_club_id="hull-city",
            home_goals=2,
            away_goals=0,
        )
        # Stale H2H meeting (> 5 years old -> MUST be excluded!)
        store.upsert_match(
            match_id="eng-premier-league:2016-17:arsenal:vs:coventry-city",
            competition_id="eng-premier-league",
            competition_type="league",
            season_id="2016-17",
            matchweek=20,
            kickoff_utc="2017-05-14T14:00:00Z",
            match_date="2017-05-14",
            status="FINISHED",
            home_club_id="arsenal",
            away_club_id="coventry-city",
            home_goals=4,
            away_goals=0,
        )
        # MW1 2026-27 fixture with ZERO finished 2026-27 matches and ZERO appearances
        store.upsert_match(
            match_id="eng-premier-league:2026-27:arsenal:vs:coventry-city",
            competition_id="eng-premier-league",
            competition_type="league",
            season_id="2026-27",
            matchweek=1,
            kickoff_utc="2026-08-21T20:00:00Z",
            match_date="2026-08-21",
            status="SCHEDULED",
            home_club_id="arsenal",
            away_club_id="coventry-city",
            venue="Emirates Stadium",
        )

    pred = MatchPrediction(
        home_club_id="arsenal",
        away_club_id="coventry-city",
        probabilities=OutcomeProbs(0.75, 0.16, 0.09),
        home_xg=2.25,
        away_xg=0.68,
        predicted_score=(2, 0),
        top_scorelines=(((2, 0), 0.15), ((2, 1), 0.11), ((1, 0), 0.10)),
        score_grid=((0.0,),),
        rho=-0.04,
        model_name="touchline_hybrid_dc",
        xg_source_used=None,
        dc_weight_used=0.65,
        xg_weight_used=0.0,
    )
    try:
        # Early-season loader includes prior season
        assert resolve_player_history_seasons(
            store, season_id="2026-27", as_of_date="2026-08-21"
        ) == ("2025-26", "2026-27")

        pack = build_match_feature_pack(
            store,
            match_id="eng-premier-league:2026-27:arsenal:vs:coventry-city",
            baseline_prediction=pred,
            all_appearances=[],
            form_ratings={},
            goal_timings=[],
            as_of_date="2026-08-21",
        )
        pack.scenario.verify_coherence()
        assert pack.scenario.events == ()
        assert pack.scenario.unavailable_sides == ("home",)
        assert pack.home_lineup is None and pack.away_lineup is None
        assert "lineups" in pack.data_gaps
        assert "historical_form" in pack.data_gaps
        assert "standings" in pack.data_gaps
        assert "events" in pack.data_gaps

        # Current-season stats MUST remain cleanly empty (zero Tier-2 conflation!)
        assert pack.home.played == 0 and pack.home.last_5_form == ()
        assert pack.away.played == 0 and pack.away.recent_goals_for_avg is None
        assert pack.home.prior_season_summary is not None
        assert pack.home.prior_season_summary.tier == 1
        assert pack.home.prior_season_summary.promoted is False
        assert pack.away.prior_season_summary is not None
        assert pack.away.prior_season_summary.tier == 2
        assert pack.away.prior_season_summary.promoted is True
        assert pack.away.prior_season_summary.competition_code == "E1"

        # Stale 2017 H2H meeting excluded by 5-year recency window
        assert pack.head_to_head.meetings_count == 0
        assert pack.head_to_head.last_meeting_date is None

        # Validator accepts empty predicted_scorers on MW1 & blocks invented scorers
        for lang in ("en", "kk", "ru"):
            fb = build_deterministic_fallback(pack, lang)
            assert fb.predicted_scorers == []
            validate_llm_output_against_feature_pack(fb.model_dump_json(), pack, lang)

        invented = {
            **build_deterministic_fallback(pack, "en").model_dump(),
            "predicted_scorers": [
                {
                    "player_id": "fake-p1",
                    "player_name": "Invented Striker",
                    "team": "home",
                    "minute": 25,
                    "added_time": None,
                    "confidence": 0.4,
                }
            ],
        }
        with pytest.raises(LlmValidationError, match="must not invent home players"):
            validate_llm_output_against_feature_pack(json.dumps(invented), pack, "en")

        # Complete MW1 trilingual prediction validates against contracts/match.schema.json v1.1
        trilingual = generate_trilingual_prediction(
            store, pack, client=None, generated_at="2026-08-20T18:00:00Z"
        )
        contracts_dir = REPO_ROOT / "contracts"
        defs = json.loads((contracts_dir / "definitions.json").read_text(encoding="utf-8"))
        m_schema = json.loads((contracts_dir / "match.schema.json").read_text(encoding="utf-8"))
        reg: Registry[object] = Registry().with_resource(defs["$id"], Resource.from_contents(defs))
        validator = Draft202012Validator(m_schema, registry=reg, format_checker=FormatChecker())
        match_doc = {
            "schema_version": 1,
            "schema_minor_version": 1,
            "id": "PL_2026-2027_arsenal_vs_coventry-city",
            "competition_id": "PL",
            "competition_type": "league",
            "season": "2026-2027",
            "matchweek": 1,
            "status": "scheduled",
            "kickoff_utc": "2026-08-21T20:00:00Z",
            "venue": "Emirates Stadium",
            "home": {
                "id": "arsenal",
                "slug": "arsenal",
                "name": "Arsenal FC",
                "short_name": "Arsenal",
                "primary_color": "#EF0107",
            },
            "away": {
                "id": "coventry-city",
                "slug": "coventry-city",
                "name": "Coventry City FC",
                "short_name": "Coventry",
                "primary_color": "#27A9E1",
            },
            "result": None,
            "events": {"availability": "unavailable", "values": None},
            "observations": {
                "shot_xg": {"availability": "unavailable", "values": None},
                "player_xg": {"availability": "unavailable", "values": None},
                "player_xa": {"availability": "unavailable", "values": None},
                "injuries": {"availability": "estimated", "values": []},
                "suspensions": {"availability": "estimated", "values": []},
            },
            "prediction": trilingual.contract_prediction,
            "prediction_vs_actual": None,
        }
        assert list(validator.iter_errors(match_doc)) == []
    finally:
        store.close()


def test_prior_season_summary_omitted_once_ten_matches_played(tmp_path: Path) -> None:
    """prior_season_summary is present at MW3 (<10 played) and omitted at MW10 (>=10 played)."""
    store = TouchlineStore(tmp_path / "mw10.sqlite")
    store.init_schema()
    EntityReconciler(store).seed_canonical_clubs()

    with store.transaction():
        # Prior season record for both clubs
        store.upsert_match(
            match_id="eng-premier-league:2025-26:arsenal:vs:chelsea",
            competition_id="eng-premier-league",
            competition_type="league",
            season_id="2025-26",
            matchweek=38,
            kickoff_utc="2026-05-17T15:00:00Z",
            match_date="2026-05-17",
            status="FINISHED",
            home_club_id="arsenal",
            away_club_id="chelsea",
            home_goals=2,
            away_goals=1,
        )
        # 10 finished 2026-27 matches for Arsenal, only 2 for Chelsea
        for i in range(10):
            dt = (date(2026, 8, 22) + timedelta(days=7 * i)).isoformat()
            store.upsert_match(
                match_id=f"eng-premier-league:2026-27:arsenal:vs:opp-{i}",
                competition_id="eng-premier-league",
                competition_type="league",
                season_id="2026-27",
                matchweek=i + 1,
                kickoff_utc=f"{dt}T15:00:00Z",
                match_date=dt,
                status="FINISHED",
                home_club_id="arsenal",
                away_club_id="everton",
                home_goals=2,
                away_goals=0,
            )
        for i in range(2):
            dt = (date(2026, 8, 22) + timedelta(days=7 * i)).isoformat()
            store.upsert_match(
                match_id=f"eng-premier-league:2026-27:chelsea:vs:opp-{i}",
                competition_id="eng-premier-league",
                competition_type="league",
                season_id="2026-27",
                matchweek=i + 1,
                kickoff_utc=f"{dt}T15:00:00Z",
                match_date=dt,
                status="FINISHED",
                home_club_id="chelsea",
                away_club_id="fulham",
                home_goals=1,
                away_goals=1,
            )
        store.upsert_match(
            match_id="eng-premier-league:2026-27:arsenal:vs:chelsea",
            competition_id="eng-premier-league",
            competition_type="league",
            season_id="2026-27",
            matchweek=11,
            kickoff_utc="2026-11-15T15:00:00Z",
            match_date="2026-11-15",
            status="SCHEDULED",
            home_club_id="arsenal",
            away_club_id="chelsea",
        )

    pred = MatchPrediction(
        home_club_id="arsenal",
        away_club_id="chelsea",
        probabilities=OutcomeProbs(0.55, 0.25, 0.20),
        home_xg=1.75,
        away_xg=1.05,
        predicted_score=(2, 1),
        top_scorelines=(((2, 1), 0.13), ((1, 0), 0.11)),
        score_grid=((0.0,),),
        rho=-0.04,
        model_name="touchline_hybrid_dc",
        xg_source_used=None,
        dc_weight_used=0.65,
        xg_weight_used=0.0,
    )
    try:
        pack = build_match_feature_pack(
            store,
            match_id="eng-premier-league:2026-27:arsenal:vs:chelsea",
            baseline_prediction=pred,
            all_appearances=[],
            form_ratings={},
            goal_timings=[],
            as_of_date="2026-11-15",
        )
        prompt = pack.to_llm_prompt_dict()
        # Arsenal has 10 played -> omitted completely (+0 tokens!)
        assert pack.home.prior_season_summary is None
        assert "prior_season_summary" not in prompt["home"]
        # Chelsea has 2 played (<10) -> included!
        assert pack.away.prior_season_summary is not None
        assert "prior_season_summary" in prompt["away"]
        # Recent 2025-26 H2H meeting (<5 years) IS included with season tag
        assert pack.head_to_head.meetings_count == 1
        assert pack.head_to_head.last_meeting_season == "2025-26"
    finally:
        store.close()


def test_club_goal_timing_profile_leakage_small_sample_and_flags() -> None:
    """#66: leak-free 15-min buckets (last 10 + season), <8-goal flag suppression, & gated flags."""
    # 1. Small sample (7 goals < 8 threshold, even if 100% are in 76-95') -> flags MUST stay ()!
    small_events = [
        GoalEventTiming("eng-premier-league", "2026-09-01", "everton", "chelsea", 85, 0, f"m-{i}")
        for i in range(7)
    ]
    small_prof = compute_club_goal_timing_profile(
        small_events, club_id="everton", as_of_date="2026-11-29"
    )
    assert small_prof.season_scored == (0, 0, 0, 0, 0, 7)
    assert small_prof.flags == ()

    # 2. Leak-free cutoff & last-10 vs season separation + gated flags (>= 8 goals)
    # 12 league matches (m-0 oldest .. m-11 newest):
    # - Oldest 2 matches (m-0, m-1): 2 early goals in 1-15' (season only, NOT in last 10!)
    # - Last 10 matches (m-2..m-11): 10 goals in 2nd half (6 in 76-95', 4 in 61-75') ->
    #   total season = 12 (10/12 = 83% 2nd half, 6/12 = 50% late 76-95')
    # - Plus 8 conceded in 76-95' (late_conceder_76_95 + second_half_vulnerable)
    # - Plus 20 FUTURE events ON/AFTER as_of_date in 1-15' (MUST be ignored!)
    events: list[GoalEventTiming] = []
    recent_10_ids: list[str] = []
    for i in range(12):
        dt = (date(2026, 8, 22) + timedelta(days=7 * i)).isoformat()
        mid = f"m-{i:02d}"
        if i >= 2:
            recent_10_ids.append(mid)
        if i < 2:
            events.append(GoalEventTiming("eng-premier-league", dt, "everton", "opp", 10, 0, mid))
        elif i < 6:
            events.append(GoalEventTiming("eng-premier-league", dt, "everton", "opp", 68, 0, mid))
        else:
            events.append(GoalEventTiming("eng-premier-league", dt, "everton", "opp", 84, 0, mid))
        if i >= 4:
            events.append(GoalEventTiming("eng-premier-league", dt, "opp", "everton", 88, 0, mid))
    # Future leak trap ON as_of_date -> MUST be excluded!
    for j in range(20):
        events.append(
            GoalEventTiming(
                "eng-premier-league", "2026-11-29", "everton", "opp", 5, 0, f"future-{j}"
            )
        )

    prof = compute_club_goal_timing_profile(
        events,
        club_id="everton",
        as_of_date="2026-11-29",
        recent_match_ids=list(reversed(recent_10_ids)),
    )
    assert prof.season_scored == (2, 0, 0, 0, 4, 6)
    assert prof.last_10_scored == (0, 0, 0, 0, 4, 6)
    assert prof.season_conceded == (0, 0, 0, 0, 0, 8)
    assert prof.last_10_conceded == (0, 0, 0, 0, 0, 8)
    assert "late_scorer_76_95" in prof.flags
    assert "second_half_heavy" in prof.flags
    assert "late_conceder_76_95" in prof.flags
    assert "second_half_vulnerable" in prof.flags
    assert "fast_starter_1_15" not in prof.flags

    # 3. Fast starter (4/10 goals in 1-15', 7/10 in 1st half) -> fast_starter + first_half_heavy
    fast_events = (
        [
            GoalEventTiming("eng-premier-league", "2026-09-10", "liverpool", "opp", 8, 0, f"f-{i}")
            for i in range(4)
        ]
        + [
            GoalEventTiming(
                "eng-premier-league", "2026-09-20", "liverpool", "opp", 35, 0, f"f2-{i}"
            )
            for i in range(3)
        ]
        + [
            GoalEventTiming(
                "eng-premier-league", "2026-10-01", "liverpool", "opp", 65, 0, f"f3-{i}"
            )
            for i in range(3)
        ]
    )
    fast_prof = compute_club_goal_timing_profile(
        fast_events, club_id="liverpool", as_of_date="2026-11-29"
    )
    assert "fast_starter_1_15" in fast_prof.flags
    assert "first_half_heavy" in fast_prof.flags
    prompt_dict = fast_prof.to_prompt_dict()
    assert prompt_dict["buckets"] == ["1-15", "16-30", "31-45", "46-60", "61-75", "76-95"]
    assert prompt_dict["season_scored"] == [4, 0, 3, 0, 3, 0]

    # 4. Prior-season events MUST NOT bleed into current-season buckets/flags (MW1 safety!)
    prior_events = [
        GoalEventTiming(
            "eng-premier-league",
            "2026-04-10",
            "arsenal",
            "opp",
            88,
            0,
            f"prev-{i}",
            season_id="2025-26",
        )
        for i in range(12)
    ]
    mw1_prof = compute_club_goal_timing_profile(
        prior_events,
        club_id="arsenal",
        as_of_date="2026-08-21",
        season_id="2026-27",
        competition_id="eng-premier-league",
        recent_match_ids=[],
    )
    assert mw1_prof.season_scored == (0, 0, 0, 0, 0, 0)
    assert mw1_prof.last_10_scored == (0, 0, 0, 0, 0, 0)
    assert mw1_prof.flags == ()


def test_recent_matches_last_10_leakage_null_xg_single_provider_and_cache_key(
    tmp_path: Path,
) -> None:
    """#65: last-10 pre-match league matches, null lagging xG, single xG provider, & hash."""
    store = TouchlineStore(tmp_path / "recent10.sqlite")
    store.init_schema()
    EntityReconciler(store).seed_canonical_clubs()

    with store.transaction():
        # 12 strictly pre-match finished matches for Arsenal (alternating H/A, 7-day cadence
        # except 3 days before the newest match to test inter-match rest_days)
        opponents = [
            "chelsea",
            "everton",
            "fulham",
            "brentford",
            "brighton",
            "liverpool",
            "newcastle-united",
            "bournemouth",
            "crystal-palace",
            "aston-villa",
            "tottenham-hotspur",
            "manchester-city",
        ]
        cur_dt = date(2026, 8, 15)
        for i, opp in enumerate(opponents):
            if i > 0:
                cur_dt = cur_dt + timedelta(days=3 if i == 11 else 7)
            dt_str = cur_dt.isoformat()
            mid = f"eng-premier-league:2026-27:arsenal:m{i:02d}"
            is_home = i % 2 == 0
            store.upsert_match(
                match_id=mid,
                competition_id="eng-premier-league",
                competition_type="league",
                season_id="2026-27",
                matchweek=i + 1,
                kickoff_utc=f"{dt_str}T15:00:00Z",
                match_date=dt_str,
                status="FINISHED",
                home_club_id="arsenal" if is_home else opp,
                away_club_id=opp if is_home else "arsenal",
                home_goals=2 if is_home else 1,
                away_goals=0 if is_home else 3,
            )
            # Most recent match (i == 11) lags on football-data.co.uk xG -> MUST stay None!
            if i < 11:
                store.upsert_match_team_stats(
                    match_id=mid,
                    club_id="arsenal",
                    is_home=is_home,
                    stats_source="football_data_co_uk",
                    xg=1.85,
                    xg_source="football_data_co_uk",
                )
                store.upsert_match_team_stats(
                    match_id=mid,
                    club_id=opp,
                    is_home=not is_home,
                    stats_source="football_data_co_uk",
                    xg=0.72,
                    xg_source="football_data_co_uk",
                )

        # Future leak trap ON as_of_date -> MUST be excluded!
        store.upsert_match(
            match_id="eng-premier-league:2026-27:arsenal:future-leak",
            competition_id="eng-premier-league",
            competition_type="league",
            season_id="2026-27",
            matchweek=13,
            kickoff_utc="2026-11-29T12:00:00Z",
            match_date="2026-11-29",
            status="FINISHED",
            home_club_id="arsenal",
            away_club_id="everton",
            home_goals=9,
            away_goals=0,
        )
        store.upsert_match(
            match_id="eng-premier-league:2026-27:arsenal:vs:chelsea",
            competition_id="eng-premier-league",
            competition_type="league",
            season_id="2026-27",
            matchweek=14,
            kickoff_utc="2026-11-29T16:30:00Z",
            match_date="2026-11-29",
            status="SCHEDULED",
            home_club_id="arsenal",
            away_club_id="chelsea",
        )

    pred = MatchPrediction(
        home_club_id="arsenal",
        away_club_id="chelsea",
        probabilities=OutcomeProbs(0.55, 0.25, 0.20),
        home_xg=1.8,
        away_xg=0.95,
        predicted_score=(2, 1),
        top_scorelines=(((2, 1), 0.13), ((1, 0), 0.11)),
        score_grid=((0.0,),),
        rho=-0.04,
        model_name="touchline_hybrid_dc",
        xg_source_used="football_data_co_uk",
        dc_weight_used=0.65,
        xg_weight_used=0.35,
    )
    try:
        pack1 = build_match_feature_pack(
            store,
            match_id="eng-premier-league:2026-27:arsenal:vs:chelsea",
            baseline_prediction=pred,
            all_appearances=[],
            form_ratings={},
            goal_timings=[],
            as_of_date="2026-11-29",
        )
        pack2 = build_match_feature_pack(
            store,
            match_id="eng-premier-league:2026-27:arsenal:vs:chelsea",
            baseline_prediction=pred,
            all_appearances=[],
            form_ratings={},
            goal_timings=[],
            as_of_date="2026-11-29",
        )
        assert pack1.inputs_hash == pack2.inputs_hash
        assert len(pack1.home.recent_matches) == 10
        # Newest match first: i == 11 (away at Man City, 3-day rest, lagging null xG)
        newest = pack1.home.recent_matches[0]
        assert newest.venue == "A"
        assert newest.goals_for == 3
        assert newest.goals_against == 1
        assert newest.xg_for is None and newest.xg_against is None
        assert newest.rest_days == 3
        # Second newest (i == 10) has football_data_co_uk xG and 7-day rest
        prev = pack1.home.recent_matches[1]
        assert prev.venue == "H"
        assert prev.xg_for == 1.85 and prev.xg_against == 0.72
        assert prev.rest_days == 7
        # Match #10 (i == 2) still computes exact inter-match rest_days from match #11 (i == 1)
        assert pack1.home.recent_matches[-1].rest_days == 7
        # Future 9-0 leak match excluded!
        assert all(m.goals_for != 9 for m in pack1.home.recent_matches)

        prompt = pack1.to_llm_prompt_dict()
        assert prompt["recent_matches_cols"] == [
            "date",
            "opp",
            "venue",
            "gf",
            "ga",
            "xg_f",
            "xg_a",
            "rest_d",
        ]
        assert len(prompt["home"]["recent_matches"]) == 10
        assert len(prompt["home"]["recent_matches"][0]) == 8

        # Single xG provider invariant across ALL 10 recent matches (even match #8 -> idx 7!)
        with store.transaction():
            store.conn.execute(
                "UPDATE match_team_stats SET xg_source = 'fotmob' WHERE match_id = ?",
                ("eng-premier-league:2026-27:arsenal:m04",),
            )
        with pytest.raises(ValueError, match="Mixed xG providers detected"):
            build_match_feature_pack(
                store,
                match_id="eng-premier-league:2026-27:arsenal:vs:chelsea",
                baseline_prediction=pred,
                all_appearances=[],
                form_ratings={},
                goal_timings=[],
                as_of_date="2026-11-29",
            )
    finally:
        store.close()


def test_attacker_recent_lines_leakage_compact_encoding_and_zero_invented_xg(
    tmp_path: Path,
) -> None:
    """#67: top-5 attacker last-5 observable lines, leak exclusion, & starter deduplication."""
    store = TouchlineStore(tmp_path / "attacker_l5.sqlite")
    store.init_schema()
    EntityReconciler(store).seed_canonical_clubs()

    with store.transaction():
        for i in range(7):
            dt = (date(2026, 9, 10) + timedelta(days=7 * i)).isoformat()
            store.upsert_match(
                match_id=f"ars-h-{i}",
                competition_id="eng-premier-league",
                competition_type="league",
                season_id="2026-27",
                matchweek=i + 1,
                kickoff_utc=f"{dt}T15:00:00Z",
                match_date=dt,
                status="FINISHED",
                home_club_id="arsenal",
                away_club_id="everton",
                home_goals=2,
                away_goals=0,
                home_formation="4-3-3",
                away_formation="4-4-2",
            )
        store.upsert_match(
            match_id="eng-premier-league:2026-27:arsenal:vs:chelsea",
            competition_id="eng-premier-league",
            competition_type="league",
            season_id="2026-27",
            matchweek=13,
            kickoff_utc="2026-11-29T16:30:00Z",
            match_date="2026-11-29",
            status="SCHEDULED",
            home_club_id="arsenal",
            away_club_id="chelsea",
        )

    apps: list[AppearanceRecord] = []
    # Seed full Arsenal XI across 7 strictly pre-match dates + 1 future leak date ON as_of_date
    squad = [
        ("ars-gk", "Ars GK", "GK", 1),
        ("ars-df1", "Ars DF1", "DF", 2),
        ("ars-df2", "Ars DF2", "DF", 3),
        ("ars-df3", "Ars DF3", "DF", 4),
        ("ars-df4", "Ars DF4", "DF", 5),
        ("ars-mf1", "Ars MF1", "MF", 6),
        ("ars-mf2", "Ars MF2", "MF", 8),
        ("ars-mf3", "Ars MF3", "MF", 10),
        ("ars-lw", "Ars LW", "FW", 11),
        ("ars-rw", "Ars RW", "FW", 7),
        ("ars-st", "Ars Striker", "FW", 9),
    ]
    for i in range(7):
        dt = (date(2026, 9, 10) + timedelta(days=7 * i)).isoformat()
        mid = f"ars-h-{i}"
        for pid, pname, pos, fp in squad:
            # Give ars-rw only 2 appearances (< 5 handling!)
            if pid == "ars-rw" and i < 5:
                continue
            apps.append(
                AppearanceRecord(
                    match_id=mid,
                    match_date=dt,
                    player_id=pid,
                    player_name=pname,
                    club_id="arsenal",
                    position=pos,
                    primary_position=pos,
                    formation_place=fp,
                    started=True,
                    minutes_played=85 if pid == "ars-st" else 90,
                    goals=1 if (pid == "ars-st" and i >= 4) else 0,
                    assists=1 if (pid == "ars-lw" and i == 6) else 0,
                    shots=4 if pid == "ars-st" else (2 if pos == "FW" else 1),
                    shots_on_target=2 if pid == "ars-st" else (1 if pos == "FW" else 0),
                    yellow_cards=0,
                    red_cards=0,
                    fouls_committed=1,
                    fouls_suffered=1,
                    saves=2 if pos == "GK" else 0,
                    goals_conceded=0,
                    team_goals_for=2,
                    team_goals_against=0,
                    season_id="2026-27",
                )
            )
    # Bench impact forward (not a starter -> must retain position + form_rating in prompt!)
    for i in range(4, 7):
        dt = (date(2026, 9, 10) + timedelta(days=7 * i)).isoformat()
        apps.append(
            AppearanceRecord(
                match_id=f"ars-h-{i}",
                match_date=dt,
                player_id="ars-sub-fw",
                player_name="Ars Impact Sub",
                club_id="arsenal",
                position="FW",
                primary_position="FW",
                formation_place=None,
                started=False,
                minutes_played=28,
                goals=1,
                assists=0,
                shots=3,
                shots_on_target=2,
                yellow_cards=0,
                red_cards=0,
                fouls_committed=0,
                fouls_suffered=1,
                saves=0,
                goals_conceded=0,
                team_goals_for=2,
                team_goals_against=0,
                season_id="2026-27",
            )
        )
    # Future leak trap ON as_of_date -> MUST be strictly excluded from recent_lines!
    apps.append(
        AppearanceRecord(
            match_id="ars-future-leak",
            match_date="2026-11-29",
            player_id="ars-st",
            player_name="Ars Striker",
            club_id="arsenal",
            position="FW",
            primary_position="FW",
            formation_place=9,
            started=True,
            minutes_played=90,
            goals=5,
            assists=3,
            shots=12,
            shots_on_target=9,
            yellow_cards=0,
            red_cards=0,
            fouls_committed=0,
            fouls_suffered=0,
            saves=0,
            goals_conceded=0,
            team_goals_for=5,
            team_goals_against=0,
            season_id="2026-27",
        )
    )

    pred = MatchPrediction(
        home_club_id="arsenal",
        away_club_id="chelsea",
        probabilities=OutcomeProbs(0.55, 0.25, 0.20),
        home_xg=1.9,
        away_xg=0.9,
        predicted_score=(2, 1),
        top_scorelines=(((2, 1), 0.13), ((1, 0), 0.11)),
        score_grid=((0.0,),),
        rho=-0.04,
        model_name="touchline_hybrid_dc",
        xg_source_used=None,
        dc_weight_used=0.65,
        xg_weight_used=0.0,
    )
    try:
        ratings = compute_form_ratings(apps, as_of_date="2026-11-29", current_season="2026-27")
        pack = build_match_feature_pack(
            store,
            match_id="eng-premier-league:2026-27:arsenal:vs:chelsea",
            baseline_prediction=pred,
            all_appearances=apps,
            form_ratings=ratings,
            goal_timings=[],
            as_of_date="2026-11-29",
        )
        prompt = pack.to_llm_prompt_dict()
        assert prompt["attacker_l5_cols"] == ["min", "g", "a", "sh", "sot"]
        home_cands = prompt["top_scorer_candidates"]["home"]
        assert len(home_cands) == 5

        by_id = {c["player_id"]: c for c in home_cands}
        assert "ars-st" in by_id
        st = by_id["ars-st"]
        # 5 newest lines strictly before 2026-11-29 (3 goals total; 5-goal leak excluded!)
        assert len(st["l5"]) == 5
        assert st["l5_sum"] == [425, 3, 0, 20, 10]
        assert all(row[1] <= 1 for row in st["l5"])
        # Starter deduplication: position/form_rating already in lineups -> omitted here!
        assert st["is_starter"] is True
        assert "position" not in st
        assert "form_rating" not in st
        # Never invent player xG/xA placeholders!
        import json as _json

        serialized = _json.dumps(home_cands)
        assert '"xg"' not in serialized and '"xa"' not in serialized

        # Fewer-than-5 appearances handled cleanly without zero-padding
        if "ars-rw" in by_id:
            assert len(by_id["ars-rw"]["l5"]) == 2
        if "ars-sub-fw" in by_id:
            assert by_id["ars-sub-fw"]["is_starter"] is False
            assert by_id["ars-sub-fw"]["position"] == "FW"
            assert len(by_id["ars-sub-fw"]["l5"]) == 3
    finally:
        store.close()
