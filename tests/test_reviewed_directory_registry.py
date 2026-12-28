"""Pure configuration and admission tests, with no DNS/network calls."""

import json

import pytest

from src.lead_intelligence.models.directory_request import (
    CATO_DIRECTORY,
    CONFIG_NAME,
    ECTAA_DIRECTORY,
    DirectoryRequest,
    UnapprovedDirectoryURL,
    approved_directory_urls,
    html_directory_registry,
)
from src.lead_intelligence.services.contact_relevance import prioritize_website_emails

SOURCE = "https://association.example.org/members"


def test_default_contains_built_in_directories_only(monkeypatch):
    monkeypatch.delenv(CONFIG_NAME, raising=False)
    assert approved_directory_urls() == (CATO_DIRECTORY, ECTAA_DIRECTORY)
    assert DirectoryRequest(CATO_DIRECTORY + "/").directory_url == CATO_DIRECTORY
    assert DirectoryRequest(ECTAA_DIRECTORY).directory_url == ECTAA_DIRECTORY
    with pytest.raises(ValueError, match="Unsupported"):
        DirectoryRequest(SOURCE)


def test_unknown_directory_is_typed_as_unapproved(monkeypatch):
    monkeypatch.delenv("BLI_GENERIC_DIRECTORIES", raising=False)
    monkeypatch.delenv(CONFIG_NAME, raising=False)

    with pytest.raises(UnapprovedDirectoryURL):
        DirectoryRequest("https://membership.adventuretravel.biz/directory")


def test_configured_directory_exact_match(monkeypatch):
    monkeypatch.setenv(CONFIG_NAME, json.dumps({SOURCE: "div.members a.member"}))
    assert approved_directory_urls() == (CATO_DIRECTORY, ECTAA_DIRECTORY, SOURCE)
    assert DirectoryRequest(SOURCE, 5).directory_url == SOURCE
    for url in (SOURCE + "/", SOURCE + "?x=1", SOURCE + "#fragment"):
        with pytest.raises(ValueError):
            DirectoryRequest(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://association.example.org/members",
        "https://localhost/members",
        "https://127.0.0.1/members",
        "https://[::1]/members",
        "https://host.internal/members",
        "https://association.example.org:443/members",
        "https://user@association.example.org/members",
        "https://association.example.org/members?x=1",
        "https://association.example.org/members#x",
        "https://association.example.org/../members",
        "https://association.example.org/%2e%2e/members",
        "https://association.example.org//members",
        "https://association.example.org/",
        "https://association.example.org/\nmembers",
        CATO_DIRECTORY,
        CATO_DIRECTORY + "/",
        ECTAA_DIRECTORY,
        ECTAA_DIRECTORY + "/",
    ],
)
def test_invalid_operator_urls_fail_closed(monkeypatch, url):
    monkeypatch.setenv(CONFIG_NAME, json.dumps({url: "a.member"}))
    with pytest.raises(ValueError):
        html_directory_registry()


@pytest.mark.parametrize(
    "selector", [None, "", "a", "a:has(*)", "a.member, a.sponsor", "*", "a" * 201]
)
def test_unbounded_or_invalid_selectors_rejected(monkeypatch, selector):
    monkeypatch.setenv(CONFIG_NAME, json.dumps({SOURCE: selector}))
    with pytest.raises(ValueError):
        html_directory_registry()


@pytest.mark.parametrize("raw", ["{", "[]", "null"])
def test_invalid_registry(monkeypatch, raw):
    monkeypatch.setenv(CONFIG_NAME, raw)
    with pytest.raises(ValueError):
        html_directory_registry()


def test_registry_size_limit(monkeypatch):
    entries = {f"https://site{i}.example.org/members": "a.member" for i in range(21)}
    monkeypatch.setenv(CONFIG_NAME, json.dumps(entries))
    with pytest.raises(ValueError):
        html_directory_registry()


def test_contact_ranking_is_stable_and_lossless():
    original = [
        "compliance@other.org",
        "info@agency.example.org",
        "booking@notagency.example.org",
        "sales@eu.agency.example.org",
        "help@agency.example.net",
    ]
    ranked = prioritize_website_emails("https://www.agency.example.org", original)
    assert ranked == [original[i] for i in (1, 3, 0, 2, 4)]
    assert original[0] == "compliance@other.org"
    assert prioritize_website_emails(None, original) == original


def test_oversized_registry(monkeypatch):
    monkeypatch.setattr(
        "os.getenv",
        lambda key, default=None: "x" * 50001 if key == CONFIG_NAME else default,
    )

    with pytest.raises(ValueError):
        html_directory_registry()
