from src.lead_intelligence.services.generic_directory import discover_generic

BASE = "https://association.example.org/members"


def test_panel_headers_override_descriptions_and_keep_contact_boundaries():
    def panel(name, email, address, phone):
        return f"""<div class='panel panel-info'>
        <div class='panel-heading'><div class='row'><span>{name}</span>
        <div>E-Mail: {email}</div></div></div>
        <div class='panel-body'><h5>Our team offers great adventures.</h5></div>
        <div class='panel-footer'><div><b>{address}</b></div>
        <div><b>Phone: {phone}</b></div></div></div>"""

    first = panel(
        "First Travel", "sales@first.example.com", "10 Market Road", "+1 202-555-0123"
    )
    second = panel(
        "Second Travel", "sales@second.example.com", "20 Market Road", "+1 202-555-0124"
    )
    html = "<main><p>Malformed literal &#.</p>" + first + second + first + "</main>"
    rows = discover_generic(BASE, lambda _: html, 10)
    assert [row.name for row in rows] == ["First Travel", "Second Travel"]
    assert rows[0].address == "10 Market Road"
    assert rows[0].emails == ("sales@first.example.com",)
    assert rows[0].phone_numbers == ("+12025550123",)
    assert rows[1].phone_numbers == ("+12025550124",)
    assert all(row.website is None and row.evidence_url == BASE for row in rows)


def test_valid_numeric_reference_preserved():
    html = "<a href='https://first.example.com'>First &#38; Second Travel</a>"
    rows = discover_generic(BASE, lambda _: html, 10)
    assert rows[0].name == "First & Second Travel"
