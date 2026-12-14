"""One bounded visible Chrome session for the consented public-browser lane."""

import asyncio
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4

from .models import ChromeEvidence, Source
from .record_policy import allowed_value
from .transport import UpstreamError

NEEDS_HUMAN = "Chrome needs your help: Login screen or CAPTCHA detected — take control in the Chrome window, then click Resume"
SEARCH_INPUT = 'input[type="search"], input[name="q"], input[name="s"], input[aria-label*="Search" i]'
CHALLENGE = ('input[type="password"], iframe[src*="recaptcha" i], iframe[src*="hcaptcha" i], '
             '.g-recaptcha, .h-captcha, .cf-turnstile, [id*="captcha" i], #challenge-form')
WALL_TEXT = re.compile(r"verify (?:that )?you are human|access denied|confirm (?:that )?you.re not a robot", re.I)
ARTICLE = re.compile(r"/[a-z0-9-]+/20\d{2}-\d{2}-\d{2}/[a-z0-9-]{1,160}/?")
WUSF = "https://www.wusf.org"


def target_for(query, place):
    subject = query.person or query.given or query.surname or query.keyword or query.handle
    terms = " ".join(filter(None, (subject, place.name, place.zip_code)))
    if not subject or query.handle_provider or not allowed_value(terms):
        return None
    terms = re.sub(r"\b(?:site|inurl|intitle|filetype):\S*|[\"“”]", "", terms, flags=re.I).strip()
    return terms, WUSF + "/search?" + urlencode({"q": terms})


def public_article(url):
    parsed = urlsplit(url)
    return parsed.scheme == "https" and parsed.netloc == "www.wusf.org" and not parsed.query and not parsed.fragment and ARTICLE.fullmatch(parsed.path)


async def wall(page, status):
    parsed = urlsplit(page.url)
    if (status in {401, 403, 407, 429} or parsed.scheme != "https" or parsed.netloc != "www.wusf.org"
            or re.search(r"(?:^|/)(?:login|sign-?in|auth|challenge|captcha)(?:/|$)", parsed.path, re.I)):
        return True
    markers = page.locator(CHALLENGE)
    for index in range(min(await markers.count(), 12)):
        if await markers.nth(index).is_visible():
            return True
    return await page.get_by_text(WALL_TEXT).first.is_visible()


async def use_search_input(page, terms):
    if any(key in parse_qs(urlsplit(page.url).query) for key in ("q", "s")):
        return False
    inputs = page.locator(SEARCH_INPUT)
    for index in range(min(await inputs.count(), 8)):
        search = inputs.nth(index)
        if await search.is_visible() and await search.is_editable():
            await search.fill(terms, timeout=2500)
            await search.press("Enter", timeout=2500)
            return True
    return False


async def launch_context(chromium, folder, *, ci):
    preferences = folder / "Default" / "Preferences"
    preferences.parent.mkdir(parents=True)
    preferences.write_text(json.dumps({"credentials_enable_service": False, "profile": {
        "password_manager_enabled": False, "default_content_setting_values": {"cookies": 2}}}), encoding="utf-8")
    # Chrome is a separate process and receives none of the workstation's credentials.
    names = {"SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP", "PATH", "LOCALAPPDATA", "PROGRAMFILES",
             "PROGRAMFILES(X86)", "USERPROFILE", "DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR"}
    settings = {"accept_downloads": False, "service_workers": "block", "timeout": 7000,
                "env": {key: value for key, value in os.environ.items() if key.upper() in names}}
    try:
        return await chromium.launch_persistent_context(str(folder), channel="chrome", headless=False, **settings)
    except Exception as error:
        if not re.search(r"not found|doesn't exist|not installed|distribution|failed to launch|without having a XServer",
                         str(error), re.I):
            raise
        return await chromium.launch_persistent_context(str(folder), headless=ci, **settings)


class ChromeSession:
    def __init__(self, client, run_id, query, place, emit):
        self.client, self.run_id, self.target = client, run_id, target_for(query, place)
        self.emit = emit
        self.state = {"status": "navigating", "publisher": "WUSF", "detail": "Preparing the public browser search."}
        self.resume = asyncio.Event()
        self.pending = False
        self.receipt = None
        self.pins = []
        self.task = asyncio.create_task(self.run())

    def publish(self, status, detail):
        self.state = {"status": status, "publisher": "WUSF", "detail": detail}
        if self.receipt:
            self.state["receipt"] = self.receipt
        self.emit("chrome_needs_human" if status == "needs_human" else "chrome_status", self.state)

    def request_resume(self):
        if self.task.done() or self.pending or self.state["status"] not in {"needs_human", "ready", "pinned"}:
            return False
        self.pending = True
        self.resume.set()
        return True

    async def pin(self, receipt_id):
        if (self.task.done() or self.pending or not self.receipt or receipt_id != self.receipt.id
                or self.page.url != self.receipt.source.url or await wall(self.page, self.status)):
            return None
        existing = next((item for item in self.pins if item.source.url == self.receipt.source.url), None)
        if existing:
            return existing
        if len(self.pins) >= 5:
            return None
        self.pins.append(self.receipt)
        self.publish("pinned", "The reviewed public page is pinned to this search.")
        return self.receipt

    async def run(self):
        if self.target is None:
            self.publish("unavailable", "Enter a public subject for the browser search.")
            return
        terms, url = self.target
        try:
            async with asyncio.timeout(120):
                await self.client.permit_chrome(url)
                from pathlib import Path
                from playwright.async_api import async_playwright

                # A fresh temporary profile prevents a later run from reusing a login or challenge cookie.
                with tempfile.TemporaryDirectory(prefix="publicscope-chrome-") as profile:
                    async with async_playwright() as playwright:
                        context = await launch_context(playwright.chromium, Path(profile), ci=os.getenv("CI") == "true")
                        try:
                            await self.browse(context, terms, url)
                        finally:
                            await context.close()
        except UpstreamError:
            self.publish("unavailable", "WUSF did not provide a usable automated-access permit. Open its native search manually.")
        except TimeoutError:
            self.publish("unavailable", "The browser session expired.")
        except Exception:
            self.publish("unavailable", "Chrome could not complete this browser session. Native links are available below.")

    async def browse(self, context, terms, url):
        self.page = context.pages[0] if context.pages else await context.new_page()
        self.status = None
        self.document = ""
        self.denied_navigation = False
        navigations = 0

        async def limit_route(route):
            nonlocal navigations
            request = route.request
            parsed = urlsplit(request.url)
            if (parsed.scheme != "https" or parsed.netloc != "www.wusf.org" or request.method != "GET"
                    or request.resource_type not in {"document", "stylesheet", "script", "image"}):
                if request.is_navigation_request() and request.frame == self.page.main_frame:
                    self.denied_navigation = True
                await route.abort()
                return
            if request.is_navigation_request():
                if navigations >= 12 or parsed.path != "/search" and not public_article(WUSF + parsed.path):
                    self.denied_navigation = True
                    await route.abort()
                    return
                navigations += 1
                try:
                    await self.client.permit_chrome(request.url)
                except UpstreamError:
                    self.denied_navigation = True
                    await route.abort()
                    return
            headers = await request.all_headers()
            for key in ("cookie", "authorization", "proxy-authorization", "referer"):
                headers.pop(key, None)
            await route.continue_(headers=headers)

        def status(response):
            if response.request.resource_type == "document" and response.frame == self.page.main_frame:
                self.status, self.document = response.status, response.url
                self.denied_navigation = False

        await context.route("**/*", limit_route)
        self.page.on("response", status)
        self.publish("navigating", "Opening the WUSF native search in Chrome.")
        try:
            await self.page.goto(url, wait_until="domcontentloaded", timeout=8000)
        except Exception:
            if not self.denied_navigation:
                raise
        if not self.denied_navigation and not await wall(self.page, self.status):
            self.publish("searching", "Checking the publisher’s native public search.")
            await use_search_input(self.page, terms)
            if (terms and not self.denied_navigation and not await wall(self.page, self.status)
                    and urlsplit(self.page.url).path == "/search"):
                people = self.page.get_by_role("checkbox", name="Person", exact=True).first
                if await people.is_visible() and await people.is_enabled() and not await people.is_checked():
                    await people.check(timeout=1500)
        while True:
            self.receipt = None
            if self.denied_navigation or await wall(self.page, self.status):
                self.publish("needs_human", NEEDS_HUMAN)
                await self.page.bring_to_front()
            elif public_article(self.page.url) and self.page.url == self.document and self.status == 200:
                await self.client.permit_chrome(self.page.url)
                title = " ".join((await self.page.locator("h1").first.text_content(timeout=2000) or "").split())[:220]
                if title and allowed_value(title) and not await wall(self.page, self.status):
                    path = urlsplit(self.page.url).path
                    self.receipt = ChromeEvidence(id=uuid4().hex, title=title,
                        source=Source(provider="WUSF", kind="open index", url=self.page.url,
                                      record_id=path, retrieved_at=datetime.now(timezone.utc)))
                self.publish("ready", "Review this public headline and pin it to the search.")
            else:
                self.publish("ready", "Open a public WUSF article in Chrome, then click Resume to review its headline.")
            self.pending = False
            while not self.resume.is_set():
                try:
                    await asyncio.wait_for(self.resume.wait(), timeout=0.6)
                except TimeoutError:
                    if self.state["status"] != "needs_human" and (self.denied_navigation or await wall(self.page, self.status)):
                        self.receipt = None
                        self.publish("needs_human", NEEDS_HUMAN)
                        await self.page.bring_to_front()
            self.resume.clear()
