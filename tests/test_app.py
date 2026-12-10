from pathlib import Path

from starlette.testclient import TestClient

from sunagent_host.sessions import SessionStore

from sunagent_plugin_template.app import create_app


def _client(tmp_path: Path) -> TestClient:
    app = create_app(sessions=SessionStore(tmp_path / "sessions"), auth=None)
    client = TestClient(app)
    client.__enter__()
    return client


def test_the_host_routes_and_the_domain_route_are_mounted(tmp_path) -> None:
    client = _client(tmp_path)
    try:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/version").json()["contract"] == 1
        assert client.get("/api/example").json() == {
            "ok": True, "domain": "template"}
    finally:
        client.__exit__(None, None, None)


def test_the_board_routes_are_mounted(tmp_path) -> None:
    client = _client(tmp_path)
    try:
        board = client.get("/api/board")
        assert board.status_code == 200
        assert board.json()["tasks"] == []

        created = client.post("/api/board/tasks", json={
            "title": "first task",
            "description": "created through the sample UI",
        })
        assert created.status_code == 201
        tasks = created.json()["tasks"]
        assert [task["title"] for task in tasks] == ["first task"]

        health = client.get("/api/health").json()
        assert health["tasks"] == 1
        assert health["executor"]["paused"] is False
    finally:
        client.__exit__(None, None, None)


def test_the_domain_frontend_is_served(tmp_path) -> None:
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "index.html").write_text("<h1>hello</h1>", encoding="utf-8")

    app = create_app(sessions=SessionStore(tmp_path / "sessions"),
                     auth=None, frontend_root=frontend)
    with TestClient(app) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert "hello" in response.text


def test_the_static_export_pages_and_assets_are_served(tmp_path) -> None:
    frontend = tmp_path / "frontend"
    (frontend / "_next" / "static").mkdir(parents=True)
    (frontend / "_next" / "static" / "app.js").write_text(
        "console.log('ok')", encoding="utf-8")
    (frontend / "board.html").write_text("<h1>board</h1>", encoding="utf-8")
    (frontend / "404.html").write_text("<h1>missing</h1>", encoding="utf-8")

    app = create_app(sessions=SessionStore(tmp_path / "sessions"),
                     auth=None, frontend_root=frontend)
    with TestClient(app) as client:
        asset = client.get("/_next/static/app.js")
        assert asset.status_code == 200
        assert asset.text == "console.log('ok')"

        page = client.get("/board")
        assert page.status_code == 200
        assert "board" in page.text

        missing = client.get("/not-a-route")
        assert missing.status_code == 404
        assert "missing" in missing.text
