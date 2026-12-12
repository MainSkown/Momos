"""Pure template-rendering layer for PDF reports (Milestone 6 plan, Part
B1). Every function here takes a plain dict assembled by the caller
(`report_service.py` / B4) and returns rendered HTML or PDF bytes - no DB
access, no model calls, nothing that needs mocking to unit test.

CSS is inlined into each document's own `<style>` tag (via Jinja2's
`{% include %}` on `report.css`) rather than linked, so `html_to_pdf` never
needs a `base_url` to resolve a relative stylesheet."""

from pathlib import Path

import weasyprint
from jinja2 import Environment, FileSystemLoader

_TEMPLATES_DIR = Path(__file__).parent.parent / "templates" / "reports"

_environment = Environment(
    loader=FileSystemLoader(_TEMPLATES_DIR),
    autoescape=True,
)


def render_target_report(context: dict) -> str:
    """Renders a single target's report. `context` shape:
    {"project_name": str, "generated_at": datetime,
     "target": {"name": str, "ipv4": str | None, "ipv6": str | None,
                "ports": list[int], "description": str | None},
     "vulnerabilities": [{"name": str, "severity": str,
                           "cvss4_vector": str, "cvss4_score": float,
                           "proof_of_concept": str,
                           "found_by_model": str | None,
                           "created_at": datetime}, ...]}
    (`vulnerabilities` is assumed already severity-sorted by the caller and
    may be empty.)"""
    template = _environment.get_template("target_report.html")
    return template.render(**context)


def render_project_report(context: dict) -> str:
    """Renders the project-wide rollup report. `context` shape:
    {"project_name": str, "generated_at": datetime,
     "authorization": {"acknowledged_by": str, "description": str,
                        "host_range": str, "port_range_start": int,
                        "port_range_end": int,
                        "acknowledged_at": datetime} | None,
     "severity_counts": {"critical": int, "high": int, "medium": int,
                          "low": int, "informational": int},
     "executive_summary": str,
     "target_sections": [{"name": str, "ipv4": str | None,
                           "ipv6": str | None, "ports": list[int],
                           "description": str | None,
                           "vulnerabilities": [<same shape as
                           render_target_report's "vulnerabilities"
                           entries>, ...]}, ...]}
    Each `target_sections` entry is the per-target report's "target" dict
    with a "vulnerabilities" key merged in - this is the exact shape
    `_target_section.html` expects whether it's included standalone (via
    render_target_report) or once per entry in this loop."""
    template = _environment.get_template("project_report.html")
    return template.render(**context)


def html_to_pdf(html: str) -> bytes:
    return weasyprint.HTML(string=html).write_pdf()
