import pytest

from scalify_calling.phones import PhoneError, normalize_phone


def test_international_numbers_normalize_to_e164():
    us = normalize_phone("+1 201-555-0123", None)
    uk = normalize_phone("+44 20 7946 0000", None)
    au = normalize_phone("+61 491 570 006", None)
    assert (us.e164, us.region) == ("+12015550123", "US")
    assert (uk.e164, uk.region) == ("+442079460000", "GB")
    assert (au.e164, au.region) == ("+61491570006", "AU")


def test_missing_country_code_requires_an_explicit_country():
    with pytest.raises(PhoneError) as caught:
        normalize_phone("2015550123", None)
    assert caught.value.code == "country_required"


def test_explicit_country_is_used_and_us_is_not_assumed():
    united_states = normalize_phone("2015550123", "US")
    britain = normalize_phone("2015550123", "GB")
    assert united_states.e164 == "+12015550123"
    assert britain.e164 == "+442015550123"
    assert britain.region == "GB"


def test_invalid_number_is_rejected():
    with pytest.raises(PhoneError) as caught:
        normalize_phone("not-a-phone", "US")
    assert caught.value.code == "invalid"
