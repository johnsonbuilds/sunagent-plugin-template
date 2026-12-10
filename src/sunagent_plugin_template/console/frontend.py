"""Static hosting for the template console's Next.js export.

The host does not assume a front end: a native shell serves its own UI.  This
module is the console's own feature and is mounted by ``console.app``.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles


def _default_root() -> Path:
    configured = (os.getenv("SUNAGENT_TEMPLATE_FRONTEND_DIR")
                  or os.getenv("AGENT_RUNTIME_WEBUI_FRONTEND_DIR"))
    if configured:
        return Path(configured).expanduser()
    # ``console/frontend.py`` -> ``frontend/out`` next to ``src/``.
    return Path(__file__).resolve().parents[3] / "frontend" / "out"


FRONTEND_ROOT = _default_root()

_BUILD_HINT = """<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SunAgent — frontend not built</title>
<style>
  body { margin: 0; min-height: 100vh; display: grid; place-items: center;
         background: #0a0908; color: #eae0d5;
         font: 15px/1.7 -apple-system, BlinkMacSystemFont, "Segoe UI",
               system-ui, sans-serif; }
  main { max-width: 560px; padding: 32px; }
  h1 { margin: 0 0 12px; font-size: 20px; }
  code { display: block; margin-top: 16px; padding: 12px 14px;
         border: 1px solid #2c2a27; border-radius: 8px;
         background: #15130f; color: #c6ac8f;
         font-family: ui-monospace, Menlo, Consolas, monospace; }
</style>
</head>
<body>
<main>
  <h1>SunAgent template console is not built</h1>
  <p>The Next.js UI has not been generated yet. Build it, then reload:</p>
  <code>cd frontend &amp;&amp; npm install &amp;&amp; npm run build</code>
  <p>A wheel or git-tag install ships no frontend: the build output is not
  versioned. Build it from a source checkout, then point the console at it
  with <code>SUNAGENT_TEMPLATE_FRONTEND_DIR</code>.</p>
</main>
</body>
</html>
"""


def mount_frontend(app: FastAPI, root: Path | str | None = None) -> None:
    """Serve the static export at ``/`` (and its ``/_next`` assets)."""
    frontend_root = Path(root).expanduser() if root is not None else FRONTEND_ROOT

    if (frontend_root / "_next").is_dir():
        app.mount("/_next",
                  StaticFiles(directory=str(frontend_root / "_next")),
                  name="next-assets")

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    async def index() -> Any:
        page = frontend_root / "index.html"
        if page.is_file():
            return FileResponse(page)
        return HTMLResponse(_BUILD_HINT, status_code=503)

    @app.api_route("/{path:path}", methods=["GET", "HEAD"],
                   include_in_schema=False)
    async def frontend_file(path: str) -> FileResponse:
        """Serve remaining files from the static Next.js export."""
        resolved = frontend_root.resolve()

        def resolve_inside(relative: str) -> Path | None:
            candidate = (resolved / relative).resolve()
            try:
                candidate.relative_to(resolved)
            except ValueError:
                return None
            return candidate

        for relative in (
            path,
            f"{path.rstrip('/')}.html",
            f"{path.rstrip('/')}/index.html",
        ):
            candidate = resolve_inside(relative)
            if candidate is not None and candidate.is_file():
                return FileResponse(candidate)

        not_found = resolved / "404.html"
        if not_found.is_file():
            return FileResponse(not_found, status_code=404)
        raise HTTPException(status_code=404, detail="not found")


__all__ = ["FRONTEND_ROOT", "mount_frontend"]
