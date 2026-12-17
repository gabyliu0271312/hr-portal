from fastapi import HTTPException
from sqlalchemy import and_, or_

from app.performance.models import PerformanceProject, PROJECT_STATUS_STARTED

HISTORY_PROJECT_REF = 'history:2026:h1'
HISTORY_CYCLE_REF = 'cycle:history:2026:h1'


def require_writable_cycle(cycle):
    if getattr(cycle, 'cycle_ref', None) == HISTORY_CYCLE_REF:
        raise HTTPException(409, 'HISTORY_READ_ONLY')


def is_history(project):
    return (getattr(project, 'status', None) == 'ARCHIVED'
            and getattr(project, 'project_ref', None) == HISTORY_PROJECT_REF)


def readable_projects():
    return or_(PerformanceProject.status == PROJECT_STATUS_STARTED,
               and_(PerformanceProject.status == 'ARCHIVED', PerformanceProject.project_ref == HISTORY_PROJECT_REF))
