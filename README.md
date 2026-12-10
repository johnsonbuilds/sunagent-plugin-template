# sunagent-plugin-template

A copy-paste scaffold for a new SunAgent **domain app**.

A domain app owns its UI, its workflow and its domain routes.  It does **not**
own sessions, turns, the event stream or the observation index: those are the
generic host, and they arrive as a dependency (`sunagent[host]`).  Do not copy
`sunagent_host/sessions.py` or `turns.py` into your project.

```
your-app/
  pyproject.toml                 # sunagent[host] + plugin entry point
  src/your_app/
    plugin.py                    # tools / harness dirs / skill dirs
    app.py                       # the composition root
    harnesses/
    skills/
  frontend/                      # your UI: web, native, or nothing
  run.sh
  tests/
```

## Use it

1. Copy this directory to a new folder.
2. Rename `sunagent_plugin_template` (import path), `sunagent-plugin-template`
   (distribution and script) and the `template` entry-point name.
3. Replace `plugin.py`'s example tool with your domain tools.
4. Replace `harnesses/template-v1.yaml` and `skills/example/`, or delete them.
5. Replace `frontend/index.html`, or call `mount_frontend` with another root,
   or remove the call for a native/headless app.
6. Replace `create_domain_router()` with your domain commands.
7. Update the `parent`/version in `pyproject.toml` and `uv.lock`.

## Run it

```bash
uv sync
./run.sh start                 # background, logs to console.log
# or foreground
uv run sunagent-plugin-template --port 0
```

Set `SUNAGENT_HOST_AUTH_USER` and `SUNAGENT_HOST_AUTH_PASSWORD` in `.env`
before exposing the port; Basic Auth is the browser default.  A native shell
can use `--token <token>` (Bearer) and `--cors-origin tauri://localhost`.

## The composition root

`app.py` is the only place that knows what this app is:

```python
turns = TurnService(sessions)
app = host_create_app(
    turns,
    routers=[create_domain_router()],
    auth=BasicAuth.from_env(),
)
mount_frontend(app, "...")
```

- `routers=[...]` adds domain commands to the host.
- `lifespan=...` (optional) starts and stops your own workers.
- `health_contributor=...` (optional) appends domain fields to `/api/health`.
- `sessions = SessionStore(default_origin="your-domain")` tags runs so the
  observation page can filter by app.

The host's own commands — `/api/sessions*`, `/api/observation*`,
`/api/workspace*`, `/api/version`, `/api/health`, `/api/config` — are already
mounted. See `sunagent/docs/host-contract.md` for the stable contract.

## API-only or native UI

The host is pure Python.  Only `sunagent_host/http/` needs FastAPI/uvicorn, so
a native app can either call this HTTP app (Bearer token + CORS origin) or use
`TurnService` in-process and skip HTTP entirely.
