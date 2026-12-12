"""report_router.py - router-level tests only: ReportService is mocked at
its own call site (generate_target_report / generate_project_report), so
these assert the exception->status-code mapping and the PDF response shape,
never B4's report-assembly logic (that's test_report_service.py's job)."""

import importlib
import uuid
from unittest.mock import AsyncMock, MagicMock

report_router = importlib.import_module("src.routers.report_router")

TARGET_ID = str(uuid.uuid4())
PROJECT_ID = str(uuid.uuid4())


class _Named:
    def __init__(self, name):
        self.name = name


def test_get_target_report_happy_path_returns_pdf(api_client, monkeypatch):
    monkeypatch.setattr(
        report_router.ReportService,
        "generate_target_report",
        MagicMock(return_value=b"%PDF-1.4 fake bytes"),
    )
    monkeypatch.setattr(
        report_router.TargetService,
        "get_target",
        MagicMock(return_value=_Named("My Target")),
    )
    response = api_client.get(f"/api/target/{TARGET_ID}/report")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/pdf")
    assert ".pdf" in response.headers["content-disposition"]
    assert response.content == b"%PDF-1.4 fake bytes"


def test_get_target_report_missing_target_returns_404(api_client, monkeypatch):
    monkeypatch.setattr(
        report_router.ReportService,
        "generate_target_report",
        MagicMock(
            side_effect=report_router.TargetDoesNotExistException(
                f"Target does not exist: {TARGET_ID}", TARGET_ID
            )
        ),
    )
    response = api_client.get(f"/api/target/{TARGET_ID}/report")
    assert response.status_code == 404


def test_get_target_report_model_not_selected_returns_400(api_client, monkeypatch):
    monkeypatch.setattr(
        report_router.ReportService,
        "generate_target_report",
        MagicMock(
            side_effect=report_router.ModelNotSelectedException("no model selected")
        ),
    )
    response = api_client.get(f"/api/target/{TARGET_ID}/report")
    assert response.status_code == 400


def test_get_target_report_unexpected_error_returns_500(api_client, monkeypatch):
    monkeypatch.setattr(
        report_router.ReportService,
        "generate_target_report",
        MagicMock(side_effect=RuntimeError("pdf engine crashed")),
    )
    response = api_client.get(f"/api/target/{TARGET_ID}/report")
    assert response.status_code == 500


def test_get_project_report_happy_path_returns_pdf(api_client, monkeypatch):
    monkeypatch.setattr(
        report_router.ReportService,
        "generate_project_report",
        AsyncMock(return_value=b"%PDF-1.4 fake project bytes"),
    )
    monkeypatch.setattr(
        report_router.db_manager,
        "get_project",
        MagicMock(return_value=_Named("My Project")),
    )
    response = api_client.get(f"/api/project/{PROJECT_ID}/report")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/pdf")
    assert ".pdf" in response.headers["content-disposition"]
    assert response.content == b"%PDF-1.4 fake project bytes"


def test_get_project_report_missing_project_returns_404(api_client, monkeypatch):
    monkeypatch.setattr(
        report_router.ReportService,
        "generate_project_report",
        AsyncMock(
            side_effect=report_router.ProjectDoesNotExistException(
                f"Project does not exist: {PROJECT_ID}", PROJECT_ID
            )
        ),
    )
    response = api_client.get(f"/api/project/{PROJECT_ID}/report")
    assert response.status_code == 404


def test_get_project_report_model_not_selected_returns_400(api_client, monkeypatch):
    monkeypatch.setattr(
        report_router.ReportService,
        "generate_project_report",
        AsyncMock(
            side_effect=report_router.ModelNotSelectedException("no model selected")
        ),
    )
    response = api_client.get(f"/api/project/{PROJECT_ID}/report")
    assert response.status_code == 400


def test_get_project_report_executive_summary_failure_returns_502(api_client, monkeypatch):
    monkeypatch.setattr(
        report_router.ReportService,
        "generate_project_report",
        AsyncMock(
            side_effect=report_router.ExecutiveSummaryGenerationException(
                "LLM call failed"
            )
        ),
    )
    response = api_client.get(f"/api/project/{PROJECT_ID}/report")
    assert response.status_code == 502


def test_get_project_report_unexpected_error_returns_500(api_client, monkeypatch):
    monkeypatch.setattr(
        report_router.ReportService,
        "generate_project_report",
        AsyncMock(side_effect=RuntimeError("pdf engine crashed")),
    )
    response = api_client.get(f"/api/project/{PROJECT_ID}/report")
    assert response.status_code == 500
