"""Project eligible Florida observations before they reach caches or case evidence."""

import re
from datetime import datetime, timezone
from urllib.parse import unquote

from .models import Record
from .postal_address import street_parts

PROTECTED = re.compile(r"\b(?:redacted|withheld|exempt|sealed|confidential|protected person|juvenile|minor child)\b", re.I)
SENSITIVE_FIELD = re.compile(r"\b(?:address|street|ssn|social security|date of birth|telephone|phone|e-?mail|"
                             r"coordinates|latitude|longitude|driver.?s license|postal box)\b", re.I)
STREET = re.compile(r"\b\d{1,6}\s+[^\d\n]{1,65}\b(?:street|st|avenue|ave|road|rd|way|drive|dr|"
                    r"court|ct|boulevard|blvd|lane|ln|circle|cir|trail|trl|terrace|ter)\b", re.I)
SSN = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")


def allowed_value(value: object) -> bool:
    text = str(value)
    return not (PROTECTED.search(text) or STREET.search(text) or SSN.search(text))


def coarse_street_name(record, field):
    if record.subject_kind != "parcel" or field.section != "properties" or field.label != "Situs street name":
        return False
    parsed = street_parts("1 " + str(field.value))
    return bool(parsed and parsed[1] == field.value)


def public_record(record: Record, as_of: datetime | None = None) -> Record | None:
    date = (as_of or datetime.now(timezone.utc)).date()
    if record.subject_kind == "person" and (
        (record.birth_year is not None and date.year - record.birth_year <= 18)
        or (record.age_min is not None and record.age_min < 18)
        or (record.age_max is not None and record.age_max < 18)
    ):
        return None
    if record.address and PROTECTED.search(record.address):
        return None
    for field in record.fields:
        if (PROTECTED.search(field.label) or PROTECTED.search(str(field.value)) or (
            field.label.casefold() in {"minor", "is_minor", "protected", "restricted", "sealed"}
            and str(field.value).casefold() not in {"0", "false", "no", "n", "not applicable"}
        )):
            return None
    if not all(allowed_value(value) for value in (
        record.name, record.reported_name, record.handle, record.city, record.county, record.key, record.stable_id,
        record.source.record_id, unquote(record.source.url), unquote(record.source.retrieval_url or ""),
    )):
        return None
    allowed_sources = {name: source for name, source in record.field_sources.items()
                       if all(allowed_value(value) for value in (
                           source.record_id, unquote(source.url), unquote(source.retrieval_url or "")))}
    fields = tuple(field for field in record.fields if field.section != "addresses"
                   and (not SENSITIVE_FIELD.search(field.label) or coarse_street_name(record, field))
                   and field.label.casefold() not in {"parcel situs", "situs", "practice location as listed"}
                   and field.relation not in {"reported-relative", "reported-co-resident", "practice-location"}
                   and allowed_value(field.value)
                   and (field.label not in record.field_sources or field.label in allowed_sources))
    return record.model_copy(update={
        "address": "", "address_kind": "", "current_address": False, "fields": fields,
        "field_sources": {field.label: allowed_sources[field.label] for field in fields
                          if field.label in allowed_sources},
        "co_officers": tuple(name for name in record.co_officers if allowed_value(name)),
    })
