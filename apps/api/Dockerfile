# Build context: repo root (uv workspace + uv.lock). Used by api and worker.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/mcp-server/pyproject.toml apps/mcp-server/pyproject.toml
RUN uv sync --frozen --no-dev --package hireagent-api --no-install-workspace
COPY apps/api apps/api
RUN uv sync --frozen --no-dev --package hireagent-api
WORKDIR /app/apps/api
EXPOSE 8000
CMD ["uvicorn", "hireagent.main:app", "--host", "0.0.0.0", "--port", "8000"]
