import json
import os
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from starlette.responses import JSONResponse

from quantagent.core.token_auth import COOKIE, SESSION_SECONDS

router = APIRouter()


def reply(data, status=200):
    return JSONResponse(data, status, headers={"Cache-Control": "no-store"})


def login_required():
    return reply({"detail": "请先登录 QuantAgent。", "code": "LOGIN_REQUIRED"}, 401)


def same_origin(request) -> bool:
    origin = request.headers.get("origin")
    scheme = {"ws": "http", "wss": "https"}.get(request.url.scheme, request.url.scheme)
    public = os.getenv("QUANTAGENT_PUBLIC_ORIGIN", "").rstrip("/")
    expected = public if public and urlsplit(public).netloc == request.url.netloc else f"{scheme}://{request.url.netloc}"
    return not origin or origin == expected


@router.get("/session")
async def session(request: Request):
    store = request.app.state.token_store
    return reply({"enabled": store is not None, "authenticated": store is None or store.valid(request.cookies.get(COOKIE, ""))})


@router.post("/login")
async def login(request: Request):
    store = request.app.state.token_store
    if store is None:
        return reply({"detail": "当前未启用登录。"}, 404)
    if request.headers.get("content-type", "").split(";", 1)[0] != "application/json":
        return reply({"detail": "请提交 JSON。"}, 415)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 1024:
            return reply({"detail": "请求过大。"}, 413)
        body.extend(chunk)
    try:
        data = json.loads(body)
        token = data.get("token") if isinstance(data, dict) else None
    except (ValueError, UnicodeError):
        token = None
    value = store.login(token) if isinstance(token, str) and len(token) == 43 and token.isascii() else None
    if value is None:
        return reply({"detail": "Token 不正确或已失效。"}, 401)
    response = reply({"authenticated": True})
    response.set_cookie(COOKIE, value, max_age=SESSION_SECONDS, httponly=True, samesite="strict", secure=True)
    return response


@router.post("/logout")
async def logout(request: Request):
    request.app.state.token_store.logout(request.cookies.get(COOKIE, ""))
    response = reply({"authenticated": False})
    response.delete_cookie(COOKIE, httponly=True, samesite="strict", secure=True)
    return response


@router.post("/reset-token")
async def reset_token(request: Request):
    token = request.app.state.token_store.rotate(request.cookies.get(COOKIE, ""))
    if token is None:
        return login_required()
    response = reply({"token": token})
    response.delete_cookie(COOKIE, httponly=True, samesite="strict", secure=True)
    return response
