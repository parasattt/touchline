"""Server-side provider-agnostic LLM narrative layer with Pydantic validation & SQLite cache."""

from touchline.llm.client import (
    AnthropicLlmClient,
    GeminiLlmClient,
    LlmClient,
    LlmTransportError,
    OpenAiLlmClient,
    create_llm_client,
)
from touchline.llm.fallback import build_deterministic_fallback
from touchline.llm.schemas import (
    SUPPORTED_LANGS,
    LlmKeyFactor,
    LlmNarrativeOutput,
    LlmProbabilities,
    LlmScore,
    LlmScorerEvent,
    LlmValidationError,
    SupportedLang,
    validate_llm_output_against_feature_pack,
)
from touchline.llm.service import (
    PREDICTION_VERSION,
    PROMPT_VERSION,
    GeneratedPrediction,
    TrilingualPredictionResult,
    generate_localized_prediction,
    generate_trilingual_prediction,
)

__all__ = [
    "PREDICTION_VERSION",
    "PROMPT_VERSION",
    "SUPPORTED_LANGS",
    "AnthropicLlmClient",
    "GeminiLlmClient",
    "GeneratedPrediction",
    "LlmClient",
    "LlmKeyFactor",
    "LlmNarrativeOutput",
    "LlmProbabilities",
    "LlmScore",
    "LlmScorerEvent",
    "LlmTransportError",
    "LlmValidationError",
    "OpenAiLlmClient",
    "SupportedLang",
    "TrilingualPredictionResult",
    "build_deterministic_fallback",
    "create_llm_client",
    "generate_localized_prediction",
    "generate_trilingual_prediction",
    "validate_llm_output_against_feature_pack",
]
