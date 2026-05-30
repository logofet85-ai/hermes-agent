from fastapi import FastAPI
from fastapi.testclient import TestClient


def _mount_test_spa(monkeypatch, tmp_path):
    from hermes_cli import web_server

    dist = tmp_path / "web_dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(
        "<html><head></head><body><div id=\"root\"></div></body></html>",
        encoding="utf-8",
    )
    monkeypatch.setattr(web_server, "WEB_DIST", dist)

    app = FastAPI()
    web_server.mount_spa(app)
    return TestClient(app)


def test_cockpit_index_does_not_expose_dashboard_session_token(monkeypatch, tmp_path):
    client = _mount_test_spa(monkeypatch, tmp_path)

    for route in ("/cockpit", "/cockpit/"):
        response = client.get(route)

        assert response.status_code == 200
        assert "window.__HERMES_SESSION_TOKEN__" not in response.text
        assert "window.__HERMES_BASE_PATH__" in response.text
        assert "window.__HERMES_AUTH_REQUIRED__" in response.text


def test_regular_dashboard_index_still_exposes_session_token(monkeypatch, tmp_path):
    client = _mount_test_spa(monkeypatch, tmp_path)

    for route in ("/", "/cockpit/unknown"):
        response = client.get(route)

        assert response.status_code == 200
        assert "window.__HERMES_SESSION_TOKEN__" in response.text
