from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from engine import browser_portals, main
from engine.discovery import Discovery, Job
from engine.registries import DiscoveryBatch


def test_batch_launch_uses_the_stored_live_portals_and_rejects_client_urls(tmp_path, monkeypatch):
    launched = []

    def launcher(directory, urls):
        assert directory == tmp_path and len(urls) == len(set(urls))
        launched.append(urls)
        return {"opened": len(urls)}

    async def denied():
        return DiscoveryBatch(status="blocked", detail="Publisher declined the automated path.")

    monkeypatch.setattr(Discovery, "_smart_jobs", lambda *_: [Job("court", denied), Job("sec", denied),
                                                              Job("npi", denied), Job("fec", denied)])
    monkeypatch.setattr(main, "open_official_portals", launcher)
    token = "b" * 64
    headers = {"X-PublicScope-Internal": token}
    with TestClient(main.create_app(tmp_path, token, worker_host="testserver")) as client:
        plan = client.post("/smart-plan", headers=headers, json={
            "full_name": "Avery Example", "city": "Boca Raton", "state": "FL", "mode": "live",
            "confirm_public_research": True, "fec_evaluation": True,
        }).json()
        key = {"run_id": plan["id"]}
        assert client.post("/official-portals", headers=headers, json=key).json()["opened"] == 0
        assert client.post("/discovery-run", headers=headers, json={**key, "owner_token": plan["owner_token"]}).is_success
        assert client.post("/official-portals", headers=headers, json={**key, "url": "https://example.com"}).status_code == 422
        assert client.post("/official-portals", json=key).status_code == 403
        assert client.post("/official-portals", headers=headers, json=key).json()["opened"] >= 7
        urls, = launched
        by_host = {urlsplit(url).hostname: urlsplit(url) for url in urls}
        assert parse_qs(by_host["search.sunbiz.org"].query)["SearchTerm"] == ["Example, Avery"]
        assert parse_qs(by_host["www.floridabar.org"].query) == {"fName": ["Avery"], "lName": ["Example"], "cName": ["Boca Raton"]}
        assert parse_qs(by_host["npiregistry.cms.hhs.gov"].query)["first_name"] == ["Avery"]
        fec = parse_qs(by_host["www.fec.gov"].query)
        assert fec["contributor_name"] == ["Avery Example"] and fec["contributor_city"] == ["Boca Raton"]
        assert "mqa-internet.doh.state.fl.us" in by_host
        assert by_host["licensing.fdacs.gov"].path == "/access/individual.aspx"
        assert by_host["pbcpao.gov"].path == "/AdvSearch/AdvanceSearch"


def test_native_chrome_launch_uses_one_visible_private_window_without_worker_secrets(tmp_path, monkeypatch):
    chrome = tmp_path / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.touch()
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    monkeypatch.setenv("TAVILY_API_KEY", "fixture-key")
    selected = ("https://www.floridabar.org/directories/find-mbr/?fName=Avery&lName=Example", "https://www.fdacs.gov/")
    args = []

    class Browser:
        def wait(self):
            return 0

    def spawn(command, **options):
        args.extend(command)
        assert "TAVILY_API_KEY" not in options["env"] and "PUBLICSCOPE_WORKER_TOKEN" not in options["env"]
        assert not options.get("shell", False)
        return Browser()

    monkeypatch.setattr(browser_portals.subprocess, "Popen", spawn)
    assert browser_portals.open_official_portals(tmp_path, selected) == {"opened": 2}
    assert args[0] == str(chrome)
    assert args[-2:] == list(selected)
    assert "--incognito" in args and "--new-window" in args
