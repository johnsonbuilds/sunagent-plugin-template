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
