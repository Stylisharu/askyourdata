from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable

from .config import Settings


@dataclass
class LLMResponse:
    text: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    model: str


class LLMError(RuntimeError):
    pass


class BaseLLM:
    model: str = "unknown"

    def __init__(self, price_in: float = 0.0, price_out: float = 0.0):
        self.price_in, self.price_out = price_in, price_out
        self.send_temperature = True

    def cost_usd(self, r: LLMResponse) -> float:
        return (r.input_tokens * self.price_in + r.output_tokens * self.price_out) / 1_000_000

    def complete(self, system: str, messages: list[dict], max_tokens: int = 800,
                 temperature: float = 0.0) -> LLMResponse:
        last: Exception | None = None
        for attempt in range(4):
            try:
                t0 = time.perf_counter()
                text, tin, tout = self._call(system, messages, max_tokens, temperature)
                return LLMResponse(text, tin, tout, (time.perf_counter() - t0) * 1000, self.model)
            except _Retryable as e:
                last = e
                time.sleep(min(8.0, 0.8 * 2 ** attempt))
            except LLMError as e:
                if self.send_temperature and "temperature" in str(e).lower():
                    self.send_temperature = False
                    last = e
                    continue
                raise
        raise LLMError(f"LLM call failed after retries: {last}")

    def _call(self, system, messages, max_tokens, temperature) -> tuple[str, int, int]:
        raise NotImplementedError


class _Retryable(Exception):
    pass


def _post_json(url: str, headers: dict, body: dict, timeout: float = 25) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:500]
        if e.code in (408, 429, 500, 502, 503, 504, 529):
            raise _Retryable(f"HTTP {e.code}: {detail}") from e
        raise LLMError(f"HTTP {e.code}: {detail}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise _Retryable(str(e)) from e


class BedrockLLM(BaseLLM):

    def __init__(self, model: str, region: str, **kw):
        super().__init__(**kw)
        import boto3
        from botocore.config import Config
        self.model = model
        self.client = boto3.client("bedrock-runtime", region_name=region,
                                   config=Config(read_timeout=25, retries={"max_attempts": 0}))

    def _call(self, system, messages, max_tokens, temperature):
        from botocore.exceptions import ClientError
        try:
            r = self.client.converse(
                modelId=self.model,
                system=[{"text": system}],
                messages=[{"role": m["role"], "content": [{"text": m["content"]}]} for m in messages],
                inferenceConfig={"maxTokens": max_tokens,
                                 **({"temperature": temperature} if self.send_temperature else {})},
            )
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code", "")
            if code in ("ThrottlingException", "ServiceUnavailableException", "ModelNotReadyException",
                        "InternalServerException"):
                raise _Retryable(code) from e
            raise LLMError(f"Bedrock {code}: {e}") from e
        text = "".join(c.get("text", "") for c in r["output"]["message"]["content"])
        u = r.get("usage", {})
        return text, u.get("inputTokens", 0), u.get("outputTokens", 0)


class AnthropicLLM(BaseLLM):
    def __init__(self, model: str, api_key: str, **kw):
        super().__init__(**kw)
        self.model, self.api_key = model, api_key

    def _call(self, system, messages, max_tokens, temperature):
        r = _post_json("https://api.anthropic.com/v1/messages",
                       {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
                       {"model": self.model, "max_tokens": max_tokens, "system": system, "messages": messages,
                        **({"temperature": temperature} if self.send_temperature else {})})
        text = "".join(b.get("text", "") for b in r.get("content", []) if b.get("type") == "text")
        u = r.get("usage", {})
        return text, u.get("input_tokens", 0), u.get("output_tokens", 0)


class OpenAICompatLLM(BaseLLM):

    def __init__(self, model: str, api_key: str | None, base_url: str, **kw):
        super().__init__(**kw)
        self.model, self.api_key, self.base_url = model, api_key, base_url.rstrip("/")

    def _call(self, system, messages, max_tokens, temperature):
        headers = {"authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        body = {"model": self.model, "messages": [{"role": "system", "content": system}, *messages],
                "max_completion_tokens": max_tokens}
        if self.send_temperature:
            body["temperature"] = temperature
        try:
            r = _post_json(f"{self.base_url}/chat/completions", headers, body)
        except LLMError as e:
            if "max_completion_tokens" not in str(e):
                raise
            body["max_tokens"] = body.pop("max_completion_tokens")
            r = _post_json(f"{self.base_url}/chat/completions", headers, body)
        text = r["choices"][0]["message"].get("content") or ""
        u = r.get("usage", {})
        return text, u.get("prompt_tokens", 0), u.get("completion_tokens", 0)


class MockLLM(BaseLLM):

    def __init__(self, responder: Callable[[str, list[dict]], str], model: str = "mock", **kw):
        super().__init__(**kw)
        self.responder, self.model = responder, model

    def _call(self, system, messages, max_tokens, temperature):
        text = self.responder(system, messages)
        return text, (len(system) + sum(len(m["content"]) for m in messages)) // 4, len(text) // 4


def make_llm(s: Settings) -> BaseLLM:
    kw = {"price_in": s.price_in_per_mtok, "price_out": s.price_out_per_mtok}
    p = s.llm_provider.lower()
    if p == "mock":
        return MockLLM(lambda system, msgs: "```sql\nSELECT 'CANNOT_ANSWER: mock provider' AS message\n```", **kw)
    if not s.llm_model:
        raise LLMError("Set LLM_MODEL (a Bedrock model id / inference profile, or an API model name)")
    if p == "bedrock":
        return BedrockLLM(s.llm_model, s.aws_region, **kw)
    if p == "anthropic":
        if not s.anthropic_api_key:
            raise LLMError("Set ANTHROPIC_API_KEY")
        return AnthropicLLM(s.llm_model, s.anthropic_api_key, **kw)
    if p in ("openai", "openai_compat"):
        return OpenAICompatLLM(s.llm_model, s.openai_api_key, s.openai_base_url, **kw)
    raise LLMError(f"Unknown LLM_PROVIDER {s.llm_provider!r}")
