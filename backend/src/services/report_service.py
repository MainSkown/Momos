"""Orchestrates PDF report generation (Milestone 6 plan, Part B4): fetches
the DB-backed data the pure `report_rendering.py` (B1) and `executive_
summary.py` (B2) layers need, assembles their documented context dicts, and
hands off to them - no template or LLM logic lives here."""

from datetime import datetime, timezone

from src.core import executive_summary, report_rendering
from src.core.database_manager import db_manager
from src.schemas.vulnerability_scheme import Vulnerability, severity_label
from src.services.project_service import ProjectService
from src.services.target_service import TargetService
from src.services.vulnerability_service import VulnerabilityService
from src.utils.exceptions import ProjectDoesNotExistException, TargetDoesNotExistException

_EMPTY_SEVERITY_COUNTS = {
    "critical": 0,
    "high": 0,
    "medium": 0,
    "low": 0,
    "informational": 0,
}

_NO_VULNERABILITIES_SENTENCE = "No vulnerabilities were found during this engagement."


def _vulnerability_context(vulnerability: Vulnerability) -> dict:
    return {
        "name": vulnerability.name,
        "severity": severity_label(vulnerability.cvss4_score),
        "cvss4_vector": vulnerability.cvss4_vector,
        "cvss4_score": vulnerability.cvss4_score,
        "proof_of_concept": vulnerability.proof_of_concept,
        "found_by_model": vulnerability.found_by_model,
        "created_at": vulnerability.created_at,
    }


def _severity_sorted(vulnerabilities: list[Vulnerability]) -> list[Vulnerability]:
    return sorted(vulnerabilities, key=lambda v: v.cvss4_score, reverse=True)


def _target_context(target) -> dict:
    return {
        "name": target.name,
        "ipv4": target.ipv4,
        "ipv6": target.ipv6,
        "ports": target.ports,
        "description": target.description,
    }


def _authorization_context(acknowledgment) -> dict | None:
    if acknowledgment is None:
        return None

    return {
        "acknowledged_by": acknowledgment.acknowledged_by,
        "description": acknowledgment.description,
        "host_range": acknowledgment.acknowledged_host_range,
        "port_range_start": acknowledgment.acknowledged_port_range_start,
        "port_range_end": acknowledgment.acknowledged_port_range_end,
        "acknowledged_at": acknowledgment.created_at,
    }


class ReportService:
    @staticmethod
    def generate_target_report(target_id: str) -> bytes:
        target = TargetService.get_target(target_id)
        if target is None:
            raise TargetDoesNotExistException(
                f"Target does not exist: {target_id}", target_id
            )

        project = db_manager.get_project(target.project_id)
        vulnerabilities = _severity_sorted(VulnerabilityService.get_all_in_target(target_id))

        context = {
            "project_name": project.name if project else None,
            "generated_at": datetime.now(timezone.utc),
            "target": _target_context(target),
            "vulnerabilities": [_vulnerability_context(v) for v in vulnerabilities],
        }

        html = report_rendering.render_target_report(context)
        return report_rendering.html_to_pdf(html)

    @staticmethod
    async def generate_project_report(project_id: str) -> bytes:
        project = db_manager.get_project(project_id)
        if project is None:
            raise ProjectDoesNotExistException(
                f"Project does not exist: {project_id}", project_id
            )

        authorization = _authorization_context(db_manager.get_latest_acknowledgment(project_id))
        targets = TargetService.get_all_targets(project_id)

        severity_counts = dict(_EMPTY_SEVERITY_COUNTS)
        target_sections = []
        vulnerabilities_by_target: dict[str, list] = {}

        for target in targets:
            vulnerabilities = _severity_sorted(VulnerabilityService.get_all_in_target(target.id))

            for vulnerability in vulnerabilities:
                severity_counts[severity_label(vulnerability.cvss4_score)] += 1

            vulnerabilities_by_target[target.name] = [
                {"name": v.name, "severity": severity_label(v.cvss4_score)}
                for v in vulnerabilities
            ]

            target_sections.append(
                {
                    **_target_context(target),
                    "vulnerabilities": [_vulnerability_context(v) for v in vulnerabilities],
                }
            )

        if sum(severity_counts.values()) == 0:
            # No point calling an LLM to summarize an engagement with no
            # findings at all - see the Milestone 6 spec's own decision.
            report_executive_summary = _NO_VULNERABILITIES_SENTENCE
        else:
            model_name = ProjectService.get_project_settings(project_id).reporting_model_name
            report_executive_summary = await executive_summary.generate_executive_summary(
                model_name, project.name, severity_counts, vulnerabilities_by_target
            )

        context = {
            "project_name": project.name,
            "generated_at": datetime.now(timezone.utc),
            "authorization": authorization,
            "severity_counts": severity_counts,
            "executive_summary": report_executive_summary,
            "target_sections": target_sections,
        }

        html = report_rendering.render_project_report(context)
        return report_rendering.html_to_pdf(html)
