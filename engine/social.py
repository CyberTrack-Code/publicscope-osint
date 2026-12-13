"""Local validation for an operator's signed-out public profile observation."""

import hashlib
import json
import re
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator
from typing import Literal

HANDLE = r"[A-Za-z0-9_.-]{1,64}"
PROFILES = {
    "www.instagram.com": ("Instagram", rf"/({HANDLE})"),
    "www.tiktok.com": ("TikTok", rf"/@({HANDLE})"),
    "x.com": ("X", rf"/({HANDLE})"),
    "www.facebook.com": ("Facebook", rf"/({HANDLE})"),
    "www.linkedin.com": ("LinkedIn", rf"/in/({HANDLE})"),
    "www.youtube.com": ("YouTube", rf"/(?:@({HANDLE})|channel/(UC[A-Za-z0-9_-]{{22}}))"),
    "www.reddit.com": ("Reddit", rf"/user/({HANDLE})"),
}
RESERVED = frozenset("login accounts explore p reel reels watch groups search i home settings share help profile.php shorts video".split())
POLICY = "publicscope-social.1:" + hashlib.sha256(
    json.dumps([PROFILES, sorted(RESERVED)], sort_keys=True).encode()
).hexdigest()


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
    platform, pattern = route
    matched = re.fullmatch(pattern, parsed.path.removesuffix("/"), re.ASCII)
    locator = next((part for part in matched.groups() if part), "") if matched else ""
    if not locator or locator.casefold() in RESERVED or locator in {".", ".."} or re.fullmatch(r"\d{3}-\d{2}-\d{4}", locator):
        raise ValueError("Enter a profile URL. Posts, search pages, and sign-in pages are ineligible.")
    return f"https://{parsed.netloc.lower()}{parsed.path.removesuffix('/')}", platform, locator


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
