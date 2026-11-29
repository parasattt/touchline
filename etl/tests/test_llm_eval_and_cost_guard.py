"""Unit tests for A16: structured outputs, list-models, eval harness, fail-loud, and cost guard."""

from __future__ import annotations

import io
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import httpx
from touchline.db.store import TouchlineStore
from touchline.llm.client import (
    AnthropicLlmClient,
    GeminiLlmClient,
    LlmQuotaExhaustedError,
    LlmUsage,
    OpenAiLlmClient,
    ProviderModelInfo,
    select_gemini_eval_candidates,
)
from touchline.llm.eval_harness import (
    evaluate_model_on_packs,
    render_eval_markdown,
    select_winning_model,
)
from touchline.llm.fallback import build_deterministic_fallback
from touchline.llm.schemas import build_narrative_json_schema
from touchline.llm.service import generate_localized_prediction
from touchline.models.dixon_coles import MatchPrediction
from touchline.models.evaluate import build_exported_predictions_map
from touchline.models.feature_pack import (
    MatchFeaturePack,
    build_match_feature_pack,
    compute_refresh_window,
)
from touchline.models.form_rating import AppearanceRecord, compute_form_ratings
from touchline.models.metrics import OutcomeProbs
from touchline.predict_pipeline import emit_step_summary_and_warnings
from touchline.reconciliation.matcher import EntityReconciler


def _seed_store_and_fixture(
    tmp_path: Path,
) -> tuple[TouchlineStore, MatchPrediction, list[AppearanceRecord]]:
    store = TouchlineStore(tmp_path / "a16.sqlite")
    store.init_schema()
    EntityReconciler(store).seed_canonical_clubs()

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
        store.upsert_match(
            match_id="eng-premier-league:2026-27:chelsea:vs:arsenal",
            competition_id="eng-premier-league",
            competition_type="league",
            season_id="2026-27",
            matchweek=13,
            kickoff_utc="2026-12-05T15:00:00Z",
            match_date="2026-12-05",
            status="SCHEDULED",
            home_club_id="chelsea",
            away_club_id="arsenal",
            venue="Stamford Bridge",
        )
        store.upsert_elo_batch(
            [
                ("arsenal", "2026-12-04", 1740.0, "eng-premier-league", 12, "internal_v2"),
                ("chelsea", "2026-12-04", 1650.0, "eng-premier-league", 12, "internal_v2"),
            ]
        )

    apps: list[AppearanceRecord] = []
    for cid in ("chelsea", "arsenal"):
        squad = [
            (f"{cid}-gk", f"{cid} GK", "GK", 1, True),
            (f"{cid}-lb", f"{cid} LB", "DF", 3, True),
            (f"{cid}-lcb", f"{cid} LCB", "DF", 6, True),
            (f"{cid}-rcb", f"{cid} RCB", "DF", 5, True),
            (f"{cid}-rb", f"{cid} RB", "DF", 2, True),
            (f"{cid}-ldm", f"{cid} LDM", "MF", 8, True),
            (f"{cid}-rdm", f"{cid} RDM", "MF", 4, True),
            (f"{cid}-lw", f"{cid} LW", "MF", 11, True),
            (f"{cid}-cam", f"{cid} CAM", "MF", 10, True),
            (f"{cid}-rw", f"{cid} RW", "MF", 7, True),
            (f"{cid}-st", f"{cid} Striker", "FW", 9, True),
        ]
        for i in range(4):
            dt = (date(2026, 10, 1) + timedelta(days=7 * i)).isoformat()
            mid = f"{cid}-hist-{i}"
            for pid, pname, pos, fp, starter in squad:
                apps.append(
                    AppearanceRecord(
                        match_id=mid,
                        match_date=dt,
                        player_id=pid,
                        player_name=pname,
                        club_id=cid,
                        position=pos,
                        primary_position=pos,
                        formation_place=fp,
                        started=starter,
                        minutes_played=90,
                        goals=1 if pid.endswith("-st") else 0,
                        assists=1 if pid.endswith("-cam") else 0,
                        shots=4 if pid.endswith("-st") else 1,
                        shots_on_target=2 if pid.endswith("-st") else 0,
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

    pred = MatchPrediction(
        home_club_id="chelsea",
        away_club_id="arsenal",
        probabilities=OutcomeProbs(0.28, 0.27, 0.45),
        home_xg=1.12,
        away_xg=1.58,
        predicted_score=(1, 2),
        top_scorelines=(
            ((1, 2), 0.115),
            ((1, 1), 0.108),
            ((0, 1), 0.098),
            ((0, 2), 0.091),
            ((2, 1), 0.082),
        ),
        score_grid=((0.0,),),
        rho=-0.04,
        model_name="touchline_hybrid_dc",
        xg_source_used="football_data_co_uk",
        dc_weight_used=0.65,
        xg_weight_used=0.35,
    )
    return store, pred, apps


def test_native_structured_output_schema_sent_to_all_providers() -> None:
    schema = build_narrative_json_schema()
    schema_text = json.dumps(schema)
    assert "$ref" not in schema_text
    assert "$defs" not in schema_text
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {
        "predicted_score",
        "probabilities",
        "predicted_scorers",
        "key_factors",
        "why",
    }

    captured_bodies: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured_bodies.append(json.loads(request.content.decode("utf-8")))
        url = str(request.url)
        if "generativelanguage" in url:
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {"text": "thinking...", "thought": True},
                                    {"text": '{"ok": true}'},
                                ]
                            }
                        }
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 900,
                        "candidatesTokenCount": 210,
                        "totalTokenCount": 1110,
                    },
                },
            )
        if "anthropic" in url:
            return httpx.Response(
                200,
                json={
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "t1",
                            "name": "emit_prediction",
                            "input": {"ok": True},
                        }
                    ],
                    "usage": {"input_tokens": 800, "output_tokens": 190},
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "usage": {"prompt_tokens": 850, "completion_tokens": 200, "total_tokens": 1050},
            },
        )

    transport = httpx.MockTransport(_handler)

    g = GeminiLlmClient(model="gemini-3.8-flash", api_key="k-gem")
    g._http = httpx.Client(transport=transport)
    assert g.generate_json(system_prompt="s", user_prompt="u") == '{"ok": true}'
    assert captured_bodies[-1]["generationConfig"]["responseMimeType"] == "application/json"
    assert "responseJsonSchema" in captured_bodies[-1]["generationConfig"]
    assert captured_bodies[-1]["generationConfig"]["temperature"] == 0.1
    assert g.last_usage.input_tokens == 900
    assert g.last_usage.output_tokens == 210

    o = OpenAiLlmClient(model="gpt-4.1-mini", api_key="k-oai")
    o._http = httpx.Client(transport=transport)
    assert o.generate_json(system_prompt="s", user_prompt="u") == '{"ok": true}'
    assert captured_bodies[-1]["response_format"]["type"] == "json_schema"
    assert captured_bodies[-1]["response_format"]["json_schema"]["strict"] is True
    assert o.last_usage.input_tokens == 850

    a = AnthropicLlmClient(model="claude-haiku-4-5", api_key="k-ant")
    a._http = httpx.Client(transport=transport)
    assert json.loads(a.generate_json(system_prompt="s", user_prompt="u")) == {"ok": True}
    assert captured_bodies[-1]["tool_choice"] == {"type": "tool", "name": "emit_prediction"}
    assert a.last_usage.output_tokens == 190


def test_list_models_pagination_and_candidate_selection() -> None:
    seen_urls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        assert request.headers["x-goog-api-key"] == "secret-list-key"
        assert "secret-list-key" not in str(request.url)
        if "pageToken=p2" not in str(request.url):
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-2.5-flash",
                            "displayName": "Gemini 2.5 Flash",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/gemini-3.5-flash-lite",
                            "displayName": "Gemini 3.5 Flash-Lite",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/text-embedding-004",
                            "displayName": "Embedding",
                            "supportedGenerationMethods": ["embedContent"],
                        },
                    ],
                    "nextPageToken": "p2",
                },
            )
        return httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "models/gemini-3.0-flash",
                        "displayName": "Gemini 3.0 Flash",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {
                        "name": "models/gemini-3.5-pro",
                        "displayName": "Gemini 3.5 Pro",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {
                        "name": "models/gemini-3.5-flash-image",
                        "displayName": "Image Only",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                ]
            },
        )

    client = GeminiLlmClient(model="gemini-2.5-flash", api_key="secret-list-key")
    client._http = httpx.Client(transport=httpx.MockTransport(_handler))
    listed = client.list_models()
    assert len(seen_urls) == 2

    selection = select_gemini_eval_candidates(listed)
    assert selection.flash_lite == "gemini-3.5-flash-lite"
    assert selection.flash == "gemini-3.0-flash"
    assert selection.pro == "gemini-3.5-pro"
    # gemini-3.8-flash was NOT listed -> must be explicitly reported as skipped
    assert "gemini-3.8-flash" in selection.skipped_expected
    assert "gemini-3.5-flash-lite" not in selection.skipped_expected


def test_eval_harness_metrics_selection_rule_and_markdown_report(tmp_path: Path) -> None:
    store, pred, apps = _seed_store_and_fixture(tmp_path)
    try:
        ratings = compute_form_ratings(apps, as_of_date="2026-12-04")
        pack = build_match_feature_pack(
            store,
            match_id="eng-premier-league:2026-27:chelsea:vs:arsenal",
            baseline_prediction=pred,
            all_appearances=apps,
            form_ratings=ratings,
            goal_timings=[],
            as_of_date="2026-12-04",
        )

        class _MockEvalClient:
            supports_response_schema = False

            def __init__(self, model_name: str, *, fail_all: bool = False) -> None:
                self._model = model_name
                self._fail_all = fail_all
                self.last_usage = LlmUsage(
                    input_tokens=1000, output_tokens=200, total_tokens=1200, latency_ms=420.0
                )

            @property
            def provider_name(self) -> str:
                return "gemini"

            @property
            def model_name(self) -> str:
                return self._model

            @property
            def is_configured(self) -> bool:
                return True

            def generate_json(
                self,
                *,
                system_prompt: str,
                user_prompt: str,
                repair_turns: list[tuple[str, str]] | None = None,
            ) -> str:
                if self._fail_all:
                    return '{"bad": true}'
                lang: Literal["en", "kk", "ru"] = "en"
                if "(code: kk)" in user_prompt:
                    lang = "kk"
                elif "(code: ru)" in user_prompt:
                    lang = "ru"
                return str(build_deterministic_fallback(pack, lang).model_dump_json())

            def close(self) -> None:
                pass

        res_lite = evaluate_model_on_packs(
            _MockEvalClient("gemini-3.5-flash-lite"), [pack], tier="flash-lite"
        )
        res_flash = evaluate_model_on_packs(
            _MockEvalClient("gemini-3.8-flash"), [pack], tier="flash"
        )
        res_bad = evaluate_model_on_packs(
            _MockEvalClient("gemini-bad-flash", fail_all=True), [pack], tier="flash"
        )

        assert res_lite.passes_selection_rule is True
        assert res_flash.passes_selection_rule is True
        assert res_bad.passes_selection_rule is False
        assert res_bad.final_fallback_count == 3

        winner = select_winning_model([res_flash, res_bad, res_lite])
        assert winner is not None
        assert winner.model_id == "gemini-3.5-flash-lite"  # Cheapest eligible candidate wins

        md = render_eval_markdown(
            generated_at="2026-11-29T10:00:00Z",
            as_of_date="2026-12-04",
            provider="gemini",
            listed_models=[ProviderModelInfo("gemini-3.5-flash-lite", "Flash-Lite")],
            selection=None,
            results=[res_lite, res_flash, res_bad],
            winner=winner,
            sample_matches_count=1,
            langs=("en", "kk", "ru"),
        )
        assert "gemini-3.5-flash-lite" in md
        assert "Side-by-Side `why` Samples" in md
        assert "Locale `kk`" in md
        assert "Locale `ru`" in md
    finally:
        store.close()


def test_fail_loud_step_summary_warning_threshold_and_real_model_version(tmp_path: Path) -> None:
    # 1. Exact 10% boundary -> NO warning annotation
    summary_ok = tmp_path / "summary_ok.md"
    buf_ok = io.StringIO()
    rate_ok, warned_ok = emit_step_summary_and_warnings(
        as_of_date="2026-11-29",
        model_used="gemini:gemini-3.5-flash-lite",
        predicted_matches=10,
        llm_calls_made=30,
        llm_generated=27,
        cache_hits=0,
        fallback_generated=3,
        cached_fallbacks=0,
        evaluated_predictions=9,
        step_summary_path=summary_ok,
        annotation_stream=buf_ok,
    )
    assert rate_ok == 0.1
    assert warned_ok is False
    assert "::warning" not in buf_ok.getvalue()
    assert "gemini:gemini-3.5-flash-lite" in summary_ok.read_text(encoding="utf-8")

    # 2. >10% fallback -> emits GitHub Actions ::warning:: annotation AND marks summary WARNING
    summary_bad = tmp_path / "summary_bad.md"
    buf_bad = io.StringIO()
    rate_bad, warned_bad = emit_step_summary_and_warnings(
        as_of_date="2026-11-29",
        model_used="gemini:gemini-3.5-flash-lite",
        predicted_matches=10,
        llm_calls_made=30,
        llm_generated=25,
        cache_hits=0,
        fallback_generated=5,
        cached_fallbacks=0,
        evaluated_predictions=9,
        step_summary_path=summary_bad,
        annotation_stream=buf_bad,
    )
    assert rate_bad > 0.10
    assert warned_bad is True
    assert "::warning title=Touchline LLM fallback rate exceeded 10%::" in buf_bad.getvalue()
    assert "WARNING (>10% fallback)" in summary_bad.read_text(encoding="utf-8")

    # 3. Real meta.json model_version & why_source persistence in SQLite
    store, pred, apps = _seed_store_and_fixture(tmp_path)
    try:
        ratings = compute_form_ratings(apps, as_of_date="2026-12-04")
        pack = build_match_feature_pack(
            store,
            match_id="eng-premier-league:2026-27:chelsea:vs:arsenal",
            baseline_prediction=pred,
            all_appearances=apps,
            form_ratings=ratings,
            goal_timings=[],
            as_of_date="2026-12-04",
        )

        class _OkClient:
            @property
            def provider_name(self) -> str:
                return "gemini"

            @property
            def model_name(self) -> str:
                return "gemini-3.5-flash-lite"

            @property
            def is_configured(self) -> bool:
                return True

            def generate_json(
                self,
                *,
                system_prompt: str,
                user_prompt: str,
                repair_turns: list[tuple[str, str]] | None = None,
            ) -> str:
                return str(build_deterministic_fallback(pack, "en").model_dump_json())

            def close(self) -> None:
                pass

        gp_llm = generate_localized_prediction(store, pack, lang="en", client=_OkClient())
        gp_tpl = generate_localized_prediction(store, pack, lang="ru", client=None)
        assert gp_llm.why_source == "llm"
        assert gp_llm.llm_calls_made == 1
        assert gp_tpl.why_source == "template"
        assert gp_tpl.llm_calls_made == 0

        # Cached read preserves why_source accurately
        gp_cached = generate_localized_prediction(store, pack, lang="en", client=_OkClient())
        assert gp_cached.cache_hit is True
        assert gp_cached.why_source == "llm"
        assert gp_cached.llm_calls_made == 0

        _, model_version, _ = build_exported_predictions_map(store)
        assert model_version == "touchline_hybrid_dc+gemini:gemini-3.5-flash-lite"
    finally:
        store.close()


def test_cost_guard_inputs_hash_stability_and_t24h_t1h_and_lineup_invalidation(
    tmp_path: Path,
) -> None:
    """Repeated 20-min crons stay cached; only T-24h, T-1h, or lineup/injury updates regenerate."""
    # Verify refresh window boundaries directly
    ko = "2026-12-05T15:00:00Z"
    assert compute_refresh_window(ko, now_utc=datetime(2026, 12, 4, 14, 0, tzinfo=UTC)) == "pre_24h"
    assert compute_refresh_window(ko, now_utc=datetime(2026, 12, 4, 15, 30, tzinfo=UTC)) == "t24h"
    assert compute_refresh_window(ko, now_utc=datetime(2026, 12, 5, 13, 0, tzinfo=UTC)) == "t24h"
    assert compute_refresh_window(ko, now_utc=datetime(2026, 12, 5, 13, 45, tzinfo=UTC)) == "t1h"

    store, pred, apps = _seed_store_and_fixture(tmp_path)
    try:
        ratings = compute_form_ratings(apps, as_of_date="2026-12-05")

        def _build(now_dt: datetime) -> MatchFeaturePack:
            return build_match_feature_pack(
                store,
                match_id="eng-premier-league:2026-27:chelsea:vs:arsenal",
                baseline_prediction=pred,
                all_appearances=apps,
                form_ratings=ratings,
                goal_timings=[],
                as_of_date="2026-12-05",
                now_utc=now_dt,
            )

        # 1. Pre-24h window -> T-24h window transitions hash ONCE
        p_pre24 = _build(datetime(2026, 12, 4, 13, 0, tzinfo=UTC))
        p_t24_a = _build(datetime(2026, 12, 4, 16, 0, tzinfo=UTC))
        assert p_pre24.inputs_hash != p_t24_a.inputs_hash

        # 2. Repeated 20-min matchday cron runs inside T-24h produce IDENTICAL hash -> 0 LLM calls
        p_t24_b = _build(datetime(2026, 12, 5, 11, 20, tzinfo=UTC))
        p_t24_c = _build(datetime(2026, 12, 5, 11, 40, tzinfo=UTC))
        assert p_t24_a.inputs_hash == p_t24_b.inputs_hash == p_t24_c.inputs_hash

        # 3. Unrelated match finishing elsewhere in another league MUST NOT bust inputs_hash!
        with store.transaction():
            store.upsert_match(
                match_id="esp-la-liga:2026-27:real-madrid:vs:getafe",
                competition_id="esp-la-liga",
                competition_type="league",
                season_id="2026-27",
                matchweek=13,
                kickoff_utc="2026-12-04T20:00:00Z",
                match_date="2026-12-04",
                status="FINISHED",
                home_club_id="real-madrid",
                away_club_id="getafe",
                home_goals=1,
                away_goals=2,
            )
            store.upsert_prediction(
                prediction_id="pred-unrelated-1",
                match_id="esp-la-liga:2026-27:real-madrid:vs:getafe",
                version="v1",
                generated_at="2026-12-03T10:00:00Z",
                model="deterministic_fallback",
                prompt_version="v1.0",
                inputs_hash="a" * 64,
                lang="en",
                payload_json=json.dumps(
                    {
                        "used_fallback": True,
                        "output": {
                            "predicted_score": {"home": 2, "away": 0},
                            "probabilities": {"home_win": 0.7, "draw": 0.2, "away_win": 0.1},
                            "predicted_scorers": [],
                            "key_factors": [{"id": "home_edge", "label": "Home edge"}],
                            "why": "Unrelated fixture prediction text for evaluation test.",
                        },
                    }
                ),
            )
            store.upsert_evaluation(
                evaluation_id="eval-unrelated-1",
                prediction_id="pred-unrelated-1",
                match_id="esp-la-liga:2026-27:real-madrid:vs:getafe",
                outcome_hit=False,
                exact_score_hit=False,
                brier_score=1.4,
                rps=0.6,
                log_loss=2.1,
                evaluated_at="2026-12-05T11:50:00Z",
            )

        p_after_unrelated = _build(datetime(2026, 12, 5, 12, 0, tzinfo=UTC))
        assert p_after_unrelated.inputs_hash == p_t24_a.inputs_hash

        # 4. Crossing into T-1h window DOES invalidate hash once, then stays stable
        p_t1h_a = _build(datetime(2026, 12, 5, 13, 45, tzinfo=UTC))
        p_t1h_b = _build(datetime(2026, 12, 5, 14, 5, tzinfo=UTC))
        assert p_t1h_a.inputs_hash != p_t24_a.inputs_hash
        assert p_t1h_a.inputs_hash == p_t1h_b.inputs_hash

        # 5. New injury / absence DOES invalidate hash immediately
        with store.transaction():
            store.upsert_player(
                player_id="arsenal-st",
                canonical_name="arsenal Striker",
                normalized_name="arsenal striker",
                current_club_id="arsenal",
                primary_position="FW",
            )
            store.upsert_injury(
                injury_id="inj-arsenal-st-1",
                club_id="arsenal",
                player_id="arsenal-st",
                player_name="arsenal Striker",
                category="injury",
                reason="Hamstring strain",
                status_flag="confirmed",
                expected_return=None,
                as_of_date="2026-12-05",
                source="espn",
            )
        p_after_injury = _build(datetime(2026, 12, 5, 14, 10, tzinfo=UTC))
        assert p_after_injury.inputs_hash != p_t1h_a.inputs_hash
    finally:
        store.close()


def test_quota_failure_fast_fails_without_retry_and_rpm_backoff_recovers(
    monkeypatch: Any,
) -> None:
    """Hard PerDay/limit:0 raises LlmQuotaExhaustedError immediately; transient RPM retries."""
    import pytest
    from touchline.llm import client as client_mod

    slept: list[float] = []
    monkeypatch.setattr(client_mod.time, "sleep", lambda sec: slept.append(float(sec)))

    # 1. Hard PerDay QuotaFailure -> raises LlmQuotaExhaustedError on attempt 1 (0 sleeps)
    hard_calls = 0

    def _hard_handler(request: httpx.Request) -> httpx.Response:
        nonlocal hard_calls
        hard_calls += 1
        return httpx.Response(
            429,
            json={
                "error": {
                    "code": 429,
                    "message": "Quota exceeded",
                    "details": [
                        {
                            "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                            "violations": [
                                {
                                    "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier",
                                    "quotaValue": "20",
                                }
                            ],
                        },
                        {
                            "@type": "type.googleapis.com/google.rpc.RetryInfo",
                            "retryDelay": "7000s",
                        },
                    ],
                }
            },
        )

    g_hard = GeminiLlmClient(model="gemini-3.8-flash", api_key="k")
    g_hard._http = httpx.Client(transport=httpx.MockTransport(_hard_handler))
    with pytest.raises(LlmQuotaExhaustedError):
        g_hard.generate_json(system_prompt="s", user_prompt="u")
    assert hard_calls == 1
    assert slept == []

    # 2. Transient PerMinute 429 with RetryInfo -> sleeps retryDelay+1.5s and succeeds on retry
    rpm_calls = 0

    def _rpm_handler(request: httpx.Request) -> httpx.Response:
        nonlocal rpm_calls
        rpm_calls += 1
        if rpm_calls == 1:
            return httpx.Response(
                429,
                json={
                    "error": {
                        "code": 429,
                        "message": "Rate limit exceeded. Please retry in 12s.",
                        "details": [
                            {
                                "@type": "type.googleapis.com/google.rpc.RetryInfo",
                                "retryDelay": "12s",
                            }
                        ],
                    }
                },
            )
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]},
        )

    g_rpm = GeminiLlmClient(model="gemini-3.5-flash-lite", api_key="k")
    g_rpm._http = httpx.Client(transport=httpx.MockTransport(_rpm_handler))
    assert g_rpm.generate_json(system_prompt="s", user_prompt="u") == '{"ok": true}'
    assert rpm_calls == 2
    assert slept == [13.5]


def test_default_llm_model_and_env_override(monkeypatch: Any) -> None:
    """Default Gemini model is verified gemini-3.5-flash-lite and LLM_MODEL still overrides it."""
    from touchline.config import Settings

    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    s_default = Settings.from_env()
    assert s_default.llm_provider == "gemini"
    assert s_default.llm_model == "gemini-3.5-flash-lite"

    monkeypatch.setenv("LLM_MODEL", "gemini-3.8-flash")
    s_override = Settings.from_env()
    assert s_override.llm_model == "gemini-3.8-flash"

    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    s_anthropic = Settings.from_env()
    assert s_anthropic.llm_provider == "anthropic"
    assert s_anthropic.llm_model == "claude-haiku-4-5"
