from src.lead_intelligence.services.generic_directory import (
    _phone_region,
    discover_generic,
)

SOURCE = "https://indmount.org/IMF/contentDisplayTour"


def test_reviewed_directory_region():
    assert _phone_region(SOURCE) == "IN"


def test_unrelated_directory_has_no_region():
    assert _phone_region("https://example.org/members") is None


def test_reviewed_directory_path_is_restricted():
    assert _phone_region("https://indmount.org/other") is None


def test_reviewed_directory_host_is_restricted():
    assert (
        _phone_region("https://indmount.org.example.com/IMF/contentDisplayTour") is None
    )


def test_domestic_phone_and_address_extraction():
    def panel(name, email, address, phone):
        return f"""
        <div class="panel">
          <div class="panel-heading">
            <span>{name}</span>
            <div>E-Mail: {email}</div>
          </div>
          <div class="panel-body">
            <h5>Adventure travel services.</h5>
          </div>
          <div class="panel-footer">
            <div><b>{address}</b></div>
            <div><b>Phone: {phone}</b></div>
          </div>
        </div>
        """

    html = (
        "<main>"
        + panel(
            "First Adventure",
            "info@first.example.com",
            "Market Road, Manali, Himachal Pradesh",
            "9876543210, 011-23456789",
        )
        + panel(
            "Second Adventure",
            "info@second.example.com",
            "20 Market Road, New Delhi",
            "9123456789",
        )
        + "</main>"
    )

    rows = discover_generic(SOURCE, lambda _: html, 10)

    assert len(rows) == 2
    assert rows[0].address == "Market Road, Manali, Himachal Pradesh"
    assert set(rows[0].phone_numbers) == {
        "+919876543210",
        "+911123456789",
    }
    assert rows[1].phone_numbers == ("+919123456789",)

    unknown = discover_generic("https://example.org/members", lambda _: html, 10)
    assert len(unknown) == 2
    assert all(not row.phone_numbers for row in unknown)
