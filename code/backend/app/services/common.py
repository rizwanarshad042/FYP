import json
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Job, JobStatus, Notification
from ..models import utcnow


def notify(db: Session, tenant_id: int, message: str, user_id: int | None = None) -> None:
    db.add(Notification(tenant_id=tenant_id, user_id=user_id, message=message[:500]))


def paginate(db: Session, stmt, page: int, page_size: int) -> dict:
    page = max(page, 1)
    page_size = min(max(page_size, 1), 200)
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = db.execute(stmt.limit(page_size).offset((page - 1) * page_size)).all()
    return {"total": total or 0, "page": page, "page_size": page_size, "rows": rows}


def start_job(db: Session, tenant_id: int, kind: str) -> Job:
    job = Job(tenant_id=tenant_id, kind=kind, status=JobStatus.queued)
    db.add(job)
    db.commit()
    return job


def finish_job(db: Session, job_id: int, ok: bool, message: str = "", metrics: dict | None = None) -> None:
    job = db.get(Job, job_id)
    if not job:
        return
    job.status = JobStatus.completed if ok else JobStatus.failed
    job.message = message[:5000]
    if metrics is not None:
        job.metrics = json.dumps(metrics, default=float)
    job.finished_at = utcnow()
    db.commit()


def money(v) -> float:
    return round(float(v or 0), 2)
