import logging
import os
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.responses import JSONResponse
from starlette.responses import FileResponse

# 1. 导入我们刚刚写的路由
from quantagent import __version__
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
from quantagent.api.routers import accounts, agent_tools, agent_groups, agent_architectures, auth, factors, macro, signals
from quantagent.core.token_auth import COOKIE, TokenStore, enabled as token_login_enabled

logger = logging.getLogger("quantagent.api")
access_logger = logging.getLogger("quantagent.http")
_ACCESS_METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"}
_QUIET_API_PATHS = {"/api/auth/session", "/api/sys/logs", "/api/sys/logs/live", "/api/sys/activities"}


def api_route_label(request: Request) -> str:
    # FastAPI's effective context carries the full prefix for included routers.
    routing = request.scope.get("fastapi")
    context = routing.get("effective_route_context") if isinstance(routing, dict) else None
    for route in (context, request.scope.get("route")):
        template = getattr(route, "path", None)
        if isinstance(template, str) and template.startswith("/api/"):
            return template
    return "[unrouted]"


def log_api_access(request: Request, status: int) -> None:
    path = request.scope["path"].rstrip("/")
    if path in _QUIET_API_PATHS or not (path == "/api" or path.startswith("/api/")):
        return
    if request.method not in _ACCESS_METHODS:
        return
    level = logging.ERROR if status >= 500 else logging.WARNING if status >= 400 else logging.INFO
    # Use only the declared route template, never client-supplied path values, headers or queries.
    access_logger.log(level, "%s %s -> %d", request.method, api_route_label(request), status)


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
        version=__version__,
        description="AI Quant Operating System powered by OpenClaw"
    )

    store = TokenStore() if token_login_enabled() else None
    if store:
        store.initialize()
    app.state.token_store = store

    cors = api_cors_settings()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors["allow_origins"],
        allow_credentials=cors["allow_credentials"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def protect_api(request, call_next):
        path = request.scope["path"]
        method = request.method
        api_route = path == "/api" or path.startswith("/api/")
        protected = api_route or path in {"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"}
        if path == "/healthz" and method in {"GET", "HEAD"}:
            return JSONResponse({"status": "ok"})
        if store and protected:
            if path == "/api/agent-tools/rpc" and method == "POST":
                if not request.headers.get("X-Agent-Tool-Token"):
                    return auth.login_required()
                return await call_next(request)  # The RPC validates its own scoped per-run token.
            if method not in {"GET", "HEAD", "OPTIONS"} and not auth.same_origin(request):
                return auth.reply({"detail": "不允许跨站请求。"}, 403)
            public = (method, path) in {("GET", "/api/auth/session"), ("POST", "/api/auth/login")}
            if not public and not store.valid(request.cookies.get(COOKIE, "")):
                return auth.login_required()
            request.state.operator_authenticated = not public
            response = await call_next(request)
            response.headers["Cache-Control"] = "private, no-store"
            return response
        if not store and path in {"/api/auth/logout", "/api/auth/reset-token"}:
            return auth.reply({"detail": "当前未启用登录。"}, 404)
        admin_token = os.getenv("QUANTAGENT_ADMIN_TOKEN", "")
        if (
            admin_token
            and request.url.path.startswith("/api/")
            and request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}
            and request.headers.get("X-QuantAgent-Admin-Token") != admin_token
        ):
            return JSONResponse({"detail": "Admin token required for API write operation."}, status_code=401)
        return await call_next(request)

    @app.middleware("http")
    async def log_api_requests(request: Request, call_next):
        try:
            response = await call_next(request)
        except Exception:
            log_api_access(request, 500)
            logger.exception("Unhandled request error on %s", api_route_label(request))
            raise
        log_api_access(request, response.status_code)
        return response

    # 2. 挂载 API 路由 (前缀统一加 /api)
    app.include_router(auth.router, prefix="/api/auth", include_in_schema=False)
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
    app.include_router(agent_groups.router, prefix="/api/agent-groups", tags=["AgentGroups"])
    app.include_router(accounts.router)
    app.include_router(signals.router)
    app.include_router(factors.router, prefix="/api/factors", tags=["Factors"])
    app.include_router(macro.router, prefix="/api/macro", tags=["Macro"])
    app.include_router(agent_architectures.router, prefix="/api/agent-architectures", tags=["AgentArchitectures"])

    # ==========================================
    # 核心魔法：静态挂载前端 Vite 的打包产物 (类似 Nekro)
    # ==========================================
    frontend_dist = os.path.join(os.getcwd(), "frontend-next", "dist")

    if os.path.isfile(os.path.join(frontend_dist, "index.html")):
        # 1. 挂载 css, js 等静态资源 (修复点：先检查 assets 目录是否存在再挂载)
        assets_dir = os.path.join(frontend_dist, "assets")
        if os.path.exists(assets_dir):
            app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

        legacy_dir = os.path.join(os.getcwd(), "frontend-legacy", "dist")
        legacy_index = os.path.join(legacy_dir, "index.html")
        if os.path.isfile(legacy_index):
            app.mount("/legacy/assets", StaticFiles(directory=os.path.join(legacy_dir, "assets")), name="legacy-assets")

            @app.get("/legacy", include_in_schema=False)
            @app.get("/legacy/{legacy_path:path}", include_in_schema=False)
            async def serve_legacy_frontend():
                return FileResponse(legacy_index)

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
