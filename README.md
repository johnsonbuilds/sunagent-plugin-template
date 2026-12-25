# sunagent-plugin-template

A copy-paste scaffold for a new SunAgent **domain app** with a working web
console.

A domain app owns its UI, its workflow and its domain routes.  It does **not**
own sessions, turns, the event stream or the observation index: those are the
generic host, and they arrive as a dependency (`sunagent[host]`).  Do not copy
`sunagent_host/sessions.py` or `turns.py` into your project.

The scaffold ships the current console UI plus a sample task board, so
`./run.sh start` serves a usable app from the first run.  Copy it, replace the
example tool/harness/skill with your domain's, and change the frontend.

The design contracts live in `docs/`:

- [`docs/plugin-architecture.md`](docs/plugin-architecture.md): how to package
  the domain as a `sunagent.plugins` entry-point plugin (tools, harnesses,
  skills), the plugin API surface and file-asset boundaries.
- [`docs/host-contract.md`](docs/host-contract.md): the stable host commands,
  event frames, session record, auth and lifecycle hooks a domain app consumes.

```
your-app/
  pyproject.toml                 # sunagent[host] + plugin entry point
  src/your_app/
    plugin.py                    # tools / harness dirs / skill dirs
    app.py                       # the composition root
    harnesses/                   # example harness (replace it)
    skills/                      # example skill (replace it)
    board.py                     # sample: persistent task board
    board_model.py               # sample: board data model
    board_service.py             # sample: board workflow
    executor.py                  # sample: serial task executor
    console/
      frontend.py                # serve the static Next.js export
      routers.py                 # sample: board + restart routes
  frontend/                      # the console UI (Next.js static export)
  docs/                          # plugin + host contracts
  run.sh
  tests/
```

## Run it

```bash
./run.sh start                 # uv sync + build UI, then background
./run.sh status
./run.sh stop
```

`start` builds `frontend/out` with `npm ci` + `npm run build` when it is
missing or stale.  Set `SUNAGENT_TEMPLATE_SKIP_BUILD=1` to skip the build, or
`SUNAGENT_TEMPLATE_FRONTEND_DIR=/path/to/export` to serve a prebuilt UI.

Foreground, with a random port:

```bash
uv run sunagent-plugin-template --port 0
```

Open the printed URL.  The UI covers chat, the task board, workspace files,
observation and settings; it talks to the host's `/api/sessions*`,
`/api/observation*`, `/api/workspace*` and to the sample `/api/board*` routes.

Set `SUNAGENT_HOST_AUTH_USER` and `SUNAGENT_HOST_AUTH_PASSWORD` in `.env`
before exposing the port; Basic Auth is the browser default.  A native shell
can use `--token <token>` (Bearer) and `--cors-origin tauri://localhost`.

The sample board is stored at `state/board.json` under `SUNAGENT_ROOT`.

## Make it yours

1. Copy this directory to a new folder.
2. Rename `sunagent_plugin_template` (import path), `sunagent-plugin-template`
   (distribution, script and frontend package name) and the `template`
   entry-point name in `pyproject.toml`.
3. Replace `plugin.py`'s example tool with your domain tools. Keep the
   plugin identity (`name`, `api_version = PLUGIN_API_VERSION`) and the three
   contribution methods (`tool_specs`, `harness_dirs`, `skills_dirs`); the
   `sunagent.plugins` entry point in `pyproject.toml` is what makes the
   installed package discoverable.
4. Replace `harnesses/template-v1.yaml` and `skills/example/`, or delete them.
   Add your plugin tool name to the harness `tools.enabled` list and your skill
   name to `skills` if the harness should use them.
5. Replace `create_domain_router()` in `app.py` with your domain commands.
6. Change `frontend/` — the routes live in `frontend/lib/routes.ts`, the pages
   in `frontend/views/`, and the shell in `frontend/components/shell/`.
   Rebuild with `./run.sh build-frontend`.
7. If your domain does not need a task board, delete `board*.py`,
   `executor.py`, `console/routers.py`, the board calls in `app.py` and the
   board pages in `frontend/`.
8. Update the `parent`/version in `pyproject.toml` and `uv.lock`.

## The composition root

`app.py` is the only place that knows what this app is:

```python
turns = TurnService(sessions)
service = BoardService(board, sessions, turns)
turns.on_turn_finished(service.executor.wake)

app = host_create_app(
    turns,
    routers=[create_domain_router(),
             create_board_router(service, turns),
             create_restart_router()],
    lifespan=lifespan,
    health_contributor=lambda: {"tasks": len(board.list_all())},
)
mount_frontend(app, "...")
```

- `routers=[...]` adds domain commands to the host.
- `lifespan=...` starts and stops your own workers.
- `health_contributor=...` appends domain fields to `/api/health`.
- `sessions = SessionStore(default_origin="your-domain")` tags runs so the
  observation page can filter by app.

The host's own commands — `/api/sessions*`, `/api/observation*`,
`/api/workspace*`, `/api/version`, `/api/health`, `/api/config` — are already
mounted.  See [`docs/host-contract.md`](docs/host-contract.md) for the stable
host contract and [`docs/plugin-architecture.md`](docs/plugin-architecture.md)
for the plugin contract.

## API-only or native UI

The host is pure Python.  Only `sunagent_host/http/` needs FastAPI/uvicorn, so
a native app can either call this HTTP app (Bearer token + CORS origin) or use
`TurnService` in-process and skip HTTP entirely.  In that case remove
`mount_frontend` and the frontend build from `run.sh`.

## Tests

```bash
uv run pytest
cd frontend && npm run typecheck && npm run build
```
