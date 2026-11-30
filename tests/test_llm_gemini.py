import pytest

from fogofwar import llm


def resp(text, finish="STOP", thought=None):
    parts = ([{"text": thought, "thought": True}] if thought else []) + [{"text": text}]
    return {"candidates": [{"content": {"parts": parts}, "finishReason": finish}],
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5}}


def test_parse_plain_fenced_and_wrapped_json():
    assert llm.parse_gemini_json(resp('{"a": 1}')) == ({"a": 1}, "")
    assert llm.parse_gemini_json(resp('```json\n{"a": 1}\n```')) == ({"a": 1}, "")
    assert llm.parse_gemini_json(resp('Here you go:\n{"a": {"b": 2}}\nDone.')) == ({"a": {"b": 2}}, "")
    assert llm.parse_gemini_json(resp('{"a": 1}', thought="thinking {not json")) == ({"a": 1}, "")


def test_parse_reports_why_it_failed():
    assert llm.parse_gemini_json(resp('{"a": ', finish="MAX_TOKENS")) == (None, "not valid JSON (cut off: MAX_TOKENS)")
    assert llm.parse_gemini_json(resp("", finish="SAFETY")) == (None, "empty answer, finishReason SAFETY")
    assert llm.parse_gemini_json({"promptFeedback": {"blockReason": "OTHER"}}) == (None, "blocked: OTHER")
    assert llm.parse_gemini_json(resp("[1, 2]")) == (None, "JSON is not an object")


def test_generate_retries_once_then_succeeds(monkeypatch):
    replies = [resp("not json at all"), resp('{"ok": true}')]
    sent = []
    monkeypatch.setattr(llm.Gemini, "_post", lambda self, body: (sent.append(body), replies.pop(0))[1])
    data, meta = llm.Gemini().generate("sys", "prompt", {"type": "object"})
    assert data == {"ok": True}
    assert meta["input_tokens"] == 20 and meta["output_tokens"] == 10
    assert sent[0]["generationConfig"]["responseJsonSchema"] == {"type": "object"}


def test_generate_gives_up_after_two_bad_answers(monkeypatch):
    monkeypatch.setattr(llm.Gemini, "_post", lambda self, body: resp("nope"))
    with pytest.raises(llm.BackendError, match="not valid JSON"):
        llm.Gemini().generate("sys", "prompt", {"type": "object"})


def test_generate_drops_the_schema_when_gemini_rejects_it(monkeypatch):
    calls = []

    def post(self, body):
        calls.append(dict(body["generationConfig"]))
        if "responseJsonSchema" in body["generationConfig"]:
            raise llm.BackendError("Gemini API error 400: unsupported schema")
        return resp('{"ok": 1}')

    monkeypatch.setattr(llm.Gemini, "_post", post)
    assert llm.Gemini().generate("sys", "prompt", {"type": "object"})[0] == {"ok": 1}
    assert "responseJsonSchema" in calls[0] and "responseJsonSchema" not in calls[1]


class FakeGemini:
    """Stands in for urlopen: pops one scripted reply per request (an int is an HTTP error status)."""

    def __init__(self, monkeypatch, replies, retry_after=None):
        import io
        import json
        import urllib.error
        self.replies, self.models, self.waits = list(replies), [], []

        def urlopen(req, timeout=None):
            self.models.append(req.full_url.split("/models/")[1].split(":")[0])
            r = self.replies.pop(0)
            if isinstance(r, int):
                hdrs = {"Retry-After": retry_after} if retry_after else {}
                raise urllib.error.HTTPError(req.full_url, r, "err", hdrs, io.BytesIO(b'{"error": "busy"}'))
            return type("R", (io.BytesIO,), {"__enter__": lambda s: s, "__exit__": lambda s, *a: None})(
                json.dumps(r).encode())

        monkeypatch.setattr(llm.urllib.request, "urlopen", urlopen)
        monkeypatch.setattr(llm.time, "sleep", self.waits.append)
        monkeypatch.setenv("GEMINI_API_KEY", "test")


def test_overload_is_retried_with_backoff(monkeypatch):
    fake = FakeGemini(monkeypatch, [503, 503, resp('{"ok": 1}')])
    data, meta = llm.Gemini().generate("s", "p", {"type": "object"})
    assert data == {"ok": 1} and fake.waits == [2.0, 5.0]
    assert meta["model"] == llm.GEMINI_MODEL


def test_retry_after_header_is_honoured_and_capped(monkeypatch):
    fake = FakeGemini(monkeypatch, [429, resp('{"ok": 1}')], retry_after="120")
    llm.Gemini().generate("s", "p", {"type": "object"})
    assert fake.waits == [30.0]


def test_still_overloaded_falls_back_to_the_lite_model(monkeypatch):
    fake = FakeGemini(monkeypatch, [503, 503, 503, 503, resp('{"ok": 1}')])
    data, meta = llm.Gemini().generate("s", "p", {"type": "object"})
    assert data == {"ok": 1}
    assert fake.models == [llm.GEMINI_MODEL] * 4 + [llm.GEMINI_FALLBACK_MODEL]
    assert meta["model"] == llm.GEMINI_FALLBACK_MODEL


def test_bad_key_is_not_retried(monkeypatch):
    fake = FakeGemini(monkeypatch, [403])
    with pytest.raises(llm.BackendError, match="403"):
        llm.Gemini().generate("s", "p", {"type": "object"})
    assert fake.waits == [] and len(fake.models) == 1
