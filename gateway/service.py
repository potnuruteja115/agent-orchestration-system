"""Small text-only OpenAI-compatible chat endpoint with failover before first output."""

import asyncio
import hashlib
import json
import math
import os
import threading
import time
import uuid
from collections import OrderedDict
from typing import Literal

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from settings import STATE

from . import providers
from .limits import Quotas
from .observe import Monitor


def estimate(text):
    return math.ceil(len(text) / 4)


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1, max_length=12000)


class Chat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    messages: list[Message] = Field(min_length=1, max_length=24)
    model: Literal["auto", "fast", "quality"] = "auto"
    max_tokens: int = Field(192, ge=1, le=2048)
    stream: bool = False
    fault: Literal["none", "primary", "all", "timeout"] = "none"
    cache: bool = True

    @model_validator(mode="after")
    def validate_dialog(self):
        if (
            self.messages[-1].role != "user"
            or sum(len(m.content) for m in self.messages) > 24000
        ):
            raise ValueError(
                "Finish with a user message and limit the conversation to 24,000 characters."
            )
        return self


class Gateway:
    def __init__(
        self, path=STATE / "budgets.db", *, backends=None, keys=None, quotas=None
    ):
        self.providers = backends or providers.configured()
        self.live = not self.providers[0].name.endswith("-demo")
        self.keys = keys or (
            {"student-demo": "student", "research-demo": "research"}
            if not self.live
            else {
                v: k
                for k, v in [
                    ("student", os.getenv("LAB_TEAM_KEY")),
                    ("research", os.getenv("LAB_RESEARCH_KEY")),
                ]
                if v
            }
        )
        if self.live and not keys and not os.getenv("LAB_TEAM_KEY"):
            raise ValueError("LAB_TEAM_KEY is required for live mode")
        if not self.keys:
            raise ValueError("Set LAB_TEAM_KEY for live calls")
        self.limits = quotas or Quotas(
            path,
            int(os.getenv("LAB_BURST", "12")),
            float(os.getenv("LAB_RPM", "60")),
            int(os.getenv("LAB_BUDGET", "25000")),
            os.getenv("REDIS_URL"),
        )
        self.monitor = Monitor()
        self.cache = OrderedDict()
        self.lock = threading.Lock()

    def identify(self, auth):
        key = auth[7:] if auth.startswith("Bearer ") else ""
        if key not in self.keys:
            raise HTTPException(401, "Unknown team key")
        return self.keys[key]

    def route(self, body):
        text = body.messages[-1].content.lower()
        complex_task = len(text) > 180 or any(
            w in text for w in ("compare", "evaluate", "analyse", "analyze", "design")
        )
        quality = body.model == "quality" or (body.model == "auto" and complex_task)
        return self.providers[::-1] if quality else self.providers

    async def prepare(self, body, team):
        start = self.monitor.begin()
        try:
            if self.live and body.fault != "none":
                raise HTTPException(400, "Fault injection is demo only")
            if not self.limits.take_credit(team):
                raise HTTPException(429, "Request rate exceeded. Wait for a credit.")
            messages = [m.model_dump() for m in body.messages]
            inp = estimate(" ".join(m.content for m in body.messages))
            digest = hashlib.sha256(
                json.dumps([team, body.model, body.max_tokens, messages]).encode()
            ).digest()
            use_cache = body.cache and body.fault == "none"
            with self.lock:
                hit = self.cache.get(digest) if use_cache else None
            if hit and hit[0] > time.monotonic():
                _, name, text = hit

                async def cached():
                    yield text

                self.monitor.end(start, team, name, "cache")
                return name, False, True, inp, cached()
            reserved = inp + body.max_tokens
            day = self.limits.reserve(team, reserved)
        except HTTPException as e:
            self.monitor.end(start, team, "gateway", str(e.status_code))
            raise

        # Do not commit the HTTP response until the first text arrives.
        try:
            for attempt, p in enumerate(self.route(body)):
                gen = providers.stream(p, messages, body.max_tokens)
                try:
                    if body.fault == "all" or (
                        attempt == 0 and body.fault == "primary"
                    ):
                        raise ConnectionError("simulated provider outage")
                    if attempt == 0 and body.fault == "timeout":
                        await asyncio.wait_for(asyncio.sleep(0.2), 0.03)
                    first = await asyncio.wait_for(anext(gen), timeout=45)
                    break
                except Exception:
                    start[1].add_event("provider.failed", {"provider": p.name})
                    await gen.aclose()
            else:
                raise HTTPException(503, "All providers unavailable")
        except BaseException:
            self.limits.release(team, day, reserved)
            self.monitor.end(start, team, "gateway", "unavailable")
            raise

        async def consume():
            parts = [first]
            status = "interrupted"
            try:
                yield first
                async with asyncio.timeout(120):
                    async for part in gen:
                        parts.append(part)
                        yield part
                status = "ok"
                if use_cache:
                    with self.lock:
                        self.cache[digest] = (
                            time.monotonic() + 180,
                            p.name,
                            "".join(parts),
                        )
                        if len(self.cache) > 128:
                            self.cache.popitem(last=False)
            finally:
                # Cap accounting at the amount quoted to the student at admission.
                billed = min(reserved, inp + estimate("".join(parts)))
                self.limits.release(team, day, reserved - billed)
                self.monitor.end(
                    start,
                    team,
                    p.name,
                    status,
                    billed,
                    p.price,
                    attempt > 0 and status == "ok",
                )
                await gen.aclose()

        return p.name, attempt > 0, False, inp, consume()

    async def complete(self, body, team):
        name, fallback, hit, inp, parts = await self.prepare(body, team)
        try:
            reply = "".join([x async for x in parts])
        except Exception:
            raise HTTPException(502, "Provider interrupted its response") from None
        n = estimate(reply)
        return dict(
            id="chatcmpl-" + uuid.uuid4().hex,
            object="chat.completion",
            created=int(time.time()),
            model=name,
            choices=[
                dict(
                    index=0,
                    message=dict(role="assistant", content=reply),
                    finish_reason="stop",
                )
            ],
            usage=dict(prompt_tokens=inp, completion_tokens=n, total_tokens=inp + n),
            routing=dict(fallback=fallback, cache_hit=hit, estimated_tokens=True),
        )

    def router(self):
        api = APIRouter()

        @api.post("/v1/chat/completions")
        async def chat(body: Chat, authorization: str = Header("")):
            team = self.identify(authorization)
            if not body.stream:
                return await self.complete(body, team)
            name, fallback, hit, _, parts = await self.prepare(body, team)
            meta = dict(
                id="chatcmpl-" + uuid.uuid4().hex,
                object="chat.completion.chunk",
                created=int(time.time()),
                model=name,
            )

            def event(delta, finish=None):
                value = dict(
                    **meta, choices=[dict(index=0, delta=delta, finish_reason=finish)]
                )
                return "data: " + json.dumps(value) + "\n\n"

            async def events():
                try:
                    async for part in parts:
                        yield event(dict(content=part))
                    yield event({}, "stop")
                except Exception:
                    yield 'data: {"error":{"message":"Provider interrupted the stream"}}\n\n'
                finally:
                    await parts.aclose()
                yield "data: [DONE]\n\n"

            return StreamingResponse(
                events(),
                media_type="text/event-stream",
                headers={
                    "X-Provider": name,
                    "X-Fallback": str(int(fallback)),
                    "X-Cache": str(int(hit)),
                    "Cache-Control": "no-store",
                    "X-Accel-Buffering": "no",
                },
            )

        @api.get("/gateway/stats")
        def stats(authorization: str = Header("")):
            team = self.identify(authorization)
            return dict(
                team=team,
                used=self.limits.used(team),
                budget=self.limits.budget,
                recent=[r for r in list(self.monitor.recent) if r["team"] == team][:7],
            )

        @api.get("/metrics")
        def metrics():
            return Response(
                self.monitor.payload(), media_type="text/plain; version=0.0.4"
            )

        return api
