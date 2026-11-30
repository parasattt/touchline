"""Unit & contract tests for the provider-agnostic LLM layer, validator, retry, and cache."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from touchline.config import REPO_ROOT, Settings
from touchline.db.store import TouchlineStore
from touchline.llm.client import (
    AnthropicLlmClient,
    GeminiLlmClient,
    LlmTransportError,
    OpenAiLlmClient,
    create_llm_client,
)
from touchline.llm.fallback import build_deterministic_fallback
from touchline.llm.schemas import (
    LlmValidationError,
    build_trilingual_narrative_json_schema,
    evaluate_trilingual_llm_output,
    validate_llm_output_against_feature_pack,
    validate_trilingual_llm_output_against_feature_pack,
)
from touchline.llm.service import (
    generate_localized_prediction,
    generate_trilingual_prediction,
)
from touchline.models.dixon_coles import MatchPrediction
from touchline.models.feature_pack import MatchFeaturePack, build_match_feature_pack
from touchline.models.form_rating import AppearanceRecord, compute_form_ratings
from touchline.models.metrics import OutcomeProbs
from touchline.reconciliation.matcher import EntityReconciler


def _seed_store_and_pack(tmp_path: Path) -> tuple[TouchlineStore, MatchFeaturePack]:
    store = TouchlineStore(tmp_path / "llm.sqlite")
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
            kickoff_utc="2026-11-29T16:30:00Z",
            match_date="2026-11-29",
            status="SCHEDULED",
            home_club_id="chelsea",
            away_club_id="arsenal",
            venue="Stamford Bridge",
        )
        store.upsert_elo_batch(
            [
                ("arsenal", "2026-11-28", 1740.0, "eng-premier-league", 12, "internal_v2"),
                ("chelsea", "2026-11-28", 1650.0, "eng-premier-league", 12, "internal_v2"),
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

    ratings = compute_form_ratings(apps, as_of_date="2026-11-29")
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
    pack = build_match_feature_pack(
        store,
        match_id="eng-premier-league:2026-27:chelsea:vs:arsenal",
        baseline_prediction=pred,
        all_appearances=apps,
        form_ratings=ratings,
        goal_timings=[],
        as_of_date="2026-11-29",
    )
    return store, pack


class _StubLlmClient:
    def __init__(self, responses: list[str | Exception], *, provider: str = "gemini") -> None:
        self._responses = list(responses)
        self._provider = provider
        self.calls: list[dict[str, Any]] = []

    @property
    def provider_name(self) -> str:
        return self._provider

    @property
    def model_name(self) -> str:
        return "gemini-2.5-flash"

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
        self.calls.append(
            {
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
                "repair_turns": repair_turns,
            }
        )
        nxt = self._responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt

    def close(self) -> None:
        pass


def test_validator_catches_all_domain_violations(tmp_path: Path) -> None:
    store, pack = _seed_store_and_pack(tmp_path)
    try:
        good = build_deterministic_fallback(pack, "en").model_dump()
        # Fenced valid JSON passes cleanly
        fenced = f"```json\n{json.dumps(good)}\n```"
        validated = validate_llm_output_against_feature_pack(fenced, pack, "en")
        assert validated.predicted_score.home == 1 and validated.predicted_score.away == 2

        # 1. Score outside baseline top-5
        bad_score = {**good, "predicted_score": {"home": 5, "away": 5}}
        with pytest.raises(LlmValidationError, match="top-5"):
            validate_llm_output_against_feature_pack(json.dumps(bad_score), pack, "en")

        # 2. Altered probabilities
        bad_probs = {**good, "probabilities": {"home_win": 0.50, "draw": 0.25, "away_win": 0.25}}
        with pytest.raises(LlmValidationError, match="must match baseline"):
            validate_llm_output_against_feature_pack(json.dumps(bad_probs), pack, "en")

        # 3. Hallucinated player_id
        bad_player = {
            **good,
            "predicted_scorers": [
                {**good["predicted_scorers"][0], "player_id": "invented-player-999"},
                *good["predicted_scorers"][1:],
            ],
        }
        with pytest.raises(LlmValidationError, match="not in valid"):
            validate_llm_output_against_feature_pack(json.dumps(bad_player), pack, "en")

        # 4. Forbidden betting/odds language
        bad_betting = {
            **good,
            "why": "Bookmaker odds favor Arsenal away at Stamford Bridge with strong value.",
        }
        with pytest.raises(LlmValidationError, match="bookmakers, odds, or betting"):
            validate_llm_output_against_feature_pack(json.dumps(bad_betting), pack, "en")

        # 5. Wrong language (English returned when Kazakh requested)
        with pytest.raises(LlmValidationError, match="Cyrillic"):
            validate_llm_output_against_feature_pack(json.dumps(good), pack, "kk")
    finally:
        store.close()


def test_retry_then_success_and_fallback_and_sqlite_caching(tmp_path: Path) -> None:
    store, pack = _seed_store_and_pack(tmp_path)
    try:
        good_en = build_deterministic_fallback(pack, "en").model_dump()
        bad_en = {**good_en, "predicted_score": {"home": 4, "away": 4}}

        # Case 1: Invalid first response -> 1 error-feedback retry -> valid response cached
        client_recover = _StubLlmClient([json.dumps(bad_en), json.dumps(good_en)])
        res1 = generate_localized_prediction(store, pack, lang="en", client=client_recover)
        assert res1.used_fallback is False
        assert res1.retry_count == 1
        assert res1.cache_hit is False
        assert len(client_recover.calls) == 2
        assert client_recover.calls[1]["repair_turns"] is not None
        assert "top-5" in client_recover.calls[1]["repair_turns"][0][1]

        # Case 2: Second call with same (match_id, inputs_hash, lang) hits SQLite cache (0 calls)
        res2 = generate_localized_prediction(store, pack, lang="en", client=client_recover)
        assert res2.cache_hit is True
        assert len(client_recover.calls) == 2

        # Case 3: New inputs_hash triggers fresh call; double failure -> deterministic fallback
        pack_changed = replace(pack, inputs_hash="b" * 64)
        client_always_bad = _StubLlmClient([json.dumps(bad_en), "{not json"])
        res3 = generate_localized_prediction(
            store, pack_changed, lang="ru", client=client_always_bad
        )
        assert res3.used_fallback is True
        assert res3.retry_count == 1
        assert len(client_always_bad.calls) == 2  # Exactly 1 retry, never more
        assert "Арсенал" in res3.output.why or "Arsenal" in res3.output.why

        # Case 4: Transport error -> graceful deterministic Kazakh fallback
        client_err = _StubLlmClient([LlmTransportError("timeout")])
        res4 = generate_localized_prediction(store, pack_changed, lang="kk", client=client_err)
        assert res4.used_fallback is True
        assert res4.lang == "kk"
    finally:
        store.close()


def test_trilingual_prediction_validates_against_match_contract(tmp_path: Path) -> None:
    store, pack = _seed_store_and_pack(tmp_path)
    try:
        trilingual = generate_trilingual_prediction(
            store,
            pack,
            client=None,  # Deterministic localized en/kk/ru fallback
            generated_at="2026-11-28T20:00:00Z",
        )
        assert set(trilingual.by_lang.keys()) == {"en", "kk", "ru"}
        pred_block = trilingual.contract_prediction
        assert all(pred_block["why"][lang] for lang in ("en", "kk", "ru"))
        assert pred_block["why_source"] == {"en": "template", "kk": "template", "ru": "template"}
        assert pred_block["confidence_tier"] == "low"
        assert pred_block["predicted_score_probability"] == pytest.approx(0.115, abs=1e-6)
        assert len(pred_block["predicted_scorers"]) == 3  # 1-2 predicted score

        # Validate complete match document against contracts/match.schema.json
        contracts_dir = REPO_ROOT / "contracts"
        defs = json.loads((contracts_dir / "definitions.json").read_text(encoding="utf-8"))
        match_schema = json.loads((contracts_dir / "match.schema.json").read_text(encoding="utf-8"))
        registry: Registry[Any] = Registry().with_resource(
            defs["$id"], Resource.from_contents(defs)
        )
        validator = Draft202012Validator(
            match_schema, registry=registry, format_checker=FormatChecker()
        )
        full_match_doc = {
            "schema_version": 1,
            "schema_minor_version": 1,
            "id": "PL_2026-2027_chelsea_vs_arsenal",
            "competition_id": "PL",
            "competition_type": "league",
            "season": "2026-2027",
            "matchweek": 13,
            "status": "scheduled",
            "kickoff_utc": "2026-11-29T16:30:00Z",
            "venue": "Stamford Bridge",
            "home": {
                "id": "chelsea",
                "slug": "chelsea",
                "name": "Chelsea FC",
                "short_name": "Chelsea",
                "primary_color": "#034694",
            },
            "away": {
                "id": "arsenal",
                "slug": "arsenal",
                "name": "Arsenal FC",
                "short_name": "Arsenal",
                "primary_color": "#EF0107",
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
            "prediction": pred_block,
            "prediction_vs_actual": None,
        }
        errors = list(validator.iter_errors(full_match_doc))
        assert errors == [], f"Schema errors: {[e.message for e in errors]}"
    finally:
        store.close()


def test_http_provider_clients_use_headers_and_never_put_keys_in_url(tmp_path: Path) -> None:
    seen: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if "generativelanguage" in str(request.url):
            return httpx.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]},
            )
        if "anthropic" in str(request.url):
            return httpx.Response(200, json={"content": [{"type": "text", "text": '{"ok": true}'}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})

    transport = httpx.MockTransport(_handler)

    # Gemini
    g_client = GeminiLlmClient(model="gemini-2.5-flash", api_key="secret-gemini-key")
    g_client._http = httpx.Client(transport=transport)
    assert (
        g_client.generate_json(
            system_prompt="sys", user_prompt="usr", repair_turns=[("bad", "fix")]
        )
        == '{"ok": true}'
    )
    assert "secret-gemini-key" not in str(seen[-1].url)
    assert seen[-1].headers["x-goog-api-key"] == "secret-gemini-key"

    # OpenAI
    o_client = OpenAiLlmClient(model="gpt-4o-mini", api_key="secret-openai-key")
    o_client._http = httpx.Client(transport=transport)
    assert o_client.generate_json(system_prompt="sys", user_prompt="usr") == '{"ok": true}'
    assert seen[-1].headers["authorization"] == "Bearer secret-openai-key"

    # Anthropic
    a_client = AnthropicLlmClient(model="claude-haiku-4-5", api_key="secret-anthropic-key")
    a_client._http = httpx.Client(transport=transport)
    assert a_client.generate_json(system_prompt="sys", user_prompt="usr") == '{"ok": true}'
    assert seen[-1].headers["x-api-key"] == "secret-anthropic-key"

    # Factory returns None cleanly when LLM_API_KEY is unset
    settings_no_key = Settings(
        db_path=tmp_path / "t.sqlite",
        raw_cache_dir=tmp_path / "r",
        user_agent="UA",
        football_data_org_key=None,
        api_football_key=None,
        enable_fotmob=False,
        enable_understat=False,
        llm_provider="gemini",
        llm_model="gemini-2.5-flash",
        llm_api_key=None,
    )
    assert create_llm_client(settings_no_key) is None
    settings_with_key = replace(settings_no_key, llm_api_key="test-key")
    created = create_llm_client(settings_with_key)
    assert isinstance(created, GeminiLlmClient)
    created.close()


def _make_trilingual_payload(
    pack: MatchFeaturePack,
    *,
    ru_why_override: str | None = None,
) -> dict[str, Any]:
    fb_en = build_deterministic_fallback(pack, "en")
    fb_kk = build_deterministic_fallback(pack, "kk")
    fb_ru = build_deterministic_fallback(pack, "ru")
    kfs: list[dict[str, Any]] = []
    for idx, kf in enumerate(fb_en.key_factors):
        kfs.append(
            {
                "id": kf.id,
                "label": {
                    "en": kf.label,
                    "kk": fb_kk.key_factors[idx].label,
                    "ru": fb_ru.key_factors[idx].label,
                },
            }
        )
    return {
        "predicted_score": fb_en.predicted_score.model_dump(),
        "probabilities": fb_en.probabilities.model_dump(),
        "predicted_scorers": [e.model_dump() for e in fb_en.predicted_scorers],
        "key_factors": kfs,
        "why": {
            "en": fb_en.why,
            "kk": fb_kk.why,
            "ru": ru_why_override if ru_why_override is not None else fb_ru.why,
        },
    }


def test_trilingual_single_call_schema_cache_and_partial_fallback(tmp_path: Path) -> None:
    """#72: single-call trilingual schema, 1-call generation, SQLite cache, and partial fallback."""
    tri_schema = build_trilingual_narrative_json_schema()
    assert "$defs" not in json.dumps(tri_schema)
    assert tri_schema["additionalProperties"] is False
    assert set(tri_schema["properties"]["why"]["properties"].keys()) == {"en", "kk", "ru"}

    store, pack = _seed_store_and_pack(tmp_path)
    try:
        # 1. Partial-language validation isolates an error in ru while keeping en and kk valid
        bad_ru = _make_trilingual_payload(
            pack,
            ru_why_override="Хозяева точно победят без сомнений, вероятность 40%.",
        )
        partial_res = evaluate_trilingual_llm_output(json.dumps(bad_ru, ensure_ascii=False), pack)
        assert not partial_res.is_fully_valid
        assert not partial_res.shared_errors
        assert set(partial_res.valid_by_lang.keys()) == {"en", "kk"}
        assert partial_res.per_lang_errors["ru"]
        with pytest.raises(LlmValidationError, match=r"\[ru\]"):
            validate_trilingual_llm_output_against_feature_pack(
                json.dumps(bad_ru, ensure_ascii=False), pack
            )

        # 2. Happy path: 1 API call generates en + kk + ru, persists 3 standard SQLite cache rows,
        #    and repeat run returns 3 cache hits with 0 LLM calls.
        calls: list[dict[str, Any]] = []
        valid_payload = _make_trilingual_payload(pack)

        class _SingleCallClient:
            supports_response_schema = True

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
                response_schema: dict[str, Any] | None = None,
            ) -> str:
                calls.append({"repairs": repair_turns, "has_schema": response_schema is not None})
                return json.dumps(valid_payload, ensure_ascii=False)

            def close(self) -> None:
                pass

        client = _SingleCallClient()
        res1 = generate_trilingual_prediction(
            store,
            pack,
            client=client,
            generated_at="2026-11-28T12:00:00Z",
            single_call_trilingual=True,
        )
        assert len(calls) == 1
        assert calls[0]["has_schema"] is True
        assert sum(gp.llm_calls_made for gp in res1.by_lang.values()) == 1
        assert all(not gp.used_fallback and gp.why_source == "llm" for gp in res1.by_lang.values())

        # Repeat call hits standard per-language SQLite cache (works in BOTH modes!)
        res2 = generate_trilingual_prediction(
            store,
            pack,
            client=client,
            generated_at="2026-11-28T12:05:00Z",
            single_call_trilingual=True,
        )
        assert len(calls) == 1
        assert all(gp.cache_hit and gp.llm_calls_made == 0 for gp in res2.by_lang.values())

        # Compatible with 3-call mode reading the exact same SQLite cache rows
        res3 = generate_trilingual_prediction(
            store,
            pack,
            client=client,
            generated_at="2026-11-28T12:10:00Z",
            single_call_trilingual=False,
        )
        assert len(calls) == 1
        assert all(gp.cache_hit for gp in res3.by_lang.values())

        # 3. Partial-language retry failure preserves valid en/kk LLM outputs and falls back ONLY ru
        retry_calls = 0

        class _PartialFailClient:
            supports_response_schema = False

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
                nonlocal retry_calls
                retry_calls += 1
                return json.dumps(bad_ru, ensure_ascii=False)

            def close(self) -> None:
                pass

        res_partial = generate_trilingual_prediction(
            store,
            pack,
            client=_PartialFailClient(),
            force_refresh=True,
            generated_at="2026-11-28T12:15:00Z",
            single_call_trilingual=True,
        )
        assert retry_calls == 2
        assert sum(gp.llm_calls_made for gp in res_partial.by_lang.values()) == 2
        assert res_partial.by_lang["en"].why_source == "llm"
        assert res_partial.by_lang["kk"].why_source == "llm"
        assert res_partial.by_lang["ru"].why_source == "template"
        assert res_partial.by_lang["ru"].used_fallback is True

        # 4. Russian natural illustrative phrasing passes while Kazakh leakage in ru is rejected
        ok_ru_order = _make_trilingual_payload(
            pack,
            ru_why_override=(
                "Базовые вероятности: хозяева 28%, ничья 27%, гости 45%. "
                "Приведенный прогноз авторов голов носит иллюстративный характер."
            ),
        )
        ok_res = evaluate_trilingual_llm_output(json.dumps(ok_ru_order, ensure_ascii=False), pack)
        assert ok_res.is_fully_valid
        kk_leak_in_ru = _make_trilingual_payload(
            pack,
            ru_why_override=(
                "Базовые вероятности: хозяева 28%, ничья 27%, гости 45%. "
                "Прогноз голов представлен как иллюстративті сценарий."
            ),
        )
        leak_res = evaluate_trilingual_llm_output(
            json.dumps(kk_leak_in_ru, ensure_ascii=False), pack
        )
        assert not leak_res.is_fully_valid
        assert leak_res.per_lang_errors["ru"]
    finally:
        store.close()
