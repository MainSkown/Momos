import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core import executive_summary, report_rendering
from src.schemas.project_scheme import Project
from src.schemas.target_scheme import Target
from src.schemas.vulnerability_scheme import Vulnerability
from src.services.project_service import ProjectService
from src.services.report_service import ReportService
from src.services.target_service import TargetService
from src.services.vulnerability_service import VulnerabilityService
from src.utils.exceptions import (
    ModelNotSelectedException,
    ProjectDoesNotExistException,
    TargetDoesNotExistException,
)

VALID_CVSS4_VECTOR = "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:H/SC:N/SI:N/SA:N"


@pytest.fixture
def patched_db(fake_db_manager, monkeypatch):
    monkeypatch.setattr("src.services.report_service.db_manager", fake_db_manager)
    return fake_db_manager


@pytest.fixture
def collaborators(monkeypatch):
    """Patches every real collaborator ReportService orchestrates - its
    whole job is calling these correctly, which is exactly what the tests
    below assert on."""
    mocks = {
        "get_target": MagicMock(),
        "get_all_targets": MagicMock(return_value=[]),
        "get_all_in_target": MagicMock(return_value=[]),
        "get_project_settings": MagicMock(),
        "render_target_report": MagicMock(return_value="<html></html>"),
        "render_project_report": MagicMock(return_value="<html></html>"),
        "html_to_pdf": MagicMock(return_value=b"%PDF-fake"),
        "generate_executive_summary": AsyncMock(return_value="a summary"),
    }
    monkeypatch.setattr(TargetService, "get_target", mocks["get_target"])
    monkeypatch.setattr(TargetService, "get_all_targets", mocks["get_all_targets"])
    monkeypatch.setattr(VulnerabilityService, "get_all_in_target", mocks["get_all_in_target"])
    monkeypatch.setattr(ProjectService, "get_project_settings", mocks["get_project_settings"])
    monkeypatch.setattr(report_rendering, "render_target_report", mocks["render_target_report"])
    monkeypatch.setattr(report_rendering, "render_project_report", mocks["render_project_report"])
    monkeypatch.setattr(report_rendering, "html_to_pdf", mocks["html_to_pdf"])
    monkeypatch.setattr(
        executive_summary, "generate_executive_summary", mocks["generate_executive_summary"]
    )
    return mocks


def make_target(**overrides):
    defaults = dict(
        id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        name="target",
        ipv4="10.0.0.1",
        ipv6=None,
        description="a target",
        ports=[80, 443],
        task_duration=None,
    )
    defaults.update(overrides)
    return Target(**defaults)


def make_project(**overrides):
    defaults = dict(id=uuid.uuid4(), name="project")
    defaults.update(overrides)
    return Project(**defaults)


def make_vulnerability(**overrides):
    cvss4_score = overrides.pop("cvss4_score", 5.0)
    defaults = dict(
        id=uuid.uuid4(),
        name="vuln",
        cvss4_vector=VALID_CVSS4_VECTOR,
        proof_of_concept="poc",
        found_in=uuid.uuid4(),
        related_to_project=uuid.uuid4(),
        found_by_model="llama3",
        created_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
    )
    defaults.update(overrides)
    vulnerability = Vulnerability(**defaults)
    # Vulnerability's __init__ always re-derives cvss4_score from the
    # vector (see its own docstring) - overriding the attribute afterward
    # is the only way a test can control severity independently of a real
    # CVSS vector string.
    vulnerability.cvss4_score = cvss4_score
    return vulnerability


# --- generate_target_report ---------------------------------------------


def test_generate_target_report_sorts_vulnerabilities_descending_by_score(
    patched_db, collaborators
):
    target = make_target()
    project = make_project()
    low = make_vulnerability(name="low", cvss4_score=2.0)
    critical = make_vulnerability(name="critical", cvss4_score=9.5)
    medium = make_vulnerability(name="medium", cvss4_score=5.0)

    collaborators["get_target"].return_value = target
    patched_db.get_project.return_value = project
    collaborators["get_all_in_target"].return_value = [low, critical, medium]

    result = ReportService.generate_target_report(str(target.id))

    assert result == b"%PDF-fake"
    rendered_context = collaborators["render_target_report"].call_args.args[0]
    rendered_names = [v["name"] for v in rendered_context["vulnerabilities"]]
    assert rendered_names == ["critical", "medium", "low"]
    collaborators["html_to_pdf"].assert_called_once_with("<html></html>")


def test_generate_target_report_derives_severity_per_vulnerability(patched_db, collaborators):
    target = make_target()
    project = make_project()
    critical = make_vulnerability(name="critical", cvss4_score=9.5)
    low = make_vulnerability(name="low", cvss4_score=1.0)

    collaborators["get_target"].return_value = target
    patched_db.get_project.return_value = project
    collaborators["get_all_in_target"].return_value = [critical, low]

    ReportService.generate_target_report(str(target.id))

    rendered_context = collaborators["render_target_report"].call_args.args[0]
    severities_by_name = {v["name"]: v["severity"] for v in rendered_context["vulnerabilities"]}
    assert severities_by_name == {"critical": "critical", "low": "low"}


def test_generate_target_report_raises_when_target_missing(patched_db, collaborators):
    collaborators["get_target"].return_value = None

    with pytest.raises(TargetDoesNotExistException):
        ReportService.generate_target_report("missing-id")

    patched_db.get_project.assert_not_called()
    collaborators["get_all_in_target"].assert_not_called()
    collaborators["render_target_report"].assert_not_called()


# --- generate_project_report ---------------------------------------------


@pytest.mark.asyncio
async def test_generate_project_report_raises_when_project_missing(patched_db, collaborators):
    patched_db.get_project.return_value = None

    with pytest.raises(ProjectDoesNotExistException):
        await ReportService.generate_project_report("missing-id")

    collaborators["get_all_targets"].assert_not_called()
    collaborators["render_project_report"].assert_not_called()


@pytest.mark.asyncio
async def test_generate_project_report_with_no_vulnerabilities_skips_executive_summary(
    patched_db, collaborators
):
    project = make_project()
    target = make_target(project_id=project.id)

    patched_db.get_project.return_value = project
    patched_db.get_latest_acknowledgment.return_value = None
    collaborators["get_all_targets"].return_value = [target]
    collaborators["get_all_in_target"].return_value = []

    result = await ReportService.generate_project_report(str(project.id))

    assert result == b"%PDF-fake"
    collaborators["generate_executive_summary"].assert_not_called()
    rendered_context = collaborators["render_project_report"].call_args.args[0]
    assert (
        rendered_context["executive_summary"]
        == "No vulnerabilities were found during this engagement."
    )
    assert rendered_context["severity_counts"] == {
        "critical": 0,
        "high": 0,
        "medium": 0,
        "low": 0,
        "informational": 0,
    }


@pytest.mark.asyncio
async def test_generate_project_report_with_findings_calls_executive_summary_with_counts(
    patched_db, collaborators
):
    project = make_project(name="my project")
    target_a = make_target(project_id=project.id, name="target-a")
    target_b = make_target(project_id=project.id, name="target-b")
    settings = MagicMock(reporting_model_name="llama3:8b")

    patched_db.get_project.return_value = project
    patched_db.get_latest_acknowledgment.return_value = None
    collaborators["get_all_targets"].return_value = [target_a, target_b]
    collaborators["get_project_settings"].return_value = settings

    critical = make_vulnerability(name="critical-finding", cvss4_score=9.5)
    medium = make_vulnerability(name="medium-finding", cvss4_score=5.0)
    low = make_vulnerability(name="low-finding", cvss4_score=1.0)

    def vulnerabilities_for_target(target_id):
        return {str(target_a.id): [critical, medium], str(target_b.id): [low]}[str(target_id)]

    collaborators["get_all_in_target"].side_effect = vulnerabilities_for_target

    result = await ReportService.generate_project_report(str(project.id))

    assert result == b"%PDF-fake"
    collaborators["generate_executive_summary"].assert_called_once()
    call_args = collaborators["generate_executive_summary"].call_args.args
    assert call_args[0] == "llama3:8b"
    assert call_args[1] == "my project"
    assert call_args[2] == {
        "critical": 1,
        "high": 0,
        "medium": 1,
        "low": 1,
        "informational": 0,
    }

    rendered_context = collaborators["render_project_report"].call_args.args[0]
    assert rendered_context["severity_counts"] == {
        "critical": 1,
        "high": 0,
        "medium": 1,
        "low": 1,
        "informational": 0,
    }
    assert rendered_context["executive_summary"] == "a summary"


@pytest.mark.asyncio
async def test_generate_project_report_propagates_model_not_selected_exception(
    patched_db, collaborators
):
    project = make_project()
    target = make_target(project_id=project.id)

    patched_db.get_project.return_value = project
    patched_db.get_latest_acknowledgment.return_value = None
    collaborators["get_all_targets"].return_value = [target]
    collaborators["get_all_in_target"].return_value = [make_vulnerability(cvss4_score=9.5)]
    collaborators["generate_executive_summary"].side_effect = ModelNotSelectedException(
        "no model configured"
    )

    with pytest.raises(ModelNotSelectedException):
        await ReportService.generate_project_report(str(project.id))

    collaborators["render_project_report"].assert_not_called()


@pytest.mark.asyncio
async def test_generate_project_report_includes_authorization_from_latest_acknowledgment(
    patched_db, collaborators
):
    project = make_project()
    acknowledgment = MagicMock(
        acknowledged_by="alice",
        description="pentest authorized",
        acknowledged_host_range="10.0.0.0/24",
        acknowledged_port_range_start=1,
        acknowledged_port_range_end=1024,
        created_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
    )

    patched_db.get_project.return_value = project
    patched_db.get_latest_acknowledgment.return_value = acknowledgment
    collaborators["get_all_targets"].return_value = []

    await ReportService.generate_project_report(str(project.id))

    rendered_context = collaborators["render_project_report"].call_args.args[0]
    assert rendered_context["authorization"] == {
        "acknowledged_by": "alice",
        "description": "pentest authorized",
        "host_range": "10.0.0.0/24",
        "port_range_start": 1,
        "port_range_end": 1024,
        "acknowledged_at": acknowledgment.created_at,
    }
