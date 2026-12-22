"""Agent Orchestration System. No external services at startup."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from agents.service import routes
from agents.workflow import Workflow
from gateway.service import Gateway
from rag.service import Library
from settings import ROOT, STATE


def create_app(folder=STATE, *, sample_only=False, gateway=None):
    gateway = gateway or Gateway(folder / "budgets.db")
    library = Library(gateway, include_user=not sample_only)
    flow = Workflow(folder, library, gateway)

    @asynccontextmanager
    async def lifespan(app):
        flow.recover()
        yield
        flow.close()

    app = FastAPI(title="B.Tech AI Project Lab", lifespan=lifespan)
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["localhost", "127.0.0.1", "testserver", "lab"],
    )
    app.state.gateway = gateway
    app.state.flow = flow
    app.state.library = library

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and origin not in (
            "http://" + request.headers.get("host", ""),
            "https://" + request.headers.get("host", ""),
        ):
            return JSONResponse(
                {"detail": "Use the local project page"}, status_code=403
            )
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.exception_handler(RequestValidationError)
    async def bad_request(request, exc):
        return JSONResponse(
            {"detail": "Check the required text, length and options."}, status_code=422
        )

    @app.get("/")
    def home():
        return FileResponse(ROOT / "web" / "index.html")

    @app.get("/info")
    def info():
        return {
            "live": gateway.live,
            "providers": [p.name for p in gateway.providers],
            **library.stats(),
        }

    app.mount("/static", StaticFiles(directory=ROOT / "web"), name="static")
    app.include_router(routes(flow), tags=["01 · Agents"])
    app.include_router(library.router(), tags=["03 · Search"])
    return app
