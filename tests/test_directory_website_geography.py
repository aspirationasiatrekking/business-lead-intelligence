from unittest.mock import patch

from src.lead_intelligence.models.business import Business
from src.lead_intelligence.scrapers.website_scraper import FetchedPage
from src.lead_intelligence.services.contact_discovery import ContactDiscoveryService

MODULE = "src.lead_intelligence.services.contact_discovery"
URL = "https://example.com"
HTML = """
<script type="application/ld+json">
{"@type":"TravelAgency","name":"Example Travel","address":{
"@type":"PostalAddress","addressCountry":"AU","addressLocality":"Sydney"}}
</script>
"""


def test_opt_in_uses_country_for_contact_extraction_without_extra_fetches():
    for enabled in (False, True):
        business = Business(name="Example Travel", website=URL)
        service = ContactDiscoveryService(enrich_geography=enabled)
        with (
            patch(
                f"{MODULE}.fetch_homepage", return_value=FetchedPage(HTML, URL)
            ) as homepage,
            patch(f"{MODULE}.find_contact_pages", return_value=[]),
            patch.object(
                service, "_extract_contacts", return_value=([], [])
            ) as extract,
        ):
            service.discover(business)
        homepage.assert_called_once_with(URL)
        extract.assert_called_once_with(HTML, region="AU" if enabled else None)
        assert business.country_code == ("AU" if enabled else None)
