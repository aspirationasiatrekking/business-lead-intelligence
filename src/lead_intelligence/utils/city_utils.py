"""Offline city suggestions; not a restriction on user-entered search locations."""

from functools import lru_cache

from src.lead_intelligence.utils.country_utils import validate_country_code


@lru_cache(maxsize=1)
def city_catalog() -> dict[str, tuple[str, ...]]:
    # GeoNames data (CC BY 4.0): https://www.geonames.org/
    from geonamescache import GeonamesCache

    countries: dict[str, dict[str, str]] = {}
    for city in GeonamesCache().get_cities().values():
        name = city["name"].strip()
        if name and len(name) <= 100:
            countries.setdefault(city["countrycode"], {}).setdefault(
                name.casefold(), name
            )
    return {
        code: tuple(sorted(names.values(), key=str.casefold))
        for code, names in countries.items()
    }


def get_city_options(country_code: str) -> list[str]:
    code = validate_country_code(country_code)
    return list(city_catalog().get(code, ()))
