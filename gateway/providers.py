"""Each adapter yields text as soon as the upstream provider sends it."""

import asyncio
import json
import os
import re
from dataclasses import dataclass, field

import httpx


@dataclass(frozen=True)
class Provider:
    name: str
    model: str
    url: str = ""
    key: str = field(default="", repr=False)
    price: float = 0.0  # User-supplied blended USD per million estimated tokens.


def configured():
    if os.getenv("LAB_LIVE") != "1":
        return [Provider("swift-demo", "swift"), Provider("atlas-demo", "atlas")]
    providers = []
    for name, url in [
        ("ollama", "http://127.0.0.1:11434/v1/chat/completions"),
        ("openai", "https://api.openai.com/v1/chat/completions"),
        ("anthropic", "https://api.anthropic.com/v1/messages"),
    ]:
        prefix = name.upper()
        model = os.getenv(prefix + "_MODEL")
        key = os.getenv(prefix + "_API_KEY", "")
        if model and (key or name == "ollama"):
            providers.append(
                Provider(
                    name, model, url, key, float(os.getenv(prefix + "_PRICE", "0"))
                )
            )
    if not providers:
        raise ValueError("Set a model for an enabled provider before using LAB_LIVE=1")
    return providers


def demonstration(prompt, name):
    """Small deterministic FAQ for exercising the gateway with no credentials."""
    faq = [
        (
            "fallback",
            "Fallback routing tries the next provider when the first one fails before returning text.",
        ),
        (
            "cache",
            "A cache reuses a recent response to an identical request from the same team.",
        ),
        (
            "bucket",
            "A token bucket refills over time. Each request spends one credit and an empty bucket rejects new requests.",
        ),
        (
            "rag",
            "Retrieval-augmented generation finds relevant passages before producing an answer with evidence.",
        ),
        (
            "bm25",
            "BM25 ranks documents using query terms, their frequency and the length of the document.",
        ),
        (
            "agent",
            "A supervisor passes work to specialist agents and can pause the workflow for a human decision.",
        ),
        (
            "latency",
            "Latency measures elapsed time. At p95, 95 percent of measured requests finished within that time.",
        ),
        (
            "gateway",
            "An LLM gateway routes model calls and applies common limits, retry rules and monitoring.",
        ),
    ]
    reply = next(
        (text for key, text in faq if key in prompt.lower()),
        "Request received. This offline simulator has short explanations of RAG, agents, caching, fallback and latency.",
    )
    if name == "atlas-demo":
        reply += " For a live demonstration, change the routing controls and check the request trace."
    return reply


async def stream(provider, messages, limit):
    if provider.name.endswith("-demo"):
        answer = demonstration(messages[-1]["content"], provider.name)
        for word in re.findall(r"\S+\s*", answer[: limit * 4]):
            await asyncio.sleep(0.006)
            yield word
        return

    claude = provider.name == "anthropic"
    headers = {}
    payload = {"model": provider.model, "messages": messages, "stream": True}
    if claude:
        headers = {"x-api-key": provider.key, "anthropic-version": "2023-06-01"}
        system = "\n".join(m["content"] for m in messages if m["role"] == "system")
        payload.update(
            messages=[m for m in messages if m["role"] != "system"], max_tokens=limit
        )
        if system:
            payload["system"] = system
    else:
        if provider.key:
            headers["Authorization"] = "Bearer " + provider.key
        payload[
            "max_completion_tokens" if provider.name == "openai" else "max_tokens"
        ] = limit
    async with httpx.AsyncClient(timeout=httpx.Timeout(40, connect=5)) as client:
        async with client.stream(
            "POST", provider.url, headers=headers, json=payload
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    return
                item = json.loads(data)
                if "error" in item:
                    raise RuntimeError("Upstream error")
                if claude:
                    if item.get("type") == "message_stop":
                        return
                    delta = item.get("delta", {})
                    part = (
                        delta.get("text", "")
                        if delta.get("type") == "text_delta"
                        else ""
                    )
                else:
                    choices = item.get("choices", [])
                    part = choices[0].get("delta", {}).get("content") if choices else ""
                if part:
                    yield part
            raise RuntimeError("Upstream ended without a completion marker")
