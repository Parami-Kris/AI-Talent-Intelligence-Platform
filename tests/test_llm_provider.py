from backend.app.services import llm_provider


def test_chat_completion_json_returns_groq_result_without_calling_gemini(monkeypatch):
    calls = []
    monkeypatch.setattr(llm_provider, "_call_groq", lambda *a, **k: calls.append("groq") or {"ok": True})
    monkeypatch.setattr(llm_provider, "_call_gemini", lambda *a, **k: calls.append("gemini") or {"ok": False})

    result = llm_provider.chat_completion_json("prompt")

    assert calls == ["groq"]
    assert result == {"ok": True}


def test_chat_completion_json_falls_back_to_gemini_when_groq_fails(monkeypatch):
    calls = []
    monkeypatch.setattr(llm_provider, "_call_groq", lambda *a, **k: calls.append("groq") or None)
    monkeypatch.setattr(llm_provider, "_call_gemini", lambda *a, **k: calls.append("gemini") or {"ok": True})

    result = llm_provider.chat_completion_json("prompt")

    assert calls == ["groq", "gemini"]
    assert result == {"ok": True}


def test_chat_completion_json_returns_none_when_both_providers_fail(monkeypatch):
    monkeypatch.setattr(llm_provider, "_call_gemini", lambda *a, **k: None)
    monkeypatch.setattr(llm_provider, "_call_groq", lambda *a, **k: None)

    assert llm_provider.chat_completion_json("prompt") is None


def test_call_groq_returns_none_without_api_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    assert llm_provider._call_groq("prompt", 100) is None


def test_call_gemini_returns_none_without_api_key(monkeypatch):
    monkeypatch.delenv("GOOGLE_API_KEY_2", raising=False)
    monkeypatch.setattr(llm_provider, "_gemini_client", None)

    assert llm_provider._call_gemini("prompt", 100) is None


class _FakeModels:
    def __init__(self, text=None, error=None):
        self.text, self.error, self.calls = text, error, []

    def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return type("R", (), {"text": self.text})()


def _fake_gemini(monkeypatch, models):
    client = type("C", (), {"models": models})()
    monkeypatch.setattr(llm_provider, "_get_gemini_client", lambda: client)


def test_call_gemini_parses_json_and_uses_configured_model(monkeypatch):
    models = _FakeModels(text='{"ok": true}')
    _fake_gemini(monkeypatch, models)

    assert llm_provider._call_gemini("prompt", 100) == {"ok": True}
    assert models.calls[0]["model"] == llm_provider.JOB_SEEKER_GEMINI_MODEL
    # thinking tokens share the output budget, so it must exceed the answer budget
    assert models.calls[0]["config"].max_output_tokens > 100


def test_call_gemini_returns_none_on_sdk_error_empty_or_bad_json(monkeypatch):
    for models in (_FakeModels(error=RuntimeError("429 quota")), _FakeModels(text=None),
                   _FakeModels(text="not json"), _FakeModels(text="[1, 2]")):
        _fake_gemini(monkeypatch, models)
        assert llm_provider._call_gemini("prompt", 100) is None
