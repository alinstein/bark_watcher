"""
LLM Provider Abstraction Layer

Provides a unified interface for different LLM backends:
- Local vLLM server
- Google Gemini API
- Anthropic Claude API

Easy to swap providers by changing config.yaml or LLM_PROVIDER env var.
"""

from functools import lru_cache
from typing import Optional

from config import Config, get_config
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI


class LLMProviderError(Exception):
    """Raised when LLM provider initialization fails."""

    pass


def get_llm(config: Optional[Config] = None) -> BaseChatModel:
    """
    Get the configured LLM instance.

    Supports:
    - "local": vLLM server with OpenAI-compatible API
    - "gemini": Google Gemini API
    - "claude": Anthropic Claude API

    Args:
        config: Optional config override. Uses global config if None.

    Returns:
        LangChain chat model instance.

    Raises:
        LLMProviderError: If provider is unknown or misconfigured.
    """
    if config is None:
        config = get_config()

    provider = config.get_current_provider()

    if provider.type == "vllm":
        if not provider.base_url:
            raise LLMProviderError("vLLM requires base_url. Set VLLM_BASE_URL env var.")
        return ChatOpenAI(
            base_url=provider.base_url,
            model=provider.model,
            api_key="not-needed",  # vLLM doesn't require API key
            temperature=0.7,
        )

    elif provider.type == "google":
        if not provider.api_key:
            raise LLMProviderError("Gemini requires API key. Set GOOGLE_API_KEY env var.")
        return ChatGoogleGenerativeAI(
            model=provider.model,
            google_api_key=provider.api_key,
            temperature=0.7,
        )

    elif provider.type == "anthropic":
        if not provider.api_key:
            raise LLMProviderError("Claude requires API key. Set ANTHROPIC_API_KEY env var.")
        return ChatAnthropic(
            model=provider.model,
            anthropic_api_key=provider.api_key,
            temperature=0.7,
        )

    else:
        raise LLMProviderError(f"Unknown provider type: {provider.type}. Supported: vllm, google, anthropic")


@lru_cache(maxsize=1)
def get_cached_llm() -> BaseChatModel:
    """Get a cached LLM instance (singleton pattern)."""
    return get_llm()


def test_llm_connection() -> tuple[bool, str]:
    """
    Test if the LLM is reachable and working.

    Returns:
        Tuple of (success: bool, message: str)
    """
    try:
        llm = get_llm()
        response = llm.invoke("Say 'woof' if you can hear me.")
        return True, f"Connected! Response: {response.content[:100]}"
    except Exception as e:
        return False, f"Connection failed: {str(e)}"
