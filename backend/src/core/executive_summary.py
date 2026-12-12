from langchain_ollama import ChatOllama

from src.core import ollama_manager
from src.utils.exceptions import (
    ExecutiveSummaryGenerationException,
    ModelNotSelectedException,
)


def _vuln_name(vulnerability) -> str:
    return vulnerability["name"] if isinstance(vulnerability, dict) else vulnerability.name


def _vuln_severity(vulnerability) -> str:
    if isinstance(vulnerability, dict):
        return vulnerability.get("severity", "unknown")
    return getattr(vulnerability, "severity", "unknown")


def _build_prompt(
    project_name: str,
    severity_counts: dict[str, int],
    vulnerabilities_by_target: dict[str, list],
) -> str:
    counts_line = ", ".join(f"{count} {severity}" for severity, count in severity_counts.items())

    findings_lines = []
    for target_name, vulnerabilities in vulnerabilities_by_target.items():
        names = ", ".join(
            f"{_vuln_name(vuln)} ({_vuln_severity(vuln)})" for vuln in vulnerabilities
        )
        findings_lines.append(f"- {target_name}: {names or 'no findings'}")
    findings_block = "\n".join(findings_lines) or "No targets were tested."

    return (
        "You are writing the executive summary section of a penetration "
        "testing report for a non-technical stakeholder audience.\n\n"
        f"Project: {project_name}\n"
        f"Finding counts by severity: {counts_line or 'none'}\n"
        f"Findings by target:\n{findings_block}\n\n"
        "Write a short narrative executive summary (a few sentences) "
        "describing the overall security posture found. Do not repeat the "
        "raw counts verbatim; describe the risk in plain language."
    )


async def generate_executive_summary(
    model_name: str,
    project_name: str,
    severity_counts: dict[str, int],
    vulnerabilities_by_target: dict[str, list],
) -> str:
    """Generates the narrative executive-summary paragraph for a per-project
    report via a single, plain `ChatOllama.ainvoke()` call - not an agent
    (see Milestone 6 plan Scope note point 3). `vulnerabilities_by_target`
    is expected to hold plain dicts (`{"name": ..., "severity": ...}`)
    rather than `Vulnerability`/`ResponseVulnerability` ORM/schema objects,
    though either works (`_vuln_name`/`_vuln_severity` duck-type on
    `dict` vs. attribute access): dicts keep this module from importing the
    ORM layer at all, preserving the pure-core/DB-aware split
    `report_rendering.py`/`report_service.py` also follow (Scope note
    point 1)."""
    if not model_name:
        raise ModelNotSelectedException(
            "No reporting model is configured; cannot generate an executive summary."
        )

    prompt = _build_prompt(project_name, severity_counts, vulnerabilities_by_target)

    # reasoning=False: this is a single one-shot narrative-text generation
    # call, not a tool-using agent turn, so there is nothing for a
    # reasoning pass to deliberate over.
    chat_ollama_kwargs = dict(
        model=model_name,
        base_url=ollama_manager.base_url,
        reasoning=False,
    )
    if ollama_manager.headers:
        chat_ollama_kwargs["client_kwargs"] = {"headers": ollama_manager.headers}
    llm = ChatOllama(**chat_ollama_kwargs)

    try:
        response = await llm.ainvoke(prompt)
    except Exception as exc:
        raise ExecutiveSummaryGenerationException(str(exc)) from exc

    return response.content
