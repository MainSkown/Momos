"""report_rendering.py - see Milestone 6 plan Part B1 (docs/plans/
milestone-6-report-generation.md). These tests feed hand-built context
dicts (the shape report_service.py / B4 is responsible for assembling)
straight into the pure Jinja2/WeasyPrint rendering functions - no DB, no
mocking of weasyprint itself, since html_to_pdf actually running end to end
is the one assertion that proves WeasyPrint works at all in this
environment."""

from datetime import datetime, timezone

from src.core import report_rendering


def _target_context():
    return {
        "project_name": "Project Phoenix",
        "generated_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "target": {
            "name": "web-01.internal",
            "ipv4": "10.0.0.5",
            "ipv6": None,
            "ports": [80, 443],
            "description": "Internal web server",
        },
        "vulnerabilities": [
            {
                "name": "SQL Injection",
                "severity": "critical",
                "cvss4_vector": "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:H/SC:N/SI:N/SA:N",
                "cvss4_score": 9.5,
                "proof_of_concept": "' OR 1=1 --",
                "found_by_model": "gpt-oss:20b",
                "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
            },
            {
                "name": "Reflected XSS",
                "severity": "low",
                "cvss4_vector": "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:A/VC:L/VI:L/VA:N/SC:N/SI:N/SA:N",
                "cvss4_score": 2.0,
                "proof_of_concept": "<script>alert(1)</script>",
                "found_by_model": "gpt-oss:20b",
                "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
            },
        ],
    }


def test_render_target_report_contains_target_and_vulnerability_details():
    html = report_rendering.render_target_report(_target_context())

    assert "web-01.internal" in html
    assert "SQL Injection" in html
    assert "Reflected XSS" in html
    assert "critical" in html
    assert "low" in html


def test_render_target_report_with_no_vulnerabilities_shows_no_findings_sentence():
    context = _target_context()
    context["vulnerabilities"] = []

    html = report_rendering.render_target_report(context)

    assert "No vulnerabilities were found for this target." in html


def _project_context():
    target_context = _target_context()
    second_target = {
        "name": "db-01.internal",
        "ipv4": "10.0.0.6",
        "ipv6": None,
        "ports": [5432],
        "description": "Database server",
        "vulnerabilities": [],
    }
    first_target_section = {
        **target_context["target"],
        "vulnerabilities": target_context["vulnerabilities"],
    }

    return {
        "project_name": "Project Phoenix",
        "generated_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "authorization": {
            "acknowledged_by": "Jane Doe",
            "description": "Full black-box engagement",
            "host_range": "10.0.0.0/24",
            "port_range_start": 1,
            "port_range_end": 65535,
            "acknowledged_at": datetime(2025, 12, 1, tzinfo=timezone.utc),
        },
        "severity_counts": {
            "critical": 1,
            "high": 0,
            "medium": 0,
            "low": 1,
            "informational": 0,
        },
        "executive_summary": "The engagement uncovered one critical SQL injection finding.",
        "target_sections": [first_target_section, second_target],
    }


def test_render_project_report_contains_authorization_summary_and_targets():
    html = report_rendering.render_project_report(_project_context())

    assert "Jane Doe" in html
    assert "Full black-box engagement" in html
    assert "10.0.0.0/24" in html
    assert "1" in html
    assert str(_project_context()["severity_counts"]["critical"]) in html
    assert "The engagement uncovered one critical SQL injection finding." in html
    assert "web-01.internal" in html
    assert "db-01.internal" in html


def test_render_project_report_with_no_authorization_does_not_raise():
    context = _project_context()
    context["authorization"] = None

    html = report_rendering.render_project_report(context)

    assert "The engagement uncovered one critical SQL injection finding." in html
    assert "web-01.internal" in html
    assert "db-01.internal" in html


def test_html_to_pdf_returns_real_pdf_bytes():
    pdf = report_rendering.html_to_pdf("<html><body>test</body></html>")

    assert isinstance(pdf, bytes)
    assert pdf.startswith(b"%PDF")
