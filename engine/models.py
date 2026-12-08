from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

Mode = Literal["offline", "live"]
STATES = frozenset("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY AS GU MP PR VI".split())
COUNTY_NUMBERS = {
    "palm beach": 60, "broward": 16, "miami dade": 23, "orange": 58,
    "hillsborough": 39, "duval": 26,
}


def normalized(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return " ".join("".join(
        char if char.isalnum() else " " if not unicodedata.combining(char) else ""
        for char in decomposed
    ).split())


def public_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        not value.isascii() or any(char.isspace() for char in value)
        or parsed.scheme != "https" or not parsed.hostname
        or parsed.username or parsed.password or parsed.port or "\\" in value
    ):
        raise ValueError("Expected a plain HTTPS source URL")
    return value


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    full_name: Annotated[str, Field(max_length=100)] = ""
    handle: Annotated[str, Field(max_length=40)] = ""
    city: Annotated[str, Field(max_length=64)] = ""
    county: Annotated[str, Field(max_length=64)] = ""
    state: Annotated[str, Field(max_length=2)] = ""
    zip_code: Annotated[str, Field(pattern=r"^(?:[0-9]{5})?$")] = ""
    middle: Annotated[str, Field(max_length=1)] = ""
    age_min: Annotated[StrictInt, Field(ge=0, le=120)] | None = None
    age_max: Annotated[StrictInt, Field(ge=0, le=120)] | None = None
    keyword: Annotated[str, Field(max_length=100)] = ""
    mode: Mode = "offline"

    @field_validator("full_name", "city", "county", "keyword", "middle")
    @classmethod
    def safe_text(cls, value: str) -> str:
        if not all(
            unicodedata.category(char)[0] in "LMN" or char in " .,'’&/-"
            for char in value
        ):
            raise ValueError("Use letters, numbers and ordinary punctuation")
        return " ".join(value.split())

    @field_validator("state")
    @classmethod
    def state_code(cls, value: str) -> str:
        if value and value.upper() not in STATES:
            raise ValueError("Use a two-letter US state or territory code")
        return value.upper()

    @field_validator("handle")
    @classmethod
    def public_handle(cls, value: str) -> str:
        value = value.removeprefix("@")
        if value and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,38}", value):
            raise ValueError("Use an @handle with up to 39 letters, digits, dots, hyphens or underscores")
        return value

    @model_validator(mode="after")
    def ranges_and_name(self) -> Search:
        parts = self.full_name.split()
        if not self.full_name and not self.handle:
            raise ValueError("Enter a first and last name or a public handle")
        if self.full_name and (len(parts) < 2 or not all(any(c.isalpha() for c in part) for part in (parts[0], parts[-1]))):
            raise ValueError("Enter a first and last name")
        if self.middle and not self.middle.isalpha():
            raise ValueError("Middle initial must be a letter")
        if self.age_min is not None and self.age_max is not None and self.age_min > self.age_max:
            raise ValueError("Minimum age must be at most the maximum age")
        return self


class Source(BaseModel):
    provider: str
    url: str
    retrieval_url: str | None = None
    response_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    retrieved_at: datetime
    kind: Literal["official", "open index", "synthetic fixture"]

    _validate_url = field_validator("url")(public_url)

    @field_validator("retrieval_url")
    @classmethod
    def validate_retrieval_url(cls, value: str | None) -> str | None:
        return public_url(value) if value else None

    @field_validator("retrieved_at")
    @classmethod
    def require_utc(cls, value: datetime) -> datetime:
        if value.utcoffset() is None or value.utcoffset().total_seconds() != 0:
            raise ValueError("Source timestamp must be UTC")
        return value


Scalar = str | int | float | bool


class EvidenceField(BaseModel):
    section: Literal["addresses", "properties", "businesses", "licenses", "finance", "indexes", "relationships", "identity"]
    label: Annotated[str, Field(min_length=1, max_length=100)]
    value: Scalar
    relation: Literal["co-owner", "co-officer", "reported-relative", "reported-co-resident",
                      "organization", "co-filer", "practice-location", "public-handle", "published-website",
                      "published-profile", "public-avatar"] | None = None


class Record(BaseModel):
    key: str
    source: Source
    name: str
    handle: str = ""
    reported_name: str = ""
    city: str = ""
    county: str = ""
    state: str = ""
    zip_code: str = ""
    address: str = ""
    address_kind: Literal["residence", "mailing", "business", "parcel", ""] = ""
    current_address: bool = False
    birth_year: int | None = None
    age_min: int | None = None
    age_max: int | None = None
    stable_id: str = ""
    co_officers: tuple[str, ...] = ()
    fields: tuple[EvidenceField, ...] = ()
    field_sources: dict[str, Source] = Field(default_factory=dict)

    @field_validator("zip_code")
    @classmethod
    def postal_prefix(cls, value: str) -> str:
        match = re.match(r"^[0-9]{5}", value.strip())
        return match[0] if match else ""


class Coverage(BaseModel):
    provider: str
    family: str
    url: str
    status: Literal["ok", "cached", "fixture", "empty", "manual", "blocked", "unavailable", "skipped"]
    count: int = 0
    detail: str = ""

    _validate_url = field_validator("url")(public_url)


class Factor(BaseModel):
    label: str
    weight: float


class Fact(EvidenceField):
    source: Source
    weight: float
    record_key: str
    factors: list[Factor]


class GraphEdge(BaseModel):
    label: str
    target: str
    category: Literal["Property and household records", "Business and professional affiliations", "Public accounts and websites"]
    strength: Literal["Direct record", "Publisher-reported", "Multiple citations"]
    evidence: Annotated[list[Fact], Field(min_length=1)]


class Candidate(BaseModel):
    id: str
    name: str
    confidence: int
    records: int
    factors: list[Factor]
    facts: list[Fact]
    handles: list[str] = Field(default_factory=list)
    graph: list[GraphEdge] = Field(default_factory=list)


class SearchResult(BaseModel):
    id: str
    mode: Mode
    candidates: list[Candidate]
    coverage: list[Coverage]
