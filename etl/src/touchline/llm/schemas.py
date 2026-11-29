"""Strict Pydantic JSON schemas and domain-invariant validation for LLM match outputs."""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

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

    errors: list[str] = []

    # 1. Predicted score must belong to the statistical baseline's top-5 scorelines
    top5 = [
        (int(item["score"]["home"]), int(item["score"]["away"]))
        for item in pack.baseline["top_scorelines"][:5]
    ]
    chosen_score = (output.predicted_score.home, output.predicted_score.away)
    if chosen_score not in top5:
        errors.append(
            f"predicted_score {chosen_score[0]}-{chosen_score[1]} is not in baseline top-5 {top5}"
        )

    # 2. Probabilities must be copied verbatim from baseline (never invented or altered)
    base_p = pack.baseline["probabilities"]
    for field_name in ("home_win", "draw", "away_win"):
        got_v = float(getattr(output.probabilities, field_name))
        exp_v = float(base_p[field_name])
        if abs(got_v - exp_v) > 1e-4:
            errors.append(
                f"probabilities.{field_name} ({got_v:.6f}) must match baseline ({exp_v:.6f})"
            )

    # 3. Scorer goal counts must match predicted_score exactly & players must be valid squad members
    h_goals = sum(1 for e in output.predicted_scorers if e.team == "home")
    a_goals = sum(1 for e in output.predicted_scorers if e.team == "away")
    if h_goals != output.predicted_score.home or a_goals != output.predicted_score.away:
        errors.append(
            f"predicted_scorers counts ({h_goals}-{a_goals}) must equal predicted_score "
            f"({output.predicted_score.home}-{output.predicted_score.away})"
        )

    valid_home = _valid_squad_map(pack, "home")
    valid_away = _valid_squad_map(pack, "away")
    prev_t: tuple[int, int] = (-1, -1)
    for idx, ev in enumerate(output.predicted_scorers):
        pool = valid_home if ev.team == "home" else valid_away
        if pool and ev.player_id not in pool:
            errors.append(
                f"predicted_scorers[{idx}].player_id {ev.player_id!r} "
                f"is not in valid {ev.team} squad"
            )
        cur_t = (ev.minute, ev.added_time or 0)
        if cur_t < prev_t:
            errors.append("predicted_scorers must be sorted in chronological minute order")
            break
        prev_t = cur_t

    # 4. Script sanity check for requested language (en vs kk/ru)
    cyr_count = len(_CYRILLIC_RE.findall(output.why))
    if lang in {"kk", "ru"} and cyr_count < 15:
        errors.append(f"why explanation for lang={lang!r} must be written in {lang} (Cyrillic)")
    elif lang == "en" and cyr_count > 5:
        errors.append("why explanation for lang='en' must be written in English")

    if errors:
        raise LlmValidationError(errors)

    return output
