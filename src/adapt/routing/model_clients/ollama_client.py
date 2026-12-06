"""Thin wrapper around the Ollama HTTP API (generate, chat, tool-calling passthrough).

Uses the `ollama` package (declared in pyproject.toml) rather than raw HTTP,
imported lazily so this module is importable even where `ollama` isn't
installed (e.g. unit tests that mock `OllamaClient` entirely).

Every call records the real token counts and timings Ollama returns
(prompt_eval_count, eval_count, total_duration, eval_duration), so the rest
of the system can report genuine API usage instead of an estimate.
"""
from __future__ import annotations

from typing import Any

# Default context window. Ollama's own default (2048) silently truncates the
# large source-code prompts this project builds, so we raise it. Callers can
# override per call via num_ctx=.
_DEFAULT_NUM_CTX = 8192


class OllamaClient:
    def __init__(self, host: str = "http://localhost:11434") -> None:
        self.host = host.rstrip("/")
        # Real usage accounting, accumulated across every generate()/chat() call.
        self.last_usage: dict[str, Any] = {}
        self.total_prompt_tokens: int = 0
        self.total_eval_tokens: int = 0
        self.total_calls: int = 0
        self.total_duration_ns: int = 0
        self.per_model: dict[str, dict[str, int]] = {}
        try:
            import ollama

            self._client = ollama.Client(host=host)
        except ImportError:
            self._client = None

    # ------------------------------------------------------------------ usage
    def _record_usage(self, model: str, payload: dict[str, Any]) -> None:
        """Pull Ollama's real counters out of a response dict and accumulate."""
        prompt_tokens = int(payload.get("prompt_eval_count") or 0)
        eval_tokens = int(payload.get("eval_count") or 0)
        total_duration = int(payload.get("total_duration") or 0)
        eval_duration = int(payload.get("eval_duration") or 0)

        self.last_usage = {
            "model": model,
            "prompt_tokens": prompt_tokens,
            "eval_tokens": eval_tokens,
            "total_tokens": prompt_tokens + eval_tokens,
            "total_duration_ns": total_duration,
            "eval_duration_ns": eval_duration,
        }
        self.total_prompt_tokens += prompt_tokens
        self.total_eval_tokens += eval_tokens
        self.total_calls += 1
        self.total_duration_ns += total_duration

        bucket = self.per_model.setdefault(
            model, {"calls": 0, "prompt_tokens": 0, "eval_tokens": 0, "duration_ns": 0}
        )
        bucket["calls"] += 1
        bucket["prompt_tokens"] += prompt_tokens
        bucket["eval_tokens"] += eval_tokens
        bucket["duration_ns"] += total_duration

    def usage_summary(self) -> dict[str, Any]:
        """A JSON-serialisable snapshot of real API usage so far."""
        tokens_per_s = 0.0
        if self.total_duration_ns > 0:
            tokens_per_s = self.total_eval_tokens / (self.total_duration_ns / 1e9)
        return {
            "calls": self.total_calls,
            "prompt_tokens": self.total_prompt_tokens,
            "eval_tokens": self.total_eval_tokens,
            "total_tokens": self.total_prompt_tokens + self.total_eval_tokens,
            "model_seconds": round(self.total_duration_ns / 1e9, 2),
            "tokens_per_second": round(tokens_per_s, 1),
            "per_model": self.per_model,
        }

    @staticmethod
    def _as_dict(response: Any) -> dict[str, Any]:
        """Normalise the ollama package's response object into a plain dict."""
        if isinstance(response, dict):
            return response
        # Newer ollama returns a pydantic-like object; model_dump() gives a dict.
        if hasattr(response, "model_dump"):
            try:
                return response.model_dump()
            except Exception:
                pass
        out: dict[str, Any] = {}
        for key in (
            "response",
            "prompt_eval_count",
            "eval_count",
            "total_duration",
            "eval_duration",
        ):
            if hasattr(response, key):
                out[key] = getattr(response, key)
        if "response" not in out:
            out["response"] = str(response)
        return out

    # --------------------------------------------------------------- generate
    def generate(
        self,
        model: str,
        prompt: str,
        num_ctx: int | None = None,
        think: bool | None = False,
        **kwargs: Any,
    ) -> str:
        options = dict(kwargs.pop("options", {}) or {})
        options.setdefault("num_ctx", num_ctx or _DEFAULT_NUM_CTX)
        # Hard cap prompt length (~3 chars/token) so Ollama never rejects it.
        # Keep both ends: instructions often trail the embedded source.
        max_chars = int((options.get("num_ctx") or _DEFAULT_NUM_CTX) * 3)
        if len(prompt) > max_chars:
            head = max_chars * 2 // 3
            tail = max_chars - head - 32
            prompt = prompt[:head] + "\n...[truncated]...\n" + prompt[-tail:]

        if self._client is not None:
            # Try with think= first (qwen3-style models reason by default, which
            # is slow); fall back for models that reject the flag.
            try:
                response = self._client.generate(
                    model=model, prompt=prompt, think=think, options=options, **kwargs
                )
            except TypeError:
                response = self._client.generate(
                    model=model, prompt=prompt, options=options, **kwargs
                )
            except Exception as e:
                raise RuntimeError(f"Ollama generation failed for {model!r}: {e}") from e

            payload = self._as_dict(response)
            self._record_usage(model, payload)
            text = payload.get("response", "")
            if not str(text).strip():
                # Empty answer: retry once without thinking so we get usable text.
                try:
                    response = self._client.generate(
                        model=model, prompt=prompt, think=False, options=options, **kwargs
                    )
                    payload = self._as_dict(response)
                    self._record_usage(model, payload)
                    text = payload.get("response", "")
                except Exception:
                    pass
            return str(text)

        import json
        import urllib.request

        body = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": options,
        }
        if think is not None:
            body["think"] = think
        req = urllib.request.Request(
            f"{self.host}/api/generate",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=180.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            raise RuntimeError(f"Ollama generation failed for {model!r}: {e}") from e
        self._record_usage(model, data)
        return data.get("response", "")

    # ------------------------------------------------------------------- chat
    def chat(self, model: str, messages: list[dict], **kwargs: Any) -> dict:
        options = dict(kwargs.pop("options", {}) or {})
        options.setdefault("num_ctx", _DEFAULT_NUM_CTX)

        if self._client is not None:
            try:
                response = self._client.chat(
                    model=model, messages=messages, options=options, **kwargs
                )
            except Exception as e:
                raise RuntimeError(f"Ollama chat failed for {model!r}: {e}") from e
            payload = self._as_dict(response)
            self._record_usage(model, payload)
            if isinstance(response, dict):
                return response
            content = ""
            msg = getattr(response, "message", None)
            if msg is not None:
                content = getattr(msg, "content", "")
            return {"message": {"content": content}}

        import json
        import urllib.request

        req = urllib.request.Request(
            f"{self.host}/api/chat",
            data=json.dumps(
                {"model": model, "messages": messages, "stream": False, "options": options}
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=180.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            raise RuntimeError(f"Ollama chat failed for {model!r}: {e}") from e
        self._record_usage(model, data)
        return data
