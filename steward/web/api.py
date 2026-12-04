"""The FastAPI application: routes, SSE, static files.

This layer is deliberately thin. Validation is Pydantic, errors are normalized
to `{"error": ...}` (the shape the page already speaks), and everything with
behavior lives in `service.py`.

The page is a single built bundle in `steward/web/static/`: `/assets/*` is
served by StaticFiles, and any other unknown path falls back to `index.html`.
`/docs` comes free with FastAPI and is genuinely useful when poking at the API.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from steward import __version__
from steward.config import Config, persist_stored
from steward.providers.base import Provider
from steward.tools.settings import tool_settings, validate_settings
from steward.web.auth import SESSION_COOKIE, TOKEN_TTL_SECONDS
from steward.web.service import Busy, UnknownSession, WebService

STATIC_DIR = Path(__file__).parent / "static"
INDEX = STATIC_DIR / "index.html"
ASSETS = STATIC_DIR / "assets"

POLL_INTERVAL = 0.05
PING_INTERVAL = 12.0

MISSING_BUILD = (
    "前端还没有构建。\n\n"
    "在仓库根目录运行：\n"
    "    make web        # 或 cd web && npm ci && npm run build\n\n"
    "然后刷新这个页面。\n"
)


class TurnRequest(BaseModel):
    session: str | None = None
    text: str


class ApprovalDecision(BaseModel):
    id: str
    decision: str


class PermissionChange(BaseModel):
    mode: str


class ProviderUpdate(BaseModel):
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None
    temperature: float | None = None
    stream_usage: bool | None = None


class ModelSync(BaseModel):
    """Unsaved dialog values, so you can sync before you save."""

    base_url: str | None = None
    api_key: str | None = None


class ProfileSave(BaseModel):
    name: str
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None
    temperature: float | None = None
    stream_usage: bool | None = None
    # The settings dialog applies the same values to the active provider, so
    # the profile it files them under is the one in effect.
    mark_active: bool = False


class ProfileApply(BaseModel):
    name: str


class LoginRequest(BaseModel):
    username: str
    password: str


class PasswordChange(BaseModel):
    current_password: str
    new_password: str


class ScheduledTaskCreate(BaseModel):
    name: str
    cron: str
    prompt: str


class ScheduledTaskUpdate(BaseModel):
    name: str | None = None
    cron: str | None = None
    prompt: str | None = None
    enabled: bool | None = None


class FeishuChannelUpdate(BaseModel):
    app_id: str
    app_secret: str


class ToolSettingsUpdate(BaseModel):
    policies: dict[str, str]
    search_api_key: str | None = None


def get_service(request: Request) -> WebService:
    return request.app.state.service


ServiceDep = Depends(get_service)


def get_user(request: Request) -> str:
    """Session dependency: the username behind a valid session cookie.

    JavaScript never sees the token — it lives in an HttpOnly cookie, which
    also makes the SSE connection (which cannot set headers) work.
    """
    service = request.app.state.service
    token = request.cookies.get(SESSION_COOKIE) or ""
    username = service.verify_session(token) if token else None
    if username is None:
        raise HTTPException(401, "login required")
    return username


UserDep = Depends(get_user)


def create_app(
    config: Config,
    provider: Provider | None = None,
    on_ready: Callable[[], None] | None = None,
) -> FastAPI:
    """Build the app. `provider` is the test seam; `on_ready` opens the browser."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        app.state.service = WebService(config, provider=provider)
        if on_ready is not None:
            on_ready()
        try:
            yield
        finally:
            await app.state.service.close()

    app = FastAPI(title="steward", version=__version__, lifespan=lifespan)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def invalid_body(request: Request, exc: RequestValidationError) -> JSONResponse:
        first: dict[str, Any] = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(part) for part in first.get("loc", ())[1:]) or "body"
        return JSONResponse(
            {"error": f"invalid {where}: {first.get('msg', 'bad request')}"},
            status_code=400,
        )

    # -- auth -----------------------------------------------------------

    @app.post("/api/login")
    async def login(
        body: LoginRequest, response: Response, service: WebService = ServiceDep
    ) -> dict[str, Any]:
        try:
            token = service.login(body.username, body.password)
        except ValueError as exc:
            raise HTTPException(401, str(exc)) from None
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=TOKEN_TTL_SECONDS,
            httponly=True,
            samesite="strict",
            path="/",
        )
        return {"username": body.username}

    @app.post("/api/logout")
    async def logout(response: Response) -> dict[str, Any]:
        """Clear the session cookie. The JWT itself runs out with its TTL;
        there is no server-side session state to revoke."""
        response.delete_cookie(SESSION_COOKIE, path="/")
        return {"logged_out": True}

    @app.get("/api/me")
    async def me(user: str = UserDep) -> dict[str, Any]:
        return {"username": user}

    @app.post("/api/password")
    async def change_password(
        body: PasswordChange, user: str = UserDep, service: WebService = ServiceDep
    ) -> dict[str, Any]:
        try:
            service.change_password(user, body.current_password, body.new_password)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        return {"changed": True}

    # -- channels -------------------------------------------------------

    @app.get("/api/channel/feishu")
    async def feishu_channel(
        service: WebService = ServiceDep, user: str = UserDep
    ) -> dict[str, Any]:
        return service.feishu_status()

    @app.post("/api/channel/feishu")
    async def update_feishu_channel(
        body: FeishuChannelUpdate,
        response: Response,
        service: WebService = ServiceDep,
        user: str = UserDep,
    ) -> dict[str, Any]:
        app_id = body.app_id.strip()
        app_secret = body.app_secret.strip()
        if not app_id or not app_secret:
            raise HTTPException(400, "app_id 和 app_secret 都不能为空")
        service.config.feishu_app_id = app_id
        service.config.feishu_app_secret = app_secret
        persist_stored(
            service.config,
            service.store,
            {"feishu_app_id": app_id, "feishu_app_secret": app_secret},
        )
        service.store.append_log(
            "INFO",
            "system",
            "config.feishu",
            f"更新飞书渠道配置（app_id={app_id}）",
            detail={"app_id": app_id},
        )
        # The ws thread cannot be stopped from the outside, so a credential
        # change takes effect on the next process start — the status payload
        # says so instead of pretending it already reconnected.
        service.feishu_error = ""
        response.status_code = 200
        return {**service.feishu_status(), "restart_required": True}

    # -- logs -----------------------------------------------------------

    @app.get("/api/logs")
    async def get_logs(
        level: str = "",
        category: str = "",
        session_id: str = "",
        q: str = "",
        before_id: int | None = None,
        limit: int = 100,
        service: WebService = ServiceDep,
        user: str = UserDep,
    ) -> dict[str, Any]:
        _ = user
        return service.query_logs(
            level=level,
            category=category,
            session_id=session_id,
            query=q,
            before_id=before_id,
            limit=limit,
        )

    @app.delete("/api/logs")
    async def delete_logs(
        service: WebService = ServiceDep,
        user: str = UserDep,
    ) -> dict[str, Any]:
        _ = user
        return {"cleared": service.clear_logs()}

    # -- reads ----------------------------------------------------------

    @app.get("/api/status")
    async def status(service: WebService = ServiceDep, user: str = UserDep) -> dict[str, Any]:
        return service.status()

    @app.get("/api/sessions")
    async def sessions(service: WebService = ServiceDep, user: str = UserDep) -> dict[str, Any]:
        return {"sessions": service.sessions()}

    @app.get("/api/sessions/{session_id}")
    async def transcript(
        session_id: str, service: WebService = ServiceDep, user: str = UserDep
    ) -> dict[str, Any]:
        try:
            return service.transcript(session_id)
        except UnknownSession:
            raise HTTPException(404, f"no such session: {session_id}") from None

    # -- writes ---------------------------------------------------------

    @app.post("/api/sessions")
    async def new_session(service: WebService = ServiceDep, user: str = UserDep) -> dict[str, Any]:
        return {"session_id": service.new_session()}

    @app.post("/api/turn")
    async def turn(
        body: TurnRequest, service: WebService = ServiceDep, user: str = UserDep
    ) -> dict[str, Any]:
        try:
            session_id = await service.start_turn(body.session or "", body.text)
        except Busy as exc:
            raise HTTPException(409, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        return {"session_id": session_id}

    @app.post("/api/approval")
    async def approval(
        body: ApprovalDecision, service: WebService = ServiceDep, user: str = UserDep
    ) -> dict[str, Any]:
        try:
            resolved = service.resolve_approval(body.id, body.decision)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        if not resolved:
            raise HTTPException(404, f"no pending approval: {body.id}")
        return {"resolved": True}

    @app.post("/api/permission")
    async def permission(
        body: PermissionChange, service: WebService = ServiceDep, user: str = UserDep
    ) -> dict[str, Any]:
        try:
            return {"permission": service.set_permission(body.mode)}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    # -- tool settings --------------------------------------------------

    @app.get("/api/tools")
    async def get_tools(service: WebService = ServiceDep, user: str = UserDep) -> dict[str, Any]:
        return tool_settings(service.config)

    @app.post("/api/tools")
    async def set_tools(body: ToolSettingsUpdate, service: WebService = ServiceDep, user: str = UserDep) -> dict[str, Any]:
        try:
            updates = validate_settings(body.policies, body.search_api_key, service.config)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        persist_stored(service.config, service.store, updates)
        for key, value in updates.items():
            setattr(service.config, key, value)
        # Invalidate remembered approvals whenever tool permissions change.
        service.clear_tool_approvals()
        service.store.append_log("INFO", "system", "config.tools", "更新内置工具配置", detail={"policies": body.policies})
        return tool_settings(service.config)

    # -- provider settings ----------------------------------------------

    @app.get("/api/provider")
    async def get_provider(service: WebService = ServiceDep, user: str = UserDep) -> dict[str, Any]:
        return service.provider_settings()

    @app.post("/api/provider")
    async def update_provider(
        body: ProviderUpdate, service: WebService = ServiceDep, user: str = UserDep
    ) -> dict[str, Any]:
        try:
            return service.set_provider(body.model_dump())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/provider/test")
    async def test_provider(
        body: ProviderUpdate | None = None, service: WebService = ServiceDep, user: str = UserDep
    ) -> dict[str, Any]:
        return await service.probe_provider(body.model_dump(exclude_none=True) if body else None)

    @app.post("/api/models")
    async def models(
        body: ModelSync, service: WebService = ServiceDep, user: str = UserDep
    ) -> dict[str, Any]:
        return await service.list_models(body.base_url, body.api_key)

    # -- provider profiles ----------------------------------------------

    @app.get("/api/profiles")
    async def get_profiles(service: WebService = ServiceDep, user: str = UserDep) -> dict[str, Any]:
        return service.profiles()

    @app.post("/api/profiles")
    async def upsert_profile(
        body: ProfileSave, service: WebService = ServiceDep, user: str = UserDep
    ) -> dict[str, Any]:
        try:
            values = {key: value for key, value in body.model_dump().items() if key != "mark_active"}
            return service.save_profile(body.name, values, mark_active=body.mark_active)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/profiles/apply")
    async def apply_profile(
        body: ProfileApply, service: WebService = ServiceDep, user: str = UserDep
    ) -> dict[str, Any]:
        try:
            return service.apply_profile(body.name)
        except KeyError:
            raise HTTPException(404, f"no such profile: {body.name}") from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.delete("/api/profiles/{name}")
    async def remove_profile(
        name: str, service: WebService = ServiceDep, user: str = UserDep
    ) -> dict[str, Any]:
        try:
            return service.delete_profile(name)
        except KeyError:
            raise HTTPException(404, f"no such profile: {name}") from None


    # -- scheduled tasks ----------------------------------------------

    @app.get("/api/scheduled-tasks")
    async def list_scheduled_tasks(
        service: WebService = ServiceDep, user: str = UserDep
    ) -> dict[str, Any]:
        return service.scheduled_tasks()

    @app.post("/api/scheduled-tasks")
    async def create_scheduled_task(
        body: ScheduledTaskCreate, service: WebService = ServiceDep, user: str = UserDep
    ) -> dict[str, Any]:
        try:
            task = service.create_scheduled_task(body.name.strip(), body.cron.strip(), body.prompt.strip())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        return task

    @app.put("/api/scheduled-tasks/{task_id}")
    async def update_scheduled_task(
        task_id: str,
        body: ScheduledTaskUpdate,
        service: WebService = ServiceDep,
        user: str = UserDep,
    ) -> dict[str, Any]:
        updates: dict[str, Any] = {}
        if body.name is not None:
            updates["name"] = body.name.strip()
        if body.cron is not None:
            updates["cron"] = body.cron.strip()
        if body.prompt is not None:
            updates["prompt"] = body.prompt.strip()
        if body.enabled is not None:
            updates["enabled"] = body.enabled
        try:
            task = service.update_scheduled_task(task_id, updates)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        if task is None:
            raise HTTPException(404, f"no such task: {task_id}")
        return task

    @app.delete("/api/scheduled-tasks/{task_id}")
    async def delete_scheduled_task(
        task_id: str, service: WebService = ServiceDep, user: str = UserDep
    ) -> dict[str, Any]:
        if not service.delete_scheduled_task(task_id):
            raise HTTPException(404, f"no such task: {task_id}")
        return {"deleted": True}

    @app.post("/api/scheduled-tasks/{task_id}/run")
    async def run_scheduled_task_now(
        task_id: str, service: WebService = ServiceDep, user: str = UserDep
    ) -> dict[str, Any]:
        try:
            return await service.run_scheduled_task_now(task_id)
        except KeyError:
            raise HTTPException(404, f"no such task: {task_id}") from None
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None

    # -- stream ---------------------------------------------------------

    @app.get("/api/stream")
    async def stream(
        request: Request, service: WebService = ServiceDep, user: str = UserDep
    ) -> StreamingResponse:
        cursor = _cursor(request)
        return StreamingResponse(
            stream_events(service, cursor, stop=request.is_disconnected),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-store",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    # -- the page -------------------------------------------------------

    if ASSETS.is_dir():
        app.mount("/assets", StaticFiles(directory=ASSETS), name="assets")

    @app.get("/", include_in_schema=False)
    async def index() -> Response:
        return _index_response()

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> Response:
        if path.startswith("api/"):
            raise HTTPException(404, f"no route for GET /{path}")
        target = _resolve_static(path)
        if target is not None and target.is_file():
            return FileResponse(target)
        return _index_response()

    # Without this, an unmatched POST would hit the GET catch-all above and
    # surface as a confusing "405 Method Not Allowed" — which is exactly what
    # a page newer than its backend process looks like after a `git pull`.
    @app.api_route(
        "/{path:path}",
        methods=["POST", "PUT", "DELETE", "PATCH", "OPTIONS"],
        include_in_schema=False,
    )
    async def unknown_method(path: str) -> Response:
        raise HTTPException(404, f"no route for /{path}")

    return app


async def stream_events(
    service: WebService,
    cursor: int = 0,
    stop: Callable[[], Awaitable[bool]] | None = None,
    poll: float = POLL_INTERVAL,
    ping: float = PING_INTERVAL,
) -> AsyncIterator[str]:
    """Tail the event log as SSE.

    A cursor, not a queue: the client sends `Last-Event-ID` on reconnect and we
    answer with everything after it. If it fell off the bounded log we ask it to
    reload from SQLite (`resync`) and continue from now, rather than replaying
    events it may already have.
    """
    last_ping = 0.0
    while True:
        if stop is not None and await stop():
            return

        batch = service.events.since(cursor)
        if batch.lost:
            yield _sse(None, {"type": "resync"})
            last_ping = time.monotonic()
            cursor = service.events.cursor
            batch = service.events.since(cursor)

        for item in batch.events:
            cursor = int(item["seq"])
            yield _sse(cursor, item)
            last_ping = time.monotonic()

        if not batch.events:
            now = time.monotonic()
            if now - last_ping > ping:
                yield ": ping\n\n"
                last_ping = now
            await asyncio.sleep(poll)


def _sse(event_id: int | None, payload: dict[str, Any]) -> str:
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}data: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n"


def _cursor(request: Request) -> int:
    header = request.headers.get("last-event-id")
    raw = header if header else request.query_params.get("cursor", "0")
    try:
        return int(str(raw))
    except (TypeError, ValueError):
        return 0


def _resolve_static(path: str) -> Path | None:
    """Map a URL path to a file under the build output, refusing traversal."""
    relative = path.lstrip("/")
    if not relative or ".." in Path(relative).parts:
        return None
    root = STATIC_DIR.resolve()
    target = (root / relative).resolve()
    if target != root and root not in target.parents:
        return None
    return target


def _index_response() -> FileResponse | PlainTextResponse:
    if not INDEX.is_file():
        return PlainTextResponse(MISSING_BUILD, status_code=503)
    return FileResponse(INDEX, headers={"Cache-Control": "no-store"})
