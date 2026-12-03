# DeerFlow Gateway on Railway: the FastAPI Gateway and agent runtime from bytedance/deer-flow,
# built from the pinned release (upstream publishes no images). It follows upstream's
# backend/Dockerfile without the dev tools, the Lark CLI and the Docker CLI (no Docker socket
# on Railway). The wrapper adds what Railway needs: config.yaml written from the template's
# variables on every boot, the first admin created from ADMIN_EMAIL/ADMIN_PASSWORD, sign-up
# closed, host bash off, a dual-stack listener, and a notice page instead of a crash loop when
# a variable is wrong. Bump together with Dockerfile.web (same release).

# upgrade: github bytedance/deer-flow
ARG DEERFLOW_VERSION=v2.2.0

# upgrade: skip
FROM ghcr.io/astral-sh/uv:0.11.1 AS uv-source

# upgrade: skip
FROM python:3.12.16-slim-bookworm AS source
ARG DEERFLOW_VERSION
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && git clone --depth 1 --branch "${DEERFLOW_VERSION}" https://github.com/bytedance/deer-flow /src \
    && rm -rf /var/lib/apt/lists/*

# upgrade: skip
FROM python:3.12.16-slim-bookworm AS builder
RUN apt-get update && apt-get install -y --no-install-recommends build-essential git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=uv-source /uv /uvx /usr/local/bin/
WORKDIR /app
COPY --from=source /src/backend ./backend
RUN --mount=type=cache,target=/root/.cache/uv \
    cd backend && uv sync --locked --no-dev

# Node for MCP servers started with npx (upstream's image ships it for the same reason).
# upgrade: skip
FROM node:22.23.5-bookworm-slim AS node

# upgrade: skip
FROM python:3.12.16-slim-bookworm
ENV LANG=C.UTF-8 LC_ALL=C.UTF-8 PYTHONIOENCODING=utf-8 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates tini \
    && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
    && node --version && npx --version
COPY --from=uv-source /uv /uvx /usr/local/bin/
WORKDIR /app
COPY --from=builder /app/backend ./backend
# readabilipy runs `npm install` inside site-packages the first time a page is read; do it here,
# so a research run neither downloads packages nor spends memory on npm.
RUN cd /app/backend/.venv/lib/python3.12/site-packages/readabilipy/javascript \
    && npm install --omit=dev --no-audit --no-fund && npm cache clean --force \
    && test -d node_modules
COPY --from=source /src/skills ./skills
COPY --from=source /src/config.example.yaml /app/railway/config.example.yaml
COPY --chmod=0755 railway/ /app/railway/

# Auth can never be switched off: DEER_FLOW_AUTH_DISABLED is ignored in production.
ENV DEER_FLOW_ENV=production \
    DEER_FLOW_PROJECT_ROOT=/app \
    DEER_FLOW_HOME=/app/backend/.deer-flow \
    DEER_FLOW_CONFIG_PATH=/app/backend/config.yaml \
    DEER_FLOW_EXTENSIONS_CONFIG_PATH=/app/backend/.deer-flow/extensions_config.json \
    PATH=/app/backend/.venv/bin:$PATH \
    PYTHONPATH=/app/backend \
    PORT=8001

EXPOSE 8001
ENTRYPOINT ["/usr/bin/tini", "--", "/app/railway/entrypoint.sh"]
