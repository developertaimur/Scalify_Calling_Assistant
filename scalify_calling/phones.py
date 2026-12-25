"""Phone parsing. A missing country code is never treated as a US number."""

from __future__ import annotations

from dataclasses import dataclass

import phonenumbers
from phonenumbers import NumberParseException, PhoneNumberFormat


class PhoneError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class ParsedPhone:
    e164: str
    region: str | None
    input_value: str


def normalize_phone(raw: str, default_region: str | None) -> ParsedPhone:
    text = (raw or "").strip()
    if not text:
        raise PhoneError("required", "A phone number is required.")
    region: str | None = None
    if text.startswith("+"):
        parse_region = None
    else:
        if not default_region or not default_region.strip():
            raise PhoneError(
                "country_required",
                "This number has no country code. Select a country before it can be parsed.",
            )
        region = default_region.strip().upper()
        if region not in phonenumbers.SUPPORTED_REGIONS:
            raise PhoneError("invalid_country", "Select a valid ISO country code.")
        parse_region = region
    try:
        parsed = phonenumbers.parse(text, parse_region)
    except NumberParseException as exc:
        raise PhoneError("invalid", "The phone number could not be parsed.") from exc
    if not phonenumbers.is_valid_number(parsed):
        raise PhoneError(
            "invalid",
            "The phone number is not structurally valid. A valid format does not prove it can be reached.",
        )
    e164 = phonenumbers.format_number(parsed, PhoneNumberFormat.E164)
    number_region = phonenumbers.region_code_for_number(parsed) or None
    return ParsedPhone(e164=e164, region=number_region, input_value=text)


def region_choices() -> list[tuple[str, str]]:
    names = {
        "US": "United States",
        "CA": "Canada",
        "GB": "United Kingdom",
        "AU": "Australia",
        "NZ": "New Zealand",
        "IE": "Ireland",
        "DE": "Germany",
        "FR": "France",
        "ES": "Spain",
        "IT": "Italy",
        "NL": "Netherlands",
        "SE": "Sweden",
        "NO": "Norway",
        "DK": "Denmark",
        "FI": "Finland",
        "CH": "Switzerland",
        "AT": "Austria",
        "BE": "Belgium",
        "PT": "Portugal",
        "PL": "Poland",
        "MY": "Malaysia",
        "SG": "Singapore",
        "IN": "India",
        "AE": "United Arab Emirates",
        "SA": "Saudi Arabia",
        "ZA": "South Africa",
        "NG": "Nigeria",
        "KE": "Kenya",
        "JP": "Japan",
        "KR": "South Korea",
        "CN": "China",
        "HK": "Hong Kong",
        "TW": "Taiwan",
        "PH": "Philippines",
        "ID": "Indonesia",
        "TH": "Thailand",
        "VN": "Vietnam",
        "MX": "Mexico",
        "BR": "Brazil",
        "AR": "Argentina",
        "CL": "Chile",
        "CO": "Colombia",
    }
    return [
        (code, f"{code} — {names.get(code, code)}")
        for code in sorted(phonenumbers.SUPPORTED_REGIONS)
    ]
