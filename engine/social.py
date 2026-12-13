"""Local validation for an operator's signed-out public profile observation."""

import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator
from typing import Literal

MANIFEST = Path(__file__).with_name("social_routes.json").read_bytes()
SOCIAL = json.loads(MANIFEST)
PROFILES = {host: (name, prefix + "(" + pattern + ")", extra[0] if extra else "fold",
                   extra[1] if len(extra) > 1 else "")
            for name, host, prefix, pattern, *extra in SOCIAL["profiles"]}
RESERVED = frozenset(SOCIAL["reserved"])
POLICY = SOCIAL["version"] + ":" + hashlib.sha256(MANIFEST).hexdigest()


def public_profile(value: str) -> tuple[str, str, str]:
    if not value.isascii() or any(ord(char) <= 32 or ord(char) == 127 for char in value) or "\\" in value:
        raise ValueError("Use an approved HTTPS public profile URL.")
    try:
        parsed = urlsplit(value)
    except ValueError:
        raise ValueError("Use an approved HTTPS public profile URL.") from None
    route = PROFILES.get(parsed.netloc.lower())
    if parsed.scheme != "https" or route is None:
        raise ValueError("Use an approved HTTPS public profile host without a port or user information.")
    platform, pattern, _, extra = route
    matched = re.fullmatch(pattern, parsed.path.removesuffix("/"), re.ASCII)
    if not matched and extra:
        matched = re.fullmatch(extra, parsed.path.removesuffix("/"), re.ASCII)
    locator = next((part for part in matched.groups() if part), "") if matched else ""
    if (not locator or locator.casefold() in RESERVED or locator in {".", ".."}
            or platform == "GitHub" and len(locator) > 39
            or re.fullmatch(r"\d{3}-\d{2}-\d{4}", locator)):
        raise ValueError("Enter a profile URL. Posts, search pages, and sign-in pages are ineligible.")
    return f"https://{parsed.netloc.lower()}{parsed.path.removesuffix('/')}", platform, locator


def profile_key(value: str) -> str:
    url, label, locator = public_profile(value)
    _, _, case, _ = PROFILES[urlsplit(url).netloc]
    exact = case == "exact" or "/channel/" in url
    return f"{label}:{locator if exact else locator.casefold()}"


def public_hub(value: str) -> str:
    if not re.fullmatch(r"https://[a-z0-9.-]+/(?:[a-zA-Z0-9_-]{1,80}/?)?", value, re.ASCII):
        raise ValueError("Use an exact approved public hub URL without redirects, parameters or fragments.")
    parsed = urlsplit(value)
    if parsed.hostname in {"linktr.ee", "beacons.ai"} and parsed.path.strip("/").casefold() not in RESERVED | {""}:
        return parsed.hostname
    if re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.carrd\.co", parsed.hostname or "") and parsed.path == "/":
        return "Carrd"
    raise ValueError("This site is outside the approved Linktree, Beacons and Carrd routes.")


class SocialRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    operation: Literal["list", "preview", "pin", "revoke"] = "pin"
    url: str | None = Field(default=None, max_length=1024)
    public_profile_observed: StrictBool = False
    observation_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")

    @model_validator(mode="after")
    def validate_operation(self):
        if self.operation in {"preview", "pin"}:
            if not self.url or self.observation_id is not None or self.public_profile_observed != (self.operation == "pin"):
                raise ValueError("Confirm that you directly observed the canonical public profile while signed out.")
        elif self.url is not None or self.public_profile_observed or (
            (self.operation == "revoke") != (self.observation_id is not None)
        ):
            raise ValueError("Supply only the fields needed for this social action.")
        return self
