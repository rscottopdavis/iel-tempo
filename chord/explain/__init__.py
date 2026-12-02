"""Provider-independent explanation adapter.

Only the deterministic (scripted, non-AI) mode is implemented. It is the default
and requires no API key, network access or model. Future modes are designed in
docs/architecture.md: "byo_ai" (export a briefing/prompt for Claude, ChatGPT or
Gemini via their normal UIs, then import and validate the response) and
"local_model" (e.g. Ollama). No AI provider dependency exists in this package.
"""

from .base import Explanation, Explainer, get_explainer
from .deterministic import DeterministicExplainer

__all__ = ["Explanation", "Explainer", "get_explainer", "DeterministicExplainer"]
