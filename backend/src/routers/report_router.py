import re
from datetime import date

from fastapi import APIRouter, HTTPException, Response, status

from src.core import db_manager
from src.services.report_service import ReportService
from src.services.target_service import TargetService
from src.utils.exceptions import (
    ExecutiveSummaryGenerationException,
    ModelNotSelectedException,
    ProjectDoesNotExistException,
    TargetDoesNotExistException,
)

router = APIRouter()


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _report_filename(name: str) -> str:
    return f"{slug(name)}-report-{date.today().isoformat()}.pdf"


def _pdf_response(pdf_bytes: bytes, name: str) -> Response:
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{_report_filename(name)}"'
        },
    )


@router.get("/target/{target_id}/report", operation_id="GetTargetReport")
def get_target_report(target_id: str):
    try:
        pdf_bytes = ReportService.generate_target_report(target_id)
    except TargetDoesNotExistException as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except ModelNotSelectedException as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except ExecutiveSummaryGenerationException as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Could not generate report for target: {target_id}",
        )

    target = TargetService.get_target(target_id)
    return _pdf_response(pdf_bytes, target.name)


@router.get("/project/{project_id}/report", operation_id="GetProjectReport")
async def get_project_report(project_id: str):
    try:
        pdf_bytes = await ReportService.generate_project_report(project_id)
    except ProjectDoesNotExistException as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except ModelNotSelectedException as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except ExecutiveSummaryGenerationException as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Could not generate report for project: {project_id}",
        )

    project = db_manager.get_project(project_id)
    return _pdf_response(pdf_bytes, project.name)
