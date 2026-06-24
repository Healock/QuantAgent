import logging
import os
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.responses import JSONResponse
from starlette.responses import FileResponse

# 1. 导入我们刚刚写的路由
from quantagent.api.routers import plugins
from quantagent.api.routers import sys
from quantagent.api.routers import bots
from quantagent.api.routers import adapters
from quantagent.api.routers import config
from quantagent.api.routers import market
from quantagent.api.routers import analysis
from quantagent.api.routers import strategies
from quantagent.api.routers import models
from quantagent.api.routers import news
from quantagent.api.routers import strategy_sdk
from quantagent.api.routers import data_sources
from quantagent.api.routers import agent_tools

logger = logging.getLogger("quantagent.api")


def api_cors_settings() -> dict[str, object]:
    raw_origins = os.getenv("QUANTAGENT_CORS_ORIGINS", "")
    origins = [item.strip() for item in raw_origins.split(",") if item.strip()]
    if not origins:
        origins = [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:7800",
            "http://127.0.0.1:7800",
        ]
    allow_credentials = os.getenv("QUANTAGENT_CORS_ALLOW_CREDENTIALS", "false").lower() == "true"
    if "*" in origins and allow_credentials:
        allow_credentials = False
    return {"allow_origins": origins, "allow_credentials": allow_credentials}


def create_app() -> FastAPI:
    app = FastAPI(
        title="QuantAgent API",
        version="0.1.0",
        description="AI Quant Operating System powered by OpenClaw"
    )

    cors = api_cors_settings()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors["allow_origins"],
        allow_credentials=cors["allow_credentials"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def log_unhandled_api_errors(request, call_next):
        try:
            return await call_next(request)
        except Exception:
            logger.exception("Unhandled API error: %s %s", request.method, request.url.path)
            raise

    @app.middleware("http")
    async def protect_api_writes(request, call_next):
        admin_token = os.getenv("QUANTAGENT_ADMIN_TOKEN", "")
        if (
            admin_token
            and request.url.path.startswith("/api/")
            and request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}
            and request.headers.get("X-QuantAgent-Admin-Token") != admin_token
        ):
            return JSONResponse({"detail": "Admin token required for API write operation."}, status_code=401)
        return await call_next(request)

    # 2. 挂载 API 路由 (前缀统一加 /api)
    app.include_router(plugins.router, prefix="/api/plugins", tags=["Plugins"])
    app.include_router(sys.router, prefix="/api/sys", tags=["System"])
    app.include_router(bots.router, prefix="/api/bots", tags=["Bots"])
    app.include_router(adapters.router, prefix="/api/adapters", tags=["Adapters"])
    app.include_router(config.router, prefix="/api/sys/config", tags=["SystemConfig"])
    app.include_router(market.router, prefix="/api/market", tags=["Market"])
    app.include_router(analysis.router, prefix="/api/analysis", tags=["Analysis"])
    app.include_router(strategies.router, prefix="/api/strategies", tags=["Strategies"])
    app.include_router(models.router, prefix="/api/models", tags=["Models"])
    app.include_router(news.router, prefix="/api/news", tags=["News"])
    app.include_router(strategy_sdk.router, prefix="/api/strategy-sdk", tags=["StrategySDK"])
    app.include_router(data_sources.router, prefix="/api/data-sources", tags=["DataSources"])
    app.include_router(agent_tools.router, prefix="/api/agent-tools", tags=["AgentTools"])

    # ==========================================
    # 核心魔法：静态挂载前端 Vite 的打包产物 (类似 Nekro)
    # ==========================================
    frontend_dist = os.path.join(os.getcwd(), "frontend", "dist")

    if os.path.exists(frontend_dist):
        # 1. 挂载 css, js 等静态资源 (修复点：先检查 assets 目录是否存在再挂载)
        assets_dir = os.path.join(frontend_dist, "assets")
        if os.path.exists(assets_dir):
            app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

        # 2. SPA (单页应用) 路由兜底：所有非 /api 的请求，全返回 index.html
        @app.get("/{catchall:path}", include_in_schema=False)
        async def serve_frontend(catchall: str):
            # 如果请求的是 API，就不走前端兜底
            if catchall.startswith("api/"):
                raise HTTPException(status_code=404, detail="API endpoint not found")
            return FileResponse(os.path.join(frontend_dist, "index.html"))
    else:
        # 开发模式下，前端没打包时给个友好提示
        @app.get("/", include_in_schema=False)
        async def dev_mode_notice():
            return {
                "system": "QuantAgent Engine",
                "status": "Running",
                "notice": "Frontend 'dist' folder not found. Are you in dev mode?"
            }

    return app
