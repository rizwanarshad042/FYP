"""Background jobs (NFR: forecasting and uploads never block requests; status is tracked)."""
import json
import logging
import threading
import traceback

from ..database import SessionLocal
from ..models import Job, JobStatus, Plan, UploadJob, UploadStatus
from .common import finish_job, notify

log = logging.getLogger("stocksense.jobs")
_locks: dict[int, threading.Lock] = {}


def _tenant_lock(tid: int) -> threading.Lock:
    return _locks.setdefault(tid, threading.Lock())


def run_in_thread(fn, *args):
    t = threading.Thread(target=fn, args=args, daemon=True)
    t.start()
    return t


def forecast_job(tenant_id: int, job_id: int) -> None:
    """Forecast + recommendations. On failure the previous forecasts stay untouched (rollback)."""
    from .forecasting import NotEnoughData, run_forecast
    from .recommender import generate
    from ..deps import current_plan

    with _tenant_lock(tenant_id):
        db = SessionLocal()
        try:
            job = db.get(Job, job_id)
            job.status = JobStatus.running
            db.commit()
            summary = run_forecast(db, tenant_id, job_id)
            if current_plan(db, tenant_id) == Plan.paid:
                summary["recommendation_run"] = generate(db, tenant_id, job_id)
            notify(db, tenant_id, f"Forecast updated: {summary['series']} item/branch series, model {summary['model']}.")
            db.commit()
            finish_job(db, job_id, True, "Forecast completed", summary)
        except NotEnoughData as e:
            db.rollback()
            finish_job(db, job_id, False, str(e))
        except Exception as e:
            db.rollback()
            log.exception("forecast job failed")
            finish_job(db, job_id, False, f"Forecast failed, previous forecasts kept. {e}")
            notify(db, tenant_id, "Forecast run failed - previous forecasts are still shown.")
            db.commit()
        finally:
            db.close()


def validate_upload_job(upload_id: int) -> None:
    from .ingestion import validate_job
    db = SessionLocal()
    try:
        job = db.get(UploadJob, upload_id)
        validate_job(db, job)
    except Exception as e:
        db.rollback()
        job = db.get(UploadJob, upload_id)
        job.status = UploadStatus.failed
        job.error = str(e)
        db.commit()
    finally:
        db.close()


def import_upload_job(upload_id: int) -> None:
    from .ingestion import import_job
    db = SessionLocal()
    try:
        job = db.get(UploadJob, upload_id)
        import_job(db, job)
    except Exception as e:
        db.rollback()
        job = db.get(UploadJob, upload_id)
        job.status = UploadStatus.failed
        job.error = f"Import rolled back, no rows were saved. {e}\n{traceback.format_exc(limit=2)}"
        notify(db, job.tenant_id, f"Upload '{job.file_name}' failed and was rolled back.")
        db.commit()
    finally:
        db.close()


def job_dict(job: Job) -> dict:
    return {"id": job.id, "kind": job.kind, "status": job.status.value, "message": job.message,
            "metrics": json.loads(job.metrics or "{}"), "created_at": job.created_at,
            "finished_at": job.finished_at}
