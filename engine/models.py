from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator, model_validator

from .postal_address import AddressWindow

Mode = Literal["offline", "live"]
ModelProvider = Literal["openai", "ollama", "openrouter"]
AnalystMode = Literal["offline", "auto", "openai", "ollama", "openrouter"]
DiscoveryStatus = Literal["corroborated", "provisional", "abstained ambiguous", "abstained no-match"]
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


def folded(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


NICKNAME_VERSION = "given-names.1"
DISCOVERY_POLICY = "publicscope-discovery.1"
DEVELOPER_PROVIDERS = {"github": "GitHub public profiles", "orcid": "ORCID", "dev": "DEV Community"}
ORCID_ID = re.compile(r"\d{4}(?:-\d{4}){2}-\d{3}[\dXx]", re.ASCII)
ALIASES = {
    "alex": ("Alexander", "Alexandra"), "bob": ("Robert",), "bobby": ("Robert",),
    "rob": ("Robert",), "bill": ("William",), "liam": ("William",), "mike": ("Michael",),
    "liz": ("Elizabeth",), "beth": ("Elizabeth",), "kate": ("Katherine",),
    "jim": ("James",), "dick": ("Richard",), "joe": ("Joseph",), "meg": ("Margaret",),
    "jen": ("Jennifer",), "pat": ("Patrick", "Patricia"), "tom": ("Thomas",),
}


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
    handle_provider: Literal["", "github", "dev", "gravatar", "orcid", "wikipedia", "wikidata"] = ""
    city: Annotated[str, Field(max_length=64)] = ""
    county: Annotated[str, Field(max_length=64)] = ""
    state: Annotated[str, Field(max_length=2)] = ""
    zip_code: Annotated[str, Field(pattern=r"^(?:[0-9]{5})?$")] = ""
    middle: Annotated[str, Field(max_length=1)] = ""
    age_min: Annotated[StrictInt, Field(ge=0, le=120)] | None = None
    age_max: Annotated[StrictInt, Field(ge=0, le=120)] | None = None
    keyword: Annotated[str, Field(max_length=100)] = ""
    mode: Mode = "offline"
    confirm_public_research: StrictBool = False

    @field_validator("full_name", "city", "county", "keyword", "middle", mode="before")
    @classmethod
    def safe_text(cls, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("Expected text")
        value = unicodedata.normalize("NFKC", value)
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
        value = unicodedata.normalize("NFKC", value).removeprefix("@")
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
        self.validate_ranges()
        self.validate_profile_selection()
        return self

    def validate_profile_selection(self):
        if self.handle_provider and not self.handle:
            raise ValueError("Enter a handle to search a specific publisher")
        if self.handle_provider == "orcid" and not ORCID_ID.fullmatch(self.handle):
            raise ValueError("Enter an exact ORCID iD to search ORCID")

    def validate_ranges(self):
        if self.middle and not self.middle.isalpha():
            raise ValueError("Middle initial must be a letter")
        if self.age_min is not None and self.age_max is not None and self.age_min > self.age_max:
            raise ValueError("Minimum age must be at most the maximum age")


class SparseSearch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    first_name: Annotated[str, Field(min_length=1, max_length=40)]
    city: Annotated[str, Field(min_length=1, max_length=64)]
    county: Annotated[str, Field(max_length=64)] = ""
    state: Annotated[str, Field(max_length=2)] = ""
    zip_code: Annotated[str, Field(pattern=r"^(?:[0-9]{5})?$")] = ""
    excluded_aliases: Annotated[tuple[str, ...], Field(max_length=2)] = ()
    mode: Mode = "offline"
    confirm_public_research: StrictBool = False

    @field_validator("city", "county")
    @classmethod
    def safe_place(cls, value: str) -> str:
        return Search.safe_text(value)

    @field_validator("state")
    @classmethod
    def valid_state(cls, value: str) -> str:
        return Search.state_code(value)

    @field_validator("first_name", mode="before")
    @classmethod
    def given_name(cls, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("Enter one first name")
        value = " ".join(unicodedata.normalize("NFKC", value).split())
        if not value or not any(char.isalpha() for char in value) or not all(
            unicodedata.category(char)[0] in "LM" or char in "-'’" for char in value
        ):
            raise ValueError("Enter one first name using letters, apostrophes or hyphens")
        return value

    def variants(self) -> tuple[str, ...]:
        disabled = {folded(alias) for alias in self.excluded_aliases}
        return (self.first_name, *(alias for alias in ALIASES.get(folded(self.first_name), ()) if folded(alias) not in disabled))

    @model_validator(mode="after")
    def allowed_aliases(self) -> SparseSearch:
        if not {folded(a) for a in self.excluded_aliases} <= {folded(a) for a in ALIASES.get(folded(self.first_name), ())}:
            raise ValueError("Select only the aliases offered for this first name")
        return self


class SmartSearch(Search):
    """Operator-entered criteria. Blank fields leave that criterion unspecified."""

    first_name: Annotated[str, Field(max_length=40)] = ""
    last_name: Annotated[str, Field(max_length=64)] = ""
    locality: Annotated[str, Field(max_length=100)] = ""
    excluded_aliases: Annotated[tuple[str, ...], Field(max_length=2)] = ()
    analyst_mode: AnalystMode = "offline"
    allow_remote_analyst: bool = False
    chrome_copilot: StrictBool = False
    fec_evaluation: StrictBool = False

    @field_validator("first_name", "last_name", "locality")
    @classmethod
    def safe_criteria(cls, value: str) -> str:
        return Search.safe_text(value)

    @model_validator(mode="after")
    def ranges_and_name(self) -> SmartSearch:
        self.validate_ranges()
        if self.analyst_mode == "openrouter" and not self.allow_remote_analyst:
            raise ValueError("Enable OpenRouter explicitly before using the remote analyst")
        if self.full_name and (self.first_name or self.last_name):
            raise ValueError("Enter a full name or its first and last fields")
        self.validate_profile_selection()
        if not (self.full_name or self.first_name or self.last_name or self.handle or self.keyword
                or self.city or self.county or self.state or self.zip_code or self.locality):
            raise ValueError("Enter a query or at least one search filter")
        if self.full_name and len(self.full_name.split()) < 2:
            raise ValueError("Enter a first and last name in the full name field")
        for part in filter(None, (self.first_name, self.last_name, self.full_name)):
            if not any(char.isalpha() for char in part) or any(char.isdigit() or char in "&/" for char in part):
                raise ValueError("Use letters and ordinary name punctuation")
        if self.first_name and " " in self.first_name:
            raise ValueError("Enter one first name or use the full name field")
        if self.keyword and not any(char.isalnum() for char in self.keyword):
            raise ValueError("Enter a company, license or street keyword")
        allowed = {folded(alias) for alias in ALIASES.get(folded(self.given), ())}
        if not {folded(alias) for alias in self.excluded_aliases} <= allowed:
            raise ValueError("Select only the aliases offered for this first name")
        return self

    @property
    def given(self) -> str:
        if self.full_name:
            left, comma, right = self.full_name.partition(",")
            parts = (right if comma and folded(right.strip(". ")) not in {"jr", "sr", "ii", "iii", "iv"} else left).split()
            return parts[0] if parts else ""
        return self.first_name

    @property
    def surname(self) -> str:
        if self.full_name:
            left, comma, right = self.full_name.partition(",")
            if comma and folded(right.strip(". ")) not in {"jr", "sr", "ii", "iii", "iv"}:
                return left
            parts = left.split()
            if len(parts) > 2 and folded(parts[-1].rstrip(".")) in {"jr", "sr", "ii", "iii", "iv"}:
                parts.pop()
            return parts[-1]
        return self.last_name

    @property
    def person(self) -> str:
        return self.full_name or (" ".join((self.first_name, self.last_name)) if self.first_name and self.last_name else "")

    def variants(self) -> tuple[str, ...]:
        disabled = {folded(alias) for alias in self.excluded_aliases}
        return tuple(filter(None, (self.given, *(alias for alias in ALIASES.get(folded(self.given), ())
                                                 if folded(alias) not in disabled))))


class ResearchRequest(SmartSearch):
    analyst_mode: AnalystMode = "offline"
    query: Annotated[str, Field(max_length=280)] = ""

    @field_validator("query", mode="before")
    @classmethod
    def ordinary_input(cls, value: str) -> str:
        if not isinstance(value, str) or any(unicodedata.category(char) in {"Cc", "Cf", "Cs"} for char in value):
            raise ValueError("Remove control characters from the query")
        return " ".join(unicodedata.normalize("NFKC", value).split())

    @model_validator(mode="after")
    def ranges_and_name(self) -> ResearchRequest:
        if not self.query:
            return super().ranges_and_name()
        self.validate_ranges()
        if self.analyst_mode == "openrouter" and not self.allow_remote_analyst:
            raise ValueError("Enable OpenRouter explicitly before using the remote analyst")
        return self


class ResearchPlan(BaseModel):
    query: str
    subject: str = ""
    intent: Literal["person", "handle", "keyword", "locality"]
    alternate_surname: str = ""
    location_hint: str = ""
    note: str = ""
    locality_choices: tuple[tuple[str, str, str], ...] = ()
    live_blocked: bool = False
    model_id: str = ""
    zip_hints: tuple[str, ...] = ()
    angles: tuple[str, ...]
    strategist: Literal["offline", "openai", "ollama", "openrouter"] = "offline"
    order: tuple[int, ...] = ()
    schema_sha256: str = ""


class Source(BaseModel):
    provider: str
    url: str
    record_id: Annotated[str, Field(max_length=300)] = ""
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
    relation: Literal["co-owner", "co-officer", "co-grantee", "reported-relative", "reported-co-resident",
                      "organization", "co-filer", "practice-location", "public-handle", "published-website",
                      "published-profile", "public-avatar"] | None = None


class Record(BaseModel):
    key: str
    source: Source
    name: str
    subject_kind: Literal["person", "parcel", "organization"] = "person"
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


@dataclass(frozen=True)
class Observation:
    record: Record
    role: str
    hop: Literal[1, 2, 3]
    lineage: str
    parent: str | None = None
    authority: tuple[str, str] | None = None
    references: tuple[str, ...] = ()
    handle_link: tuple[str, str] | None = None
    instrument: str | None = None
    egress: bool = True
    export: bool = True
    cached: bool = False
    standalone: bool = False
    pivot_ceiling: int = 100
    unit_vetoes: frozenset[tuple[str, datetime]] = field(default_factory=frozenset, repr=False)
    address_window: AddressWindow | None = field(default=None, repr=False, compare=False)
    parcel_point: tuple[float, float] | None = field(default=None, repr=False, compare=False)


class Coverage(BaseModel):
    provider: str
    family: str
    url: str
    status: Literal["ok", "cached", "fixture", "empty", "manual", "blocked", "unavailable", "skipped",
                    "rate-limited", "capped", "policy disabled", "terms unreviewed"]
    count: int = 0
    detail: str = ""

    _validate_url = field_validator("url")(public_url)


class SourceEvaluation(Coverage):
    lookup_url: str | None = None
    portal_in_batch: bool = False
    receipts: list[Coverage] = Field(default_factory=list)

    @field_validator("lookup_url")
    @classmethod
    def validate_lookup(cls, value):
        return public_url(value) if value else None


class Factor(BaseModel):
    label: str
    weight: float


class Fact(EvidenceField):
    source: Source
    weight: float
    record_key: str
    factors: list[Factor]
    provenance: Provenance | None = None


class Provenance(BaseModel):
    hop: Literal[1, 2, 3]
    locator: str
    policy: str
    lineage: str
    parent: str | None = None
    observed: str | None = None
    reported_value: str | None = None
    locality_role: str = ""
    status: Literal["live", "replay", "cache"]
    expires_at: datetime | None = None
    export: bool = True
    duplicates: list[DuplicateObservation] = Field(default_factory=list)

    def allowed(self, now: datetime, *, exporting: bool = False) -> bool:
        return (self.policy == DISCOVERY_POLICY and (self.expires_at is None or self.expires_at > now)
                and (self.export or not exporting))


class DuplicateObservation(BaseModel):
    record_key: str
    source: Source
    hop: Literal[1, 2, 3]
    parent: str | None = None


class GraphEdge(BaseModel):
    label: str
    target: str
    category: Literal["Property and household records", "Business and professional affiliations", "Public accounts and websites"]
    strength: Literal["Direct record", "Publisher-reported", "Multiple citations"]
    evidence: Annotated[list[Fact], Field(min_length=1)]
    target_kind: Literal["person", "account", "instrument", "parcel", "place", "organization", "link"] | None = None
    target_id: str | None = None


class Candidate(BaseModel):
    id: str
    name: str
    confidence: int
    records: int
    factors: list[Factor]
    facts: list[Fact]
    handles: list[str] = Field(default_factory=list)
    graph: list[GraphEdge] = Field(default_factory=list)
    status: DiscoveryStatus | None = None
    reasons: list[str] = Field(default_factory=list)
    ai_rank: int | None = None
    ai_signal_badge: Literal["Top Signal Match", "Strong Multi-Source Lead", "Single-Source Lead",
                             "Ambiguous / Needs Disambiguation"] | None = None
    ai_rationale: str | None = None
    ai_citations: list[AnalystCitation] = Field(default_factory=list)
    next_best_pivots: list[AnalystPivot] = Field(default_factory=list)
    deduction: DeductiveCase | None = None
    component_id: str = ""
    parcel_context: list[ParcelContext] = Field(default_factory=list)
    intelligence: list[BriefingLine] = Field(default_factory=list)


class AnalystCitation(BaseModel):
    record_key: str
    label: str
    source: Source


class AnalystPivot(BaseModel):
    label: str
    query: dict[str, str]
    citation: AnalystCitation


class TimelineEvent(BaseModel):
    date: str
    precision: Literal["day", "month", "year"]
    label: str
    detail: str = ""
    evidence: Annotated[list[Fact], Field(min_length=1, max_length=2)]


class EvidencePin(BaseModel):
    id: str
    category: str
    label: str
    fact: Fact


class DeductiveThread(BaseModel):
    kind: Literal["confirmed", "address", "web", "conflict", "context"]
    left: str
    right: str
    explanation: str
    evidence: Annotated[list[Fact], Field(min_length=2, max_length=4)]


class DeductiveStep(BaseModel):
    stage: Literal["Observe", "Hypothesize", "Cross-Examine", "Reconstruct"]
    explanation: str
    evidence: Annotated[list[Fact], Field(min_length=1, max_length=4)]


class InvestigativeMove(BaseModel):
    label: str
    query: dict[str, str] = Field(default_factory=dict)
    url: str | None = None
    fact: Fact

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str | None) -> str | None:
        return public_url(value) if value else None


class DeductiveCase(BaseModel):
    confidence: DiscoveryStatus
    narrative: list[DeductiveStep]
    timeline: list[TimelineEvent]
    pins: list[EvidencePin]
    threads: list[DeductiveThread]
    next_moves: list[InvestigativeMove]


class AnalystReport(BaseModel):
    requested: AnalystMode
    used: AnalystMode = "offline"
    fallback: bool = False
    model_id: str = ""


class ResearchPivot(BaseModel):
    hop: Literal[2, 3]
    label: str
    query: dict[str, str]
    evidence: Fact
    score: int = Field(default=0, ge=0, le=100)


class BriefingLine(BaseModel):
    text: str
    evidence: Annotated[list[Fact], Field(min_length=1, max_length=1)]

    @classmethod
    def from_fact(cls, fact: Fact) -> BriefingLine:
        publisher = fact.source.provider
        text = (f"{publisher} lists {fact.value}." if fact.label == "Name as reported"
                else f"{publisher} reports {fact.label.lower()} as {fact.value}.")
        return cls(text=text, evidence=[fact])

    @model_validator(mode="after")
    def cited_claim(self) -> BriefingLine:
        if not self.evidence[0].source.record_id:
            raise ValueError("An atomic claim needs a publisher record ID.")
        return self


class ExecutiveBriefing(BaseModel):
    strategist: Literal["offline", "openai", "ollama", "openrouter"] = "offline"
    model_id: str = ""
    lines: list[BriefingLine]
    follow_ups: list[ResearchPivot]


class ContextRecord(BaseModel):
    facts: Annotated[list[Fact], Field(min_length=1, max_length=10)]
    snapshot_unit: str = ""
    point: ParcelPoint | None = None


class ParcelPoint(BaseModel):
    lat: float = Field(ge=24, le=31.1)
    lon: float = Field(ge=-88, le=-79)
    evidence: Fact


class ParcelContext(BaseModel):
    parcel: Fact
    signals: list[Fact] = Field(default_factory=list)
    nearby: list[ContextRecord] = Field(default_factory=list)
    address_records: list[ContextRecord] = Field(default_factory=list)
    entity_records: list[ContextRecord] = Field(default_factory=list)
    deed_records: list[ContextRecord] = Field(default_factory=list)
    links: list[InvestigativeMove] = Field(default_factory=list)
    point: ParcelPoint | None = None


class SteeringChoice(BaseModel):
    category: Literal["city", "zip", "middle", "role"]
    value: str


class SteeringQuestion(BaseModel):
    label: str
    choices: list[SteeringChoice]


class SteeringPanel(BaseModel):
    strategist: Literal["offline", "openai", "ollama", "openrouter"] = "offline"
    model_id: str = ""
    questions: list[SteeringQuestion] = Field(default_factory=list)


class ChromeEvidence(BaseModel):
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    title: str = Field(min_length=1, max_length=220)
    source: Source


class IndexLead(BaseModel):
    published_phones: list[str] = Field(default_factory=list)
    url: str
    title: str = Field(default="", max_length=240)
    snippet: str = Field(default="", max_length=400)
    source: Source
    provenance: Provenance

    _validate_url = field_validator("url")(public_url)


class SearchResult(BaseModel):
    id: str
    mode: Mode
    candidates: list[Candidate]
    coverage: list[Coverage]
    source_evaluations: list[SourceEvaluation] = Field(default_factory=list)
    status: DiscoveryStatus | None = None
    partial: Literal["cancelled", "deadline"] | None = None
    leads: list[IndexLead] = Field(default_factory=list)
    analyst: AnalystReport | None = None
    research: ResearchPlan | None = None
    briefing: ExecutiveBriefing | None = None
    pivots: list[ResearchPivot] = Field(default_factory=list)
    steering: SteeringPanel | None = None
    local_matches: list[ContextRecord] = Field(default_factory=list)
    parcel_links: dict[str, list[InvestigativeMove]] = Field(default_factory=dict)
    chrome_evidence: list[ChromeEvidence] = Field(default_factory=list)
