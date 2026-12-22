"""FastAPI app, routers."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from hireagent.config import settings
from hireagent.llm.health import is_connection_error, llm_problem, llm_status
from hireagent.routers import applications, approvals, jobs, runs, search

log = logging.getLogger("hireagent.api")

app = FastAPI(title="HireAgent")


# Registered before CORS so it sits inside it: an unexpected error becomes a JSON 500 that
# still carries the CORS headers, and the dashboard shows the message instead of the
# browser's bare "Failed to fetch".
@app.middleware("http")
async def json_errors(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    try:
        return await call_next(request)
    except Exception as exc:
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        if is_connection_error(exc):
            problem = await asyncio.to_thread(llm_problem)
            return JSONResponse(
                status_code=503, content={"detail": problem or f"Mất kết nối: {exc}"[:500]}
            )
        return JSONResponse(
            status_code=500, content={"detail": f"Lỗi máy chủ: {type(exc).__name__}: {exc}"[:500]}
        )


app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Content-Type"],
)
app.include_router(jobs.router)
app.include_router(runs.router)
app.include_router(approvals.router)
app.include_router(applications.router)
app.include_router(search.router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/llm")
def health_llm() -> dict[str, object]:
    """For the dashboard: warn when Ollama is off or a model is missing."""
    return llm_status()
