"""Provider-agnostic LLM wrapper with a configurable primary and fallback.

Built-in names: groq, gemini (GROQ_* / GEMINI_* settings). Any other name is a custom provider defined in .env as
LLM_<NAME>_TYPE (openai_compatible | anthropic | gemini | groq), _API_KEY, _MODEL and, for openai_compatible, _BASE_URL.
"""
import json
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


def _strip_fences(text: str) -> str:
    """Some models wrap JSON in ```json fences even when asked not to."""
    m = re.fullmatch(r"\s*```(?:json)?\s*(.*?)\s*```\s*", text, re.DOTALL | re.IGNORECASE)
    return m.group(1) if m else text


def _api_error_detail(res) -> str:
    """The provider's own error message (Anthropic and OpenAI-style bodies), so failures are diagnosable."""
    try:
        err = res.json().get("error")
        msg = err.get("message") if isinstance(err, dict) else err
    except (ValueError, AttributeError):
        return ""
    return f" - {str(msg)[:300]}" if msg else ""


def _http_post(name: str, url: str, headers: dict, payload: dict, timeout: float) -> dict:
    """POST JSON and map transport and HTTP failures to ProviderError."""
    import httpx

    try:
        res = httpx.post(url, headers=headers, json=payload, timeout=timeout)
    except httpx.TimeoutException as exc:
        raise ProviderError(name, "timeout", "request timed out") from exc
    except httpx.TransportError as exc:
        raise ProviderError(name, "unavailable", "could not connect") from exc
    if res.status_code == 429:
        try:
            retry_after: float | None = float(res.headers.get("retry-after", ""))
        except ValueError:
            retry_after = None
        raise ProviderError(name, "rate_limit", "rate limit reached", retry_after)
    if res.status_code in (500, 502, 503, 504, 529):
        raise ProviderError(name, "unavailable", f"HTTP {res.status_code}")
    if res.status_code >= 400:
        raise ProviderError(name, "error", f"HTTP {res.status_code}{_api_error_detail(res)}")
    try:
        return res.json()
    except ValueError as exc:
        raise ProviderError(name, "error", "response was not JSON") from exc


def _parse_extra_body(name: str, raw: str) -> dict:
    """LLM_<NAME>_EXTRA_BODY: a JSON object merged into the request payload (empty means none)."""
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except ValueError as exc:
        raise ProviderError(name, "not_configured", f"LLM_{name.upper()}_EXTRA_BODY is not valid JSON") from exc
    if not isinstance(value, dict):
        raise ProviderError(name, "not_configured", f"LLM_{name.upper()}_EXTRA_BODY must be a JSON object")
    return value


class OpenAICompatibleProvider:
    """Any endpoint that speaks the OpenAI chat-completions API: OpenAI, OpenRouter, Together, Mistral, Ollama, ..."""

    def __init__(
        self,
        name: str,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float,
        json_mode: bool = True,
        extra_body: dict | None = None,
    ):
        self.name = name
        if not base_url or not model:
            raise ProviderError(name, "not_configured", f"LLM_{name.upper()}_BASE_URL and LLM_{name.upper()}_MODEL must be set")
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._key = api_key  # may be empty for local servers such as Ollama
        self._model = model
        self._timeout = timeout
        self._json_mode = json_mode
        # Provider-specific request fields, e.g. NVIDIA's chat_template_kwargs to switch off reasoning.
        self._extra_body = extra_body or {}

    def complete_json(self, system: str, user: str) -> str:
        payload: dict = {
            "model": self._model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0,
        }
        if self._json_mode:
            payload["response_format"] = {"type": "json_object"}
        payload.update(self._extra_body)
        headers = {"Authorization": f"Bearer {self._key}"} if self._key else {}
        data = _http_post(self.name, self._url, headers, payload, self._timeout)
        try:
            return _strip_fences(data["choices"][0]["message"]["content"] or "")
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(self.name, "error", "unexpected response shape") from exc


class AnthropicProvider:
    """Claude via the native Messages API."""

    API_URL = "https://api.anthropic.com/v1/messages"

    def __init__(
        self, name: str, api_key: str, model: str, timeout: float, max_tokens: int = 8192, workspace_id: str = ""
    ):
        self.name = name
        if not api_key or not model:
            raise ProviderError(name, "not_configured", f"LLM_{name.upper()}_API_KEY and LLM_{name.upper()}_MODEL must be set")
        self._key = api_key
        self._workspace_id = workspace_id  # only needed for API keys that are not scoped to a workspace
        self._model = model
        self._timeout = timeout
        self._max_tokens = max_tokens

    def complete_json(self, system: str, user: str) -> str:
        payload = {
            "model": self._model,
            "max_tokens": self._max_tokens,
            # No `temperature`: newer Claude models reject it as deprecated (HTTP 400).
            "system": system + "\n\nRespond with a single valid JSON object only, no prose or code fences.",
            "messages": [{"role": "user", "content": user}],
        }
        headers = {"x-api-key": self._key, "anthropic-version": "2023-06-01"}
        if self._workspace_id:
            headers["anthropic-workspace-id"] = self._workspace_id
        data = _http_post(self.name, self.API_URL, headers, payload, self._timeout)
        try:
            text = "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")
        except (KeyError, TypeError, AttributeError) as exc:
            raise ProviderError(self.name, "error", "unexpected response shape") from exc
        return _strip_fences(text)


_PROVIDERS = {"groq": GroqProvider, "gemini": GeminiProvider}
_CUSTOM_TYPES = ("openai_compatible", "anthropic", "gemini", "groq")


def _build_provider(name: str, s: Settings) -> Provider:
    """Built-in names use the GROQ_*/GEMINI_* settings; any other name is read from LLM_<NAME>_* settings."""
    if name in _PROVIDERS:
        return _PROVIDERS[name](s)
    ptype = s.custom_provider_setting(name, "type").lower()
    if not ptype:
        raise ProviderError(
            name,
            "not_configured",
            f"unknown provider: use groq, gemini, or define LLM_{name.upper()}_TYPE ({' | '.join(_CUSTOM_TYPES)})",
        )

    def get(field: str) -> str:
        return s.custom_provider_setting(name, field)

    timeout = s.llm_timeout_seconds
    if ptype == "openai_compatible":
        json_mode = get("json_mode").lower() not in ("off", "false", "0", "prompt_only")
        extra_body = _parse_extra_body(name, get("extra_body"))
        return OpenAICompatibleProvider(
            name, get("base_url"), get("api_key"), get("model"), timeout, json_mode, extra_body
        )
    if ptype == "anthropic":
        return AnthropicProvider(name, get("api_key"), get("model"), timeout, workspace_id=get("workspace_id"))
    if ptype in ("groq", "gemini"):
        # Reuse the SDK-backed providers under a custom name with its own key and model.
        override = s.model_copy(update={f"{ptype}_api_key": get("api_key"), f"{ptype}_model": get("model")})
        provider = _PROVIDERS[ptype](override)
        provider.name = name
        return provider
    raise ProviderError(name, "not_configured", f"unknown LLM_{name.upper()}_TYPE '{ptype}' (use: {' | '.join(_CUSTOM_TYPES)})")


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
        try:
            providers.append(_build_provider(name, s))
        except ProviderError as exc:
            errors.append(exc)
    return LLMClient(providers, errors, rate_limit_retries)
