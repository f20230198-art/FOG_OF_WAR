"""Which LLM writes explanations and confirms concept tags. The map, tracer,
questions and learner model run without one.

Backends, tried in this order unless FOG_LLM names one:

  claude-code  your Claude Code login (`claude -p`, headless). No API key; it
               uses the plan you already pay for. Tools are disabled, so it can
               only answer.
  anthropic    an Anthropic API key (ANTHROPIC_API_KEY).
  gemini       a Google AI Studio key (GEMINI_API_KEY or GOOGLE_API_KEY).

Every backend returns JSON for the same schema, and every answer goes through
the same citation checker, so the guarantee does not depend on the provider.
If a backend is missing or fails (not installed, usage limit, network), the
next available one is tried.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

ANTHROPIC_MODEL = os.environ.get("FOG_MODEL", "claude-opus-5-5")
# Small, cheap model for bulk work (concept tagging); explanations keep the big one.
FAST_ANTHROPIC_MODEL = os.environ.get("FOG_FAST_MODEL", "claude-haiku-5-5")
FAST_CLAUDE_MODEL = os.environ.get("FOG_FAST_CLAUDE_MODEL", "haiku")
GEMINI_MODEL = os.environ.get("FOG_GEMINI_MODEL", "gemini-2.5-flash")
# Tried when GEMINI_MODEL stays overloaded (503) or rate limited (429) after the retries. Empty disables it.
GEMINI_FALLBACK_MODEL = os.environ.get("FOG_GEMINI_FALLBACK_MODEL", "gemini-2.5-flash-lite")
EFFORT = os.environ.get("FOG_EFFORT", "high")
CLAUDE_TIMEOUT = int(os.environ.get("FOG_CLAUDE_TIMEOUT", "600"))


class BackendError(Exception):
    """This backend could not produce an answer; try the next one."""


class GeminiHTTPError(BackendError):
    """An HTTP error status from the Gemini API, kept so the caller can decide on a fallback model."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


class Backend:
    name = ""
    label = ""

    def available(self) -> bool:  # pragma: no cover - interface
        raise NotImplementedError

    def generate(self, system: str, prompt: str, schema: dict, fast: bool = False) -> tuple[dict, dict]:  # pragma: no cover
        """Returns (parsed JSON, usage) where usage has input_tokens, output_tokens, model.
        `fast` asks for the small model (bulk tagging), not the explainer's."""
        raise NotImplementedError


class ClaudeCode(Backend):
    name = "claude-code"
    label = "your Claude Code login"

    def exe(self) -> str | None:
        return os.environ.get("FOG_CLAUDE_BIN") or shutil.which("claude")

    def available(self) -> bool:
        return self.exe() is not None

    def generate(self, system: str, prompt: str, schema: dict, fast: bool = False) -> tuple[dict, dict]:
        args = [self.exe(), "-p", "--output-format", "json", "--json-schema", json.dumps(schema),
                "--system-prompt", system, "--tools", "", "--no-session-persistence", "--strict-mcp-config"]
        if fast:
            args += ["--model", FAST_CLAUDE_MODEL]
        elif os.environ.get("FOG_CLAUDE_MODEL"):
            args += ["--model", os.environ["FOG_CLAUDE_MODEL"]]
        if os.environ.get("FOG_EFFORT") and not fast:
            args += ["--effort", EFFORT]
        try:
            # run outside the repo so no project CLAUDE.md or settings shape the answer
            with tempfile.TemporaryDirectory(prefix="fog-explain-") as cwd:
                proc = subprocess.run(args, input=prompt, capture_output=True, text=True, encoding="utf-8",
                                      timeout=CLAUDE_TIMEOUT, cwd=cwd)
        except subprocess.TimeoutExpired as e:
            raise BackendError(f"Claude Code did not answer within {CLAUDE_TIMEOUT}s.") from e
        except OSError as e:
            raise BackendError(f"Could not start Claude Code: {e}") from e
        try:
            out = json.loads(proc.stdout)
        except json.JSONDecodeError as e:
            tail = (proc.stderr or proc.stdout).strip()[-300:]
            raise BackendError(f"Claude Code returned no JSON (exit {proc.returncode}): {tail}") from e
        if out.get("is_error") or out.get("subtype") != "success":
            raise BackendError(f"Claude Code: {str(out.get('result') or out.get('subtype'))[:300]}")
        data = out.get("structured_output")
        if data is None:
            try:
                data = json.loads(out.get("result") or "")
            except json.JSONDecodeError as e:
                raise BackendError("Claude Code answered without the requested JSON.") from e
        models = out.get("modelUsage") or {}
        model = max(models, key=lambda m: models[m].get("outputTokens", 0)) if models else "claude-code"
        usage = out.get("usage") or {}
        return data, {
            "input_tokens": int(usage.get("input_tokens", 0)) + int(usage.get("cache_creation_input_tokens", 0))
            + int(usage.get("cache_read_input_tokens", 0)),
            "output_tokens": int(usage.get("output_tokens", 0)),
            "model": model,
        }


class AnthropicAPI(Backend):
    name = "anthropic"
    label = "your Anthropic API key"

    def available(self) -> bool:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            return False
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return False
        return True

    def generate(self, system: str, prompt: str, schema: dict, fast: bool = False) -> tuple[dict, dict]:
        import anthropic
        client = anthropic.Anthropic()
        fmt = {"type": "json_schema", "schema": schema}
        try:
            resp = client.beta.messages.create(
                model=FAST_ANTHROPIC_MODEL if fast else ANTHROPIC_MODEL,
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={"format": fmt} if fast else {"effort": EFFORT, "format": fmt},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.AuthenticationError as e:
            raise BackendError("The Anthropic API key was rejected.") from e
        except anthropic.RateLimitError as e:
            raise BackendError("Rate limited by the Anthropic API.") from e
        except anthropic.APIConnectionError as e:
            raise BackendError("Could not reach the Anthropic API.") from e
        except anthropic.APIStatusError as e:
            raise BackendError(f"Anthropic API error {e.status_code}: {e.message}") from e
        if resp.stop_reason == "refusal":
            raise BackendError("Claude declined to answer.")
        if resp.stop_reason == "max_tokens":
            raise BackendError("The answer ran past the token limit.")
        text = next((b.text for b in resp.content if b.type == "text"), None)
        if text is None:
            raise BackendError("No answer text returned.")
        return json.loads(text), {"input_tokens": resp.usage.input_tokens,
                                  "output_tokens": resp.usage.output_tokens, "model": resp.model}


class Gemini(Backend):
    name = "gemini"
    label = "your Gemini API key"

    def key(self) -> str | None:
        return os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")

    def available(self) -> bool:
        return bool(self.key())

    ATTEMPTS = 2  # Gemini occasionally returns unparseable JSON; one retry fixes most of those
    # Overload (503), rate limit (429) and other transient server errors are retried after these waits.
    RETRY_STATUS = {429, 500, 502, 503, 504}
    RETRY_DELAYS = (2.0, 5.0, 10.0)
    MAX_RETRY_AFTER = 30.0

    def _post_once(self, body: dict, model: str) -> dict:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"content-type": "application/json", "x-goog-api-key": self.key() or ""})
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read().decode("utf-8"))

    def _post_model(self, body: dict, model: str) -> dict:
        """One model, retrying transient server errors with backoff (Retry-After wins when Google sends one)."""
        for attempt in range(len(self.RETRY_DELAYS) + 1):
            try:
                return self._post_once(body, model)
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", "replace")[:300]
                if e.code not in self.RETRY_STATUS or attempt == len(self.RETRY_DELAYS):
                    raise GeminiHTTPError(e.code, f"Gemini API error {e.code} ({model}): {detail}") from e
                wait = self.RETRY_DELAYS[attempt]
                try:
                    wait = min(float(e.headers.get("Retry-After") or wait), self.MAX_RETRY_AFTER)
                except (TypeError, ValueError):
                    pass
                time.sleep(wait)
            except urllib.error.URLError as e:
                raise BackendError(f"Could not reach the Gemini API: {e.reason}") from e
        raise AssertionError("unreachable")

    def _post(self, body: dict) -> dict:
        """POST to GEMINI_MODEL; if it stays overloaded or rate limited, try GEMINI_FALLBACK_MODEL once.
        The model that answered is kept in self.model_used for the usage record."""
        self.model_used = GEMINI_MODEL
        try:
            return self._post_model(body, GEMINI_MODEL)
        except GeminiHTTPError as e:
            if e.code not in (429, 503) or not GEMINI_FALLBACK_MODEL or GEMINI_FALLBACK_MODEL == GEMINI_MODEL:
                raise
            first = str(e)
        try:
            out = self._post_model(body, GEMINI_FALLBACK_MODEL)
        except BackendError as e2:
            raise BackendError(f"{first} | fallback: {e2}") from e2
        self.model_used = GEMINI_FALLBACK_MODEL
        return out

    def generate(self, system: str, prompt: str, schema: dict, fast: bool = False) -> tuple[dict, dict]:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt + "\n\nReturn only JSON matching this JSON Schema:\n"
                                                     + json.dumps(schema)}]}],
            # responseJsonSchema makes Gemini decode against the schema itself, not just "some JSON"
            "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": schema},
        }
        tokens_in = tokens_out = 0
        problem = "no answer"
        for attempt in range(self.ATTEMPTS):
            try:
                out = self._post(body)
            except BackendError as e:
                if "responseJsonSchema" in body["generationConfig"] and "error 400" in str(e):
                    # this model or API version rejects the schema: fall back to the prompt-only request
                    body["generationConfig"].pop("responseJsonSchema")
                    out = self._post(body)
                else:
                    raise
            meta = out.get("usageMetadata", {})
            tokens_in += int(meta.get("promptTokenCount", 0))
            tokens_out += int(meta.get("candidatesTokenCount", 0))
            data, problem = parse_gemini_json(out)
            if data is not None:
                return data, {"input_tokens": tokens_in, "output_tokens": tokens_out,
                              "model": getattr(self, "model_used", GEMINI_MODEL)}
        raise BackendError(f"Gemini answered without the requested JSON ({problem}), twice.")


def parse_gemini_json(out: dict) -> tuple[dict | None, str]:
    """The JSON object in a Gemini response, or None and the reason it is not there."""
    try:
        cand = out["candidates"][0]
    except (KeyError, IndexError, TypeError):
        block = (out.get("promptFeedback") or {}).get("blockReason")
        return None, f"blocked: {block}" if block else "no candidates"
    finish = cand.get("finishReason")
    text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", [])
                   if not p.get("thought")).strip()
    if not text:
        return None, f"empty answer, finishReason {finish}"
    if text.startswith("```"):  # ```json ... ``` despite the JSON mime type
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0].strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        try:  # prose around the object: take the outermost {...}
            data = json.loads(text[text.index("{"):text.rindex("}") + 1])
        except ValueError:
            cut = " (cut off: MAX_TOKENS)" if finish == "MAX_TOKENS" else ""
            return None, f"not valid JSON{cut}"
    if not isinstance(data, dict):
        return None, "JSON is not an object"
    return data, ""


ALL: list[Backend] = [ClaudeCode(), AnthropicAPI(), Gemini()]


def backends() -> list[Backend]:
    """Available backends in the order they will be tried."""
    forced = os.environ.get("FOG_LLM")
    if forced:
        return [b for b in ALL if b.name == forced and b.available()]
    return [b for b in ALL if b.available()]


def status() -> dict:
    av = backends()
    return {"available": [{"name": b.name, "label": b.label} for b in av],
            "default": av[0].name if av else None}
