from src.lead_intelligence.services.generic_directory import discover_generic


def test_company_profile_link_and_matching_structured_contacts():
    base = "https://example.org/tour-operators"
    profile = "https://example.org/company/example-travel-123"
    pages = {
        base: '<div><a href="/company/example-travel-123">Example Travel</a></div>',
        profile: f'''<script type="application/ld+json">{{
          "@type":"LocalBusiness", "name":"Example Travel", "url":"{profile}",
          "email":"info@example.net", "additionalType":"Travel Agency",
          "address":{{"addressLocality":"Dhaka","addressCountry":"BD"}}
        }}</script><div><h1>Example Travel</h1>
        <p>Example Travel, Travel Agency, https://example.net</p></div>
        <div><h2><a href="{profile}">Example Travel</a></h2>
        <p><i class="bi bi-geo-alt-fill"></i>10 Market Road, Dhaka, Bangladesh</p>
        <p><i class="bi bi-telephone-fill"></i>+88-01713-444361</p></div>
        <section><h3>Related businesses</h3><p>other@example.net</p></section>''',
    }
    rows = discover_generic(base, pages.__getitem__, 10)
    assert len(rows) == 1
    assert rows[0].name == "Example Travel"
    assert rows[0].emails == ("info@example.net",)
    assert rows[0].phone_numbers == ("+8801713444361",)
    assert rows[0].address == "10 Market Road, Dhaka, Bangladesh"
    assert rows[0].website == "https://example.net"
    assert rows[0].evidence_url == profile
