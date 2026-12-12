"""End-to-end PDF report generation (Milestone 6 plan, Part T, subtask T1).
Every other test touching report generation mocks at least one of
report_rendering/executive_summary/the DB (see test_report_service.py's
own `collaborators` fixture and test_executive_summary.py) - this is the
one place the real chain (real Postgres via pg_container, real
report_rendering.py Jinja2/WeasyPrint, real ReportService orchestration)
runs wired together, with only the actual network call to an LLM stubbed
at the `ChatOllama` boundary executive_summary.py itself imports.

db_manager is imported by name into each service module at import time
(see tests/integration/api/conftest.py's own docstring on this), so each
module ReportService's call graph touches - report_service, project_
service, target_service, vulnerability_service - needs its own
monkeypatch to pg_container rather than patching
src.core.database_manager.db_manager once."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core import executive_summary
from src.schemas.project_scheme import AuthorizationAcknowledgment, Project, ProjectScope
from src.schemas.target_scheme import Target
from src.schemas.vulnerability_scheme import Vulnerability
from src.services.report_service import ReportService

VALID_CVSS4_VECTOR = "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:H/SC:N/SI:N/SA:N"
OTHER_CVSS4_VECTOR = "CVSS:4.0/AV:L/AC:L/AT:N/PR:L/UI:N/VC:L/VI:L/VA:N/SC:N/SI:N/SA:N"


@pytest.fixture
def real_db(pg_container, monkeypatch):
    """Points every service module ReportService's call graph touches at
    the real testcontainers Postgres-backed db_manager, instead of each
    module's own unpatched, unreachable production singleton."""
    monkeypatch.setattr("src.services.report_service.db_manager", pg_container)
    monkeypatch.setattr("src.services.project_service.db_manager", pg_container)
    monkeypatch.setattr("src.services.target_service.db_manager", pg_container)
    monkeypatch.setattr("src.services.vulnerability_service.db_manager", pg_container)
    return pg_container


@pytest.fixture
def mocked_chat_ollama(monkeypatch):
    """The one legitimate mock in this test - the real network call to an
    LLM, stubbed at exactly the name executive_summary.py itself calls
    (same convention as test_executive_summary.py)."""
    fake_response = MagicMock()
    fake_response.content = "Overall, the engagement found one notable issue."

    fake_llm = MagicMock()
    fake_llm.ainvoke = AsyncMock(return_value=fake_response)
    chat_ollama_mock = MagicMock(return_value=fake_llm)
    monkeypatch.setattr(executive_summary, "ChatOllama", chat_ollama_mock)
    return fake_llm


def _seed_project_with_target_and_vulnerabilities(real_db, *, reporting_model_name: str):
    project = real_db.add_project(
        Project(name="Acme Corp Pentest"),
        ProjectScope(host_range="10.0.0.0/24", port_range_start=1, port_range_end=1024),
    )

    settings = real_db.get_project_settings(project.id)
    settings.reporting_model_name = reporting_model_name
    real_db.update_project_settings(settings)

    real_db.add_authorization_acknowledgment(
        AuthorizationAcknowledgment(
            project_id=project.id,
            acknowledged_by="alice",
            description="Authorized for the Milestone 6 engagement.",
            acknowledged_host_range="10.0.0.0/24",
            acknowledged_port_range_start=1,
            acknowledged_port_range_end=1024,
        )
    )

    target = real_db.add_target(
        Target(
            project_id=project.id,
            name="web-01",
            ipv4="10.0.0.5",
            ipv6=None,
            description="Internal web server",
            ports=[80, 443],
            task_duration=None,
        )
    )

    real_db.add_vulnerability(
        Vulnerability(
            name="Unauthenticated SQL Injection",
            cvss4_vector=VALID_CVSS4_VECTOR,
            proof_of_concept="curl 'http://10.0.0.5/login?user=1%27%20OR%201=1--' returned "
            "all user records.",
            found_in=target.id,
            related_to_project=project.id,
        )
    )
    real_db.add_vulnerability(
        Vulnerability(
            name="Stored Cross-Site Scripting",
            cvss4_vector=OTHER_CVSS4_VECTOR,
            proof_of_concept="Posting <script>alert(1)</script> as a comment executed when "
            "another user viewed the page.",
            found_in=target.id,
            related_to_project=project.id,
        )
    )

    return project, target


def test_generate_target_report_returns_a_real_pdf(real_db):
    _project, target = _seed_project_with_target_and_vulnerabilities(
        real_db, reporting_model_name="llama3:8b"
    )

    result = ReportService.generate_target_report(str(target.id))

    assert isinstance(result, bytes)
    assert result.startswith(b"%PDF")


@pytest.mark.asyncio
async def test_generate_project_report_returns_a_real_pdf_and_calls_the_llm(
    real_db, mocked_chat_ollama
):
    project, _target = _seed_project_with_target_and_vulnerabilities(
        real_db, reporting_model_name="llama3:8b"
    )

    result = await ReportService.generate_project_report(str(project.id))

    assert isinstance(result, bytes)
    assert result.startswith(b"%PDF")
    mocked_chat_ollama.ainvoke.assert_awaited_once()


@pytest.mark.asyncio
async def test_generate_project_report_with_no_vulnerabilities_skips_the_llm_entirely(
    real_db, mocked_chat_ollama
):
    project = real_db.add_project(
        Project(name="Clean Bill of Health Corp"),
        ProjectScope(host_range="10.0.1.0/24", port_range_start=1, port_range_end=1024),
    )
    real_db.add_authorization_acknowledgment(
        AuthorizationAcknowledgment(
            project_id=project.id,
            acknowledged_by="bob",
            description="Authorized engagement, no findings.",
            acknowledged_host_range="10.0.1.0/24",
            acknowledged_port_range_start=1,
            acknowledged_port_range_end=1024,
        )
    )
    real_db.add_target(
        Target(
            project_id=project.id,
            name="web-02",
            ipv4="10.0.1.5",
            ipv6=None,
            description="A target with no reported findings",
            ports=[80],
            task_duration=None,
        )
    )

    result = await ReportService.generate_project_report(str(project.id))

    assert isinstance(result, bytes)
    assert result.startswith(b"%PDF")
    mocked_chat_ollama.ainvoke.assert_not_called()
