"""A separate, operator-attested public record lane. It never fetches the URL."""

import hashlib
import hmac
import json
import re
from datetime import date
from typing import Literal
from urllib.parse import parse_qsl, urlsplit

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from .record_policy import allowed_value
from .social import PROFILES, profile_key, public_hub, public_profile

POLICY = "publicscope-capture.1"
CLERK, CORP, PARCEL, DEED = "Public civil docket", "Florida Sunbiz", "Property appraiser", "Public deed reference"
VIDEO_FIELDS = {"Public video title", "Public video description", "Published hashtag", "Published topic"}
TOPIC_ROUTES = {
    "www.youtube.com": ("YouTube", r"/shorts/([A-Za-z0-9_-]{11})/?", r"/hashtag/([A-Za-z0-9_]{1,60})/?"),
    "www.tiktok.com": ("TikTok", r"/@[A-Za-z0-9_.]{1,24}/video/([0-9]{8,25})/?", r"/tag/([A-Za-z0-9_]{1,60})/?"),
    "www.instagram.com": ("Instagram", r"/reel/([A-Za-z0-9_-]{5,24})/?", r"/explore/tags/([A-Za-z0-9_]{1,60})/?"),
}
ROUTES = {
    "appsgp.mypalmbeachclerk.com": (CLERK, r"/ecaseview(?:/search(?:/case(?:details)?)?)?", {"caseid", "casenumber"}),
    "www.mypalmbeachclerk.com": (CLERK, r"/records/court-records", set()),
    "www2.miamidadeclerk.gov": (CLERK, r"/ocs(?:/search(?:\.aspx)?)?", set()),
    "www.browardclerk.org": (CLERK, r"/web2/casesearcheca", set()),
    "www.courtlistener.com": (CLERK, r"/docket/[1-9][0-9]{0,11}(?:/[a-z0-9]+(?:-[a-z0-9]+)*)?", set()),
    "officialrecords.mypalmbeachclerk.com": (DEED, r"/(?:search|details|document)(?:/[A-Za-z0-9-]+)?", {"id", "instrumentnumber"}),
    "onlineservices.miamidadeclerk.gov": (DEED, r"/officialrecords/(?:standardsearch\.aspx|details\.aspx)", {"instrumentnumber"}),
    "search.sunbiz.org": (CORP, r"/inquiry/corporationsearch/(?:byname|bydocumentnumber|detail)", {"aggregateid"}),
    "pbcpao.gov": (PARCEL, r"/(?:propertysearch|propertydetails)", {"pcn", "parcelid"}),
    "www.miamidade.gov": (PARCEL, r"/pa(?:/property_search\.asp)?", set()),
    "bcpa.net": (PARCEL, r"/(?:recinfo\.asp|propertysearch)", {"url_folio", "folio"}),
    "web.bcpa.net": (PARCEL, r"/bcpaapex(?:/recinfo\.asp)?", {"folio"}),
}
LOCATOR = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", re.ASCII)
CASE_LOCATOR = re.compile(r"(?:[0-9]{4}[- ]?(?:CA|CC|SC)[- ]?[0-9]{4,10}(?:-[A-Z0-9]+)*|"
                          r"[0-9]{4}-[0-9]{4,10}-(?:CA|CC|SC)(?:-[A-Z0-9]+)*)", re.I)
FIELDS = {CLERK: {"Case status", "Court division"},
          CORP: {"Entity name", "Filing status", "Registered agent", "Officer as listed"},
          PARCEL: {"Parcel classification", "Municipality", "Assessment year"},
          DEED: {"Grantor as listed", "Grantee as listed", "Trustee as listed"}}
PERSONAL_CONTACT = re.compile(r"\b(?:P\.?\s*O\.?\s+BOX|POST OFFICE BOX|BIRTH DATE|DATE OF BIRTH)\b|"
                              r"(?<!\d)(?:\+?1[ .-]?)?(?:\(?\d{3}\)?[ .-]?)?\d{3}[ .-]\d{4}(?!\d)", re.I)


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    url: str = Field(min_length=10, max_length=500)
    record_id: str = Field(default="", max_length=80)
    field: str = Field(default="", max_length=40)
    value: str = Field(default="", max_length=400)
    publisher_date: str = Field(default="", pattern=r"^(?:\d{4}(?:-\d{2}(?:-\d{2})?)?)?$")
    deed_parcel: str = Field(default="", max_length=65)
    signed_date: str = Field(default="", pattern=r"^(?:\d{4}-\d{2}-\d{2})?$")
    observed_public: StrictBool
    hub_url: str = Field(default="", max_length=500)


class CaptureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: Literal["list", "preview", "pin", "revoke"]
    entity_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    owner_token: str = Field(pattern=r"^[a-f0-9]{64}$")
    draft: Draft | None = None
    preview_token: str | None = Field(default=None, pattern=r"^\d{10}\.[a-f0-9]{64}$")
    observation_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")

    @model_validator(mode="after")
    def check_action(self):
        if ((self.draft is not None) != (self.operation in {"preview", "pin"})
                or (self.preview_token is not None) != (self.operation == "pin")
                or (self.observation_id is not None) != (self.operation == "revoke")):
            raise ValueError("Supply only fields for the selected capture action.")
        return self


def public_topic(url, draft):
    route = TOPIC_ROUTES.get(url.netloc)
    if not route or draft.hub_url or draft.deed_parcel or draft.signed_date:
        raise ValueError("Use an approved public video or hashtag page for this field.")
    publisher, video, tag = route
    clip = re.fullmatch(video, url.path) if not url.query else None
    topic = re.fullmatch(tag, url.path) if not url.query else None
    watch = (re.fullmatch(r"v=([A-Za-z0-9_-]{11})", url.query)
             if publisher == "YouTube" and url.path == "/watch" else None)
    locator = clip or topic or watch
    value = draft.value.strip()
    if (not locator or locator[1] != draft.record_id or not value or not value.isprintable()
            or not allowed_value(value) or PERSONAL_CONTACT.search(value) or any(char in value for char in "<>@")
            or (topic and (draft.field != "Published hashtag" or value != "#" + topic[1]))
            or (draft.field == "Published hashtag" and not re.fullmatch(r"#[\w]{1,60}", value))):
        raise ValueError("Enter the exact public video or hashtag ID and its published field. Comments are excluded.")
    if draft.publisher_date:
        suffix = {4: "-01-01", 7: "-01", 10: ""}[len(draft.publisher_date)]
        date.fromisoformat(draft.publisher_date + suffix)
    return {"url": draft.url, "publisher": publisher, "record_id": locator[1], "field": draft.field,
            "value": value, "publisher_date": draft.publisher_date}


def approve(draft: Draft):
    if not draft.observed_public:
        raise ValueError("Confirm the record is public, unrestricted and visible while signed out.")
    value = draft.url
    if (not value.isascii() or any(ord(char) < 33 or ord(char) == 127 for char in value)
            or any(char in value for char in "\\#%")):
        raise ValueError("Paste the exact public HTTPS URL without alternate encodings or fragments.")
    url = urlsplit(value)
    if url.scheme != "https" or set(url.path.split("/")) & {"..", "."}:
        raise ValueError("Use an approved public HTTPS locator.")
    has_deed_fields = bool(draft.deed_parcel or draft.signed_date)
    if draft.field in VIDEO_FIELDS:
        return public_topic(url, draft)
    if url.netloc in PROFILES:
        if "?" in value or has_deed_fields or any((draft.record_id, draft.field, draft.value, draft.publisher_date)):
            raise ValueError("Social capture accepts only a public profile URL without parameters.")
        _, platform, locator = public_profile(value)
        if not allowed_value(locator):
            raise ValueError("This profile locator cannot be retained.")
        hub = {}
        if draft.hub_url:
            public_hub(draft.hub_url)
            hub = {"hub_url": draft.hub_url, "relationship": "operator-observed outbound link"}
        return {"url": value, "publisher": platform, "record_id": locator, "field": "Public profile URL",
                "canonical_key": profile_key(value), **hub}
    if draft.hub_url:
        raise ValueError("A hub observation can only cite a directly observed social profile.")
    route = ROUTES.get(url.netloc)
    if not route or not re.fullmatch(route[1], url.path.lower().rstrip("/")):
        raise ValueError("The publisher and path are outside the public capture allowlist.")
    publisher, _, params = route
    pairs = parse_qsl(url.query, strict_parsing=True, max_num_fields=4, keep_blank_values=True)
    keys = [key.lower() for key, _ in pairs]
    if (len(keys) != len(set(keys)) or not set(keys) <= params or any(not LOCATOR.fullmatch(val) for _, val in pairs)
            or any(not allowed_value(val) for _, val in pairs) or "?" in value and not pairs):
        raise ValueError("The record URL contains an unapproved parameter.")
    if not LOCATOR.fullmatch(draft.record_id) or not allowed_value(draft.record_id):
        raise ValueError("Enter the publisher's public record identifier.")
    if url.netloc == "www.courtlistener.com":
        if draft.record_id != url.path.split("/")[2]:
            raise ValueError("Use the public docket identifier shown in the URL.")
    elif publisher == CLERK and not CASE_LOCATOR.fullmatch(draft.record_id):
        raise ValueError("Only public civil docket locators are eligible.")
    if (draft.field not in FIELDS[publisher] or not draft.value.strip() or not draft.value.isprintable()
            or any(char in draft.value for char in "<>@") or not allowed_value(draft.value)
            or PERSONAL_CONTACT.search(draft.value) or not allowed_value(url.path.replace("-", " "))):
        raise ValueError("Enter an approved public field as plain text. Protected and personal contact fields are excluded.")
    if draft.publisher_date:
        suffix = {4: "-01-01", 7: "-01", 10: ""}[len(draft.publisher_date)]
        date.fromisoformat(draft.publisher_date + suffix)
    if publisher == DEED:
        if not LOCATOR.fullmatch(draft.deed_parcel) or not allowed_value(draft.deed_parcel) or len(draft.publisher_date) != 10:
            raise ValueError("A deed needs a verified parcel and the exact recorded and signed dates.")
        if not draft.signed_date or date.fromisoformat(draft.signed_date) > date.fromisoformat(draft.publisher_date):
            raise ValueError("Recheck the deed's signed and recorded dates.")
    elif has_deed_fields:
        raise ValueError("Parcel and signed date are permitted only for an approved deed reference.")
    return {"url": value, "publisher": publisher, "record_id": draft.record_id, "field": draft.field,
            "value": draft.value, "publisher_date": draft.publisher_date,
            **({"deed_parcel": draft.deed_parcel, "signed_date": draft.signed_date} if publisher == DEED else {})}


def preview_token(secret, request, approved, deadline):
    payload = json.dumps([POLICY, request.entity_id, request.owner_token, approved, deadline], sort_keys=True).encode()
    return f"{deadline}.{hmac.new(secret, payload, hashlib.sha256).hexdigest()}"
