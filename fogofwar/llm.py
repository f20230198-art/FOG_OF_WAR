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
import urllib.error
import urllib.request

ANTHROPIC_MODEL = os.environ.get("FOG_MODEL", "claude-opus-5-5")
# Small, cheap model for bulk work (concept tagging); explanations keep the big one.
FAST_ANTHROPIC_MODEL = os.environ.get("FOG_FAST_MODEL", "claude-haiku-5-5")
FAST_CLAUDE_MODEL = os.environ.get("FOG_FAST_CLAUDE_MODEL", "haiku")
GEMINI_MODEL = os.environ.get("FOG_GEMINI_MODEL", "gemini-2.5-flash")
EFFORT = os.environ.get("FOG_EFFORT", "high")
CLAUDE_TIMEOUT = int(os.environ.get("FOG_CLAUDE_TIMEOUT", "600"))


class BackendError(Exception):
    """This backend could not produce an answer; try the next one."""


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

    def generate(self, system: str, prompt: str, schema: dict, fast: bool = False) -> tuple[dict, dict]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt + "\n\nReturn only JSON matching this JSON Schema:\n"
                                                     + json.dumps(schema)}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        }
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"content-type": "application/json", "x-goog-api-key": self.key() or ""})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                out = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise BackendError(f"Gemini API error {e.code}: {e.read().decode('utf-8', 'replace')[:300]}") from e
        except urllib.error.URLError as e:
            raise BackendError(f"Could not reach the Gemini API: {e.reason}") from e
        try:
            text = "".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"])
            data = json.loads(text)
        except (KeyError, IndexError, json.JSONDecodeError) as e:
            raise BackendError("Gemini answered without the requested JSON.") from e
        meta = out.get("usageMetadata", {})
        return data, {"input_tokens": int(meta.get("promptTokenCount", 0)),
                      "output_tokens": int(meta.get("candidatesTokenCount", 0)), "model": GEMINI_MODEL}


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
