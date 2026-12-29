"""Run with python -m league_web.server; publish through Cloudflare Tunnel."""
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from aiohttp import web
from league_web.data import public_data
from league_web.awards import period

STATIC = Path(__file__).parent / "static"


@web.middleware
async def headers(request, handler):
    response = await handler(request)
    response.headers.update({
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        "Cache-Control": "no-cache",
    })
    return response


async def index(request):
    return web.FileResponse(STATIC / "index.html")


async def snapshot(request):
    params = request.query
    window = None
    if any(k in params for k in ('round', 'month', 'week')):
        try:
            window = period(month=params.get('month'), week=params.get('week'),
                            round_no=int(params['round']) if 'round' in params else None)
        except ValueError:
            return web.json_response({"error": "Invalid leaderboard period."}, status=400)
    try:
        payload = await asyncio.to_thread(public_data, request.app[DATA_DIR], board_period=window)
    except Exception:
        logging.exception("Could not read league data")
        return web.json_response({"error": "League data is temporarily unavailable. Please retry."}, status=503)
    return web.json_response(payload)


DATA_DIR = web.AppKey("data_dir", object)


def create_app(data_dir=None, *, import_stats=False):
    app = web.Application(middlewares=[headers])
    app[DATA_DIR] = data_dir
    if import_stats:
        from league_web.player_stats import importer_context
        app.cleanup_ctx.append(importer_context)
    app.router.add_get("/", index)
    app.router.add_get("/api/league", snapshot)
    app.router.add_static("/assets/", STATIC, show_index=False)
    return app


@asynccontextmanager
async def running_site(data_dir=None, *, port=None):
    """Own the HTTP listener for the lifetime of the Discord bot process."""
    port = int(os.environ.get("LEAGUE_WEB_PORT", "7030")) if port is None else port
    runner = web.AppRunner(create_app(data_dir, import_stats=True))
    try:
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", port)
        await site.start()
        logging.info("League website started at http://127.0.0.1:%s", port)
        yield runner
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    from fixture_store import initialize
    initialize()
    web.run_app(create_app(os.environ.get("LEAGUE_DATA_DIR"), import_stats=True), host="127.0.0.1", port=int(os.environ.get("LEAGUE_WEB_PORT", "7030")))
