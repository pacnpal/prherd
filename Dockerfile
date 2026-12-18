# prherd web: one image holding the FastAPI control plane, the SvelteKit SPA and prherd.py.
# Stage 1: build the SvelteKit SPA.
FROM node:26-bookworm-slim@sha256:7aca44a7e957ff8170d0ea1fcfdc4c5828cd31927abd829007d4e5b668ad207e AS frontend
WORKDIR /fe
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build   # -> /fe/build (adapter-static, SPA fallback)

# uv comes from the official image, as a named stage so COPY --from names an alias (DL3022).
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

# Stage 2: runtime. prherd.py is stdlib-only and talks to GitHub over HTTPS, so the image
# needs only Python, the backend's locked dependencies and tini.
FROM python:3.15-slim-bookworm@sha256:703fe652e2a2e47adbeaad9e7513221004a80f013c7c2e01a5ddccf2854c43cc AS runtime

# Remove the base image's system pip: nothing uses it (the app runs from a uv venv), and its
# vendored packages carry HIGH CVEs no pip release has picked up yet.
RUN apt-get update && apt-get install -y --no-install-recommends tini \
    && python -m pip uninstall -y -q pip \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --user-group --home-dir /data --no-create-home --shell /usr/sbin/nologin prherd

COPY --from=uv /uv /bin/

WORKDIR /app/backend
# Dependency layer (cached), from the lockfile. --frozen fails on a stale uv.lock.
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-cache

# App code, the engine and the built SPA. Copy only the runtime package so a host-side
# backend/.venv can't overwrite the Linux venv made above. app/engine.py finds prherd.py
# two folders up, at /app/prherd.py.
COPY backend/app/ ./app/
COPY prherd.py /app/prherd.py
COPY --from=frontend /fe/build /app/frontend/build

# The release tag (.github/workflows/docker-image.yml) is stamped into prherd.py's __version__, as the desktop
# build does (packaging/build.py). Not an environment variable: a container recreated with an older one's settings
# would keep the old version. A local build says 0.0.0-dev rather than a made-up number.
ARG APP_VERSION=0.0.0-dev
RUN sed -i "s/^__version__ = \".*\"$/__version__ = \"${APP_VERSION}\"/" /app/prherd.py \
    && grep -qx "__version__ = \"${APP_VERSION}\"" /app/prherd.py

ENV PATH="/app/backend/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PRHERD_HOST=0.0.0.0 \
    PRHERD_PORT=8080 \
    PRHERD_DATA_DIR=/data \
    PRHERD_FRONTEND_DIR=/app/frontend/build \
    XDG_CONFIG_HOME=/data/config \
    HOME=/data

LABEL org.opencontainers.image.title="prherd" \
      org.opencontainers.image.description="Watch GitHub repos' open PRs and squash-merge each one Codex has cleared, from a browser." \
      org.opencontainers.image.source="https://github.com/pacnpal/prherd" \
      org.opencontainers.image.licenses="MIT"

VOLUME ["/data"]
EXPOSE 8080

# The health check runs inside the container, so it reaches the app from loopback, which the
# host guard always allows.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ.get('PRHERD_PORT', '8080')}/api/health\", timeout=4)"]

# The entrypoint makes /data the prherd user's (or PUID/PGID's), then drops root and execs
# the CMD. tini stays PID 1 and the script execs, so uvicorn is tini's direct child.
COPY scripts/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod 0755 /usr/local/bin/docker-entrypoint.sh
ENTRYPOINT ["tini", "--", "/usr/local/bin/docker-entrypoint.sh"]
# Bind where PRHERD_HOST/PRHERD_PORT say: under host networking there's no port mapping, so
# the env var is the only way to move the port.
CMD ["/bin/sh", "-c", "exec uvicorn app.main:app --host \"${PRHERD_HOST:-0.0.0.0}\" --port \"${PRHERD_PORT:-8080}\""]
