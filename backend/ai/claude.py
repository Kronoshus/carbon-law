"""Anthropic Messages API client with the same interface as the Beam client (no SDK; one retry on network errors or 5xx).
The key is ANTHROPIC_API_KEY (the firm's Carbon-billed key); the model ANTHROPIC_MODEL, a fast one by default."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
import uuid

import httpx

import db
from ai import Completion, ModelError

BASE_URL = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com")
DEFAULT_MODEL = "claude-haiku-4-5"


def _messages(messages):
    """Only role and text (Beam's reasoning_content is not part of this API), starting with the user and alternating."""
    out = []
    for m in messages or []:
        role = "assistant" if m.get("role") == "assistant" else "user"
        text = str(m.get("content", ""))
        if out and out[-1]["role"] == role:
            out[-1]["content"] += "\n\n" + text
        else:
            out.append({"role": role, "content": text})
    if not out or out[0]["role"] != "user":
        out.insert(0, {"role": "user", "content": "(The client opened the chat.)"})
    return out


class AnthropicClient:
    def __init__(self, *, api_key: str | None = None, model: str | None = None, base_url: str | None = None,
                 timeout: float = 60.0) -> None:
        self._api_key = api_key
        self.base_url = (base_url or BASE_URL).rstrip("/")
        self.model = model or os.environ.get("ANTHROPIC_MODEL") or DEFAULT_MODEL
        self.timeout = timeout

    def _key(self) -> str:
        key = self._api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise ModelError("missing ANTHROPIC_API_KEY")
        return key

    async def complete(self, system, messages, max_tokens, *, purpose, temperature=None) -> Completion:
        payload = {"model": self.model, "max_tokens": int(max_tokens), "messages": _messages(messages)}
        if system:
            payload["system"] = system
        if temperature is not None:
            payload["temperature"] = temperature
        headers = {"x-api-key": self._key(), "anthropic-version": "2023-06-01", "content-type": "application/json"}
        request_hash = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        started = time.monotonic()

        async def record(ok, body, usage):
            await asyncio.to_thread(
                db.execute,
                "INSERT INTO ai_calls (id, purpose, model, prompt_tokens, completion_tokens, latency_ms, cost_usd_est, "
                "request_sha256, response_sha256, ok) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (str(uuid.uuid4()), purpose, self.model, usage.get("input_tokens"), usage.get("output_tokens"),
                 int((time.monotonic() - started) * 1000), None, request_hash,
                 hashlib.sha256(body.encode()).hexdigest(), ok))

        for attempt in (1, 2):
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    resp = await client.post(self.base_url + "/v1/messages", headers=headers, json=payload)
            except (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError) as exc:
                if attempt == 1:
                    continue
                await record(0, "", {})
                raise ModelError(str(exc)) from exc
            if resp.status_code >= 500 and attempt == 1:
                continue
            if resp.status_code != 200:
                await record(0, resp.text, {})
                raise ModelError(f"anthropic error {resp.status_code}")
            data = resp.json()
            text = "".join(b.get("text", "") for b in data.get("content") or [] if b.get("type") == "text")
            usage = data.get("usage") or {}
            await record(1, resp.text, usage)
            return Completion(text=text, usage=usage, latency_ms=int((time.monotonic() - started) * 1000))
