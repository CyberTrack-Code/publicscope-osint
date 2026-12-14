import asyncio
from pathlib import Path

import pytest

from engine.ai_strategist import deterministic_plan
from engine.chrome_copilot import ChromeSession, NEEDS_HUMAN, launch_context, target_for, use_search_input, wall
from engine.discovery import Discovery, Job
from engine.models import ResearchRequest, SmartSearch
from engine.registries import batch, map_point
from engine.storage import Storage


class Locator:
    first = property(lambda self: self)

    def __init__(self, visible=False, title=""):
        self.visible, self.title, self.actions = visible, title, []

    async def is_visible(self):
        return self.visible

    async def is_editable(self):
        return self.visible

    async def is_enabled(self):
        return self.visible

    async def count(self):
        return 1

    def nth(self, _):
        return self

    async def fill(self, terms, **_):
        self.actions.append(terms)

    async def press(self, key, **_):
        self.actions.append(key)

    async def text_content(self, **_):
        return self.title


class Page:
    def __init__(self, url="https://www.wusf.org/search", blocked=False):
        self.url, self.blocked = url, blocked
        self.search = Locator(visible=True)
        self.main_frame = self
        self.callbacks = {}

    def locator(self, selector):
        return self.search if 'input[type="search"]' in selector else Locator(self.blocked, "Public test headline")

    def get_by_text(self, _):
        return Locator(False)

    def get_by_role(self, *_, **__):
        return Locator(False)

    def on(self, event, callback):
        self.callbacks[event] = callback

    async def goto(self, url, **_):
        self.url = url

    async def bring_to_front(self):
        return None


class MockContext:
    def __init__(self, page):
        self.pages = [page]

    async def route(self, _pattern, _callback):
        return None


class MockClient:
    async def permit_chrome(self, url):
        assert url.startswith("https://www.wusf.org/") and "site%3A" not in url


def test_native_box_and_wall_checks():
    async def verify():
        page = Page()
        assert await use_search_input(page, "Alex Example Boynton Beach 33435")
        assert page.search.actions == ["Alex Example Boynton Beach 33435", "Enter"]
        page.url += "?q=already+supplied"
        assert not await use_search_input(page, "unused")
        assert await wall(page, 403)
        page.blocked = True
        assert await wall(page, 200)
        page.url = "https://www.wusf.org/sign-in"
        page.blocked = False
        assert await wall(page, 200)
    asyncio.run(verify())


def test_visible_chrome_uses_disposable_profile_and_scrubs_worker_secrets(tmp_path, monkeypatch):
    calls = []

    class Chromium:
        async def launch_persistent_context(self, folder, **settings):
            calls.append(settings)
            assert folder == str(tmp_path)
            assert "OPENAI_API_KEY" not in settings["env"] and "PUBLICSCOPE_WORKER_TOKEN" not in settings["env"]
            if "channel" in settings:
                raise RuntimeError("Chrome distribution is not installed")
            return "fallback"

    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-fixture-only")
    monkeypatch.setenv("PUBLICSCOPE_WORKER_TOKEN", "synthetic-fixture-only")
    assert asyncio.run(launch_context(Chromium(), tmp_path, ci=True)) == "fallback"
    assert calls[0]["channel"] == "chrome" and calls[0]["headless"] is False
    assert calls[1]["headless"] is True


@pytest.mark.parametrize("preview_chrome", [False, True])
def test_live_search_skips_the_browser_without_start_opt_in(tmp_path, monkeypatch, preview_chrome):
    def unexpected_browser(*_):
        pytest.fail("A standard search attempted to open Chrome.")

    async def evidence():
        return batch(())

    store = Storage(tmp_path)
    discovery = Discovery(MockClient(), store, Path(__file__).parent / "fixtures/discovery.json", chrome_factory=unexpected_browser)
    monkeypatch.setattr(discovery, "_research_jobs", lambda _: [Job("npi", evidence)])
    assert not SmartSearch(full_name="Alex Example", city="Boynton Beach", mode="live").chrome_copilot
    spec = {"chrome_copilot": True} if preview_chrome else {}
    query, place, plan = deterministic_plan(ResearchRequest(query="Alex Example In Boynton Beach", mode="live", **spec))
    assert target_for(query, place) and query.chrome_copilot == preview_chrome

    async def verify():
        prepared = discovery.prepare(query, place=place, research=plan)
        assert prepared["chrome_copilot"] == preview_chrome
        assert any("WUSF" in row["provider"] for row in prepared["recipients"]) == preview_chrome
        events = []
        result = await discovery.run(prepared["id"], emit=lambda event, _: events.append(event))
        assert any(item.provider == "CMS NPI Registry" for item in result.coverage)
        assert discovery.chrome is None and not result.chrome_evidence
        assert not any(event.startswith("chrome_") for event in events)

    asyncio.run(verify())


def test_live_run_completes_while_chrome_waits_then_pins_the_public_article(tmp_path, monkeypatch):
    page = Page(blocked=True)

    class PausedChrome(ChromeSession):
        async def run(self):
            await self.browse(MockContext(page), *self.target)

    store = Storage(tmp_path)
    discovery = Discovery(MockClient(), store, Path(__file__).parent / "fixtures/discovery.json", chrome_factory=PausedChrome)
    query, place, plan = deterministic_plan(ResearchRequest(query="Alex Example In Boynton Beach", mode="live", chrome_copilot=True))
    terms, url = target_for(query, place)
    assert terms == "Alex Example Boynton Beach" and url.endswith("q=Alex+Example+Boynton+Beach")
    trace = []

    async def evidence():
        await asyncio.sleep(0.01)
        return batch(())

    monkeypatch.setattr(discovery, "_research_jobs", lambda _: [Job("npi", evidence)])

    async def verify():
        prepared = discovery.prepare(query, place=place, research=plan)
        assert any(row["provider"] == "WUSF · visible Chrome" for row in prepared["recipients"])
        report = await discovery.run(prepared["id"], emit=lambda event, data: trace.append((event, data)), chrome_copilot=True)
        session = discovery.chrome
        assert any(event == "chrome_needs_human" and data["detail"] == NEEDS_HUMAN for event, data in trace)
        assert any(item.provider == "CMS NPI Registry" for item in report.coverage)
        assert not session.task.done() and not page.search.actions and not report.chrome_evidence
        assert session.request_resume()
        await asyncio.sleep(0.01)
        assert session.state["status"] == "needs_human" and session.receipt is None
        page.blocked = False
        page.url = "https://www.wusf.org/local/2025-06-14/public-test-headline"
        session.document, session.status = page.url, 200
        assert session.request_resume()
        await asyncio.sleep(0.01)
        assert session.state["status"] == "ready" and session.receipt.title == "Public test headline"
        pin = await session.pin(session.receipt.id)
        store.save_chrome_pins(report.id, [pin])
        assert store.read_discovery(report.id).chrome_evidence == [pin]
        assert session.state["status"] == "pinned" and not report.candidates
        await discovery.close_chrome()
    asyncio.run(verify())


@pytest.mark.parametrize("feature, expected", [
    ({"centroid": {"x": -80.1, "y": 26.5}}, (26.5, -80.1)),
    ({"geometry": {"rings": [[[-80.1001, 26.4999], [-80.0999, 26.5001]]]}}, (26.5, -80.1)),
    ({"geometry": {"rings": [[[0, 26.5], [-80.1, 26.5]]]}}, None),
    ({"centroid": {"x": "-80.1", "y": 26.5}}, None),
])
def test_parcel_map_uses_only_valid_publisher_coordinates(feature, expected):
    assert map_point(feature) == expected
