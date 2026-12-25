# SunAgent Host Contract

`sunagent_host` is the generic layer between the engine and a domain app.  It
owns sessions, turns, the event stream, observation and workspace inspection;
it does not know about a board, a quoting workbench, a front end or any other
product surface.

```
domain app        web console · native shell · other domain UX
      │  Host API (commands + frames + session record)
sunagent_host     sessions · turns · event bus · observation · inspect · HTTP
      │  Python API (run_turn / AgentEvent / HarnessSpec / storage …)
agent_runtime     loop · context · tools · execution · harness · trace
```

Dependency direction is one-way and tested in `tests/test_import_graph.py`:

```
sunagent_host  ──imports──▶  agent_runtime
agent_runtime  ──✗ never ──▶  sunagent_host
```

The pure-Python core (`sessions`, `runner`, `turns`, `observation`, `inspect`)
has no FastAPI dependency.  Only `sunagent_host/http/` needs the `[host]`
extra.

## Install

```bash
pip install sunagent            # engine only
pip install 'sunagent[host]'    # engine + FastAPI/uvicorn binding
```

A domain app usually pins the range instead, for example
`sunagent[host]>=3.6.4,<4.0.0` in its `pyproject.toml`.

The generic launcher is `sunagent-host`:

```bash
uv run sunagent-host --port 8000
uv run sunagent-host --port 0                 # prints the chosen port
uv run sunagent-host --token <token>          # Bearer auth
uv run sunagent-host --cors-origin tauri://localhost
```

It serves the host API and no front end.  A domain app composes its own UI and
domain routes with `create_app`.

## Commands

Host routes are the stable surface every domain app gets:

| Method | Path | Notes |
|---|---|---|
| `GET` | `/api/version` | `{contract, runtime}` |
| `GET` | `/api/health` | `{ok, sessions}` plus `health_contributor` fields |
| `GET` | `/api/config` | default model/harness, catalogs, harness list, enabled tools, stream flag |
| `GET` | `/api/sessions` | session summaries: pinned first, then newest first |
| `POST` | `/api/sessions` | create with optional `title` / `model` / `harness`; 201 returns the summary |
| `GET` | `/api/sessions/{id}` | summary fields plus `segments` transcript |
| `PATCH` | `/api/sessions/{id}` | rename / pin / model / harness; changing harness on a non-empty session is 409 |
| `DELETE` | `/api/sessions/{id}` | fires `on_session_deleting`, cancels and joins the running turn, unlinks, then fires `on_session_deleted` |
| `POST` | `/api/sessions/{id}/messages` | body `{message, replace?}`; starts a background turn; `replace: true` cancels and joins a running turn first; returns `{run_id}` |
| `POST` | `/api/sessions/{id}/cancel` | cancel the running chat turn; returns `{ok: bool}` |
| `POST` | `/api/sessions/{id}/branch` | body `{segment_id, title?}`; copy up to one answer into a new session; 201 returns detail |
| `GET` | `/api/sessions/{id}/events` | SSE frames (`Last-Event-ID` or `?after=` resumes) |
| `GET` | `/api/observation/sessions` | run index grouped by session; filters `range`, `origin`, `harness`, `model`, `q`; pagination `sort`, `order`, `page`, `page_size` |
| `GET` | `/api/observation/sessions/{id}` | runs, tools, compaction, context events and timeline |
| `POST` | `/api/observation/refresh` | rebuild the in-memory run index from disk |
| `GET` | `/api/workspace/tree` | one directory level (`path`, `ignored`) |
| `GET` | `/api/workspace/file` | text preview (`path`) |
| `GET` | `/api/workspace/repos` | git repositories under the workspace |
| `GET` | `/api/workspace/changes` | git status (`repo`) |
| `GET` | `/api/workspace/diff` | one file's diff (`path`, `old_path`, `context`, `full`) |

`POST /api/sessions/{id}/messages` rejects an empty message with 400 and a busy
session with 409 unless `replace: true` was sent.  `GET /api/config` returns
safe ids and labels, never endpoint secrets: `model`, `harness`, `models`,
`default_model`, `harnesses` (`id`, `mutation`, `reason`), `default_harness`,
`stream`, `tools`, and `error`.

`GET /api/observation/sessions` returns the session rows together with the
`origins` seen in the run index, so a domain console can derive its origin
filter from the data.  An unknown `origin` is rejected with 400 when the store
was initialized with a closed `allowed_origins` set.

Domain apps add their own routes through `routers=[...]`.  They must not add
routes under the host's `/api/sessions`, `/api/observation` or
`/api/workspace` namespaces.

## Frames

`agent_runtime.channels.webui.WebUIChannel` produces the frame vocabulary; the
host only fans it out over a per-session `FrameBus`.

| Frame | Payload |
|---|---|
| `run.started` | `run_id`, `message` |
| `delta` | `id`, `channel` (`assistant` / `reasoning`), `text` |
| `tool.started` | `id`, `call_id`, `tool`, `summary`, `arguments` |
| `tool.completed` | `id`, `call_id`, `tool`, `summary`, `arguments`, `status` (`ok` / `error`), `duration`, `output`, `exit_code`; `error` when failed |
| `tool.failed` | `id`, `call_id`, `tool`, `summary`, `arguments`, `status` (`error`), `duration`, `exit_code`, `output`, `error` |
| `segment` | `segment` (authoritative persistable block) |
| `run.completed` | `answer`, `iterations` |
| `run.error` | `stage`, `error` |

Every block has an `id`; clients upsert by id.  `delta` is the transient live
stream; `segment` is the authoritative final block, so replay and live delivery
use the same renderer.  A cancelled turn normally publishes `run.error` with
`stage: "cancelled"` unless it is a suppressed `replace` cancellation.

`FrameBus` adds a monotonic `seq` to every frame, keeps a replay buffer (last
500 frames by default), and the SSE endpoint also emits `: keepalive` comments
while waiting.  Resume catches up within the replay buffer; a reconnect after
the buffer has rolled should reload `GET /api/sessions/{id}`.

## Session record

The session JSON document is the persistence contract:

```json
{
  "id": "s-...",
  "title": "...",
  "created_at": 0.0,
  "updated_at": 0.0,
  "segments": [],
  "messages": [],
  "model": "main",
  "harness": "general-v3",
  "origin": "your-domain",
  "pinned": false,
  "summary": null,
  "summary_boundary": 0
}
```

`SESSION_RECORD_FIELDS` in `sunagent_host/contract.py` is the authoritative
field list.  `summary` is `null` until a summary exists; `summary_boundary` is
an integer offset (`0` when there is no summary).

The list/detail summary carries a smaller, separate field set
(`SESSION_SUMMARY_FIELDS`):

```
id, title, created_at, updated_at, busy, model, harness,
harness_locked, origin, pinned
```

`GET /api/sessions` returns these summary objects; `GET /api/sessions/{id}`
returns the summary plus `segments`.  `harness_locked` is true once the
session has transcript content: its harness can no longer be switched.

`origin` names the surface/domain app that started the turn, not a transport.
A domain app sets it once:

```python
sessions = SessionStore(default_origin="your-domain")
```

The default origin is `"webui"`.  `ObservationStore` accepts any non-empty
origin by default; pass `allowed_origins=(...)` to close the set.  Do not add
domain origins to `agent_runtime.run_records.ORIGINS`.

## Versioning

`sunagent_host/contract.py` defines `CONTRACT_VERSION = 1`.  `GET /api/version`
returns:

```json
{"contract": 1, "runtime": "3.6.4"}
```

`runtime` is the installed `sunagent` package version (`"unknown"` from an
uninstalled source tree).  A breaking change to a command, a frame, or the
session record bumps `CONTRACT_VERSION`.  Additive fields do not.  The host
contract tests in `sunagent` (`tests/host/test_contract.py`) assert the frame
vocabulary, the session record/summary fields and the version payload.

## Auth and CORS

`auth` is a strategy, not a boolean:

| Value | Use |
|---|---|
| `None` | no auth (localhost development; the launcher logs a warning) |
| `BasicAuth(user, password)` | a browser console |
| `BearerToken(token)` | a native shell / sidecar |

`BasicAuth.from_env()` reads `SUNAGENT_HOST_AUTH_USER` /
`SUNAGENT_HOST_AUTH_PASSWORD`, falls back to the legacy
`AGENT_RUNTIME_WEBUI_AUTH_*` names, and returns `None` unless both variables
are set.  `BasicAuth` challenges the page, the API and the SSE stream;
`BearerToken` expects `Authorization: Bearer <token>`.  `BearerToken.from_env()`
reads `SUNAGENT_HOST_AUTH_TOKEN` if your composition root chooses to use it;
the launchers also accept `--token <token>` explicitly.

A native shell whose origin is not the host's passes `cors_origins=...`; CORS
is added outside the auth middleware so a preflight is not challenged.  Use
Bearer tokens for native apps rather than Basic Auth.

## Lifecycle and hooks

`TurnService` owns turns and exposes four domain hooks:

```python
turns.on_turn_finished(callback)       # after a background chat turn finishes
turns.on_session_deleting(callback)    # async callback(session_id), before DELETE removes the session
turns.on_session_deleted(callback)     # async callback(session_id), after the session is gone
turns.on_shutdown(callback)            # process stop, before sessions.shutdown()
```

- `on_turn_finished` fires when the background task started by
  `start_chat_turn` finishes (success, error or cancellation; a returned
  awaitable is scheduled).  Turns executed directly through `run_turn` do not
  fire this hook.
- `on_session_deleting` / `on_session_deleted` callbacks may be sync or async
  and are awaited; callback exceptions are logged and do not stop deletion.
- `on_shutdown` callbacks run synchronously in reverse registration order;
  `shutdown()` is idempotent.  Domain callbacks run before
  `sessions.shutdown()`, so a worker can cancel and requeue its task before the
  session store cancels turns underneath it.

`create_app` wraps a domain lifespan around the host's own:

```python
@asynccontextmanager
async def lifespan(_: FastAPI):
    service.start()
    try:
        yield
    finally:
        await service.stop()

app = host_create_app(turns, routers=[...], lifespan=lifespan,
                      auth=BasicAuth.from_env())
```

The host guarantees `turns.shutdown()` in its outer `finally`, after the
domain lifespan has stopped its worker.  `create_app` also accepts `observation=`
and `workspace=` injection for custom stores/browsers, `cors_origins=...`,
`auth=...` and `health_contributor=...`.

## Composition root

```python
sessions = SessionStore(default_origin="your-domain")
sessions.load()
turns = TurnService(sessions)          # plugins discovered through entry points
board = BoardStore(); board.load()
service = BoardService(board, sessions, turns)
turns.on_turn_finished(service.executor.wake)
turns.on_session_deleting(service.cancel_session)
turns.on_session_deleted(service.unlink_session)
turns.on_shutdown(service.executor.request_stop)

app = host_create_app(
    turns,
    routers=[board_router, restart_router],
    lifespan=console_lifespan(service),
    auth=BasicAuth.from_env(),
    health_contributor=lambda: {
        "tasks": len(board.list_all()),
        "executor": service.executor.status(),
    },
)
mount_frontend(app, FRONTEND_ROOT)
```

`routers` is the only extension point for commands; there is no feature
registry.  `health_contributor` appends domain fields without teaching the
host what a board is.  Static hosting is a domain feature: a native app can
skip it entirely.

A domain app normally uses the host's `TurnService` with plugin discovery
enabled (`TurnService(sessions)` or inner `plugins=...` injection for tests);
the plugin contract itself is in [`plugin-architecture.md`](plugin-architecture.md).

## Tests

Runtime/host contract tests live in the `sunagent` repository:

```bash
uv run pytest tests/host -q          # host core + HTTP binding
uv run pytest tests/test_import_graph.py -q
```

A domain app keeps its own end-to-end test through its own `create_app`, for
example in `sunagent-plugin-template`:

```bash
uv run pytest
cd frontend && npm run typecheck && npm run build
```

`sunagent-plugin-template` is the copy-paste reference domain app; each new
domain app composes this host with its own plugin, routes, frontend and
workflow.
