"""A small client for an OpenAI-compatible model API, with a usage ledger and free-tier guards.

Standard library only, like the rest of the package. Nothing here runs unless a caller explicitly asks for a model:
the deterministic checks never touch the network. Errors carry a status and a short reason, never the request headers.
"""

from __future__ import annotations

import json
import os
import socket
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[1]
ENV_PREFIXES = ("NVIDIA_", "LLM_")
RETRY_BACKOFF_S = 8.0


class ModelError(Exception):
    """A request failed. The investigation stops and the deterministic result stands."""


class BudgetExceeded(ModelError):
    pass


class RateLimited(ModelError):
    """The endpoint said 429: we are at the free-tier limit, so stop rather than retry."""


Transport = Callable[[str, dict[str, str], bytes, float], dict[str, Any]]


def _tls_context() -> ssl.SSLContext:
    """Certificates are always verified. Some Python builds have no root store of their own, so use certifi when present."""
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def _urlopen(url: str, headers: dict[str, str], body: bytes, timeout: float) -> dict[str, Any]:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=timeout, context=_tls_context()) as response:
        return json.loads(response.read().decode("utf-8"))


def read_env(path: Path) -> dict[str, str]:
    """Only the settings this client needs. Values stay in memory and are never printed."""
    out: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                if key.strip().startswith(ENV_PREFIXES):
                    out[key.strip()] = value.strip().strip("'\"")
    out.update({k: v for k, v in os.environ.items() if k.startswith(ENV_PREFIXES)})
    return out


@dataclass
class Ledger:
    """One JSON line per request, so that a day's usage is known across processes."""

    path: Path

    def _entries(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def add(self, **entry: Any) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        entry["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def used_since(self, start: datetime) -> int:
        return sum(1 for e in self._entries() if datetime.fromisoformat(e["at"]) >= start)


@dataclass
class ChatModel:
    api_key: str
    model: str
    base_url: str
    thinking: bool = False
    ledger: Ledger | None = None
    rpm_limit: int = 20
    daily_limit: int = 300
    timeout_s: float = 180.0
    max_output_tokens: int = 2048
    temperature: float = 0.2
    transport: Transport = _urlopen
    sleep: Callable[[float], None] = time.sleep
    _last_request: float = field(default=0.0, repr=False)

    def _before_request(self) -> None:
        now = datetime.now(timezone.utc)
        if self.ledger:
            today = now.replace(hour=0, minute=0, second=0, microsecond=0)
            if self.ledger.used_since(today) >= self.daily_limit:
                raise BudgetExceeded(f"今日请求已达上限 {self.daily_limit}")
            for _ in range(60):
                if self.ledger.used_since(datetime.now(timezone.utc) - timedelta(minutes=1)) < self.rpm_limit:
                    break
                self.sleep(2.0)
        wait = self._last_request + 60.0 / max(self.rpm_limit, 1) - time.monotonic()
        if wait > 0:
            self.sleep(wait)
        self._last_request = time.monotonic()

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        """One turn: {"content", "tool_calls": [{"id", "name", "arguments"}], "finish_reason", "usage", "seconds"}."""
        body = json.dumps({"model": self.model, "messages": messages, "tools": tools, "tool_choice": "auto",
                           "max_tokens": self.max_output_tokens, "temperature": self.temperature,
                           "chat_template_kwargs": {"thinking": self.thinking}}, ensure_ascii=False).encode("utf-8")
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json", "Accept": "application/json"}
        url = self.base_url.rstrip("/") + "/chat/completions"
        for attempt in (1, 2):
            self._before_request()
            started = time.monotonic()
            try:
                data = self.transport(url, headers, body, self.timeout_s)
            except urllib.error.HTTPError as e:
                self._note("rate_limited" if e.code == 429 else "error", started, error=f"HTTP {e.code}")
                if e.code == 429:
                    raise RateLimited("模型接口返回 429（免费额度限流）") from None
                if e.code < 500 or attempt == 2:
                    raise ModelError(f"模型接口返回 HTTP {e.code}") from None
            except (urllib.error.URLError, socket.timeout, TimeoutError) as e:
                reason = type(getattr(e, "reason", e)).__name__  # the class only: a message could quote the request
                self._note("error", started, error=reason)
                if isinstance(getattr(e, "reason", None), ssl.SSLError):  # a retry cannot fix a certificate
                    raise ModelError(f"模型请求失败：{reason}") from None
                if attempt == 2:
                    raise ModelError(f"模型请求失败：{reason}") from None
            else:
                return self._parse(data, started)
            self.sleep(RETRY_BACKOFF_S)
        raise ModelError("模型请求失败")

    def _note(self, status: str, started: float, **extra: Any) -> None:
        if self.ledger:
            self.ledger.add(model=self.model, status=status, seconds=round(time.monotonic() - started, 2), **extra)

    def _parse(self, data: dict[str, Any], started: float) -> dict[str, Any]:
        try:
            choice = data["choices"][0]
            message = choice["message"]
        except (KeyError, IndexError, TypeError):
            self._note("error", started, error="malformed response")
            raise ModelError("模型返回的格式无法解析") from None
        usage = data.get("usage") or {}
        tokens_in, tokens_out = usage.get("prompt_tokens") or 0, usage.get("completion_tokens") or 0
        seconds = round(time.monotonic() - started, 2)
        if self.ledger:
            self.ledger.add(model=data.get("model") or self.model, status="ok", seconds=seconds, input_tokens=tokens_in, output_tokens=tokens_out)
        calls = [{"id": tc.get("id") or f"call_{i}", "name": tc["function"]["name"], "arguments": tc["function"].get("arguments") or "{}"}
                 for i, tc in enumerate(message.get("tool_calls") or [])]
        return {"content": message.get("content") or "", "tool_calls": calls, "finish_reason": choice.get("finish_reason"),
                "usage": {"input_tokens": tokens_in, "output_tokens": tokens_out}, "seconds": seconds}


def open_model(ledger_path: Path, env_path: Path | None = None, transport: Transport | None = None) -> ChatModel:
    env = read_env(env_path or REPO_ROOT / ".env")
    key = env.get("NVIDIA_API_KEY", "")
    if not key:
        raise ModelError("没有配置 NVIDIA_API_KEY（放在仓库根目录的 .env 中）")
    model = ChatModel(api_key=key, model=env.get("NVIDIA_MODEL") or "deepseek-ai/deepseek-v4.1-flash",
                      base_url=env.get("NVIDIA_BASE_URL") or "https://integrate.api.nvidia.com/v1",
                      thinking=env.get("NVIDIA_THINKING", "false").lower() == "true", ledger=Ledger(ledger_path),
                      rpm_limit=int(env.get("LLM_RPM_LIMIT") or 20), daily_limit=int(env.get("LLM_DAILY_REQUEST_LIMIT") or 300),
                      timeout_s=float(env.get("LLM_TIMEOUT_S") or 180))
    if transport:
        model.transport = transport
    return model
