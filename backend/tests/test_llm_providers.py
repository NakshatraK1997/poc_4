import httpx
import pytest

from app.config import Settings
from app.services import llm
from app.services.llm import (
    AnthropicProvider,
    OpenAICompatibleProvider,
    ProviderError,
    _strip_fences,
    get_llm_client,
)


def _settings(**kw) -> Settings:
    return Settings(_env_file=None, **kw)


def _mock_post(monkeypatch, status=200, body=None, headers=None, capture=None, exc=None):
    def fake_post(url, headers=None, json=None, timeout=None):
        if capture is not None:
            capture.update(url=url, headers=headers, json=json)
        if exc:
            raise exc
        return httpx.Response(status, json=body if body is not None else {}, headers=_h)

    _h = headers or {}
    monkeypatch.setattr(httpx, "post", fake_post)


def test_strip_fences():
    assert _strip_fences('```json\n{"a": 1}\n```') == '{"a": 1}'
    assert _strip_fences('{"a": 1}') == '{"a": 1}'


def test_openai_compatible_success_and_request_shape(monkeypatch):
    seen: dict = {}
    _mock_post(monkeypatch, body={"choices": [{"message": {"content": '{"ok": true}'}}]}, capture=seen)
    p = OpenAICompatibleProvider("x", "https://api.example.com/v1/", "k", "m1", 5)
    assert p.complete_json("sys", "usr") == '{"ok": true}'
    assert seen["url"] == "https://api.example.com/v1/chat/completions"
    assert seen["headers"] == {"Authorization": "Bearer k"}
    assert seen["json"]["response_format"] == {"type": "json_object"}


def test_openai_compatible_json_mode_off_and_no_key(monkeypatch):
    seen: dict = {}
    _mock_post(monkeypatch, body={"choices": [{"message": {"content": "```json\n{}\n```"}}]}, capture=seen)
    p = OpenAICompatibleProvider("local", "http://localhost:11434/v1", "", "llama3", 5, json_mode=False)
    assert p.complete_json("s", "u") == "{}"
    assert "response_format" not in seen["json"]
    assert seen["headers"] == {}


def test_openai_compatible_extra_body_is_merged(monkeypatch):
    seen: dict = {}
    _mock_post(monkeypatch, body={"choices": [{"message": {"content": "{}"}}]}, capture=seen)
    extra = {"chat_template_kwargs": {"enable_thinking": False}}
    OpenAICompatibleProvider("x", "http://h/v1", "k", "m", 5, extra_body=extra).complete_json("s", "u")
    assert seen["json"]["chat_template_kwargs"] == {"enable_thinking": False}
    assert seen["json"]["model"] == "m"


def test_extra_body_from_settings_and_validation(monkeypatch):
    monkeypatch.setenv("LLM_NV_TYPE", "openai_compatible")
    monkeypatch.setenv("LLM_NV_BASE_URL", "http://h/v1")
    monkeypatch.setenv("LLM_NV_MODEL", "m")
    monkeypatch.setenv("LLM_NV_EXTRA_BODY", '{"a": 1}')
    ok = get_llm_client(_settings(llm_primary_provider="nv"))
    assert ok._providers[0]._extra_body == {"a": 1}
    for bad in ("{not json", "[1]"):
        monkeypatch.setenv("LLM_NV_EXTRA_BODY", bad)
        client = get_llm_client(_settings(llm_primary_provider="nv"))
        assert client._providers == [] and "EXTRA_BODY" in str(client._setup_errors[0])


def test_anthropic_success_and_request_shape(monkeypatch):
    seen: dict = {}
    _mock_post(monkeypatch, body={"content": [{"type": "text", "text": '{"ok": 1}'}]}, capture=seen)
    assert AnthropicProvider("claude", "key", "model-x", 5).complete_json("sys", "usr") == '{"ok": 1}'
    assert seen["headers"]["x-api-key"] == "key"
    assert seen["headers"]["anthropic-version"]
    assert seen["json"]["model"] == "model-x"
    assert seen["json"]["messages"] == [{"role": "user", "content": "usr"}]


@pytest.mark.parametrize(
    "status,kind", [(429, "rate_limit"), (503, "unavailable"), (529, "unavailable"), (401, "error")]
)
def test_http_errors_map_to_provider_error(monkeypatch, status, kind):
    _mock_post(monkeypatch, status=status, headers={"retry-after": "7"} if status == 429 else None)
    with pytest.raises(ProviderError) as e:
        OpenAICompatibleProvider("x", "http://h/v1", "k", "m", 5).complete_json("s", "u")
    assert e.value.kind == kind
    if status == 429:
        assert e.value.retry_after == 7


def test_timeout_and_connection_errors(monkeypatch):
    _mock_post(monkeypatch, exc=httpx.ReadTimeout("t"))
    with pytest.raises(ProviderError) as e:
        AnthropicProvider("c", "k", "m", 5).complete_json("s", "u")
    assert e.value.kind == "timeout"
    _mock_post(monkeypatch, exc=httpx.ConnectError("c"))
    with pytest.raises(ProviderError) as e:
        AnthropicProvider("c", "k", "m", 5).complete_json("s", "u")
    assert e.value.kind == "unavailable"


def test_bad_response_shape(monkeypatch):
    _mock_post(monkeypatch, body={"nope": 1})
    with pytest.raises(ProviderError) as e:
        OpenAICompatibleProvider("x", "http://h/v1", "k", "m", 5).complete_json("s", "u")
    assert e.value.kind == "error"


def test_missing_config_is_not_configured():
    with pytest.raises(ProviderError) as e:
        AnthropicProvider("c", "", "m", 5)
    assert e.value.kind == "not_configured"
    with pytest.raises(ProviderError):
        OpenAICompatibleProvider("x", "", "k", "m", 5)


def test_factory_builds_custom_providers_from_env(monkeypatch):
    for k, v in {
        "LLM_SMART_TYPE": "anthropic",
        "LLM_SMART_API_KEY": "k1",
        "LLM_SMART_MODEL": "claude-x",
        "LLM_LOCAL_TYPE": "openai_compatible",
        "LLM_LOCAL_BASE_URL": "http://localhost:11434/v1",
        "LLM_LOCAL_MODEL": "llama3",
    }.items():
        monkeypatch.setenv(k, v)
    client = get_llm_client(_settings(llm_primary_provider="smart", llm_fallback_provider="local"))
    assert [type(p) for p in client._providers] == [AnthropicProvider, OpenAICompatibleProvider]
    assert [p.name for p in client._providers] == ["smart", "local"]
    assert client._setup_errors == []


def test_factory_reports_unknown_and_unconfigured_names():
    client = get_llm_client(_settings(llm_primary_provider="mystery", llm_fallback_provider="groq"))
    assert client._providers == []
    kinds = {(e.provider, e.kind) for e in client._setup_errors}
    assert kinds == {("mystery", "not_configured"), ("groq", "not_configured")}


def test_factory_unknown_custom_type(monkeypatch):
    monkeypatch.setenv("LLM_ODD_TYPE", "carrier_pigeon")
    client = get_llm_client(_settings(llm_primary_provider="odd"))
    assert client._providers == []
    assert "carrier_pigeon" in str(client._setup_errors[0])


def test_legacy_builtin_providers_still_work():
    s = _settings(groq_api_key="k", groq_model="m", gemini_api_key="g", gemini_model="gm",
                  llm_primary_provider="groq", llm_fallback_provider="gemini")
    client = get_llm_client(s)
    assert [p.name for p in client._providers] == ["groq", "gemini"]


def test_custom_name_with_groq_type_reuses_sdk_provider(monkeypatch):
    monkeypatch.setenv("LLM_FAST_TYPE", "groq")
    monkeypatch.setenv("LLM_FAST_API_KEY", "gk")
    monkeypatch.setenv("LLM_FAST_MODEL", "llama")
    client = get_llm_client(_settings(llm_primary_provider="fast"))
    assert isinstance(client._providers[0], llm.GroqProvider)
    assert client._providers[0].name == "fast"


def test_anthropic_sends_workspace_header_and_no_temperature(monkeypatch):
    seen: dict = {}
    _mock_post(monkeypatch, body={"content": [{"type": "text", "text": "{}"}]}, capture=seen)
    AnthropicProvider("c", "k", "m", 5, workspace_id="wrkspc_123").complete_json("s", "u")
    assert seen["headers"]["anthropic-workspace-id"] == "wrkspc_123"
    assert "temperature" not in seen["json"]


def test_anthropic_omits_workspace_header_when_unset(monkeypatch):
    seen: dict = {}
    _mock_post(monkeypatch, body={"content": [{"type": "text", "text": "{}"}]}, capture=seen)
    AnthropicProvider("c", "k", "m", 5).complete_json("s", "u")
    assert "anthropic-workspace-id" not in seen["headers"]


def test_http_error_includes_provider_message(monkeypatch):
    _mock_post(monkeypatch, status=400, body={"type": "error", "error": {"message": "bad thing happened"}})
    with pytest.raises(ProviderError) as e:
        AnthropicProvider("c", "k", "m", 5).complete_json("s", "u")
    assert "HTTP 400" in str(e.value) and "bad thing happened" in str(e.value)


def test_factory_passes_workspace_id(monkeypatch):
    monkeypatch.setenv("LLM_SMART_TYPE", "anthropic")
    monkeypatch.setenv("LLM_SMART_API_KEY", "k")
    monkeypatch.setenv("LLM_SMART_MODEL", "m")
    monkeypatch.setenv("LLM_SMART_WORKSPACE_ID", "wrkspc_9")
    client = get_llm_client(_settings(llm_primary_provider="smart"))
    assert client._providers[0]._workspace_id == "wrkspc_9"
