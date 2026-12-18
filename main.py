from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import quote
from fastapi import FastAPI, Request, Response, Query
from fastapi.responses import JSONResponse, FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import RequestValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import PositiveInt
from paperless import Paperless, Problem, Doc, Page, env, log
from relationships import Change, Result, change

root = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app):
    log.info("Starting Paperless Linker")
    app.state.p = None
    try:
        app.state.p = Paperless()
        await app.state.p.discover()
    except Problem as exc:
        app.state.error = exc
    except Exception:
        app.state.error = Problem(
            "Check URL, timezone, numeric settings and API response format."
        )
    yield
    if app.state.p:
        await app.state.p.client.aclose()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=env("ALLOWED_HOSTS", "localhost,127.0.0.1").split(","),
)
app.mount("/static", StaticFiles(directory=root), name="static")


@app.middleware("http")
async def protect(request: Request, call_next):
    if request.headers.get("sec-fetch-site") == "cross-site" or (
        request.method == "POST" and request.headers.get("x-linker") != "1"
    ):
        return JSONResponse({"message": "Use the local Linker window."}, 403)
    try:
        r = await call_next(request)
    except Exception:
        log.error("Unexpected %s request error", request.method)
        r = JSONResponse(
            dict(
                message="Unexpected response. Refresh and check Paperless.",
                error="unexpected",
                retryable=False,
                state_known=False,
                partial=None,
            ),
            502,
        )
    r.headers.update(
        {
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        }
    )
    r.headers.setdefault("cache-control", "no-store")
    return r


@app.exception_handler(Problem)
async def problem(request, exc):
    return JSONResponse(exc.body, exc.code)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return await problem(
        request, Problem("Check document IDs, dates and request values.", 422)
    )


def client():
    if not app.state.p or not app.state.p.ready:
        raise app.state.error
    return app.state.p


@app.get("/")
async def home():
    return FileResponse(root / "index.html")


@app.get("/api/config")
async def config(refresh: bool = False):
    p = app.state.p
    if refresh and p:
        async with p.lock:
            try:
                await p.discover()
            except Problem as e:
                app.state.error = e
                raise
    p = client()
    return dict(
        **p.names,
        days=p.days,
        mode=p.mode,
        version=p.version,
        field=p.field,
        bank=p.bank,
        inbox=p.inbox,
    )


@app.get("/api/banks")
async def banks(
    scope: Literal["inbox", "today", "all"] = "inbox", page: PositiveInt = 1
) -> Page:
    return await client().banks(scope, page)


@app.get("/api/documents/{i}")
async def detail(i: PositiveInt) -> Doc:
    p = client()
    return p.doc(await p.raw(i))


@app.get("/api/documents/{i}/links")
async def links(i: PositiveInt) -> list[Doc]:
    p = client()
    ids = p.doc(await p.raw(i)).links
    return [p.doc(r) for r in (await p.many(ids)).values()]


@app.get("/api/documents/{i}/candidates")
async def candidates(
    i: PositiveInt,
    span: str = "1",
    start: date | None = None,
    end: date | None = None,
    person: int | None = Query(None, ge=0),
    title: str = "",
    kind: PositiveInt | None = None,
) -> list[Doc]:
    p = client()
    return await p.candidates(
        p.doc(await p.raw(i)), span, start, end, person, title, kind
    )


@app.post("/api/relationships")
async def relationships(c: Change) -> Result:
    return await change(client(), c)


@app.get("/api/documents/{i}/{media}")
async def media_file(i: PositiveInt, media: Literal["thumb", "preview"]):
    p = client()
    pdf = media == "preview"
    try:
        r = await p.request(f"documents/{i}/{media}/", headers={"Accept": "*/*"})
        mime = r.headers.get("content-type", "").split(";")[0]
        if pdf and r.content.startswith(b"%PDF-"):
            name = (
                p.doc(await p.raw(i))
                .title.replace("/", "-")
                .replace(chr(92), "-")[:150]
            )
            return Response(
                r.content,
                media_type="application/pdf",
                headers={
                    "Content-Disposition": "inline; filename*=UTF-8''"
                    + quote(name + ".pdf")
                },
            )
        if not pdf and mime in ("image/jpeg", "image/webp", "image/png"):
            return Response(
                r.content,
                media_type=mime,
                headers={"Cache-Control": "private, max-age=300"},
            )
    except Problem as e:
        return PlainTextResponse(e.body["message"], e.code)
    return PlainTextResponse(
        "No compatible preview available. Inspect the original in Paperless.", 415
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=env("HOST", "127.0.0.1"),
        port=int(env("PORT", "8000")),
        access_log=False,
    )
