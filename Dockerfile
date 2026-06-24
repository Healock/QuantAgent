# syntax=docker/dockerfile:1

FROM node:20-slim AS frontend-builder
WORKDIR /app/frontend

RUN npm config set registry https://registry.npmmirror.com
COPY frontend/package*.json ./
RUN npm install
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim

ENV DEBIAN_FRONTEND=noninteractive
ENV TZ=Asia/Shanghai
ENV PYTHONUNBUFFERED=1

RUN ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone && \
    apt-get update && apt-get install -y --no-install-recommends \
    curl gcc libpq-dev && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml ./
RUN pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple && \
    pip install --no-cache-dir ".[test]"

COPY quantagent/ ./quantagent/
COPY quantagent_strategy/ ./quantagent_strategy/
COPY migrations/ ./migrations/
COPY sandbox/ ./sandbox/
COPY run.py ./
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

EXPOSE 7800

HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
    CMD curl -f http://127.0.0.1:7800/ || exit 1

CMD ["python", "run.py"]
