import os

from scripts.run_worker import load_worker_directory_environment
from src.lead_intelligence.models.directory_request import DirectoryRequest


def test_worker_loads_only_directory_settings_from_env_file(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "BLI_GENERIC_DIRECTORIES=0\n"
        'BLI_HTML_DIRECTORIES={"https://example.org/members":"div.members a.member"}\n'
        "SERPER_API_KEY=not-loaded-by-this-helper\n",
        encoding="utf-8",
    )
    for name in (
        "BLI_GENERIC_DIRECTORIES",
        "BLI_HTML_DIRECTORIES",
        "SERPER_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)

    load_worker_directory_environment(env_file)

    assert os.environ["BLI_GENERIC_DIRECTORIES"] == "0"
    assert os.environ["BLI_HTML_DIRECTORIES"] == (
        '{"https://example.org/members":"div.members a.member"}'
    )
    assert "SERPER_API_KEY" not in os.environ
    assert DirectoryRequest("https://example.org/members").directory_url == (
        "https://example.org/members"
    )


def test_process_directory_settings_override_env_file(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "BLI_GENERIC_DIRECTORIES=1\n"
        'BLI_HTML_DIRECTORIES={"https://example.org/members":"div.members a.member"}\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("BLI_GENERIC_DIRECTORIES", "0")
    monkeypatch.setenv("BLI_HTML_DIRECTORIES", "{}")

    load_worker_directory_environment(env_file)

    assert os.environ["BLI_GENERIC_DIRECTORIES"] == "0"
    assert os.environ["BLI_HTML_DIRECTORIES"] == "{}"


def test_worker_loads_generic_directory_opt_in_from_env_file(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("BLI_GENERIC_DIRECTORIES=1\n", encoding="utf-8")
    monkeypatch.delenv("BLI_GENERIC_DIRECTORIES", raising=False)
    monkeypatch.delenv("BLI_HTML_DIRECTORIES", raising=False)

    load_worker_directory_environment(env_file)

    assert DirectoryRequest("https://directory.example.org/members").directory_url == (
        "https://directory.example.org/members"
    )
