from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql

from src.lead_intelligence.database.exceptions import (
    PersistenceConflictError,
    PersistenceValidationError,
)
from src.lead_intelligence.database.repositories.directory import DirectoryRepository
from src.lead_intelligence.models.directory_request import (
    CATO_DIRECTORY,
    DirectoryRequest,
)


@pytest.mark.parametrize("suffix", ["", "/", "  "])
def test_directory_normalization(suffix):
    assert DirectoryRequest(CATO_DIRECTORY + suffix).directory_url == CATO_DIRECTORY


@pytest.mark.parametrize(
    "url",
    [
        None,
        "http://www.cato.travel/our-members",
        CATO_DIRECTORY + "?x=1",
        CATO_DIRECTORY + "#x",
        "https://localhost/",
        "https://example.com/",
    ],
)
def test_unsupported_directory(url):
    with pytest.raises(ValueError):
        DirectoryRequest(url)


@pytest.mark.parametrize("limit", [0, 101, True, 1.0, "5"])
def test_invalid_limit(limit):
    with pytest.raises(ValueError):
        DirectoryRequest(CATO_DIRECTORY, limit)


def repository_with_parent():
    session = Mock()
    parent = Mock(id=uuid4())
    session.execute.return_value.scalar_one.return_value = parent
    return DirectoryRepository(session), session, parent


def test_submit_new_directory():
    repository, session, parent = repository_with_parent()
    session.scalar.side_effect = [None, None]
    job = repository.submit(DirectoryRequest(CATO_DIRECTORY, 5))
    assert job.query_id == parent.id
    assert job.max_results == 5
    assert job.status == "queued"
    statements = [call.args[0] for call in session.execute.call_args_list]
    sql = [str(s.compile(dialect=postgresql.dialect())) for s in statements]
    assert "ON CONFLICT ON CONSTRAINT uq_search_queries_directory_url" in sql[0]
    assert "FOR UPDATE" in sql[1]
    session.add.assert_called_once_with(job)
    session.flush.assert_called_once()
    session.commit.assert_not_called()


@pytest.mark.parametrize("refetch", [False, True])
def test_active_job_blocks_submission(refetch):
    repository, session, _ = repository_with_parent()
    session.scalar.return_value = uuid4()
    with pytest.raises(PersistenceConflictError, match="active job"):
        repository.submit(DirectoryRequest(CATO_DIRECTORY), refetch=refetch)
    session.add.assert_not_called()


def test_history_requires_confirmation():
    repository, session, _ = repository_with_parent()
    session.scalar.side_effect = [None, uuid4()]
    with pytest.raises(PersistenceConflictError, match="confirm refetch"):
        repository.submit(DirectoryRequest(CATO_DIRECTORY))
    session.add.assert_not_called()


def test_confirmed_refetch():
    repository, session, parent = repository_with_parent()
    session.scalar.return_value = None
    job = repository.submit(DirectoryRequest(CATO_DIRECTORY), refetch=True)
    assert job.query_id == parent.id
    session.scalar.assert_called_once()


def test_invalid_refetch_does_not_access_database():
    repository, session, _ = repository_with_parent()
    with pytest.raises(PersistenceValidationError):
        repository.submit(DirectoryRequest(CATO_DIRECTORY), refetch="yes")
    session.execute.assert_not_called()


def test_find_query_uses_canonical_url():
    repository, session, _ = repository_with_parent()
    repository.find_query(DirectoryRequest(CATO_DIRECTORY + "/"))
    query = session.scalar.call_args.args[0].compile(dialect=postgresql.dialect())
    assert CATO_DIRECTORY in query.params.values()
    assert "website_directory" in query.params.values()
