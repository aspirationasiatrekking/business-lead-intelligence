"""Parser for ECTAA's public full-members page."""

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from bs4.element import NavigableString, Tag

from src.lead_intelligence.extractors.contact_extractor import (
    extract_emails,
    extract_phone_numbers,
)
from src.lead_intelligence.services.directory_discovery import (
    MAX_HTML_BYTES,
    DirectoryCandidate,
    _candidate_url,
    _host,
)

_COUNTRY_HEADING_STYLE = re.compile(r"font-size\s*:\s*22px", re.I)


def _is_country_heading(strong: Tag) -> bool:
    spans = [*strong.select("span[style]"), *strong.find_parents("span")]
    return any(
        _COUNTRY_HEADING_STYLE.search(str(span.get("style", ""))) for span in spans
    )


def _clean_member_name(value: str) -> str | None:
    name = " ".join(value.split())
    name = re.sub(r"^\d+\s*[.)]\s*", "", name)
    if (
        2 <= len(name) <= 250
        and any(character.isalpha() for character in name)
        and not name.casefold().startswith(
            ("e-mail", "email", "web:", "website:", "tel:", "phone:")
        )
    ):
        return name
    return None


def _business_website(value: str, source_url: str) -> str | None:
    value = value.strip().rstrip(".,;)")
    if value.casefold().startswith("www."):
        value = f"https://{value}"
    try:
        website = _candidate_url(urljoin(source_url, value))
    except ValueError:
        return None
    if website is None or _host(website) == _host(source_url):
        return None
    return website


def _member_groups(module: Tag) -> tuple[list[tuple[Tag, str]], set[int]]:
    strongs = module.select("strong")
    groups = []
    skipped = set()
    index = 0
    while index < len(strongs):
        strong = strongs[index]
        index += 1
        if _is_country_heading(strong):
            continue
        parts = [strong]
        while True:
            sibling = parts[-1].next_sibling
            while isinstance(sibling, NavigableString) and not str(sibling).strip():
                sibling = sibling.next_sibling
            if not isinstance(sibling, Tag) or sibling.name != "strong":
                break
            try:
                next_index = strongs.index(sibling, index)
            except ValueError:
                break
            if _is_country_heading(sibling):
                break
            parts.append(sibling)
            skipped.add(id(sibling))
            index = next_index + 1
        name = _clean_member_name(
            " ".join(part.get_text(" ", strip=True) for part in parts)
        )
        if name:
            groups.append((strong, name))
    return groups, skipped


def _candidate_from_contacts(
    name: str,
    text_parts: list[str],
    anchors: list[tuple[str, str]],
    source_url: str,
) -> DirectoryCandidate | None:
    text = " ".join(" ".join(text_parts).split())
    emails = list(extract_emails(text))
    websites = set()
    for href, label in anchors:
        if href.casefold().startswith("mailto:"):
            emails.extend(extract_emails(href.partition(":")[2].split("?", 1)[0]))
        elif label.casefold().startswith(("www.", "http://", "https://")):
            website = _business_website(href, source_url)
            if website:
                websites.add(website)
    if not websites:
        for match in re.finditer(
            r"\b(?:web|website)\s*:\s*((?:https?://|www\.)[^\s<>]+)",
            text,
            re.I,
        ):
            website = _business_website(match.group(1), source_url)
            if website:
                websites.add(website)
    phones = []
    for match in re.finditer(
        r"\b(?:tel|telephone|phone|mobile)\s*\.?\s*:\s*([\d+()./\-\s]{3,80})",
        text,
        re.I,
    ):
        phones.extend(extract_phone_numbers(match.group(1)))
    if len(websites) > 1:
        return None
    unique_emails = tuple(dict.fromkeys(emails))[:10]
    unique_phones = tuple(dict.fromkeys(phones))[:10]
    website = next(iter(websites), None)
    if website is None and not unique_emails and not unique_phones:
        return None
    return DirectoryCandidate(
        name=name,
        website=website,
        source_url=source_url,
        emails=unique_emails,
        phone_numbers=unique_phones,
        evidence_url=source_url,
    )


def _module_candidates(module: Tag, source_url: str) -> list[DirectoryCandidate]:
    groups, skipped = _member_groups(module)
    if not groups:
        return []

    starts = {id(marker): name for marker, name in groups}
    current_name = None
    text_parts = []
    anchors = []
    candidates = []

    def finish() -> None:
        if current_name is None:
            return
        candidate = _candidate_from_contacts(
            current_name, text_parts, anchors, source_url
        )
        if candidate is not None:
            candidates.append(candidate)

    for node in module.descendants:
        if isinstance(node, Tag) and node.name == "strong":
            node_id = id(node)
            if node_id in starts:
                finish()
                current_name = starts[node_id]
                text_parts = []
                anchors = []
            if node_id in skipped or node_id in starts or _is_country_heading(node):
                continue
        if isinstance(node, NavigableString):
            if current_name is not None and not node.find_parent("strong"):
                text_parts.append(str(node))
        elif (
            isinstance(node, Tag)
            and node.name == "a"
            and current_name is not None
            and isinstance(node.get("href"), str)
        ):
            anchors.append((node["href"], node.get_text(" ", strip=True)))
    finish()
    return candidates


def parse_ectaa_members(
    html: str, source_url: str, *, limit: int = 100
) -> list[DirectoryCandidate]:
    """Extract explicitly named association records from ECTAA's static page."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100")
    if len(html.encode("utf-8")) > MAX_HTML_BYTES:
        raise ValueError("Directory HTML exceeds size limit")

    soup = BeautifulSoup(html, "html.parser")
    if soup.select_one('[rel~="next"]') is not None:
        raise ValueError("Paginated ECTAA member pages are not supported")
    for element in soup(["script", "style", "template", "nav", "footer", "header"]):
        element.decompose()

    candidates = []
    seen = set()
    for block in soup.select(".row.blok"):
        if block.find_parent(class_="blok"):
            continue
        for module in block.select(".moduleTextContent"):
            for candidate in _module_candidates(module, source_url):
                key = (candidate.name.casefold(), candidate.website)
                if key in seen:
                    continue
                seen.add(key)
                candidates.append(candidate)
                if len(candidates) >= limit:
                    return candidates
    return candidates
