"""Bounded heuristic discovery of public static business directories."""

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from src.lead_intelligence.extractors.contact_extractor import (
    extract_emails,
    extract_phone_numbers,
    normalize_phone_number,
)
from src.lead_intelligence.models.directory_request import validate_public_directory_url
from src.lead_intelligence.services.directory_discovery import (
    DirectoryCandidate,
    _candidate_url,
    _host,
)
from src.lead_intelligence.services.directory_pagination import (
    next_listing_url,
    pagination_links,
)
from src.lead_intelligence.services.postal_geography import explicit_address_country

MAX_LISTINGS = 20
MAX_PROFILES = 100
MAX_ANCHORS = 2000
MAX_JSONLD_BYTES = 256 * 1024
MAX_JSONLD_NODES = 1000


@dataclass(slots=True)
class GenericDiscoveryStats:
    """Bounded discovery diagnostics; counts are not verified business totals."""

    listing_pages_fetched: int = 0
    profile_links_queued: int = 0
    profiles_attempted: int = 0
    profiles_unavailable: int = 0
    profiles_unmatched: int = 0
    profiles_resolved: int = 0
    profiles_not_attempted: int = 0


_ORGANIZATION_TYPES = {
    "Organization",
    "LocalBusiness",
    "TravelAgency",
    "Corporation",
    "TouristInformationCenter",
    "LodgingBusiness",
    "Hotel",
}
_GENERIC = re.compile(
    r"(?:visit (?:our |the )?website|website|web site|"
    r"view (?:profile|details)|read more|learn more|click here|"
    r"more|details|here|home|contact|about|privacy|terms|"
    r"next|previous|download|login|sign in|contact us|about us|"
    r"get in touch|customer support|support|directory|members)",
    re.I,
)
_PROFILE = re.compile(
    r"/(?:members?|compan(?:y|ies)|businesses|profiles?|directory|listings?)/[^/]+/?$",
    re.I,
)
_FILE = re.compile(r"\.(?:pdf|zip|png|jpg|jpeg|svg|gif|docx?|xlsx?)$", re.I)


def _name(text: str) -> str | None:
    text = " ".join(text.split())
    if (
        not 2 <= len(text) <= 250
        or len(text.casefold().encode("utf-8")) > 512
        or "\x00" in text
        or "@" in text
        or not any(c.isalpha() for c in text)
    ):
        return None
    # Decorative link arrows must not turn a generic label into a name.
    label = text.strip(" ↗↘→←↑↓»›«‹➜➔⤴⤢\ufe0f")
    if _GENERIC.fullmatch(label) or text.lower().startswith(
        ("http://", "https://", "www.")
    ):
        return None
    return text


def _internal(base: str, href: str) -> str | None:
    try:
        url = validate_public_directory_url(urljoin(base, href))
        return url if urlsplit(url).netloc == urlsplit(base).netloc else None
    except ValueError:
        return None


def _external(base: str, href: str) -> str | None:
    try:
        href = href.strip()
        if re.fullmatch(r"www\.[A-Za-z0-9.-]+(?:/[^\s]*)?", href, re.I):
            href = "https://" + href
        url = _candidate_url(urljoin(base, href))
        if url and _host(url) != _host(base) and not _FILE.search(urlsplit(url).path):
            return url
    except ValueError:
        pass
    return None


def _types(node):
    values = node.get("@type", [])
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        return set()
    return {
        value.removeprefix("https://schema.org/").removeprefix("http://schema.org/")
        for value in values
        if isinstance(value, str)
    }


def _structured_candidates(soup, base: str):
    """Use explicit organizations inside ItemList, not publisher/site metadata."""
    remaining_bytes = MAX_JSONLD_BYTES
    remaining_nodes = MAX_JSONLD_NODES
    for script in soup.find_all("script", type="application/ld+json", limit=20):
        raw = script.string
        if not isinstance(raw, str):
            continue
        size = len(raw.encode("utf-8"))
        if size > remaining_bytes:
            continue
        remaining_bytes -= size
        try:
            root = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        stack = [root]
        while stack and remaining_nodes:
            remaining_nodes -= 1
            node = stack.pop()
            if isinstance(node, list):
                available = max(0, remaining_nodes - len(stack))
                stack.extend(reversed(node[:available]))
                continue
            if not isinstance(node, dict):
                continue
            graph = node.get("@graph")
            if isinstance(graph, list):
                stack.append(graph)
            if "ItemList" not in _types(node):
                continue
            items = node.get("itemListElement")
            if not isinstance(items, list):
                continue
            for entry in items[:remaining_nodes]:
                remaining_nodes -= 1
                if not isinstance(entry, dict):
                    continue
                item = entry.get("item") if "ListItem" in _types(entry) else entry
                if not isinstance(item, dict) or not (
                    _types(item) & _ORGANIZATION_TYPES
                ):
                    continue
                label, href = item.get("name"), item.get("url")
                if isinstance(label, str) and isinstance(href, str):
                    name, website = _name(label), _external(base, href)
                    if name and website:
                        yield name, website
        if not remaining_nodes:
            break


def _embedded_candidates(soup, base: str):
    """Read explicit business collections from JSON scripts, without executing code."""
    collections = {
        "businesses",
        "companies",
        "operators",
        "touroperators",
        "travelagencies",
        "members",
        "organizations",
    }
    remaining_bytes = 512 * 1024
    remaining_nodes = 3000
    for script in soup.find_all("script", type="application/json", limit=20):
        raw = script.string
        if not isinstance(raw, str):
            continue
        size = len(raw.encode("utf-8"))
        if size > remaining_bytes:
            continue
        remaining_bytes -= size
        try:
            root = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        stack = [(root, False)]
        while stack and remaining_nodes > 0:
            remaining_nodes -= 1
            node, record = stack.pop()
            available = max(0, remaining_nodes - len(stack))
            if isinstance(node, list):
                stack.extend((child, record) for child in reversed(node[:available]))
                continue
            if not isinstance(node, dict):
                continue
            if record:
                label = next(
                    (
                        node[k]
                        for k in ("name", "businessName", "companyName")
                        if isinstance(node.get(k), str)
                    ),
                    None,
                )
                href = next(
                    (
                        node[k]
                        for k in ("website", "websiteUrl", "officialWebsite")
                        if isinstance(node.get(k), str)
                    ),
                    None,
                )
                if label and href:
                    name, website = _name(label), _external(base, href)
                    if name and website:
                        yield name, website
            # Only named business arrays confer record context; arbitrary nested
            # metadata and generic URLs are not treated as business identities.
            for key, child in node.items():
                if available <= 0:
                    break
                if isinstance(child, (dict, list)):
                    normalized = re.sub(r"[^a-z]", "", key.lower())
                    stack.append(
                        (child, isinstance(child, list) and normalized in collections)
                    )
                    available -= 1
        if remaining_nodes <= 0:
            break


def _page(html: str, *, structured_base: str | None = None, keep_profile_schema=False):
    # Escape malformed numeric references so html.parser cannot swallow
    # subsequent markup. Valid numeric references remain untouched.
    html = re.sub(r"&#(?![0-9]|[xX][0-9a-fA-F])", "&amp;#", html)
    soup = BeautifulSoup(html, "html.parser")
    if _challenge(soup):
        raise DirectoryChallengeError(
            "Directory requires browser verification (CAPTCHA)"
        )
    controls = pagination_links(soup) if structured_base else []
    next_url = next_listing_url(structured_base, controls) if structured_base else None
    for control in controls:
        if control.parent is not None:
            control.decompose()
    structured = (
        list(_structured_candidates(soup, structured_base)) if structured_base else []
    )
    if structured_base:
        structured.extend(_embedded_candidates(soup, structured_base))
    for node in soup(["script", "style", "template", "nav", "footer", "aside", "form"]):
        if (
            keep_profile_schema
            and node.name == "script"
            and node.get("type") == "application/ld+json"
        ):
            continue
        if node.parent is not None:
            node.decompose()
    # Some themes use ordinary sections/divs rather than semantic footers.
    for footer in soup.select('#footer, [role="contentinfo"], .footer-copyright'):
        if footer.parent is not None:
            footer.decompose()
    for header in soup.find_all("header"):
        if header.parent is not None and not header.find_parent(
            ["article", "li", "section", "main"]
        ):
            header.decompose()
    return soup, next_url, structured


def _context(anchor):
    for parent in anchor.parents:
        if parent.name in {"body", "html", "main", "section", "[document]"}:
            break
        if parent.name in {"tr", "li", "article"} or any(
            re.search(r"member|company|business|listing|card|profile", str(c), re.I)
            for c in parent.get("class", [])
        ):
            headings = parent.select("h2,h3,h4,th,strong", limit=21)
            # A wrapper containing multiple named headings is not one member.
            if len(parent.select("h2,h3,h4", limit=2)) > 1:
                continue
            for heading in headings[:20]:
                name = _name(heading.get_text(" ", strip=True))
                if name:
                    return name
            if parent.name == "tr":
                cell = parent.select_one("td")
                if cell:
                    name = _name(cell.get_text(" ", strip=True))
                    if name:
                        return name
            # Keep looking past nested button wrappers for the member heading.
    return None


def _repeated_card_name(anchor, base: str, website: str) -> str | None:
    """Recognize unlabelled repeated cards with one linked business heading."""
    label = anchor.get_text(" ", strip=True)
    try:
        visible = label if "://" in label else f"https://{label}"
        if _host(visible) != _host(website) or any(c.isspace() for c in label):
            return None
    except ValueError:
        return None
    for depth, parent in enumerate(anchor.parents):
        if depth >= 6 or parent.name in {
            "body",
            "html",
            "main",
            "section",
            "article",
            "[document]",
        }:
            break
        headings = parent.select("h2,h3,h4,h5", limit=2)
        if len(headings) > 1:
            break
        if len(headings) != 1 or parent.name != "div":
            continue
        heading = headings[0]
        link = heading.select_one("a[href]")
        name = _name(heading.get_text(" ", strip=True))
        if not link or not name or not _internal(base, link.get("href")):
            continue
        siblings = parent.find_previous_siblings("div", limit=10)
        siblings += parent.find_next_siblings("div", limit=10)
        for sibling in siblings:
            other = sibling.select("h2,h3,h4,h5", limit=2)
            if len(other) != 1:
                continue
            other_link = other[0].select_one("a[href]")
            if not other_link or not _internal(base, other_link.get("href")):
                continue
            if _name(other[0].get_text(" ", strip=True)) == name:
                continue
            if any(
                _external(base, a.get("href"))
                for a in sibling.select("a[href]", limit=20)
            ):
                return name
    return None


# A geography-labelled directory path is a parsing hint, not a location claim.
# Never infer national numbering from a generic domain or an employee's locale.
_COUNTRY_PATH_REGIONS = {
    "china": "CN",
    "india": "IN",
    "nepal": "NP",
    "japan": "JP",
    "australia": "AU",
    "canada": "CA",
    "united-states": "US",
    "united-kingdom": "GB",
    "france": "FR",
    "germany": "DE",
}
_CONTINENTS = {"asia", "europe", "africa", "oceania", "north-america", "south-america"}


def _phone_region(base: str) -> str | None:
    # Reviewed national directory: phone parsing context only.
    if (
        _host(base) == "indmount.org"
        and urlsplit(base).path == "/IMF/contentDisplayTour"
    ):
        return "IN"
    match = re.search(r"\.gov\.([a-z]{2})$", _host(base))
    if match:
        return match.group(1).upper()
    parts = urlsplit(base).path.casefold().strip("/").split("/")
    hints = {
        _COUNTRY_PATH_REGIONS[second]
        for first, second in zip(parts, parts[1:], strict=False)
        if first in _CONTINENTS and second in _COUNTRY_PATH_REGIONS
    }
    return next(iter(hints)) if len(hints) == 1 else None


def _profile_link(base: str, href: str, name: str) -> str | None:
    """Admit only observed, same-origin identity links; not user-submitted URLs."""
    if not isinstance(href, str) or not href or len(href) > 1800:
        return None
    if any(ord(c) < 32 or ord(c) == 127 for c in href) or "\\" in href:
        return None
    try:
        parsed = urlsplit(urljoin(base, href))
        clean = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
        if (
            parsed.fragment
            or not _internal(base, clean)
            or parsed.path == urlsplit(base).path
            or _FILE.search(parsed.path)
        ):
            return None
        if not parsed.query:
            return clean if _PROFILE.search(parsed.path) else None
        if len(parsed.query) > 512 or not re.search(
            r"(?:detail|profile|member|company|business|operator)",
            parsed.path.rsplit("/", 1)[-1],
            re.I,
        ):
            return None
        pairs = parse_qsl(
            parsed.query,
            keep_blank_values=True,
            strict_parsing=True,
            max_num_fields=3,
            errors="strict",
        )
        seen = set()
        identifiers = 0
        for key, value in pairs:
            normalized = key.casefold()
            if normalized in seen:
                return None
            seen.add(normalized)
            if normalized in {
                "id",
                "tour",
                "memberid",
                "companyid",
                "businessid",
                "operatorid",
            }:
                if not re.fullmatch(r"[0-9]{1,12}", value):
                    return None
                identifiers += 1
            elif normalized in {"agency", "name", "company", "business"}:
                label = _name(value)
                if not label or label.casefold() != name.casefold():
                    return None
                if not all(c.isalnum() or c in " .,&'()-" for c in value):
                    return None
            else:
                return None
        if identifiers != 1:
            return None
        return urlunsplit(
            (parsed.scheme, parsed.netloc, parsed.path, urlencode(pairs), "")
        )
    except (ValueError, UnicodeError):
        return None


def _contact_fields(node, base: str, name: str, *, region: str | None = None):
    """Read explicitly labelled contact fields within one bounded listing."""
    emails = extract_emails(node.get_text(" ", strip=True))[:10]
    phones = []
    address = None
    # National government registry suffix is a phone-parsing hint only.
    # Ordinary country domains do not establish a member's location.
    region = region or _phone_region(base)
    websites = set()
    for link in node.select("a[href]", limit=50):
        href = link.get("href", "")
        if not isinstance(href, str):
            continue
        scheme, _, target = href.partition(":")
        if scheme.lower() == "mailto":
            emails.extend(extract_emails(unquote(target.split("?", 1)[0])))
        elif scheme.lower() == "tel":
            phone = normalize_phone_number(unquote(target.split(";", 1)[0]), region)
            if phone:
                phones.append(phone)
        else:
            label = link.get_text(" ", strip=True).lower()
            icon = link.select_one("img[alt]")
            if icon:
                label += " " + str(icon.get("alt", "")).lower()
            if (
                "website" in label
                or label.startswith(("www.", "http"))
                or label == name.casefold()
            ):
                website = _external(base, href)
                if website:
                    websites.add(website)
    for field in node.select("p,li,td,div,span,address", limit=150):
        text = field.get_text(" ", strip=True)
        if not text or len(text) > 500:
            continue
        icon = field.select_one("img[alt]")
        label = str(icon.get("alt", "")).strip().lower() if icon else ""
        # Only leaf-like fields: do not treat a whole contact card as a phone.
        if len(field.select("img[alt]", limit=2)) > 1:
            continue
        phone_label = re.match(
            r"^(?:phone|telephone|tel|mobile|call)\s*[:\-]\s*", text, re.I
        )
        if label in {"call", "phone", "telephone", "mobile"} or phone_label:
            value = text[phone_label.end() :] if phone_label else text
            if len(value) <= 80:
                phones.extend(extract_phone_numbers(value, region=region))
        address_label = re.match(r"^(?:address|location)\s*[:\-]\s*", text, re.I)
        if address is None and (
            field.name == "address"
            or label in {"location", "address"}
            or address_label
            or field.get("itemprop") == "address"
        ):
            value = text[address_label.end() :] if address_label else text
            value = " ".join(value.split())
            if (
                5 <= len(value) <= 500
                and len(value.casefold().encode("utf-8")) <= 1024
                and "@" not in value
                and "\x00" not in value
            ):
                address = value
        if len(text) <= 250 and (
            label == "website" or text.lower().startswith("website:")
        ):
            value = re.sub(r"^website:\s*", "", text, flags=re.I)
            if value.startswith(("https://", "http://", "www.")):
                website = _external(base, value)
                if website:
                    websites.add(website)
    return (
        tuple(dict.fromkeys(emails))[:10],
        tuple(dict.fromkeys(phones))[:10],
        address,
        next(iter(websites)) if len(websites) == 1 else None,
    )


class DirectoryChallengeError(ValueError):
    """A browser verification page was returned instead of directory content."""


def _challenge(soup):
    title = soup.title.get_text(" ", strip=True).casefold() if soup.title else ""
    return title in {
        "checking your browser",
        "just a moment...",
        "verify you are human",
    } and bool(
        soup.select_one('form[action*="recaptcha"], #recaptchadiv, #challenge-form')
    )


def _address_text(text):
    value = " ".join(text.split())
    if 5 <= len(value) <= 500 and len(value.encode("utf-8")) <= 1024:
        if "@" not in value and "\x00" not in value:
            return value
    return None


def _class_field(node, suffixes):
    matches = []
    for field in node.find_all(["span", "a", "div", "p", "h2", "h3", "h4"], limit=100):
        if any(
            re.split(r"[-_]", token.lower())[-1] in suffixes
            for token in field.get("class", [])
        ):
            matches.append(field)
    return matches[0] if len(matches) == 1 else None


def _panel_records(soup, base, source):
    """Recognize repeated panels with a distinct identity and contact footer."""
    groups = defaultdict(list)
    for panel in soup.select("div.panel", limit=MAX_ANCHORS):
        if panel.find_parent(class_="panel") or panel.find_parent(class_="modal"):
            continue
        if panel.find(class_="panel"):
            continue
        header = panel.find(class_="panel-heading", recursive=False)
        body = panel.find(class_="panel-body", recursive=False)
        footer = panel.find(class_="panel-footer", recursive=False)
        if header is None or body is None or footer is None:
            continue
        fields = header.select(".panel-title, h2, h3, h4, h5, span", limit=20)
        names = {
            name
            for field in fields
            if (name := _name(field.get_text(" ", strip=True)))
            and not field.find(["span", "h2", "h3", "h4", "h5"])
        }
        if len(names) != 1:
            continue
        name = next(iter(names))
        # Require explicit email evidence in the header. Never treat the body
        # description, logo path or neighboring panel as identity evidence.
        emails = extract_emails(header.get_text(" ", strip=True))[:10]
        if not emails or not re.search(
            r"\be-?mail\s*:", header.get_text(" ", strip=True), re.I
        ):
            continue
        groups[id(panel.parent)].append((footer, name, emails))
    for records in groups.values():
        if len({record[1].casefold() for record in records}) < 2:
            continue
        for footer, name, emails in records:
            # This layout uses a first bold address field and a separate
            # labelled phone field. Reject ambiguous or empty address fields.
            fields = footer.select("b, strong, address", limit=20)
            address = None
            if fields:
                first = fields[0].get_text(" ", strip=True)
                if not re.match(
                    r"^(?:phone|telephone|tel|mobile|fax|email|e-mail|website)\s*:",
                    first,
                    re.I,
                ) and (
                    fields[0].name == "address"
                    or any(c.isdigit() for c in first)
                    or (
                        len(first.split()) >= 3
                        and any(c.isalpha() for c in first)
                        and "," in first
                    )
                ):
                    address = _address_text(first)
            # Do not infer a national numbering plan from the source host.
            # An explicit country in the address can supply the region.
            region = explicit_address_country(address) or _phone_region(base)
            _, phones, _, website = _contact_fields(footer, base, name, region=region)
            found_phones = list(phones)
            for field in fields:
                value = field.get_text(" ", strip=True)
                match = re.match(r"^(?:phone|telephone|tel|mobile)\s*:\s*", value, re.I)
                if match and len(value) <= 160:
                    found_phones.extend(
                        extract_phone_numbers(value[match.end() :], region=region)
                    )
            yield DirectoryCandidate(
                name,
                website,
                source,
                address,
                tuple(emails),
                tuple(dict.fromkeys(found_phones))[:10],
                base,
            )


def _named_div_records(soup, base, source, profile_links):
    """Admit repeated, explicitly labelled business cards without external links."""
    record_classes = {
        "agency-card",
        "business-card",
        "business-listing",
        "company-card",
        "directory-item",
        "listing-card",
        "listing-item",
        "member-card",
        "member-item",
        "operator-card",
        "travel-agent-card",
    }
    identity_classes = {
        "agency-name",
        "business-name",
        "card-title",
        "company-name",
        "listing-name",
        "member-name",
        "operator-name",
        "name",
    }
    address_classes = {
        "address",
        "agency-address",
        "business-address",
        "company-address",
        "listing-address",
        "member-address",
        "operator-address",
    }

    def record_token(node):
        return next(
            (c for c in node.get("class", []) if c.casefold() in record_classes),
            None,
        )

    groups = defaultdict(list)
    for card in soup.select("div[class]", limit=MAX_ANCHORS):
        token = record_token(card)
        if not token or card.find_parent(["article", "table"]):
            continue
        if any(record_token(parent) for parent in card.parents if parent.name == "div"):
            continue
        if card.find(lambda node: node.name == "div" and record_token(node)):
            continue
        fields = card.find_all(
            ["span", "div", "p", "a", "h2", "h3", "h4", "h5", "address"],
            limit=100,
        )
        identities = [
            field
            for field in fields
            if {c.casefold() for c in field.get("class", [])} & identity_classes
        ]
        if not identities:
            identities = [
                field for field in fields if field.name in {"h2", "h3", "h4", "h5"}
            ]
        addresses = [
            field
            for field in fields
            if field.name == "address"
            or {c.casefold() for c in field.get("class", [])} & address_classes
            or field.get("itemprop") == "address"
        ]
        if len(identities) != 1 or len(addresses) != 1:
            continue
        identity, address_field = identities[0], addresses[0]
        if (
            identity is address_field
            or any(parent is address_field for parent in identity.parents)
            or any(parent is identity for parent in address_field.parents)
        ):
            continue
        name = _name(identity.get_text(" ", strip=True))
        address = _address_text(
            re.sub(
                r"^address\s*:\s*",
                "",
                address_field.get_text(" ", strip=True),
                flags=re.I,
            )
        )
        if (
            not name
            or not address
            or name.casefold() == address.casefold()
            or not any(c.isalpha() for c in address)
            or address.lower().startswith(("http://", "https://", "www."))
        ):
            continue
        if len(card.get_text(" ", strip=True)) > 2500:
            continue
        # A distinct, labelled address is enough for a listing-only lead, but
        # never use a contact person's name or a logo as business identity.
        if re.match(r"^(?:contact name|contact person|email|phone)\s*:", name, re.I):
            continue
        groups[(id(card.parent), token.casefold())].append(
            (card, identities[0], name, address)
        )
    for records in groups.values():
        if len({name.casefold() for _, _, name, _ in records}) < 3:
            continue
        if len({address.casefold() for _, _, _, address in records}) < 2:
            continue
        for card, field, name, address in records:
            emails, phones, _, website = _contact_fields(
                card, base, name, region=explicit_address_country(address)
            )
            anchor = field if field.name == "a" else field.find("a")
            if (
                profile_links is not None
                and len(profile_links) < MAX_PROFILES
                and anchor is not None
            ):
                profile = _profile_link(base, anchor.get("href"), name)
                if profile:
                    profile_links[(name, address)] = profile
            yield DirectoryCandidate(
                name, website, source, address, emails, phones, base
            )


def _semantic_records(soup, base, source, profile_links=None):
    """Recognize header-labelled tables and repeated named records."""
    yield from _panel_records(soup, base, source)
    yield from _named_div_records(soup, base, source, profile_links)
    name_headers = {
        "agency",
        "agency name",
        "company",
        "company name",
        "business",
        "business name",
        "member",
        "member name",
        "organization",
        "name",
    }
    address_headers = {"address", "business address", "postal address", "location"}
    for table in soup.select("table", limit=50):
        header = table.select_one("thead tr")
        if header is None:
            continue
        labels = [
            cell.get_text(" ", strip=True).casefold()
            for cell in header.find_all("th", recursive=False)
        ]
        names = [i for i, label in enumerate(labels) if label in name_headers]
        addresses = [i for i, label in enumerate(labels) if label in address_headers]
        if len(names) != 1 or len(addresses) != 1:
            continue
        for row in table.select("tbody tr", limit=MAX_ANCHORS):
            cells = row.find_all("td", recursive=False, limit=20)
            if len(cells) != len(labels) or row.find("table"):
                continue
            name_cell = cells[names[0]]
            # Prefer direct anchor text over nested membership/status badges.
            anchor = name_cell.find("a")
            label = (
                anchor.get_text(" ", strip=True)
                if anchor
                else name_cell.get_text(" ", strip=True)
            )
            if anchor:
                direct = " ".join(
                    str(t).strip()
                    for t in anchor.find_all(string=True, recursive=False)
                )
                if direct.strip():
                    label = direct
            name = _name(label)
            address = _address_text(cells[addresses[0]].get_text(" ", strip=True))
            if name and address:
                emails, phones, _, website = _contact_fields(row, base, name)
                if (
                    profile_links is not None
                    and len(profile_links) < MAX_PROFILES
                    and anchor is not None
                ):
                    profile = _profile_link(base, anchor.get("href"), name)
                    if profile:
                        profile_links[(name, address)] = profile
                yield DirectoryCandidate(
                    name, website, source, address, emails, phones, base
                )
    groups = defaultdict(list)
    for article in soup.select("article", limit=MAX_ANCHORS):
        if article.find("article") or article.find_parent("article"):
            continue
        field = _class_field(article, {"name", "title"})
        address_field = _class_field(article, {"address"})
        if field is None or address_field is None:
            continue
        name = _name(field.get_text(" ", strip=True))
        address = _address_text(address_field.get_text(" ", strip=True))
        if not name or not address:
            continue
        for token in article.get("class", []):
            if re.search(
                r"business|listing|member|company|directory|card|record", token, re.I
            ):
                groups[token].append((article, name, address))
                break
    for records in groups.values():
        if len({name.casefold() for _, name, _ in records}) < 2:
            continue
        for article, name, address in records:
            emails, phones, _, website = _contact_fields(article, base, name)
            yield DirectoryCandidate(
                name, website, source, address, emails, phones, base
            )


def _direct_candidates(soup, base: str, source: str):
    """Discover contact-bearing cards/rows without requiring a website link."""
    for heading in soup.select("h2,h3,h4,h5", limit=MAX_ANCHORS):
        name = _name(heading.get_text(" ", strip=True))
        if not name:
            continue
        best = None
        for depth, parent in enumerate(heading.parents):
            if depth >= 6 or parent.name in {
                "body",
                "html",
                "main",
                "section",
                "[document]",
            }:
                break
            if len(parent.select("h2,h3,h4,h5", limit=2)) != 1:
                break
            if len(parent.get_text(" ", strip=True)) > 2500:
                break
            # A record must have a semantic container, recognizable record class,
            # or same-level repeated headings. Never read the whole page as a card.
            siblings = parent.find_next_siblings(parent.name, limit=10)
            siblings += parent.find_previous_siblings(parent.name, limit=10)
            record_scope = (
                parent.name in {"article", "li", "tr"}
                or any(
                    re.search(
                        r"member|company|business|listing|card|profile", str(c), re.I
                    )
                    for c in parent.get("class", [])
                )
                or any(sibling.select_one("h2,h3,h4,h5") for sibling in siblings)
            )
            if not record_scope:
                continue
            emails, phones, address, website = _contact_fields(parent, base, name)
            if emails or phones:
                best = DirectoryCandidate(
                    name, website, source, address, emails, phones, base
                )
                break
        if best:
            yield best
    # Table layouts often use the first cell as the business name.
    for row in soup.select("tr", limit=MAX_ANCHORS):
        cells = row.find_all("td", recursive=False, limit=20)
        if len(cells) < 2 or row.select_one("h2,h3,h4,h5"):
            continue
        name = _name(cells[0].get_text(" ", strip=True))
        if not name or "@" in name:
            continue
        if len(row.get_text(" ", strip=True)) > 2500:
            continue
        emails, phones, address, website = _contact_fields(row, base, name)
        if emails or phones:
            yield DirectoryCandidate(
                name, website, source, address, emails, phones, base
            )


def _profile_groups(soup, base: str):
    """Infer detail routes from repeated, distinct business-heading links."""
    groups = defaultdict(dict)
    for anchor in soup.select("a[href]", limit=MAX_ANCHORS):
        href = anchor.get("href")
        if not isinstance(href, str):
            continue
        url = _internal(base, href)
        if not url or url == base:
            continue
        path = urlsplit(url).path.rstrip("/")
        prefix, _, slug = path.rpartition("/")
        if not prefix or not slug or urlsplit(url).query:
            continue
        # Require a heading, not an arbitrary navigation/category link.
        heading = anchor.select_one("h2,h3,h4,h5") or anchor.find_parent(
            ["h2", "h3", "h4", "h5"]
        )
        if not heading:
            continue
        name = _name(heading.get_text(" ", strip=True))
        if name:
            groups[prefix].setdefault(url, name)
    for links in groups.values():
        if len(set(name.casefold() for name in links.values())) >= 2:
            yield from links.items()


def _labelled_profile(soup, profile, expected, source):
    """Match a single named profile and read only explicitly labelled fields."""
    if not expected:
        return None
    headings = []
    for heading in soup.select("h1,h2,h3,h4,h5", limit=100):
        text = heading.get_text(" ", strip=True)
        text = re.sub(
            r"\s*\((?:active|allied|honorary)\s*-\s*\d+\)$",
            "",
            text,
            flags=re.I,
        )
        if text.casefold() == expected.casefold():
            headings.append(heading)
    if len(headings) != 1:
        return None
    heading = headings[0]
    labels = re.compile(
        r"^(?:e-?mail|mobile|phone|telephone|tel|website|address|"
        r"contact persons?\(s\)|contact persons?|location)\s*:",
        re.I,
    )
    for depth, parent in enumerate(heading.parents):
        if depth >= 6 or parent.name in {"body", "html", "[document]"}:
            break
        if len(parent.get_text(" ", strip=True)) > 4000:
            break
        fields = []
        for child in parent.select("h1,h2,h3,h4,h5", limit=40):
            if child is heading:
                continue
            if not labels.match(child.get_text(" ", strip=True)):
                return None
            fields.append(child)
        if not fields:
            continue
        region = _phone_region(source)
        # A country domain alone is insufficient: corroborate with address.
        if not region and _host(source).endswith(".in"):
            for field in fields:
                text = field.get_text(" ", strip=True)
                if re.match(r"^address\s*:", text, re.I) and re.search(
                    r"\b(?:India|Delhi|Maharashtra|Karnataka|Kerala|Goa|"
                    r"Gujarat|Rajasthan|Uttar Pradesh|Tamil Nadu|Punjab|"
                    r"Himachal Pradesh|West Bengal|Bihar|Srinagar|Odisha|"
                    r"Orissa|Uttarakhand|Chhattisgarh)\b",
                    text,
                    re.I,
                ):
                    region = "IN"
                    break
        emails, phones, websites = [], [], set()
        for field in fields:
            text = field.get_text(" ", strip=True)
            if re.match(r"^e-?mail\s*:", text, re.I):
                e, _, _, _ = _contact_fields(field, profile, expected)
                emails.extend(e)
            elif re.match(r"^(?:mobile|phone|telephone|tel)\s*:", text, re.I):
                for anchor in field.select('a[href^="tel:"]', limit=10):
                    raw = unquote(anchor["href"][4:].split(";", 1)[0])
                    if re.fullmatch(r"/[0-9]+", raw):
                        raw = raw[1:]
                    number = normalize_phone_number(raw, region)
                    if number:
                        phones.append(number)
                phones.extend(extract_phone_numbers(text, region=region))
            elif re.match(r"^website\s*:", text, re.I):
                for anchor in field.select("a[href]", limit=10):
                    website = _external(profile, anchor["href"])
                    if website:
                        websites.add(website)
        if emails or phones or len(websites) == 1:
            return DirectoryCandidate(
                expected,
                next(iter(websites)) if len(websites) == 1 else None,
                source,
                None,
                tuple(dict.fromkeys(emails))[:10],
                tuple(dict.fromkeys(phones))[:10],
                profile,
            )
    return None


def _structured_profile(soup, profile, expected, source):
    """Read a matching top-level business record and its bounded contact card."""
    if not expected:
        return None
    matches = []
    for script in soup.find_all("script", type="application/ld+json", limit=20):
        raw = script.string
        if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_JSONLD_BYTES:
            continue
        try:
            item = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        if not isinstance(item, dict) or not (_types(item) & _ORGANIZATION_TYPES):
            continue
        name, url = item.get("name"), item.get("url")
        if not isinstance(name, str) or not isinstance(url, str):
            continue
        if name.casefold() == expected.casefold() and url.rstrip("/") == profile.rstrip(
            "/"
        ):
            matches.append(item)
    if len(matches) != 1:
        return None
    item = matches[0]
    emails = extract_emails(item.get("email", ""))
    address = None
    region = None
    postal = item.get("address")
    if isinstance(postal, dict):
        country = postal.get("addressCountry")
        if isinstance(country, str) and re.fullmatch(r"[A-Z]{2}", country):
            region = country
        address = _address_text(
            ", ".join(
                postal[k]
                for k in (
                    "streetAddress",
                    "addressLocality",
                    "addressRegion",
                    "postalCode",
                    "addressCountry",
                )
                if isinstance(postal.get(k), str)
            )
        )
    phones = []
    raw_phone = item.get("telephone")
    if isinstance(raw_phone, str) and len(raw_phone) <= 80:
        number = normalize_phone_number(raw_phone, region)
        if number:
            phones.append(number)
    websites = set()
    # A matching card heading must link to this exact profile, not a related firm.
    for heading in soup.select("h1,h2,h3", limit=100):
        link = heading.select_one("a[href]")
        if (
            not link
            or heading.get_text(" ", strip=True).casefold() != expected.casefold()
        ):
            continue
        href = _internal(profile, link["href"])
        if not href or href.rstrip("/") != profile.rstrip("/"):
            continue
        for depth, parent in enumerate(heading.parents):
            if depth >= 6 or parent.name in {"body", "html", "[document]"}:
                break
            if len(parent.select("h1,h2,h3,h4,h5", limit=2)) != 1:
                break
            if len(parent.get_text(" ", strip=True)) > 3000:
                break
            for field in parent.select("p", limit=30):
                if field.select_one('i[class*="telephone"], i[class*="phone"]'):
                    phones.extend(
                        extract_phone_numbers(
                            field.get_text(" ", strip=True), region=region
                        )
                    )
                if field.select_one('i[class*="geo-alt"], i[class*="map-marker"]'):
                    address = _address_text(field.get_text(" ", strip=True)) or address
            if phones and address:
                break
    # Only accept a URL in a text line explicitly prefixed by this exact business
    # and its structured category. Never scan arbitrary page text for websites.
    category = item.get("additionalType")
    if isinstance(category, str) and category:
        prefix = f"{expected}, {category}, "
        for paragraph in soup.select("p", limit=150):
            text = paragraph.get_text(" ", strip=True)
            if text.casefold().startswith(prefix.casefold()):
                match = re.match(r"https?://[^\s,<>]+", text[len(prefix) :], re.I)
                if match:
                    website = _external(profile, match.group())
                    if website:
                        websites.add(website)
    if not (emails or phones or address or websites):
        return None
    return DirectoryCandidate(
        expected,
        next(iter(websites)) if len(websites) == 1 else None,
        source,
        address,
        tuple(dict.fromkeys(emails))[:10],
        tuple(dict.fromkeys(phones))[:10],
        profile,
    )


def _tec_listing_url(url):
    return _host(url) == "tourismexportcouncil.org.nz" and bool(
        re.fullmatch(
            r"/member-type/inbound-member(?:/page/[0-9]{1,6})?/?",
            urlsplit(url).path,
        )
    )


def _tec_profile(soup, profile, expected, source):
    """Read only the named member's explicit business fields."""
    if not expected or not re.fullmatch(
        r"/member_listing/[^/]+/?", urlsplit(profile).path
    ):
        return None
    headings = soup.select("#content .post h1.listing-heading", limit=2)
    if len(headings) != 1:
        return None
    heading = headings[0]
    name = _name(heading.get_text(" ", strip=True))
    if not name or name.casefold() != expected.casefold():
        return None
    card = heading.find_parent("div", class_="post")
    if card is None or len(card.select("h1", limit=2)) != 1:
        return None
    fields = defaultdict(list)
    for row in card.select(".listing, .listing-top", limit=100):
        label = row.find("label", recursive=False)
        detail = row.find("div", class_="listing-detail", recursive=False)
        if label is not None and detail is not None:
            key = label.get_text(" ", strip=True).rstrip(":").casefold()
            fields[key].append(detail)
    region = None
    if len(fields["country"]) == 1:
        if fields["country"][0].get_text(" ", strip=True).casefold() == "new zealand":
            region = "NZ"
    address = None
    if len(fields["physical address"]) == 1:
        address = _address_text(fields["physical address"][0].get_text(" ", strip=True))
    phones = []
    for key in ("phone", "telephone", "mobile", "nz freephone"):
        for field in fields[key]:
            phones.extend(
                extract_phone_numbers(field.get_text(" ", strip=True), region=region)
            )
    emails = []
    for link in card.select('.listing-contact-link a[href^="mailto:"]', limit=10):
        emails.extend(extract_emails(unquote(link["href"][7:].split("?", 1)[0])))
    websites = set()
    links = list(card.select(".listing-website-link a[href]", limit=10))
    for field in fields["website"]:
        links.extend(field.select("a[href]", limit=10))
    for link in links:
        website = _external(profile, link["href"])
        if website:
            websites.add(website)
    website = next(iter(websites)) if len(websites) == 1 else None
    if not (website or address or emails or phones):
        return None
    return DirectoryCandidate(
        name,
        website,
        source,
        address,
        tuple(dict.fromkeys(emails))[:10],
        tuple(dict.fromkeys(phones))[:10],
        profile,
    )


def _profile_candidate(soup, profile: str, expected: str | None, source: str):
    """Require identity agreement and business evidence in a bounded scope."""
    if _tec_listing_url(source):
        return _tec_profile(soup, profile, expected, source)
    labelled = _labelled_profile(soup, profile, expected, source)
    if labelled:
        return labelled
    headings = soup.select("h1,h2,h3", limit=100)
    for heading in headings:
        name = _name(heading.get_text(" ", strip=True))
        if not name or (expected and name.casefold() != expected.casefold()):
            continue
        if not expected and heading.name != "h1":
            continue
        for depth, parent in enumerate(heading.parents):
            if depth >= 8 or parent.name in {"html", "body"}:
                break
            # A bare HTML fragment can have a top-level heading and contacts.
            # Never widen a nested heading's scope to the entire document.
            if parent.name == "[document]" and heading.parent is not parent:
                break
            if len(parent.get_text(" ", strip=True)) > 6000:
                break
            # Never attribute contacts from another listing to this company.
            if len(parent.select("h1,h2", limit=2)) > 1:
                break
            if any(
                child is not heading
                for child in parent.select("h3 a,h4 a,h5 a,a h3,a h4,a h5", limit=20)
            ):
                break
            # Plain linked related-business lists may have no headings at all.
            # Reject this scope rather than attaching another firm's contacts.
            links = parent.select("a[href]", limit=51)
            if len(links) > 50:
                break
            if any(
                other.rstrip("/") != profile.rstrip("/")
                for link in links
                if (
                    other := _profile_link(
                        profile, link["href"], link.get_text(" ", strip=True)
                    )
                )
            ):
                break
            emails, phones, address, website = _contact_fields(
                parent, profile, name, region=_phone_region(source)
            )
            if not (website or emails or phones or address):
                continue
            return DirectoryCandidate(
                name, website, source, address, emails, phones, profile
            )
    return _structured_profile(soup, profile, expected, source)


def _reviewed_listing(soup, base, source):
    """Restrict observed directory layouts to their own member records.

    A recognized but empty layout must not fall back to promotional links.
    Profile links are observed, not generated, and remain subject to the
    existing same-origin URL checks and identity verification.
    """
    key = (_host(base), urlsplit(base).path.rstrip("/"))
    if _tec_listing_url(base):
        profiles = {}
        for card in soup.select("#content .post.listing-archive", limit=MAX_ANCHORS):
            links = card.select("h3 > a[href]", limit=2)
            if len(links) != 1:
                continue
            link = links[0]
            name = _name(link.get_text(" ", strip=True))
            profile = _internal(base, link["href"])
            if (
                name
                and profile
                and re.fullmatch(r"/member_listing/[^/]+/?", urlsplit(profile).path)
                and not urlsplit(profile).query
            ):
                profiles.setdefault(profile, name)
            if len(profiles) >= MAX_PROFILES:
                break
        return [], profiles
    if key == ("taasl.lk", "/members-directory"):
        rows = []
        for row in soup.select(
            "#tam-results .tam-wrapper > .tam-row", limit=MAX_ANCHORS
        ):
            fields = row.select(".tam-name", limit=2)
            if len(fields) != 1:
                continue
            field = fields[0]
            name = _name(field.get_text(" ", strip=True))
            sibling = field.find_next_sibling()
            address = (
                _address_text(sibling.get_text(" ", strip=True))
                if sibling is not None and sibling.name == "div"
                else None
            )
            if name and address and any(c.isalpha() for c in address):
                rows.append(
                    DirectoryCandidate(name, None, source, address, evidence_url=base)
                )
        return rows, {}
    if key == ("satsa.co.za", "/membership-directory/corporate"):
        profiles = {}
        for card in soup.select(".membership-listing-content", limit=MAX_ANCHORS):
            links = card.select(".membership-listing-title h2 a[href]", limit=2)
            if len(links) != 1:
                continue
            link = links[0]
            name = _name(link.get_text(" ", strip=True))
            href = link.get("href", "")
            if (
                not name
                or not isinstance(href, str)
                or not re.fullmatch(
                    r"/membership-directory/corporate/[0-9]{1,12}#page-member-ajax",
                    href,
                )
            ):
                continue
            profile = _internal(base, href.split("#", 1)[0])
            if profile:
                profiles.setdefault(profile, name)
            if len(profiles) >= MAX_PROFILES:
                break
        return [], profiles
    if key in {
        ("kcta.co.ke", "/tour-operators"),
        ("atta.or.th", "/members-directory"),
        ("atta.or.th", "/member-directory-2"),
        ("tourismexportcouncil.org.nz", "/members/inbound-members"),
    }:
        # Reviewed captures contain no member rows. Do not promote navigation,
        # sponsors or association links. Permit structured records if the page
        # subsequently changes to a recognized layout.
        return list(_semantic_records(soup, base, source)), {}
    return None


def discover_generic(
    source: str,
    fetch: Callable[[str], str],
    limit: int,
    *,
    fetch_profile: Callable[[str], str | None] | None = None,
    fetch_next: Callable[[str], str | None] | None = None,
    pagination_warnings: list[str] | None = None,
    requests_stopped: Callable[[], bool] | None = None,
    stats: GenericDiscoveryStats | None = None,
):
    """Follow bounded same-directory pagination and same-origin profiles."""
    validate_public_directory_url(source)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid result limit")
    candidates = []
    seen = set()
    seen_addresses = set()
    listing_visited = set()
    listing_bodies = set()
    profile_visited = set()
    profiles = {}
    semantic_profiles = {}
    stats = stats if stats is not None else GenericDiscoveryStats()
    stopped = False
    profile_fetch = fetch_profile or fetch
    next_fetch = fetch_next or fetch

    def warn(message):
        if pagination_warnings is not None and message not in pagination_warnings:
            pagination_warnings.append(message)

    def halted():
        return stopped or (requests_stopped is not None and requests_stopped())

    def add(name, website, candidate=None, *, evidence=None):
        if not name or len(candidates) >= limit:
            return
        candidate = candidate or DirectoryCandidate(
            name, website, source, evidence_url=evidence
        )
        if not website and not (
            candidate.emails or candidate.phone_numbers or candidate.address
        ):
            return
        key = (
            name.casefold(),
            _host(website) if website else "",
            ()
            if website
            else (candidate.address, candidate.emails, candidate.phone_numbers),
        )
        address_key = (
            (name.casefold(), " ".join(candidate.address.casefold().split()))
            if candidate.address
            else None
        )
        if key in seen or (address_key is not None and address_key in seen_addresses):
            return
        seen.add(key)
        if address_key is not None:
            seen_addresses.add(address_key)
        candidates.append(candidate)

    def read_profile(profile):
        if (
            halted()
            or profile in listing_visited
            or profile in profile_visited
            or len(profile_visited) >= MAX_PROFILES
        ):
            return None
        profile_visited.add(profile)
        stats.profiles_attempted += 1
        html = profile_fetch(profile)
        if html is None:
            stats.profiles_unavailable += 1
            return None
        try:
            detail, _, _ = _page(html, keep_profile_schema=True)
        except DirectoryChallengeError:
            stats.profiles_unavailable += 1
            raise
        return detail

    def match_profile(detail, profile, name):
        candidate = _profile_candidate(detail, profile, name, source)
        if candidate is None:
            stats.profiles_unmatched += 1
        else:
            stats.profiles_resolved += 1
        return candidate

    def resolve_profiles():
        # Resolve each page's inferred profiles before advancing: enough valid
        # results should stop both listing and profile requests immediately.
        for profile, name in profiles.items():
            if (
                halted()
                or len(candidates) >= limit
                or len(profile_visited) >= MAX_PROFILES
            ):
                break
            detail = read_profile(profile)
            if detail is None:
                continue
            candidate = match_profile(detail, profile, name)
            if candidate:
                add(candidate.name, candidate.website, candidate)

    url = source
    for _ in range(MAX_LISTINGS):
        if halted() or not url or url in listing_visited or len(candidates) >= limit:
            break
        if url in profile_visited:
            warn("Directory pagination stopped: listing URL already fetched.")
            break
        first = not listing_visited
        listing_visited.add(url)
        html = fetch(url) if first else next_fetch(url)
        if html is None:
            if first:
                raise ValueError("Directory listing could not be fetched")
            warn("Directory pagination stopped: a later page could not be fetched.")
            stopped = True
            break
        stats.listing_pages_fetched += 1
        fingerprint = hashlib.sha256(html.encode("utf-8")).digest()
        if fingerprint in listing_bodies:
            warn("Directory pagination stopped: repeated listing content.")
            break
        listing_bodies.add(fingerprint)
        try:
            soup, next_url, structured = _page(html, structured_base=url)
        except DirectoryChallengeError:
            if first:
                raise
            warn("Directory pagination stopped: browser verification required.")
            stopped = True
            break
        reviewed = _reviewed_listing(soup, url, source)
        if reviewed is not None:
            rows, reviewed_profiles = reviewed
            for candidate in rows:
                add(candidate.name, candidate.website, candidate)
                if len(candidates) >= limit:
                    break
            for profile, name in reviewed_profiles.items():
                if len(profiles) >= MAX_PROFILES:
                    break
                profiles.setdefault(profile, name)
            try:
                resolve_profiles()
            except DirectoryChallengeError:
                warn("Profile discovery stopped: browser verification required.")
                stopped = True
                break
            url = next_url
            continue
        semantic_found = False
        for candidate in _semantic_records(soup, url, source, semantic_profiles):
            semantic_found = True
            add(candidate.name, candidate.website, candidate)
            if len(candidates) >= limit:
                break
        if not semantic_found:
            for candidate in _direct_candidates(soup, url, source):
                add(candidate.name, candidate.website, candidate)
                if len(candidates) >= limit:
                    break
            for profile, name in _profile_groups(soup, url):
                if len(profiles) >= MAX_PROFILES:
                    break
                if profile not in listing_visited:
                    profiles.setdefault(profile, name)
            for anchor in soup.select("a[href]", limit=MAX_ANCHORS):
                if len(candidates) >= limit:
                    break
                href = anchor.get("href")
                if not isinstance(href, str):
                    continue
                if "sponsored" in {
                    str(value).casefold() for value in anchor.get("rel", [])
                }:
                    continue
                label = anchor.get_text(" ", strip=True)
                if label.casefold() in {
                    "directions",
                    "get directions",
                    "show phone number",
                }:
                    continue
                text = _name(label)
                website = _external(url, href)
                if website:
                    name = (
                        _context(anchor)
                        or _repeated_card_name(anchor, url, website)
                        or text
                    )
                    if not name and label.lower().startswith(
                        ("https://", "http://", "www.")
                    ):
                        visible = label if "://" in label else f"https://{label}"
                        try:
                            if _host(visible) == _host(website):
                                name = _host(website)
                        except ValueError:
                            pass
                    add(name, website, evidence=url)
                else:
                    profile = _profile_link(url, href, text or "")
                    if (
                        profile
                        and profile not in listing_visited
                        and text
                        and not urlsplit(profile).query
                        and len(profiles) < MAX_PROFILES
                    ):
                        profiles.setdefault(profile, _context(anchor) or text)
            for name, website in structured:
                add(name, website, evidence=url)
            try:
                resolve_profiles()
            except DirectoryChallengeError:
                warn("Profile discovery stopped: browser verification required.")
                stopped = True
                break
        url = next_url
    else:
        if not halted() and url and len(candidates) < limit:
            warn("Directory pagination stopped: listing page limit reached.")

    # Enrich already discovered address-only rows even at the requested limit.
    # Retain listing provenance whenever the profile does not confirm identity.
    if fetch_profile is not None and not halted():
        for index, original in enumerate(candidates):
            if halted() or len(profile_visited) >= MAX_PROFILES:
                break
            profile = semantic_profiles.get((original.name, original.address))
            if (
                not profile
                or original.website
                or original.emails
                or original.phone_numbers
            ):
                continue
            try:
                detail = read_profile(profile)
            except DirectoryChallengeError:
                warn("Profile enrichment stopped: browser verification required.")
                stopped = True
                break
            if detail is None:
                continue
            enriched = match_profile(detail, profile, original.name)
            if enriched and (
                enriched.website or enriched.emails or enriched.phone_numbers
            ):
                candidates[index] = DirectoryCandidate(
                    original.name,
                    enriched.website,
                    source,
                    original.address,
                    enriched.emails,
                    enriched.phone_numbers,
                    profile,
                )
    queued = set(profiles) | set(semantic_profiles.values())
    stats.profile_links_queued = len(queued)
    stats.profiles_not_attempted = len(queued - profile_visited)
    if len(candidates) < limit and len(profile_visited) >= MAX_PROFILES:
        warn("Directory profile discovery stopped: profile request limit reached.")
    if stats.profiles_unavailable:
        warn(
            f"{stats.profiles_unavailable} directory profile(s) could not be fetched; "
            "unverified profile-only entries were not promoted to leads."
        )
    if stats.profiles_unmatched:
        warn(
            f"{stats.profiles_unmatched} directory profile(s) lacked matching "
            "business evidence."
        )
    if halted() and stats.profiles_not_attempted:
        warn(
            f"{stats.profiles_not_attempted} queued profile(s) were not attempted "
            "after directory requests stopped."
        )
    return candidates
