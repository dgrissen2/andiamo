"""
Unified ASGI entry point: Flask API + MCP server on a single port.

Flask endpoints: /analyze, /save, /words, /review/*, /srs/*, /lessons, etc.
MCP endpoint:   /mcp (streamable HTTP for Claude)

Run locally:
  uvicorn asgi_app:app --host 0.0.0.0 --port 8080

Production (Fly.io):
  gunicorn asgi_app:app -k uvicorn.workers.UvicornWorker --bind 0.0.0.0:8080 ...
"""

import contextlib

from mcp_server import mcp
from server import app as flask_app
from starlette.applications import Starlette
from starlette.middleware.wsgi import WSGIMiddleware

# MCP serves at "/" relative to its mount (so /mcp hits the MCP handler directly)
mcp.settings.streamable_http_path = "/"

mcp_app = mcp.streamable_http_app()
flask_asgi = WSGIMiddleware(flask_app)


@contextlib.asynccontextmanager
async def _lifespan(app):
    async with mcp.session_manager.run():
        yield


# Starlette only for lifespan management (MCP session manager startup/shutdown)
_lifespan_app = Starlette(routes=[], lifespan=_lifespan)


class App:
    """ASGI app: routes /mcp to MCP, everything else to Flask."""

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            await _lifespan_app(scope, receive, send)
        elif scope.get("path", "").startswith("/mcp"):
            # Strip /mcp prefix for the MCP sub-app
            scope = dict(scope)
            path = scope["path"]
            scope["path"] = path[4:] or "/"
            scope["root_path"] = scope.get("root_path", "") + "/mcp"
            await mcp_app(scope, receive, send)
        else:
            await flask_asgi(scope, receive, send)


app = App()
