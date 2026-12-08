# syntax=docker/dockerfile:1

FROM node:24-slim AS frontend-builder
WORKDIR /app/frontend-next

RUN npm config set registry https://registry.npmmirror.com
COPY frontend-next/package*.json ./
RUN npm ci
COPY frontend-next/ ./
RUN npm run build

WORKDIR /app/frontend-legacy
COPY frontend-legacy/package*.json ./
RUN npm ci
COPY frontend-legacy/ ./
RUN npm run build -- --base=/legacy/

FROM docker:28.5.2-cli AS docker-cli

FROM python:3.11-slim

ARG QUANTAGENT_VERSION=0.0.2-beta.1
LABEL org.opencontainers.image.version=$QUANTAGENT_VERSION

ENV DEBIAN_FRONTEND=noninteractive
ENV TZ=Asia/Shanghai
ENV PYTHONUNBUFFERED=1
ENV QUANTAGENT_AUTH_DB=/app/data/auth/state.sqlite3

RUN ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone && \
    apt-get update && apt-get install -y --no-install-recommends \
    curl gcc libpq-dev && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker

COPY pyproject.toml ./
RUN pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple && \
    pip install --no-cache-dir ".[test]"

COPY quantagent/ ./quantagent/
COPY quantagent_strategy/ ./quantagent_strategy/
COPY migrations/ ./migrations/
COPY sandbox/ ./sandbox/
COPY run.py ./
COPY --chmod=755 scripts/token /usr/local/bin/token
# Keep the shell entrypoint executable even if a build context uses CRLF.
RUN sed -i 's/\r$//' /usr/local/bin/token && \
    auth_dir="$(mktemp -d)" && \
    QUANTAGENT_AUTH_DB="$auth_dir/state.sqlite3" token >/dev/null && \
    rm "$auth_dir/state.sqlite3" && rmdir "$auth_dir"
COPY --from=frontend-builder /app/frontend-next/dist ./frontend-next/dist
COPY --from=frontend-builder /app/frontend-legacy/dist ./frontend-legacy/dist

EXPOSE 7800

HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
    CMD curl -f http://127.0.0.1:7800/healthz || exit 1

CMD ["python", "run.py"]
