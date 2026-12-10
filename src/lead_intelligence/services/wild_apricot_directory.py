"""Safely parse Wild Apricot responses without network or code execution."""

import json
import re
from dataclasses import dataclass
from html import unescape
from urllib.parse import urlsplit

from src.lead_intelligence.services.directory_discovery import (
    DirectoryCandidate,
    _candidate_url,
    _host,
)

MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_DEPTH = 24
_PREFIX = "while(1);"
_TOKEN = re.compile(
    r"\s*(?:(?P<string>'(?:[^'\\\x00-\x1f]|\\.)*'|"
    r'"(?:[^"\\\x00-\x1f]|\\.)*")|'
    r"(?P<integer>-?(?:0|[1-9][0-9]*))|"
    r"(?P<identifier>[A-Za-z_$][A-Za-z0-9_$]*)|"
    r"(?P<punct>[{}\[\],:]))",
    re.ASCII,
)
_SPACE = re.compile(r"\s*", re.ASCII)
_ESCAPE = re.compile(r"\\(?:u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|.)")


@dataclass(frozen=True, slots=True)
class WildApricotPreview:
    total_count: int
    parsed_count: int
    candidates: list[DirectoryCandidate]
    warnings: tuple[str, ...] = ()
    diagnostics: dict[str, int | dict[str, int]] | None = None


def _decode_string(token: str) -> str:
    def replace(match: re.Match[str]) -> str:
        value = match.group()[1:]
        if value.startswith(("u", "x")) and len(value) in (3, 5):
            return chr(int(value[1:], 16))
        escapes = {
            "'": "'",
            '"': '"',
            "\\": "\\",
            "/": "/",
            "n": "\n",
            "r": "\r",
            "t": "\t",
            "b": "\b",
            "f": "\f",
        }
        if value not in escapes:
            raise ValueError("Unsupported string escape")
        return escapes[value]

    decoded = _ESCAPE.sub(replace, token[1:-1])
    # Combine valid UTF-16 surrogate pairs and reject lone surrogates.
    return decoded.encode("utf-16-le", errors="surrogatepass").decode("utf-16-le")


class _LiteralParser:
    """Accept only objects, arrays, strings, integers, booleans and null."""

    def __init__(self, text: str):
        self.text = text
        self.pos = 0
        self.token: tuple[str, str] | None = None
        self.advance()

    def advance(self) -> None:
        self.pos = _SPACE.match(self.text, self.pos).end()
        if self.pos == len(self.text):
            self.token = None
            self.pos = len(self.text)
            return
        match = _TOKEN.match(self.text, self.pos)
        if match is None or match.lastgroup is None:
            raise ValueError("Unsupported directory literal")
        self.pos = match.end()
        self.token = (match.lastgroup, match.group(match.lastgroup))

    def take(self, value: str) -> bool:
        if self.token == ("punct", value):
            self.advance()
            return True
        return False

    def expect(self, value: str) -> None:
        if not self.take(value):
            raise ValueError("Malformed directory literal")

    def parse(self):
        result = self.value(0)
        if self.token is not None:
            raise ValueError("Unexpected trailing directory data")
        return result

    def value(self, depth: int):
        if depth > MAX_DEPTH or self.token is None:
            raise ValueError("Invalid directory literal depth or value")
        if self.take("{"):
            result = {}
            if self.take("}"):
                return result
            while True:
                if self.token is None or self.token[0] not in ("identifier", "string"):
                    raise ValueError("Invalid directory object key")
                kind, raw = self.token
                key = _decode_string(raw) if kind == "string" else raw
                self.advance()
                self.expect(":")
                if key in result:
                    raise ValueError("Duplicate directory object key")
                result[key] = self.value(depth + 1)
                if self.take("}"):
                    return result
                self.expect(",")
        if self.take("["):
            items = []
            if self.take("]"):
                return items
            while True:
                items.append(self.value(depth + 1))
                if self.take("]"):
                    return items
                self.expect(",")
        kind, raw = self.token
        self.advance()
        if kind == "string":
            return _decode_string(raw)
        if kind == "integer" and len(raw) <= 20:
            return int(raw)
        if kind == "identifier" and raw in ("true", "false", "null"):
            return {"true": True, "false": False, "null": None}[raw]
        raise ValueError("Unsupported directory value")


def _field(row: dict, key: str) -> str:
    entries = row.get(key)
    if not isinstance(entries, list) or len(entries) != 1:
        return ""
    entry = entries[0]
    if not isinstance(entry, dict) or not isinstance(entry.get("v"), str):
        return ""
    return unescape(entry["v"]).strip()


def parse_wild_apricot_response(
    response: str, source_url: str, *, limit: int = 100
) -> WildApricotPreview:
    """Read CATO's observed listing layout; candidates are not verified ownership."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100")
    if len(response.encode("utf-8")) > MAX_RESPONSE_BYTES:
        raise ValueError("Directory response exceeds size limit")
    if not _candidate_url(source_url):
        raise ValueError("Invalid directory URL")
    text = response.lstrip()
    if not text.startswith(_PREFIX):
        raise ValueError("Missing Wild Apricot response prefix")
    try:
        outer = json.loads(text[len(_PREFIX) :])
        if not isinstance(outer, dict):
            raise ValueError("Invalid directory envelope")
        total = outer.get("TotalCount")
        inner = outer.get("JsonStructure")
        if type(total) is not int or total < 0 or not isinstance(inner, str):
            raise ValueError("Invalid directory metadata")
        data = _LiteralParser(inner).parse()
        groups = data.get("members") if isinstance(data, dict) else None
        if not isinstance(groups, list) or any(
            not isinstance(group, list) for group in groups
        ):
            raise ValueError("Unexpected directory member structure")
        # Wild Apricot may return a parallel profile-ID array after the rows.
        # It is metadata, not another page of member records.
        if len(groups) == 2 and all(type(item) is int for item in groups[1]):
            rows = groups[0]
            if len(groups[1]) != len(rows) or any(item <= 0 for item in groups[1]):
                raise ValueError("Invalid directory profile IDs")
        else:
            rows = [row for group in groups for row in group]
        if any(not isinstance(row, dict) for row in rows) or len(rows) > total:
            raise ValueError("Unexpected directory member records")
    except (ValueError, RecursionError) as exc:
        raise ValueError("Invalid Wild Apricot response") from exc

    candidates = []
    seen = set()
    for row in rows:
        name = " ".join(_field(row, "c2").split())
        website = _field(row, "c4")
        if not name or len(name) > 250 or not website or len(website) > 2048:
            continue
        if any(ord(char) < 32 or ord(char) == 127 for char in name):
            continue
        # Accept bare domains as well as www-prefixed addresses. Do not
        # interpret multi-website fields or arbitrary text as a single URL.
        try:
            if not urlsplit(website).scheme and not website.startswith(("/", "#")):
                website = "https://" + website
            website = _candidate_url(website)
        except (ValueError, UnicodeError):
            continue
        if not website or _host(website) == _host(source_url):
            continue
        key = (name.casefold(), _host(website), urlsplit(website).path.rstrip("/"))
        if key in seen:
            continue
        seen.add(key)
        candidates.append(DirectoryCandidate(name, website, source_url))
        if len(candidates) == limit:
            break
    return WildApricotPreview(total, len(rows), candidates)
