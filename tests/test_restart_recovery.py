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
db.execute("INSERT INTO run_terminal(query_id,sequence,owner_digest,epoch) VALUES (?,1,'uncommitted',1)", (run_id,))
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


def test_transfer_compare_and_swap_and_scoped_reset(tmp_path):
    token = "d" * 64
    internal = {"Host": "127.0.0.1:4320", "X-PublicScope-Internal": token}
    def capabilities(value):
        return {"X-PublicScope-Run-Capability": value}
    app = create_app(tmp_path, token)
    with TestClient(app, headers=internal) as session:
        def prepare():
            reply = session.post("/research-plan", json={"query": "Alex in Boynton"})
            assert reply.status_code == 200
            return reply.json()

        sealed = prepare()
        sealed_id = {"run_id": sealed["id"]}
        original = capabilities(sealed["owner_token"])
        assert session.post("/search-stream", json=sealed_id, headers=original).status_code == 200
        candidate = session.post("/discovery-read", json=sealed_id).json()["candidates"][0]
        export = session.post("/dossier", json={"entity_id": candidate["id"], "format": "json"})
        assert export.status_code == 200
        assert app.state.store.attach_photo(candidate["id"], b"synthetic cleanup fixture", {"width": 1})
        archive = tmp_path / "dossiers" / export.headers["Content-Disposition"].split('"')[1]
        assert archive.is_file()

        fresh = prepare()
        run_id = {"run_id": fresh["id"]}
        old = capabilities(fresh["owner_token"])
        # Hold the execution at an unsealed state. The Chromium test exercises an actual stream.
        run = app.state.discovery.plans[fresh["id"]]
        app.state.discovery.active = run
        reset = "/discovery-reset"
        transfer = "/discovery-transfer"
        before = {**run_id, "owner_epoch": 0}
        nonce = session.post(reset, headers=old, json=before).json()["nonce"]
        code = session.post(transfer, headers=old, json=before).json()["code"]
        new = capabilities("a" * 64)
        competing = capabilities("b" * 64)
        prepare_body = {**run_id, "phase": "prepare", "code": code}
        commit = {**before, "phase": "commit", "code": code}
        assert session.post(transfer, headers=new, json=commit).status_code == 403
        prepared = session.post(transfer, headers=new, json=prepare_body)
        assert prepared.status_code == 200 and prepared.json() == {"owner_epoch": 0}
        assert session.post(transfer, headers=competing, json=prepare_body).status_code == 403
        assert session.post(reset, headers=old, json=before).status_code == 200
        print(f"V12-G7 destination prepare HTTP {prepared.status_code}: {json.dumps(prepared.json())}; "
              "old owner still authorized before commit.")
        assert session.post(transfer, headers=new, json=commit).json() == {"owner_epoch": 1}
        assert session.post(transfer, headers=new, json=commit).json() == {"owner_epoch": 1}
        assert session.post("/discovery-stop", headers=old, json=before).status_code == 403
        assert session.post(reset, headers=old, json={**before, "nonce": nonce}).status_code == 403
        assert session.post(reset, headers=new, json={**before, "nonce": nonce}).status_code == 403
        assert session.post("/discovery-stop", headers=new, json=before).status_code == 403
        assert run.epoch == 0
        after = {**run_id, "owner_epoch": 1}
        assert session.post(reset, headers=new, json={**after, "nonce": nonce}).status_code == 403
        nonce = session.post(reset, headers=new, json=after).json()["nonce"]
        assert session.post(reset, headers=new, json={**after, "nonce": nonce}).json() == {"reset": True}
        assert run.stop.is_set() and run.epoch == 1
        assert session.post(reset, headers=new, json={**after, "nonce": nonce}).status_code == 403
        assert session.post("/search-stream", json=run_id).status_code == 404
        app.state.discovery.active = None

        assert archive.is_file(), "Reset of another run removed this run's dossier"
        sealed_reset = {**sealed_id, "owner_epoch": sealed["owner_epoch"]}
        confirmation = session.post(reset, headers=original, json=sealed_reset).json()["nonce"]
        assert session.post(reset, headers=original, json={**sealed_reset, "nonce": confirmation}).json() == {"reset": True}
        assert not archive.exists() and not list((tmp_path / "photos").glob("*.png"))
        assert session.post("/discovery-read", json=sealed_id).status_code == 404
        assert session.post("/local-index", json={"text": candidate["name"].split()[0]}).json() == []
        with app.state.store.connect() as db:
            for table in ("queries", "run_terminal", "raw_records", "resolved_entities", "entity_attributes",
                          "evidence_fts", "dossiers", "reference_photos", "artifact_retire"):
                assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
    print("V12-G7 owner prepare/CAS/ack replay: rival proof denied, old Stop and reset 403, stale epoch unchanged; "
          "one-use reset cleared run, FTS, dossiers and photos and preserved unrelated data.")
