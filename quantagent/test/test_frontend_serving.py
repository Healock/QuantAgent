from fastapi.testclient import TestClient

from quantagent.api.core import create_app


def test_serves_the_new_workspace_and_legacy_console_separately(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    dist = tmp_path / "frontend-next" / "dist"
    legacy = tmp_path / "frontend-legacy" / "dist"
    for directory, name in ((dist, "workbench"), (legacy, "legacy")):
        (directory / "assets").mkdir(parents=True)
        (directory / "index.html").write_text(name, encoding="utf-8")
        (directory / "assets" / "entry.js").write_text(f"// {name}", encoding="utf-8")

    with TestClient(create_app()) as client:
        assert client.get("/").text == "workbench"
        assert client.get("/groups/group-id").text == "workbench"
        assert client.get("/assets/entry.js").text == "// workbench"
        assert client.get("/legacy/").text == "legacy"
        assert client.get("/legacy/config/models").text == "legacy"
        assert client.get("/legacy/assets/entry.js").text == "// legacy"
        assert client.get("/legacy/assets/missing.js").status_code == 404
        assert client.get("/api/missing").status_code == 404
