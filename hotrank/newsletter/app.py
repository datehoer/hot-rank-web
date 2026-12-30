"""A development-only composition root, separate from the trial and legacy app."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .db import ROOT, Store


def create_app(store: Store, *, webhook_secret: str | None = None):
    app = FastAPI(openapi_url=None)
    app.state.store = store
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    @app.exception_handler(RequestValidationError)
    async def invalid(request, error):
        return JSONResponse({"detail": "invalid_input"}, status_code=422)

    @app.middleware("http")
    async def local(request: Request, call_next):
        origin = request.headers.get("origin")
        if request.method != "GET" and origin and origin != store.base:
            return JSONResponse({"detail": "origin"}, status_code=403)
        res = await call_next(request)
        res.headers["Cache-Control"] = "no-store"
        res.headers["Referrer-Policy"] = "no-referrer"
        res.headers["X-Content-Type-Options"] = "nosniff"
        res.headers["X-Frame-Options"] = "SAMEORIGIN"
        return res

    from . import admin, archive, readers

    app.include_router(archive.router, prefix="/api/press")
    app.include_router(readers.router, prefix="/api/press")
    app.include_router(admin.router, prefix="/api/press")
    if webhook_secret:
        from .receipts import receiver
        app.include_router(receiver(store, webhook_secret), prefix="/api/press")
    return app


def mount_reader(app, *, enabled=True, snapshot=False, pilot=False):
    import json
    import time

    from fastapi.responses import FileResponse, HTMLResponse
    from fastapi.staticfiles import StaticFiles

    build = ROOT / ".press-local"
    renderer = build / "renderer"
    reader = build / "reader"
    if enabled:
        # The live ranking API is intentionally unavailable in the sandbox.
        # Keep real, source-linked stories from the bundled public issue instead.
        from .samples import articles

        groups: dict[str, list[dict]] = {}
        for item in articles():
            groups.setdefault(item["section"], []).append(
                {"hot_label": item["title"], "hot_value": None, "hot_url": item["sources"][0]["url"]}
            )
        boards = [{"name": "样刊 · " + section, "data": items} for section, items in groups.items()]
    else:
        boards = json.loads((renderer / "ranks.json").read_text())
    html = (
        (renderer / "initial.html") if snapshot and not enabled else (reader / "index.html")
    ).read_text()
    if enabled:
        html = html.replace("<html ", '<html data-newsletter="on" ', 1)

    if pilot:
        html = html.replace("<html ", '<html data-pilot="on" ', 1)

    @app.get("/")
    def home():
        return HTMLResponse(
            html,
            headers={"Content-Security-Policy": "connect-src 'self'; object-src 'none'; base-uri 'self'"},
        )

    @app.get("/admin")
    def console():
        return FileResponse(build / "admin/index.html")

    @app.get("/feed/ranks.json")
    def feed():
        return {"boards": boards, "fetchedAt": int(time.time() * 1000)}

    @app.get("/local/rank/hot")
    def ranks():
        return {"code": 200, "data": boards}

    @app.get("/local/todayTopNews")
    def news():
        with app.state.store.tx() as cur:
            cur.execute("""SELECT items FROM issues WHERE state='published' AND validated
                        ORDER BY date DESC,slot LIMIT 1""")
            row = cur.fetchone()
        return {
            "code": 200,
            "data": [
                {
                    "hot_label": i["title"],
                    "hot_url": i["sources"][0]["url"],
                    "hot_source": i["sources"][0]["name"],
                    "hot_tag": i["section"],
                    "hot_value": None,
                    "hot_content": i["sentence"],
                    "content": i["sentence"],
                }
                for i in row["items"]
            ]
            if row
            else [],
        }

    app.mount("/admin-ui", StaticFiles(directory=build / "admin"))
    app.mount("/assets", StaticFiles(directory=reader / "assets"))
    app.mount("/sample", StaticFiles(directory=reader / "sample"))
