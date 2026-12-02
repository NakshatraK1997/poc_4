"""Provider-agnostic LLM wrapper (Groq, Gemini) with a configurable primary and fallback."""
import logging
import re
import time
from typing import Protocol

from app.config import Settings, get_settings

log = logging.getLogger(__name__)


class ProviderError(Exception):
    """A single provider call failed. `kind` is one of: not_configured, rate_limit, timeout, unavailable, error."""

    def __init__(self, provider: str, kind: str, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.provider = provider
        self.kind = kind
        self.retry_after = retry_after  # seconds, when the provider says how long to wait


class LLMUnavailableError(Exception):
    """Every configured provider failed."""

    def __init__(self, errors: list[ProviderError]):
        self.errors = errors
        detail = "; ".join(f"{e.provider} ({e.kind}: {e})" for e in errors) or "no provider configured"
        super().__init__(f"AI providers unavailable - {detail}")


class Provider(Protocol):
    name: str

    def complete_json(self, system: str, user: str) -> str: ...


class GroqProvider:
    name = "groq"

    def __init__(self, settings: Settings):
        if not settings.groq_api_key or not settings.groq_model:
            raise ProviderError(self.name, "not_configured", "GROQ_API_KEY and GROQ_MODEL must be set in backend/.env")
        self._model = settings.groq_model
        self._key = settings.groq_api_key
        self._timeout = settings.llm_timeout_seconds

    def complete_json(self, system: str, user: str) -> str:
        import groq

        extra = {}
        if "gpt-oss" in self._model:
            # gpt-oss is a reasoning model: at default effort it can spend its whole completion budget on reasoning
            # and return truncated JSON (finish_reason "length" / HTTP 400 json_validate_failed).
            extra["reasoning_effort"] = "low"
        client = groq.Groq(api_key=self._key, timeout=self._timeout, max_retries=0)
        for attempt in (1, 2):
            try:
                res = client.chat.completions.create(
                    model=self._model,
                    messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                    response_format={"type": "json_object"},
                    temperature=0,
                    **extra,
                )
                return res.choices[0].message.content or ""
            except groq.RateLimitError as exc:
                wait = re.search(r"try again in ([\d.]+)s", str(exc))
                raise ProviderError(
                    self.name, "rate_limit", "rate limit reached", float(wait.group(1)) if wait else None
                ) from exc
            except groq.APITimeoutError as exc:
                raise ProviderError(self.name, "timeout", "request timed out") from exc
            except groq.APIConnectionError as exc:
                raise ProviderError(self.name, "unavailable", "could not connect") from exc
            except groq.APIStatusError as exc:
                # Groq rejects malformed model output with HTTP 400 json_validate_failed; sampling is not
                # deterministic, so one more attempt usually succeeds.
                if exc.status_code == 400 and "json_validate_failed" in str(exc) and attempt == 1:
                    log.warning("Groq returned invalid JSON (json_validate_failed); retrying once")
                    continue
                raise ProviderError(self.name, "error", f"HTTP {exc.status_code}") from exc
        raise AssertionError("unreachable")


class GeminiProvider:
    name = "gemini"

    def __init__(self, settings: Settings):
        if not settings.gemini_api_key or not settings.gemini_model:
            raise ProviderError(self.name, "not_configured", "GEMINI_API_KEY and GEMINI_MODEL must be set in backend/.env")
        self._model = settings.gemini_model
        self._key = settings.gemini_api_key
        self._timeout_ms = int(settings.llm_timeout_seconds * 1000)

    def complete_json(self, system: str, user: str) -> str:
        import httpx
        from google import genai
        from google.genai import errors, types

        try:
            client = genai.Client(api_key=self._key, http_options=types.HttpOptions(timeout=self._timeout_ms))
            res = client.models.generate_content(
                model=self._model,
                contents=user,
                config=types.GenerateContentConfig(
                    system_instruction=system, response_mime_type="application/json", temperature=0
                ),
            )
        except errors.APIError as exc:
            code = getattr(exc, "code", None)
            if code == 429:
                raise ProviderError(self.name, "rate_limit", "rate limit reached") from exc
            if code in (500, 502, 503, 504):
                raise ProviderError(self.name, "unavailable", f"HTTP {code}") from exc
            raise ProviderError(self.name, "error", f"HTTP {code}") from exc
        except httpx.TimeoutException as exc:
            raise ProviderError(self.name, "timeout", "request timed out") from exc
        except httpx.TransportError as exc:
            raise ProviderError(self.name, "unavailable", "could not connect") from exc
        return res.text or ""


_PROVIDERS = {"groq": GroqProvider, "gemini": GeminiProvider}


class LLMClient:
    """Tries each provider in order (primary, then fallback). Raises LLMUnavailableError if all fail.

    With rate_limit_retries > 0, if every provider failed and at least one was rate-limited with a short
    retry-after hint (<= MAX_RATE_LIMIT_WAIT seconds), waits once and tries the providers again.
    """

    MAX_RATE_LIMIT_WAIT = 30.0

    def __init__(
        self,
        providers: list[Provider],
        setup_errors: list[ProviderError] | None = None,
        rate_limit_retries: int = 0,
    ):
        self._providers = providers
        self._setup_errors = setup_errors or []
        self._rate_limit_retries = rate_limit_retries

    def complete_json(self, system: str, user: str) -> str:
        retries_left = self._rate_limit_retries
        while True:
            errors = list(self._setup_errors)
            waits: list[float] = []
            for p in self._providers:
                try:
                    return p.complete_json(system, user)
                except ProviderError as exc:
                    log.warning("LLM provider %s failed (%s): %s", exc.provider, exc.kind, exc)
                    errors.append(exc)
                    if exc.kind == "rate_limit" and exc.retry_after is not None:
                        waits.append(exc.retry_after)
            if retries_left > 0 and waits and min(waits) <= self.MAX_RATE_LIMIT_WAIT:
                retries_left -= 1
                delay = min(waits) + 1
                log.info("All providers failed; waiting %.1fs for rate limit to clear", delay)
                time.sleep(delay)
                continue
            raise LLMUnavailableError(errors)


def get_llm_client(settings: Settings | None = None, rate_limit_retries: int = 0) -> LLMClient:
    s = settings or get_settings()
    names = [n for n in (s.llm_primary_provider.strip().lower(), s.llm_fallback_provider.strip().lower()) if n]
    providers: list[Provider] = []
    errors: list[ProviderError] = []
    for name in dict.fromkeys(names):  # dedupe, keep order
        cls = _PROVIDERS.get(name)
        if cls is None:
            errors.append(ProviderError(name, "not_configured", f"unknown provider (use: {', '.join(_PROVIDERS)})"))
            continue
        try:
            providers.append(cls(s))
        except ProviderError as exc:
            errors.append(exc)
    return LLMClient(providers, errors, rate_limit_retries)
