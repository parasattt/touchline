"""Strict Pydantic JSON schemas and domain-invariant validation for LLM match outputs."""

from __future__ import annotations

import contextlib
import json
import re
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from touchline.models.confidence import (
    ConfidenceTier,
    classify_confidence_tier,
    compute_scoreline_entropy,
    resolve_predicted_score_probability,
)
from touchline.models.feature_pack import MatchFeaturePack

SupportedLang = Literal["en", "kk", "ru"]
SUPPORTED_LANGS: tuple[SupportedLang, ...] = ("en", "kk", "ru")

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
_CYRILLIC_RE = re.compile(r"[А-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]")
_FORBIDDEN_BETTING_RE = re.compile(
    r"\b(odds|bookmaker|bookmakers|betting|wager|parlay|handicap\s+line|moneyline|"
    r"букмекер\w*|ставк\w*|коэффициент\w*|бәс\s+тігу)\b",
    re.IGNORECASE,
)
_PERCENT_RE = re.compile(
    r"(\d{1,3}(?:[.,]\d+)?)\s*(?:%|пайыз\w*|процент\w*)",
    re.IGNORECASE,
)
_ILLUSTRATIVE_SCENARIO_RE: dict[SupportedLang, re.Pattern[str]] = {
    "en": re.compile(
        r"\b(illustrative\s+scenario|illustrative\s+(?:scorer|goal|minute|timeline|example)"
        r"|scenario\s+is\s+illustrative)\b",
        re.IGNORECASE,
    ),
    "ru": re.compile(
        r"(иллюстративн\w+\s+(?:\w+\s+)?(?:сценар\w*|прогноз\w*|вариант\w*|пример\w*|характер\w*)"
        r"|сценар\w*\s+(?:\w+\s+){0,2}иллюстративн\w+"
        r"|условн\w+\s+сценар\w*|ориентировочн\w+\s+сценар\w*)",
        re.IGNORECASE,
    ),
    "kk": re.compile(
        r"(иллюстратив\w*\s+сценар\w*|иллюстрац\w+\s+сценар\w*"
        r"|көрнекі\s+сценар\w*|шартты\s+сценар\w*|болжамды\s+көрнекі\s+сценар\w*)",
        re.IGNORECASE,
    ),
}
_OVERCONFIDENT_CERTAINTY_RE: dict[SupportedLang, re.Pattern[str]] = {
    "en": re.compile(
        r"\b(will\s+(?:definitely\s+|certainly\s+|surely\s+)?win|guaranteed|certain(?:ly)?"
        r"|sure\s+to\s+win|locked\s+in|no\s+doubt|undoubtedly"
        r"|inevitably\s+win|assured\s+victory)\b",
        re.IGNORECASE,
    ),
    "ru": re.compile(
        r"(точно\s+(?:побед\w*|выигра\w*|обыгра\w*|возьм\w*)|гарантирован\w*"
        r"|несомненн\w*|безусловн\w*\s+(?:побед\w*|выигра\w*)"
        r"|наверняка\s+(?:побед\w*|выигра\w*)|стопроцентн\w*|100\s*%\s*(?:побед\w*|выигра\w*)"
        r"|обязательно\s+(?:побед\w*|выигра\w*)|без\s+сомнений|неизбежн\w*\s+побед\w*"
        r"|гарантия\s+побед\w*)",
        re.IGNORECASE,
    ),
    "kk": re.compile(
        r"(сөзсіз|міндетті\s+түрде\s+жең\w*|кепілді\w*|кепілдендірілген"
        r"|нақты\s+жең\w*|күмәнсіз|100\s*%\s*жең\w*|анық\s+жең\w*"
        r"|сенімді\s+түрде\s+жең\w*)",
        re.IGNORECASE,
    ),
}
_NEGATED_CERTAINTY_EN_RE = re.compile(
    r"\b(?:not|never|far\s+from|rather\s+than|hardly|scarcely|anything\s+but|no)\s+"
    r"(?:a\s+)?(?:guaranteed|certain(?:ly)?)\b",
    re.IGNORECASE,
)


def _has_overconfident_certainty(text: str, lang: SupportedLang) -> bool:
    """Return True if ``text`` asserts overconfident certainty (ignoring negated humility)."""
    cleaned = _NEGATED_CERTAINTY_EN_RE.sub(" ", text) if lang == "en" else text
    return bool(_OVERCONFIDENT_CERTAINTY_RE[lang].search(cleaned))


_CLAIM_HIGH_CONF_RE: dict[SupportedLang, re.Pattern[str]] = {
    "en": re.compile(r"\b(high\s+confidence|strong\s+certainty)\b", re.IGNORECASE),
    "ru": re.compile(r"(высок\w+\s+уверенност\w*)", re.IGNORECASE),
    "kk": re.compile(r"(жоғары\s+сенімділік\w*)", re.IGNORECASE),
}
_CLAIM_LOW_CONF_RE: dict[SupportedLang, re.Pattern[str]] = {
    "en": re.compile(r"\b(low\s+confidence)\b", re.IGNORECASE),
    "ru": re.compile(r"(низк\w+\s+уверенност\w*)", re.IGNORECASE),
    "kk": re.compile(r"(төмен\s+сенімділік\w*)", re.IGNORECASE),
}


class LlmValidationError(ValueError):
    """Raised when an LLM JSON response fails schema or domain grounding checks."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("; ".join(errors))


class LlmScore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    home: int = Field(ge=0, le=15)
    away: int = Field(ge=0, le=15)


class LlmProbabilities(BaseModel):
    model_config = ConfigDict(extra="forbid")

    home_win: float = Field(ge=0.0, le=1.0)
    draw: float = Field(ge=0.0, le=1.0)
    away_win: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _check_unit_sum(self) -> LlmProbabilities:
        total = self.home_win + self.draw + self.away_win
        if abs(total - 1.0) > 1e-4:
            raise ValueError(f"probabilities must sum to 1.0 (got {total:.6f})")
        return self


class LlmScorerEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    player_id: str = Field(min_length=1, max_length=128)
    player_name: str = Field(min_length=1, max_length=128)
    team: Literal["home", "away"]
    minute: int = Field(ge=1, le=90)
    added_time: int | None = Field(default=None, ge=0, le=5)
    confidence: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _check_effective_minute(self) -> LlmScorerEvent:
        eff = self.minute + (self.added_time or 0)
        if not (1 <= eff <= 95):
            raise ValueError(f"effective minute must lie in 1..95 (got {eff})")
        return self


class LlmKeyFactor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
    label: str = Field(min_length=2, max_length=96)

    @model_validator(mode="after")
    def _check_id_and_label(self) -> LlmKeyFactor:
        if not _ID_RE.match(self.id):
            raise ValueError(f"key_factor id {self.id!r} must match contract id pattern")
        if not self.label.strip():
            raise ValueError("key_factor label must be non-empty")
        return self


class LlmNarrativeOutput(BaseModel):
    """Strict structured JSON contract returned by any LLM provider."""

    model_config = ConfigDict(extra="forbid")

    predicted_score: LlmScore
    probabilities: LlmProbabilities
    predicted_scorers: list[LlmScorerEvent]
    key_factors: list[LlmKeyFactor] = Field(min_length=1, max_length=5)
    why: str = Field(min_length=20, max_length=650)

    @model_validator(mode="after")
    def _check_unique_factors_and_no_betting(self) -> LlmNarrativeOutput:
        ids = [kf.id for kf in self.key_factors]
        if len(set(ids)) != len(ids):
            raise ValueError("key_factors must have unique ids")
        cleaned_why = self.why.strip()
        if len(cleaned_why) < 20:
            raise ValueError("why explanation must be at least 20 non-whitespace characters")
        if _FORBIDDEN_BETTING_RE.search(cleaned_why):
            raise ValueError("why explanation must not mention bookmakers, odds, or betting")
        for kf in self.key_factors:
            if _FORBIDDEN_BETTING_RE.search(kf.label):
                raise ValueError("key_factors must not mention bookmakers, odds, or betting")
        return self


class LlmLocalizedText(BaseModel):
    """Localized UI chip labels across all three supported Touchline locales."""

    model_config = ConfigDict(extra="forbid")

    en: str = Field(min_length=2, max_length=96)
    kk: str = Field(min_length=2, max_length=96)
    ru: str = Field(min_length=2, max_length=96)

    @model_validator(mode="after")
    def _check_non_empty_and_no_betting(self) -> LlmLocalizedText:
        for lang in SUPPORTED_LANGS:
            val = str(getattr(self, lang)).strip()
            if not val:
                raise ValueError(f"localized label.{lang} must be non-empty")
            if _FORBIDDEN_BETTING_RE.search(val):
                raise ValueError(
                    f"localized label.{lang} must not mention bookmakers, odds, or betting"
                )
        return self


class LlmLocalizedWhy(BaseModel):
    """Localized 2-3 sentence match reasoning across en, kk, and ru."""

    model_config = ConfigDict(extra="forbid")

    en: str = Field(min_length=20, max_length=650)
    kk: str = Field(min_length=20, max_length=650)
    ru: str = Field(min_length=20, max_length=650)

    @model_validator(mode="after")
    def _check_why_lengths_and_no_betting(self) -> LlmLocalizedWhy:
        for lang in SUPPORTED_LANGS:
            cleaned = str(getattr(self, lang)).strip()
            if len(cleaned) < 20:
                raise ValueError(
                    f"why.{lang} explanation must be at least 20 non-whitespace characters"
                )
            if _FORBIDDEN_BETTING_RE.search(cleaned):
                raise ValueError(
                    f"why.{lang} explanation must not mention bookmakers, odds, or betting"
                )
        return self


class LlmTrilingualKeyFactor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
    label: LlmLocalizedText

    @model_validator(mode="after")
    def _check_id(self) -> LlmTrilingualKeyFactor:
        if not _ID_RE.match(self.id):
            raise ValueError(f"key_factor id {self.id!r} must match contract id pattern")
        return self


class LlmTrilingualNarrativeOutput(BaseModel):
    """Single-call trilingual structured JSON contract returning en, kk, and ru together."""

    model_config = ConfigDict(extra="forbid")

    predicted_score: LlmScore
    probabilities: LlmProbabilities
    predicted_scorers: list[LlmScorerEvent]
    key_factors: list[LlmTrilingualKeyFactor] = Field(min_length=1, max_length=5)
    why: LlmLocalizedWhy

    @model_validator(mode="after")
    def _check_unique_factors(self) -> LlmTrilingualNarrativeOutput:
        ids = [kf.id for kf in self.key_factors]
        if len(set(ids)) != len(ids):
            raise ValueError("key_factors must have unique ids")
        return self

    def to_localized_output(self, lang: SupportedLang) -> LlmNarrativeOutput:
        """Project the trilingual output onto a single locale's ``LlmNarrativeOutput``."""
        return LlmNarrativeOutput(
            predicted_score=self.predicted_score,
            probabilities=self.probabilities,
            predicted_scorers=list(self.predicted_scorers),
            key_factors=[
                LlmKeyFactor(id=kf.id, label=str(getattr(kf.label, lang)))
                for kf in self.key_factors
            ],
            why=str(getattr(self.why, lang)),
        )


@dataclass(frozen=True)
class TrilingualValidationResult:
    """Granular per-language and shared-field validation report for single-call trilingual JSON."""

    valid_by_lang: dict[SupportedLang, LlmNarrativeOutput]
    shared_errors: list[str]
    per_lang_errors: dict[SupportedLang, list[str]]

    @property
    def all_errors(self) -> list[str]:
        errs: list[str] = list(self.shared_errors)
        for lang in SUPPORTED_LANGS:
            for msg in self.per_lang_errors.get(lang, []):
                errs.append(f"[{lang}] {msg}")
        return errs

    @property
    def is_fully_valid(self) -> bool:
        return not self.shared_errors and all(
            not self.per_lang_errors.get(lang) for lang in SUPPORTED_LANGS
        )


def _inline_json_schema_node(node: Any, defs: dict[str, Any]) -> Any:
    """Recursively dereference ``$defs``/``$ref`` and tighten objects for provider strict mode."""
    if isinstance(node, list):
        return [_inline_json_schema_node(item, defs) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        ref = str(node["$ref"])
        prefix = "#/$defs/"
        if ref.startswith(prefix):
            target_name = ref[len(prefix) :]
            resolved = _inline_json_schema_node(defs[target_name], defs)
            if isinstance(resolved, dict):
                return resolved
        raise ValueError(f"Unsupported JSON schema ref: {ref}")

    out: dict[str, Any] = {}
    for k, v in node.items():
        if k in {"$defs", "title", "default"}:
            continue
        out[k] = _inline_json_schema_node(v, defs)

    if out.get("type") == "object" and isinstance(out.get("properties"), dict):
        out["additionalProperties"] = False
        # Provider strict JSON-schema modes (OpenAI strict, Gemini responseJsonSchema)
        # work best when every declared property is listed under required.
        out["required"] = list(out["properties"].keys())
    return out


def build_narrative_json_schema() -> dict[str, Any]:
    """Return a self-contained JSON Schema derived directly from ``LlmNarrativeOutput``."""
    raw = LlmNarrativeOutput.model_json_schema()
    defs = raw.get("$defs")
    defs_dict = defs if isinstance(defs, dict) else {}
    inlined = _inline_json_schema_node(raw, defs_dict)
    if not isinstance(inlined, dict):
        raise RuntimeError("Failed to build narrative JSON schema object")
    return inlined


def build_trilingual_narrative_json_schema() -> dict[str, Any]:
    """Return a self-contained JSON Schema for ``LlmTrilingualNarrativeOutput``."""
    raw = LlmTrilingualNarrativeOutput.model_json_schema()
    defs = raw.get("$defs")
    defs_dict = defs if isinstance(defs, dict) else {}
    inlined = _inline_json_schema_node(raw, defs_dict)
    if not isinstance(inlined, dict):
        raise RuntimeError("Failed to build trilingual narrative JSON schema object")
    return inlined


def _strip_code_fences(raw_text: str) -> str:
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _valid_squad_map(pack: MatchFeaturePack, team: Literal["home", "away"]) -> dict[str, str]:
    """Return all valid non-excluded squad ``player_id -> player_name`` for one side."""
    valid: dict[str, str] = {}
    lineup = pack.home_lineup if team == "home" else pack.away_lineup
    if lineup is not None:
        for p in lineup.players:
            valid[p.player_id] = p.player_name
    cands = pack.scenario.home_candidates if team == "home" else pack.scenario.away_candidates
    for c in cands:
        valid[c.player_id] = c.player_name
    return valid


def _validate_shared_match_invariants(
    predicted_score: LlmScore,
    probabilities: LlmProbabilities,
    predicted_scorers: list[LlmScorerEvent],
    pack: MatchFeaturePack,
) -> list[str]:
    """Validate language-independent scoreline, verbatim probability, and squad invariants."""
    errors: list[str] = []

    # 1. Predicted score must belong to the statistical baseline's top-5 scorelines
    top5 = [
        (int(item["score"]["home"]), int(item["score"]["away"]))
        for item in pack.baseline["top_scorelines"][:5]
    ]
    chosen_score = (predicted_score.home, predicted_score.away)
    if chosen_score not in top5:
        errors.append(
            f"predicted_score {chosen_score[0]}-{chosen_score[1]} is not in baseline top-5 {top5}"
        )

    # 2. Probabilities must be copied verbatim from baseline (never invented or altered)
    base_p = pack.baseline["probabilities"]
    for field_name in ("home_win", "draw", "away_win"):
        got_v = float(getattr(probabilities, field_name))
        exp_v = float(base_p[field_name])
        if abs(got_v - exp_v) > 1e-4:
            errors.append(
                f"probabilities.{field_name} ({got_v:.6f}) must match baseline ({exp_v:.6f})"
            )

    # 3. Scorer goal counts must match predicted_score when squad candidates exist;
    #    never invent players for a side whose squad history is genuinely unavailable (e.g. MW1).
    valid_home = _valid_squad_map(pack, "home")
    valid_away = _valid_squad_map(pack, "away")
    h_goals = sum(1 for e in predicted_scorers if e.team == "home")
    a_goals = sum(1 for e in predicted_scorers if e.team == "away")

    if valid_home:
        if h_goals != predicted_score.home:
            errors.append(
                f"predicted_scorers home count ({h_goals}) must equal predicted_score.home "
                f"({predicted_score.home})"
            )
    elif h_goals > 0:
        errors.append(
            "predicted_scorers must not invent home players when no valid home squad is available"
        )

    if valid_away:
        if a_goals != predicted_score.away:
            errors.append(
                f"predicted_scorers away count ({a_goals}) must equal predicted_score.away "
                f"({predicted_score.away})"
            )
    elif a_goals > 0:
        errors.append(
            "predicted_scorers must not invent away players when no valid away squad is available"
        )

    prev_t: tuple[int, int] = (-1, -1)
    for idx, ev in enumerate(predicted_scorers):
        pool = valid_home if ev.team == "home" else valid_away
        if ev.player_id not in pool:
            errors.append(
                f"predicted_scorers[{idx}].player_id {ev.player_id!r} "
                f"is not in valid {ev.team} squad"
            )
        cur_t = (ev.minute, ev.added_time or 0)
        if cur_t < prev_t:
            errors.append("predicted_scorers must be sorted in chronological minute order")
            break
        prev_t = cur_t

    return errors


def _validate_localized_text_invariants(
    output: LlmNarrativeOutput,
    pack: MatchFeaturePack,
    lang: SupportedLang,
) -> list[str]:
    """Validate script, '%' citation, illustrative scenario, and confidence-tier framing."""
    errors: list[str] = []
    base_p = pack.baseline["probabilities"]

    # 4. Script sanity check for requested language (en vs kk/ru)
    cyr_count = len(_CYRILLIC_RE.findall(output.why))
    if lang in {"kk", "ru"} and cyr_count < 15:
        errors.append(f"why explanation for lang={lang!r} must be written in {lang} (Cyrillic)")
    elif lang == "en" and cyr_count > 5:
        errors.append("why explanation for lang='en' must be written in English")

    # 5. Explanation must cite at least one concrete grounded probability percentage
    raw_pcts = _PERCENT_RE.findall(output.why)
    chosen_score_prob = resolve_predicted_score_probability(
        (output.predicted_score.home, output.predicted_score.away),
        pack.baseline["top_scorelines"],
    )
    allowed_pcts = [
        float(base_p["home_win"]) * 100.0,
        float(base_p["draw"]) * 100.0,
        float(base_p["away_win"]) * 100.0,
        chosen_score_prob * 100.0,
    ]
    parsed_pcts: list[float] = []
    for raw_num in raw_pcts:
        with contextlib.suppress(ValueError):
            parsed_pcts.append(float(raw_num.replace(",", ".")))
    if not parsed_pcts:
        errors.append(
            "why explanation must cite the baseline probabilities (at least one '%' percentage)"
        )
    elif not any(abs(cited - target) <= 1.5 for cited in parsed_pcts for target in allowed_pcts):
        rounded_targets = [round(t) for t in allowed_pcts]
        errors.append(
            f"why cited percentages {parsed_pcts} do not match baseline probabilities "
            f"(expected near {rounded_targets}%)"
        )

    # 6. Explanation must describe scorers/minutes explicitly as an illustrative scenario
    if not _ILLUSTRATIVE_SCENARIO_RE[lang].search(output.why):
        expected_phrase = {
            "en": "'illustrative scenario'",
            "ru": "'иллюстративный сценарий'",
            "kk": "'иллюстративті сценарий'",
        }[lang]
        errors.append(
            f"why explanation must describe projected scorers/minutes as an {expected_phrase}"
        )

    # 7. Consistency with deterministic confidence_tier & anti-overconfidence guard
    raw_tier = pack.baseline.get("confidence_tier")
    if raw_tier in {"low", "medium", "high"}:
        det_tier: ConfidenceTier = raw_tier
    else:
        ent = compute_scoreline_entropy(top_scorelines=pack.baseline["top_scorelines"])
        det_tier = classify_confidence_tier(base_p, scoreline_entropy=ent)

    if det_tier in {"low", "medium"}:
        if _has_overconfident_certainty(output.why, lang):
            errors.append(
                f"why explanation uses overconfident certainty language for "
                f"deterministic confidence_tier={det_tier!r}"
            )
        for kf in output.key_factors:
            if _has_overconfident_certainty(kf.label, lang):
                errors.append(
                    f"key_factor {kf.id!r} uses overconfident certainty language for "
                    f"deterministic confidence_tier={det_tier!r}"
                )

    if det_tier == "low" and _CLAIM_HIGH_CONF_RE[lang].search(output.why):
        errors.append("why explanation claims high confidence when deterministic tier is 'low'")
    if det_tier == "high" and _CLAIM_LOW_CONF_RE[lang].search(output.why):
        errors.append("why explanation claims low confidence when deterministic tier is 'high'")

    return errors


def validate_llm_output_against_feature_pack(
    raw_text: str,
    pack: MatchFeaturePack,
    lang: SupportedLang,
) -> LlmNarrativeOutput:
    """Parse and strictly validate LLM JSON against Pydantic schema and feature-pack invariants."""
    cleaned = _strip_code_fences(raw_text)
    try:
        parsed_json = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise LlmValidationError([f"Invalid JSON syntax: {exc}"]) from exc

    try:
        output = LlmNarrativeOutput.model_validate(parsed_json)
    except ValidationError as exc:
        errs = [f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()]
        raise LlmValidationError(errs) from exc

    errors = _validate_shared_match_invariants(
        output.predicted_score,
        output.probabilities,
        output.predicted_scorers,
        pack,
    )
    errors.extend(_validate_localized_text_invariants(output, pack, lang))

    if errors:
        raise LlmValidationError(errors)

    return output


def evaluate_trilingual_llm_output(
    raw_text: str,
    pack: MatchFeaturePack,
) -> TrilingualValidationResult:
    """Parse and validate single-call trilingual JSON with granular per-language error tracking.

    Even if one locale fails schema/framing validation, any sibling locales whose shared
    fields and localized narrative pass every invariant are returned in ``valid_by_lang``
    so callers can perform targeted repair or partial fallback without discarding good locales.
    """
    per_lang_errors: dict[SupportedLang, list[str]] = {lang: [] for lang in SUPPORTED_LANGS}
    valid_by_lang: dict[SupportedLang, LlmNarrativeOutput] = {}

    cleaned = _strip_code_fences(raw_text)
    try:
        parsed_json = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        msg = f"Invalid JSON syntax: {exc}"
        return TrilingualValidationResult(
            valid_by_lang={},
            shared_errors=[msg],
            per_lang_errors=per_lang_errors,
        )

    if not isinstance(parsed_json, dict):
        return TrilingualValidationResult(
            valid_by_lang={},
            shared_errors=["Top-level JSON value must be an object"],
            per_lang_errors=per_lang_errors,
        )

    try:
        tri = LlmTrilingualNarrativeOutput.model_validate(parsed_json)
        shared_errors = _validate_shared_match_invariants(
            tri.predicted_score,
            tri.probabilities,
            tri.predicted_scorers,
            pack,
        )
        for lang in SUPPORTED_LANGS:
            loc = tri.to_localized_output(lang)
            loc_errs = _validate_localized_text_invariants(loc, pack, lang)
            per_lang_errors[lang] = loc_errs
            if not shared_errors and not loc_errs:
                valid_by_lang[lang] = loc
        return TrilingualValidationResult(
            valid_by_lang=valid_by_lang,
            shared_errors=shared_errors,
            per_lang_errors=per_lang_errors,
        )
    except ValidationError as exc:
        # Attempt granular per-language projection so a schema slip in one locale
        # (e.g., why.ru > 650 chars) does not unnecessarily discard valid sibling locales.
        raw_score = parsed_json.get("predicted_score")
        raw_probs = parsed_json.get("probabilities")
        raw_scorers = parsed_json.get("predicted_scorers")
        raw_kfs = parsed_json.get("key_factors")
        raw_why = parsed_json.get("why")

        shared_errors = []
        try:
            score_obj = LlmScore.model_validate(raw_score)
            probs_obj = LlmProbabilities.model_validate(raw_probs)
            if not isinstance(raw_scorers, list):
                raise ValueError("predicted_scorers must be a list")
            scorer_objs = [LlmScorerEvent.model_validate(item) for item in raw_scorers]
            shared_errors = _validate_shared_match_invariants(
                score_obj, probs_obj, scorer_objs, pack
            )
        except (ValidationError, ValueError):
            errs = [f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()]
            return TrilingualValidationResult(
                valid_by_lang={},
                shared_errors=errs,
                per_lang_errors=per_lang_errors,
            )

        if not isinstance(raw_kfs, list) or not isinstance(raw_why, dict):
            errs = [f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()]
            return TrilingualValidationResult(
                valid_by_lang={},
                shared_errors=errs,
                per_lang_errors=per_lang_errors,
            )

        for lang in SUPPORTED_LANGS:
            proj_kfs: list[dict[str, Any]] = []
            for item in raw_kfs:
                if isinstance(item, dict):
                    lbl = item.get("label")
                    proj_kfs.append(
                        {
                            "id": item.get("id"),
                            "label": lbl.get(lang) if isinstance(lbl, dict) else None,
                        }
                    )
            projected = {
                "predicted_score": raw_score,
                "probabilities": raw_probs,
                "predicted_scorers": raw_scorers,
                "key_factors": proj_kfs,
                "why": raw_why.get(lang),
            }
            try:
                loc = LlmNarrativeOutput.model_validate(projected)
            except ValidationError as loc_exc:
                per_lang_errors[lang] = [
                    f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in loc_exc.errors()
                ]
                continue
            loc_errs = _validate_localized_text_invariants(loc, pack, lang)
            per_lang_errors[lang] = loc_errs
            if not shared_errors and not loc_errs:
                valid_by_lang[lang] = loc

        if not shared_errors and all(not per_lang_errors[lg] for lg in SUPPORTED_LANGS):
            # Catch extra top-level keys that failed strict model_validate(parsed_json)
            shared_errors = [
                f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()
            ]
            valid_by_lang = {}

        return TrilingualValidationResult(
            valid_by_lang=valid_by_lang,
            shared_errors=shared_errors,
            per_lang_errors=per_lang_errors,
        )


def validate_trilingual_llm_output_against_feature_pack(
    raw_text: str,
    pack: MatchFeaturePack,
) -> dict[SupportedLang, LlmNarrativeOutput]:
    """Parse and strictly validate single-call trilingual JSON across en, kk, and ru."""
    res = evaluate_trilingual_llm_output(raw_text, pack)
    if not res.is_fully_valid:
        raise LlmValidationError(res.all_errors)
    return res.valid_by_lang
