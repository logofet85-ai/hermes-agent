from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

_REPO_ROOT = Path(__file__).resolve().parents[1]
_OPERATOR_SHELL = _REPO_ROOT / "web" / "src" / "pages" / "OperatorShellPage.tsx"
_INDEX_CSS = _REPO_ROOT / "web" / "src" / "index.css"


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


def test_operator_shell_declares_four_decorative_orbit_agents():
    """The standalone /cockpit shell carries exactly the four agreed orbital
    nodes, and they stay decorative — never interactive Hermes chrome."""
    source = _OPERATOR_SHELL.read_text(encoding="utf-8")

    for label in ("Советник", "Штурман", "Кадр", "Атлас"):
        assert label in source, f"missing orbital agent label: {label}"

    # The orbit layer is presentational decoration, not a control surface.
    assert "cockpit-orbit-layer" in source
    assert 'aria-hidden="true"' in source
    assert "pointer-events-none" in source

    # No interactive chrome / standard Hermes controls leaked into the shell.
    for forbidden in ("<button", "onClick", "<a ", "href=", "role=\"button\""):
        assert forbidden not in source, f"unexpected interactive chrome: {forbidden}"


def test_operator_shell_orbit_synchronizes_with_aura_and_respects_reduced_motion():
    """Orbit and aura share one cadence variable, and reduced motion freezes the
    orbit (rotor + counter-rotation) alongside the aura."""
    css = _INDEX_CSS.read_text(encoding="utf-8")

    # Single shared cadence variable, consumed by both aura and orbit rotor.
    assert "--cockpit-orbit-duration: 42s;" in css
    assert (
        "animation: cockpit-aura-clockwise var(--cockpit-orbit-duration"
        in css
    )
    assert (
        "animation: cockpit-orbit-clockwise var(--cockpit-orbit-duration"
        in css
    )

    # Reduced motion must disable aura, rotor, and counter-rotation animations.
    reduced_blocks = css.split("prefers-reduced-motion: reduce")
    assert any("cockpit-aura-spin" in block for block in reduced_blocks[1:])
    assert any(
        "cockpit-orbit-rotor" in block and "cockpit-orbit-node-counter" in block
        for block in reduced_blocks[1:]
    )
