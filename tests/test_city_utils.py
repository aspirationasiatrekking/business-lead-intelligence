import pytest

from src.lead_intelligence.utils.city_utils import get_city_options


def test_city_options_are_country_specific():
    nepal = get_city_options("NP")
    uk = get_city_options("GB")
    assert "Kathmandu" in nepal
    assert "London" in uk
    assert "London" not in nepal
    assert "Kathmandu" not in uk
    assert nepal == sorted(nepal, key=str.casefold)
    assert len(nepal) == len({name.casefold() for name in nepal})
    assert get_city_options("np") == nepal


@pytest.mark.parametrize("code", ["ZZ", "NPL", "", "12"])
def test_invalid_country(code):
    with pytest.raises(ValueError):
        get_city_options(code)


def test_returned_list_does_not_mutate_cache():
    names = get_city_options("NP")
    names.clear()
    assert "Kathmandu" in get_city_options("NP")
