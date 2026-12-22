from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field


class Task(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    task: str = Field(min_length=3, max_length=320)
    source: Literal["local", "wiki"] = "local"
    use_model: bool = False


class Decision(BaseModel):
    decision: Literal["approved", "rejected"]


def routes(flow):
    api = APIRouter()

    @api.post("/agents/runs", status_code=202)
    def begin(body: Task):
        if body.use_model and not flow.gateway.live:
            raise HTTPException(400, "Configure a model first")
        return {"id": flow.start(body.task, body.source, body.use_model)}

    @api.get("/agents/runs")
    def history():
        return flow.history()

    @api.get("/agents/runs/{rid}")
    def detail(rid: str):
        state = flow.get(rid)
        if not state:
            raise HTTPException(404, "Unknown run")
        return state

    @api.post("/agents/runs/{rid}/decision", status_code=202)
    def decide(rid: str, d: Decision):
        if not flow.decide(rid, d.decision):
            raise HTTPException(409, "Run is not waiting for approval")
        return {"id": rid}

    @api.get("/agents/runs/{rid}/download")
    def export(rid: str):
        item = detail(rid)
        if item["status"] != "approved":
            raise HTTPException(403, "Approval required")
        return PlainTextResponse(
            item["draft"],
            headers={
                "Content-Disposition": f'attachment; filename="brief-{rid[:8]}.txt"'
            },
        )

    return api
