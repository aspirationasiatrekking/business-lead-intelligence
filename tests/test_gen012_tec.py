from src.lead_intelligence.services.generic_directory import discover_generic

BASE = "https://www.tourismexportcouncil.org.nz"
SOURCE = BASE + "/member-type/inbound-member/"
PROFILE = BASE + "/member_listing/example-travel/"
CREDIT = '<section id="footer">Website designed by <a href="https://design.example.com">Designer</a></section>'  # noqa: E501
LISTING = f"""<main id="content"><div class="post listing-archive">
<h3><a href="{PROFILE}">Example Travel</a><span>Inbound Member</span></h3>
<div class="listing-intro-link"><a href="{PROFILE}">View Listing</a></div>
</div></main>{CREDIT}"""
DETAIL = """<main id="content"><div class="post">
<h1 class="listing-heading">Example Travel</h1>
<div class="listing-contact-link">
<a href="mailto:info@travel.example.com">Contact Us</a></div>
<div class="listing-website-link">
<a href="https://travel.example.com">Visit our website</a></div>
<div class="listing"><label>Physical Address:</label>
<div class="listing-detail">12 Market Road<br>Auckland</div></div>
<div class="listing"><label>Country:</label>
<div class="listing-detail">New Zealand</div></div>
<div class="listing"><label>Phone:</label>
<div class="listing-detail">+64 9 307 1206</div></div>
<div class="listing"><label>NZ Freephone:</label>
<div class="listing-detail">0800 155 168</div></div>
<div class="listing"><label>Fax:</label>
<div class="listing-detail">+64 9 307 1675</div></div>
<div class="listing"><label>Postal Address:</label>
<div class="listing-detail">PO Box 123</div></div>
</div></main><section id="footer"><a href="mailto:office@council.example.com">Council</a></section>"""  # noqa: E501


def test_tec_exact_identity_and_contact_scope():
    calls = []

    def fetch(url):
        calls.append(url)
        return DETAIL

    rows = discover_generic(SOURCE, lambda _: LISTING, 100, fetch_profile=fetch)
    assert calls == [PROFILE]
    assert len(rows) == 1
    row = rows[0]
    assert row.name == "Example Travel"
    assert row.website == "https://travel.example.com"
    assert row.address == "12 Market Road Auckland"
    assert row.emails == ("info@travel.example.com",)
    assert set(row.phone_numbers) == {"+6493071206", "+64800155168"}
    assert row.evidence_url == PROFILE


def test_tec_mismatch_fails_closed():
    rows = discover_generic(
        SOURCE,
        lambda _: LISTING,
        100,
        fetch_profile=lambda _: DETAIL.replace("Example Travel", "Other Travel"),
    )
    assert rows == []


def test_tec_external_profile_rejected():
    listing = LISTING.replace(PROFILE, "https://other.example.com/member_listing/a/")
    assert discover_generic(SOURCE, lambda _: listing, 100) == []


def test_empty_tec_and_generic_footer_are_not_leads():
    assert discover_generic(SOURCE, lambda _: CREDIT, 100) == []
    assert (
        discover_generic("https://directory.example.org/members", lambda _: CREDIT, 100)
        == []
    )  # noqa: E501


def test_tec_pagination_stays_scoped():
    next_url = SOURCE + "page/2/"
    listing = f'<link rel="next" href="{next_url}">{LISTING}'
    other = BASE + "/member_listing/other/"
    second = LISTING.replace(PROFILE, other).replace("Example Travel", "Other Travel")
    calls = []

    def next_page(url):
        calls.append(url)
        return second

    def detail(url):
        if url == PROFILE:
            return DETAIL
        return DETAIL.replace("Example Travel", "Other Travel")

    rows = discover_generic(
        SOURCE, lambda _: listing, 100, fetch_next=next_page, fetch_profile=detail
    )
    assert calls == [next_url]
    assert [row.name for row in rows] == ["Example Travel", "Other Travel"]
