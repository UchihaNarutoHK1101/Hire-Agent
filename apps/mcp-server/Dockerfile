# Build context: repo root (uv workspace + uv.lock).
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/mcp-server/pyproject.toml apps/mcp-server/pyproject.toml
RUN uv sync --frozen --no-dev --package hireagent-mcp --no-install-workspace
COPY apps/mcp-server apps/mcp-server
RUN uv sync --frozen --no-dev --package hireagent-mcp
WORKDIR /app/apps/mcp-server
EXPOSE 8100
CMD ["python", "-m", "hireagent_mcp.server"]
