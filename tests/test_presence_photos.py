from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from io import BytesIO

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image, PngImagePlugin
from pydantic import ValidationError

from engine.main import FIXTURE, create_app
from engine.models import EvidenceField, Record, Search, Source
from engine.photos import avatar_endpoint, clean_image
from engine.registries import Registries, devto, github, gravatar, orcid, wikipedia, wikidata
from engine.resolve import resolve
from engine.storage import Storage
from engine.transport import Page, RegistryClient, UpstreamError

TOKEN = "test-local-" + "x" * 32
HEADERS = {"X-PublicScope-Internal": TOKEN}
NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)


def test_name_search_handle_search_and_combined_search_are_distinct(tmp_path):
    async def run():
        registries = Registries(None, Storage(tmp_path), FIXTURE)
        by_name = Search(full_name="Robert Valefinch", city="Boca Raton", state="FL")
        by_handle = Search(handle="@publicscope-example")
        combined = by_name.model_copy(update={"handle": "example-valefinch", "handle_provider": "github"})
        na, ha, both = [await registries.lookup(q) for q in (by_name, by_handle, combined)]
        assert len(na[0]) > 4 and len(ha[0]) == 3
        assert {r.source.provider for r in ha[0]} == {"Gravatar", "Wikipedia", "Wikidata"}
        assert len(resolve(by_handle, ha[0])) == 3
        assert all(candidate.confidence == 60 for candidate, _ in resolve(by_handle, ha[0]))
        assert any(candidate.handles for candidate, _ in resolve(combined, both[0]))
        assert {r.source.provider for r in both[0]} == {"GitHub public profiles"}
    asyncio.run(run())


@pytest.mark.parametrize("handle", ["@", "../path", "user?x", "a/b", "@@other", "A B"])
def test_handle_validation_rejects_paths_and_empty_values(handle):
    with pytest.raises(ValidationError):
        Search(handle=handle)


@pytest.mark.parametrize("adapter,host,path,provided,expected", [
    (github, "api.github.com", "/users/artist", {"type":"User","login":"Artist","name":"Tara Example",
     "bio":"Cited bio","location":"Florida","blog":"https://example.invalid/","avatar_url":"https://avatars.githubusercontent.com/u/9"},
     "https://github.com/Artist"),
    (gravatar, "api.gravatar.com", "/v3/profiles/artist", {"profile_url":"https://gravatar.com/artist",
     "display_name":"Tara Example","description":"Cited bio","location":"Florida",
     "avatar_url":"https://gravatar.com/avatar/"+"a"*64,"verified_accounts":[{"url":"https://github.com/Artist"}]},
     "https://gravatar.com/artist"),
    (devto, "dev.to", "/api/users/by_username", {"username":"artist","name":"Tara Example",
     "summary":"Cited bio","location":"Florida","website_url":"https://example.invalid/"},
     "https://dev.to/artist"),
    (wikipedia, "en.wikipedia.org", "/w/api.php", {"query":{"users":[{"name":"Artist","userid":8}]}},
     "https://en.wikipedia.org/wiki/User:Artist"),
    (wikidata, "www.wikidata.org", "/w/api.php", {"query":{"users":[{"name":"Artist","userid":8}]}},
     "https://www.wikidata.org/wiki/User:Artist"),
])
def test_anonymous_exact_profile_requests(monkeypatch, adapter, host, path, provided, expected):
    async def no_delay(seconds):
        pass
    monkeypatch.setattr("engine.transport.asyncio.sleep", no_delay)

    def dispatch(request):
        assert request.url.host == host
        assert "authorization" not in request.headers and "cookie" not in request.headers
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        assert request.url.path == path
        if host == "dev.to":
            assert request.url.params["url"] == "artist"
        if host in {"en.wikipedia.org", "www.wikidata.org"}:
            assert request.url.params["ususers"] == "artist"
        return httpx.Response(200, json=provided)

    async def run():
        client = RegistryClient(transport=httpx.MockTransport(dispatch))
        try:
            return await adapter(client, Search(handle="artist", mode="live"))
        finally:
            await client.close()

    record, = asyncio.run(run())
    assert record.handle.casefold() == "artist"
    assert record.source.url == expected and record.source.retrieved_at.utcoffset().total_seconds() == 0
    assert record.source.kind == "open index"
    assert any(field.relation == "public-handle" for field in record.fields)
    if host == "api.gravatar.com":
        assert any(field.value == "https://github.com/Artist" and field.relation == "published-profile" for field in record.fields)


def test_anonymous_orcid_identifier_and_social_hosts_allowlist():
    class Client:
        async def get(self, url, **options):
            assert url == "https://pub.orcid.org/v3.0/0000-0000-0000-0001/person"
            assert "Authorization" not in options["headers"]
            return Page(url, NOW, b'{"name":{"given-names":{"value":"Tara"},"family-name":{"value":"Example"}}}', 200, "application/json")

    record, = asyncio.run(orcid(Client(), Search(handle="0000-0000-0000-0001", mode="live")))
    assert record.name == "Tara Example" and record.source.url == "https://orcid.org/0000-0000-0000-0001"

    async def deny():
        client = RegistryClient(transport=httpx.MockTransport(lambda request: pytest.fail("Makes a network request")))
        try:
            for host in ["www.instagram.com", "www.tiktok.com", "x.com", "www.linkedin.com",
                         "www.facebook.com", "www.youtube.com", "www.reddit.com"]:
                with pytest.raises(UpstreamError, match="allowlist"):
                    await client.get(f"https://{host}/some-profile")
        finally:
            await client.close()
    asyncio.run(deny())


def test_shared_professional_site_retains_two_sources_and_no_household_inference():
    rows = []
    for index, name in enumerate(("Robert Miles Valefinch", "Bob James Valefinch")):
        rows.append(Record(
            key=f"license:{index}", name=name, address="100 Example Clinic Way", city="Orlando",
            state="FL", zip_code="32801", address_kind="business",
            source=Source(provider="CMS NPI Registry", url=f"https://publicscope.example/npi/{index}",
                          retrieved_at=NOW, kind="synthetic fixture"),
        ))
    result = resolve(Search(full_name="Robert Valefinch"), rows)
    assert len(result) == 2
    for candidate, _ in result:
        shared, = [edge for edge in candidate.graph if edge.strength == "Multiple citations"]
        assert len({fact.source.url for fact in shared.evidence}) == 2
        assert all(fact.source.retrieved_at == NOW for fact in shared.evidence)
        assert all(edge.category == "Business and professional affiliations" for edge in candidate.graph)


def fixture_photo(format="PNG") -> bytes:
    stream = BytesIO()
    exif = Image.Exif()
    exif[270] = "PRIVATE TEXT IN EXIF"
    exif[274] = 6
    options = {"exif": exif}
    if format == "PNG":
        png = PngImagePlugin.PngInfo()
        png.add_text("Comment", "PRIVATE TEXT IN ANCILLARY CHUNK")
        options["pnginfo"] = png
    with Image.new("RGB", (12, 8), "#1166bb") as image:
        image.save(stream, format, **options)
    return stream.getvalue()


@pytest.mark.parametrize("kind", ["JPEG", "PNG", "WEBP"])
def test_clean_photo_removes_exif_and_applies_orientation(kind):
    output, metadata = clean_image(fixture_photo(kind))
    assert metadata["input_had_exif"] and metadata["original_format"] == kind
    assert b"PRIVATE TEXT" not in output
    with Image.open(BytesIO(output)) as image:
        assert image.size == (8, 12) and image.format == "PNG"
        assert not image.info and not image.getexif()


def test_photo_upload_preview_and_export_use_candidate_id_only(tmp_path):
    with TestClient(create_app(tmp_path, TOKEN), base_url="http://127.0.0.1:4320", headers=HEADERS) as api:
        response = api.post("/search", json={"full_name": "Robert Valefinch", "city": "Boca Raton",
                                             "handle": "example-valefinch", "handle_provider": "github"})
        candidate = next(item for item in response.json()["candidates"] if item["handles"])
        header = {**HEADERS, "X-PublicScope-Entity": candidate["id"], "Content-Type": "image/png"}
        assert api.post("/photo", content=fixture_photo("JPEG"), headers=header).status_code == 422
        assert api.post("/photo", content=b"Oversize"*(1024*1024+1), headers=header).status_code == 413
        reply = api.post("/photo", content=fixture_photo(), headers=header)
        assert reply.status_code == 200 and reply.json()["input_had_exif"]
        spec = {"entity_id": candidate["id"]}
        preview = api.post("/photo-preview", json=spec)
        assert preview.status_code == 200 and preview.headers["x-publicscope-photo-exif"] == "removed"
        assert len(list((tmp_path / "photos").iterdir())) == 1
        for kind in ["json", "md"]:
            dossier = api.post("/dossier", json={**spec, "format": kind})
            assert dossier.status_code == 200
            assert b"PRIVATE TEXT" not in dossier.content
            if kind == "json":
                assert dossier.json()["reference_photo"]["input_had_exif"]
                assert dossier.json()["candidate"]["graph"]
                assert dossier.json()["candidate"]["handles"]
            else:
                assert "## Connect the Dots" in dossier.text and "## Reference photo metadata" in dossier.text
        assert api.post("/photo", content=fixture_photo(), headers=header).status_code == 200
        assert len(list((tmp_path / "photos").iterdir())) == 1


def test_only_record_cited_github_avatar_can_be_fetched(tmp_path):
    uri = "https://avatars.githubusercontent.com/u/123?v=4"
    assert avatar_endpoint("GitHub public profiles", "https://avatars.githubusercontent.com.bad/u/123") is None
    assert avatar_endpoint("GitHub public profiles", "https://avatars.githubusercontent.com/elsewhere") is None
    assert avatar_endpoint("DEV Community", uri) is None

    class MockAvatar:
        async def get(self, url):
            assert url == "https://avatars.githubusercontent.com/u/123?s=512"
            return Page(url, NOW, fixture_photo(), 200, "image/png")

    app = create_app(tmp_path, TOKEN)
    with TestClient(app, base_url="http://127.0.0.1:4320", headers=HEADERS) as api:
        row = Record(key="github:artist", name="Tara Example", handle="artist",
                     fields=(EvidenceField(section="indexes", label="Public avatar URL", value=uri, relation="public-avatar"),),
                     source=Source(provider="GitHub public profiles", url="https://github.com/artist",
                                   retrieved_at=NOW, kind="open index"))
        query = Search(handle="artist", mode="live")
        snapshot = app.state.store.save_search(query, [row], resolve(query, [row]), [])
        app.state.client = MockAvatar()
        response = api.post("/avatar", json={"entity_id": snapshot.candidates[0].id, "provider": "GitHub public profiles"})
        assert response.status_code == 200
        with Image.open(BytesIO(response.content)) as sanitized:
            assert not sanitized.getexif() and not sanitized.info
