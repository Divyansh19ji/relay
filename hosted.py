"""Hosted Relay API. Run with uvicorn hosted:create_app --factory."""

import asyncio
import hashlib
import io
import json
import logging
import os
import secrets
import time
from contextlib import asynccontextmanager, suppress
from urllib.parse import urlsplit

import psycopg
import segno
from authlib.integrations.starlette_client import OAuth
from fastapi import FastAPI, Request
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from psycopg_pool import ConnectionPool, PoolTimeout
from starlette.concurrency import run_in_threadpool
from starlette.middleware.sessions import SessionMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

import server
import meetings
from storage import Postgres, notify, write_lock, event_schema, select_schema, create_event

log = logging.getLogger(__name__)
COOKIE = "__Host-relay"
PUBLIC_OPS = {"read", "ask", "vote"}
MOD_OPS = {"read", "edit", "review", "group_answer", "edit_finding"}
ADMIN_OPS = MOD_OPS | {"settings", "summary", "retry"}


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def origin(value):
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or value != "https://" + parsed.netloc
        or any(c in value for c in " ;'*,\\")
    ):
        raise ValueError("Expected an HTTPS origin without a path")
    return value


def error(message, status):
    return JSONResponse({"error": message}, status_code=status)


def create_app():
    site = origin((os.getenv("RELAY_URL") or os.environ["RENDER_EXTERNAL_URL"]).rstrip("/"))
    demo = os.getenv("RELAY_DEMO") == "1"
    demo_key = os.getenv("DEMO_ACCESS_KEY", "")
    frames = " ".join(origin(x) for x in os.getenv("EMBED_ORIGINS", "").split())
    issuer = "relay-demo" if demo else os.environ["OIDC_ISSUER"]
    secret = os.environ["SESSION_SECRET"]
    roles = {"demo-organizer": "organizer"} if demo else json.loads(os.environ["STAFF_ROLES"])
    enabled = os.getenv("RELAY_AI") == "1"
    if demo and (len(demo_key)<32 or len(secret)<32 or secrets.compare_digest(demo_key,secret)):
        raise ValueError("Set separate strong demo and session secrets")
    if not demo and (
        not os.environ["OIDC_CLIENT_ID"].strip()
        or not os.environ["OIDC_CLIENT_SECRET"].strip()
        or len(secret) < 32
        or not issuer.startswith("https://")
        or not isinstance(roles, dict)
        or "organizer" not in roles.values()
        or any(not k or v not in ("organizer", "moderator") for k, v in roles.items())
    ):
        raise ValueError(
            "Set a strong session secret, trusted issuer and staff subject mappings"
        )
    pool = ConnectionPool(
        os.environ["DATABASE_URL"],
        min_size=1,
        max_size=8,
        timeout=4,
        open=False,
        kwargs={"autocommit": True, "connect_timeout": 5, "prepare_threshold": None},
    )
    oauth = OAuth()
    oidc = None if demo else oauth.register(
        "staff",
        server_metadata_url=issuer.rstrip("/") + "/.well-known/openid-configuration",
        client_id=os.environ["OIDC_CLIENT_ID"],
        client_secret=os.environ["OIDC_CLIENT_SECRET"],
        client_kwargs={"scope": "openid", "code_challenge_method": "S256"},
    )

    def serial():
        with pool.connection() as conn:
            return conn.execute("SELECT serial_no FROM public.runtime").fetchone()[0]

    async def watch(app):
        while True:
            try:
                app.state.serial = await run_in_threadpool(serial)
            except (psycopg.Error, PoolTimeout):
                log.warning("Change feed unavailable")
            await asyncio.sleep(1)

    @asynccontextmanager
    async def lifespan(app):
        pool.open()
        try:
            app.state.serial = await run_in_threadpool(serial)
            task = asyncio.create_task(watch(app))
            try:
                yield
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
        finally:
            pool.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.oidc = oidc
    app.add_middleware(
        SessionMiddleware,
        secret_key=secret,
        session_cookie="__Host-auth-flow",
        https_only=True,
        same_site="lax",
        max_age=600,
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[urlsplit(site).hostname])

    @app.middleware("http")
    async def protect(request, call_next):
        path = request.url.path
        if request.method == "POST" and path!="/integrations/zoom" and (
            request.headers.get("origin") != site
            or request.headers.get("x-relay") != "1"
        ):
            return error("Invalid request origin", 403)
        try:
            res = await call_next(request)
        except (psycopg.Error, PoolTimeout):
            log.warning("Database request failed")
            return error("Service unavailable", 503)
        ancestors = ("'self' " + frames).rstrip() if path.endswith("/embed") else "'none'"
        res.headers.update(
            {
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Strict-Transport-Security": "max-age=31536000",
                "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                "style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors "
                + ancestors,
            }
        )
        return res

    def staff(conn, token):
        if not token:
            return None, None
        row = conn.execute(
            """SELECT subject FROM public.staff_sessions WHERE digest=%s
                       AND issuer=%s AND expires>now()""",
            (digest(token), issuer),
        ).fetchone()
        if not row:
            return None, None
        return row[0], roles.get(row[0])

    def issue(subject, old):
        token = secrets.token_urlsafe(32)
        with pool.connection() as conn, conn.transaction():
            conn.execute("DELETE FROM public.staff_sessions WHERE digest=%s", (digest(old),))
            conn.execute(
                """INSERT INTO public.staff_sessions VALUES(%s,%s,%s,now()+interval '8 hours')""",
                (digest(token), issuer, subject),
            )
        return token

    @app.get("/login")
    async def login(request: Request):
        request.session.clear()
        if demo:
            return HTMLResponse("""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Relay demo sign-in</title><style>body{font:16px system-ui;background:#f5f6fa;color:#20243b}main{max-width:420px;margin:12vh auto;background:white;padding:28px;border-radius:15px;border:1px solid #dde0ec}input,button{font:inherit;padding:12px;width:100%;box-sizing:border-box;margin:8px 0}button{background:#5146d8;color:white;border:0;border-radius:8px}</style><main><h1>Relay demo organizer</h1><form id="login"><label>Organizer access key<input id="key" type="password" required autocomplete="current-password"></label><button>Sign in</button></form><p id="msg" role="alert"></p><a href="/">Audience Q&A</a></main><script>
document.querySelector('form').onsubmit=async e=>{e.preventDefault();let input=document.querySelector('#key');try{let r=await fetch('/demo/login',{method:'POST',headers:{'Content-Type':'application/json','X-Relay':'1'},body:JSON.stringify({key:input.value})});input.value='';if(r.ok)location.replace('/dashboard');else document.querySelector('#msg').textContent=(await r.json()).error}catch{document.querySelector('#msg').textContent='Try again.'}}
</script></html>""")
        return await oidc.authorize_redirect(request, site + "/auth/callback")

    @app.post("/demo/login")
    async def demo_login(request: Request):
        if not demo:
            return error("Unavailable",404)
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw)+len(chunk)>2048:
                return error("Invalid request",400)
            raw.extend(chunk)
        try:
            value=json.loads(raw)["key"]
            if not isinstance(value,str): raise ValueError()
        except (KeyError,ValueError,TypeError):
            return error("Invalid request",400)
        def attempt():
            with pool.connection() as conn,conn.transaction():
                key=digest(secret+"demo-login")
                hits=conn.execute("""INSERT INTO public.buckets(client,minute) VALUES(%s,%s)
                    ON CONFLICT(client,minute) DO UPDATE SET hits=buckets.hits+1 RETURNING hits""",
                    (key,int(time.time()//60))).fetchone()[0]
                if hits>10:
                    return error("Too many attempts. Try again in a minute.",429)
            if not secrets.compare_digest(value.encode(),demo_key.encode()):
                return error("Incorrect access key",401)
            token=issue("demo-organizer",request.cookies.get(COOKIE,""))
            result=JSONResponse({"ok":True})
            result.set_cookie(COOKIE,token,max_age=28800,secure=True,httponly=True,samesite="lax")
            return result
        return await run_in_threadpool(attempt)

    @app.get("/auth/callback")
    async def callback(request: Request):
        if demo:
            return error("Unavailable",404)
        try:
            token = await oidc.authorize_access_token(
                request, claims_options={"iss": {"essential": True, "value": issuer}}
            )
            user = token["userinfo"]
            if (
                not token.get("id_token")
                or user.get("iss") != issuer
                or user.get("sub") not in roles
            ):
                return error("No staff access for this account", 403)
        except Exception as exc:  # noqa: BLE001 - never expose provider responses
            log.warning("OIDC sign-in failed (%s)", type(exc).__name__)
            return error("Sign-in failed. Start again at /login.", 401)
        finally:
            request.session.clear()
        session = await run_in_threadpool(
            issue, user["sub"], request.cookies.get(COOKIE, "")
        )
        result = RedirectResponse("/host", 303)
        result.set_cookie(
            COOKIE, session, max_age=28800, secure=True, httponly=True, samesite="lax"
        )
        return result

    @app.post("/logout")
    def logout(request: Request):
        with pool.connection() as conn:
            conn.execute(
                "DELETE FROM public.staff_sessions WHERE digest=%s",
                (digest(request.cookies.get(COOKIE, "")),),
            )
        res = JSONResponse({"ok": True})
        res.delete_cookie(COOKIE, secure=True, httponly=True, samesite="lax")
        return res

    html = (
        (server.ROOT / "index.html")
        .read_text(encoding="utf-8")
        .replace("<html ", '<html data-hosted="yes" ')
    )

    @app.get("/dashboard")
    def dashboard(request: Request):
        with pool.connection() as conn:
            if not staff(conn,request.cookies.get(COOKIE))[1]:
                return RedirectResponse("/login",303)
        return HTMLResponse((server.ROOT/"dashboard.html").read_text(encoding="utf-8"))

    @app.post("/directory")
    def directory(request: Request, data: dict):
        with pool.connection() as conn,conn.transaction():
            _,role=staff(conn,request.cookies.get(COOKIE))
            if not role:
                return error("Sign in again",401)
            if data.get("op")=="create":
                if role!="organizer":
                    return error("Organizer required",403)
                try:
                    create_event(conn,server.field(data,"slug",40),server.field(data,"title",80))
                except ValueError as exc:
                    return error(str(exc),400)
            items=[]
            for slug,schema in conn.execute("SELECT slug,schema_name FROM public.event_directory ORDER BY slug").fetchall():
                select_schema(conn,schema)
                title,paused=conn.execute("SELECT title,paused FROM settings").fetchone()
                count=conn.execute("SELECT count(*) FROM questions WHERE hidden=0").fetchone()[0]
                items.append(dict(slug=slug,title=title,paused=bool(paused),questions=count))
            return dict(events=items,role=role)

    @app.get("/e/{slug}/")
    @app.get("/e/{slug}/embed")
    @app.get("/e/{slug}/host")
    @app.get("/")
    @app.get("/embed")
    @app.get("/host")
    def page(request: Request):
        if request.url.path.endswith("/host"):
            with pool.connection() as conn:
                if not staff(conn, request.cookies.get(COOKIE))[1]:
                    return RedirectResponse("/login", 303)
        slug=request.path_params.get("slug")
        if slug:
            with pool.connection() as conn:
                try: event_schema(conn,slug)
                except ValueError: return error("Unknown event",404)
        return HTMLResponse(html)

    @app.get("/e/{slug}/qr")
    @app.get("/qr")
    def qr(request: Request):
        data = io.BytesIO()
        segno.make(site + ("/e/"+request.path_params["slug"]+"/" if "slug" in request.path_params else "/"), micro=False).save(data, kind="svg", scale=6)
        return Response(data.getvalue(), media_type="image/svg+xml")

    @app.post("/integrations/zoom")
    async def zoom(request: Request):
        raw=bytearray()
        async for chunk in request.stream():
            if len(raw)+len(chunk)>65536:
                return error("Too large",413)
            raw.extend(chunk)
        raw=bytes(raw)
        secret=os.getenv("ZOOM_WEBHOOK_SECRET","")
        if not meetings.verify_zoom(secret,raw,request.headers.get("x-zm-request-timestamp",""),request.headers.get("x-zm-signature","")):
            return error("Invalid signature",401)
        try:
            data=json.loads(raw)
            if data.get("event")=="endpoint.url_validation":
                token=data["payload"]["plainToken"]
                return dict(plainToken=token,encryptedToken=meetings.signature(secret,token.encode()))
            message=meetings.zoom_message(data,json.loads(os.getenv("ZOOM_MEETING_MAP","{}")))
            if message:
                def submit():
                    with pool.connection() as conn:
                        meetings.ingest(conn,"zoom",*message,ai=os.getenv("MEETING_AI")=="1")
                await run_in_threadpool(submit)
            return {"ok":True}
        except (ValueError,TypeError,KeyError):
            return error("Invalid notification",400)

    @app.get("/healthz")
    def live():
        return {"ok": True}

    @app.get("/readyz")
    def ready():
        serial()
        return {"ready": True}

    @app.get("/events")
    async def events():
        async def stream():
            previous = None
            ticks = 0
            while True:
                if previous != app.state.serial:
                    previous = app.state.serial
                    yield f"data: {previous}\n\n"
                elif ticks % 15 == 0:
                    yield ": ping\n\n"
                ticks += 1
                await asyncio.sleep(1)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    def execute(data, private, token, address, slug):
        op = data.get("op")
        if not isinstance(op, str):
            return error("Invalid operation", 400)
        with pool.connection() as conn, conn.transaction():
            if op == "read":
                conn.execute(
                    "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
                )
            subject, role = staff(conn, token) if private else (None, None)
            if private and not role:
                return error("Sign in again", 401)
            allowed = (
                PUBLIC_OPS
                if not private
                else ADMIN_OPS
                if role == "organizer"
                else MOD_OPS
            )
            if op not in allowed:
                return error("Operation unavailable for this role", 403)
            select_schema(conn,event_schema(conn,slug))
            if op != "read":
                write_lock(conn)
                key = digest(secret + address)
                hits = conn.execute(
                    """INSERT INTO buckets(client,minute) VALUES(%s,%s)
                   ON CONFLICT(client,minute) DO UPDATE SET hits=buckets.hits+1 RETURNING hits""",
                    (key, int(time.time() // 60)),
                ).fetchone()[0]
                if hits > int(os.getenv("WRITE_LIMIT", "300")):
                    return error("Too many writes. Retry in a minute.", 429)
            expired, calls, fresh, worker_ai = conn.execute("""SELECT expired,calls,
                coalesce(heartbeat>now()-interval '3 minutes',false),ai_enabled FROM runtime""").fetchone()
            if expired:
                return error("This event has ended", 410)
            if op == "ask" and data.get("requestId"):
                request_id = server.field(data, "requestId", 80)
                visitor = server.field(data, "visitor", 80)
                if not conn.execute(
                    "INSERT INTO requests VALUES(%s,%s) ON CONFLICT DO NOTHING",
                    (visitor, request_id),
                ).rowcount:
                    return {"ok": True}
            result = server.dispatch(Postgres(conn), data, private, enabled, site + ("/e/"+slug+"/" if slug!="default" else "/"))
            if private and op == "read":
                result.update(
                    role=role,
                    calls=calls,
                    worker=bool(fresh and (not enabled or worker_ai)),
                )
            if op != "read":
                if private:
                    conn.execute(
                        "INSERT INTO audit(subject,operation,question,action) VALUES(%s,%s,%s,%s)",
                        (
                            subject,
                            op,
                            int(data["id"]) if op in ("review", "edit") else None,
                            str(data.get("action", ""))[:20]
                            if op == "review"
                            else None,
                        ),
                    )
                notify(conn)
            return result

    @app.post("/e/{slug}/api")
    @app.post("/e/{slug}/staff/api")
    @app.post("/api")
    @app.post("/staff/api")
    async def api(request: Request):
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            return error("Expected JSON", 415)
        buf = bytearray()
        async for chunk in request.stream():
            if len(buf) + len(chunk) > 16384:
                return error("Request too large", 413)
            buf.extend(chunk)
        try:
            data = json.loads(buf)
            if not isinstance(data, dict):
                raise TypeError()
            return await run_in_threadpool(
                execute,
                data,
                request.url.path.endswith("/staff/api"),
                request.cookies.get(COOKIE),
                request.client.host if request.client else "unknown",
                request.path_params.get("slug","default"),
            )
        except (
            ValueError,
            TypeError,
            OverflowError,
            KeyError,
            RecursionError,
            psycopg.DataError,
        ):
            return error("Invalid request. Check the fields and event status.", 400)

    return app
