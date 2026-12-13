"""Recover a worker after an abrupt SQLite writer exit."""

import json
import os
import subprocess
import sys

from fastapi.testclient import TestClient

from engine.main import create_app


def test_restart_keeps_terminal_citations_and_retires_ownership(tmp_path):
    token = "c" * 64
    headers = {"Host": "127.0.0.1:4320", "X-PublicScope-Internal": token}
    app = create_app(tmp_path, token)
    with TestClient(app, headers=headers) as session:
        def plan():
            response = session.post("/research-plan", json={"query": "Alex in Boynton"})
            assert response.status_code == 200
            return response.json()

        sealed = plan()
        request = {"run_id": sealed["id"]}
        owner = {"X-PublicScope-Run-Capability": sealed["owner_token"]}
        stream = session.post("/search-stream", json=request, headers=owner)
        assert stream.status_code == 200 and stream.text.count("event: result") == 1
        candidate = session.post("/discovery-read", json=request).json()["candidates"][0]
        dossier = {"entity_id": candidate["id"], "format": "json"}
        exported = session.post("/dossier", json=dossier)
        assert exported.status_code == 200
        index = {"text": candidate["name"].split()[0]}
        indexed = session.post("/local-index", json=index).json()
        assert indexed
        epoch = app.state.store.terminal(sealed["id"])[2]

        active = plan()
        run = app.state.discovery.plans[active["id"]]
        app.state.discovery.active = run
        before = run.epoch
        assert session.post("/discovery-stop", json={"run_id": run.id}).status_code == 403
        assert run.epoch == before and not run.stop.is_set()

    artifact = tmp_path / "dossiers" / ("." + "1" * 32 + ".part")
    child = """
import os, sqlite3, sys
from pathlib import Path
root, run_id, sealed_id = sys.argv[1:]
path = Path(root)
db = sqlite3.connect(path / "publicscope.db")
db.execute("BEGIN IMMEDIATE")
db.execute("INSERT INTO queries SELECT ?,created_at,mode,input,coverage FROM queries WHERE id=?", (run_id, sealed_id))
db.execute("INSERT INTO run_terminal VALUES (?,1,'uncommitted',1)", (run_id,))
stage = path / "dossiers"
stage.mkdir(exist_ok=True)
(stage / ("." + "1"*32 + ".part")).write_text("synthetic unsealed stage", encoding="utf-8")
os._exit(23)
"""
    env = {key: value for key, value in os.environ.items() if key not in {"OPENAI_API_KEY", "OPENROUTER_API_KEY"}}
    crash = subprocess.run([sys.executable, "-c", child, str(tmp_path), active["id"], sealed["id"]],
                           env=env, capture_output=True, check=False, timeout=10)
    assert crash.returncode == 23, crash.stderr.decode(errors="replace")
    assert artifact.is_file()

    def stable_dossier(response):
        assert response.status_code == 200
        payload = response.json()
        payload.pop("created_at")
        return json.dumps(payload, sort_keys=True)

    restarted = create_app(tmp_path, token)
    with TestClient(restarted, headers=headers) as session:
        assert not artifact.exists()
        assert restarted.state.store.terminal(active["id"]) is None
        assert restarted.state.store.terminal(sealed["id"])[1:] == (None, epoch)
        assert session.post("/search-stream", json={"run_id": active["id"]}).status_code == 404
        assert session.post("/discovery-stop", json=request, headers=owner).status_code == 403
        assert session.post("/search-stream", json=request, headers=owner).status_code == 403
        assert session.post("/search-stream", json=request).text.endswith(stream.text.split("event: result")[-1])
        assert session.post("/local-index", json=index).json() == indexed
        assert stable_dossier(session.post("/dossier", json=dossier)) == stable_dossier(exported)
    print("Gate 4 / V12-G7: hard writer exit rolled back orphan run, removed .part, preserved terminal epoch, "
          "denied stale/non-owner Stop, and preserved FTS and dossier citations.")
