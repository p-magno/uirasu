# syntax=docker/dockerfile:1
# Uirasu container (#57): a multi-stage build that runs as a non-root user.
# The default command runs the offline sample (example Source, terminal Publisher, example
# Affiliator) once, with no credentials; real deployments pass their own config and plugins.

# --- build: install the locked runtime dependencies and the package into a virtual environment ---
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

# --- runtime: only the virtual environment and the sample configuration, as an unprivileged user ---
FROM python:3.12-slim AS runtime
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin uirasu
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY config/examples /app/config/examples
ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER 10001
ENTRYPOINT ["python", "-m", "uirasu"]
CMD ["run", "--config", "/app/config/examples", "--once", "--affiliator", "example"]
