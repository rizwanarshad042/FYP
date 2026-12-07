"""UC-08 Upload Historical Sales Data."""
import json
import shutil

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from sqlalchemy import select

from ..deps import Ctx, owner_only
from ..models import UploadJob, UploadStatus
from ..schemas import UploadConfirmIn
from ..services import ingestion
from ..services.jobs import import_upload_job, run_in_thread, validate_upload_job

router = APIRouter(prefix="/api/uploads", tags=["uploads"])
ALLOWED = (".csv", ".xlsx", ".xlsm")
MAX_BYTES = 50 * 1024 * 1024


def job_out(j: UploadJob, full: bool = False) -> dict:
    d = {"id": j.id, "file_name": j.file_name, "status": j.status.value, "rows_total": j.rows_total,
         "rows_accepted": j.rows_accepted, "rows_rejected": j.rows_rejected, "rows_flagged": j.rows_flagged,
         "uploaded_at": j.uploaded_at, "error": j.error, "date_format": j.date_format}
    if full:
        d["report"] = json.loads(j.report or "{}")
        d["column_mapping"] = json.loads(j.column_mapping or "{}")
    return d


@router.get("/template", response_class=PlainTextResponse)
def template():
    return PlainTextResponse(ingestion.sample_template_csv(), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=stocksense_sales_template.csv"})


@router.get("")
def list_uploads(ctx: Ctx = Depends(owner_only)):
    jobs = ctx.db.scalars(select(UploadJob).where(UploadJob.tenant_id == ctx.tenant_id)
                          .order_by(UploadJob.uploaded_at.desc()).limit(50)).all()
    return [job_out(j) for j in jobs]


@router.post("", status_code=201)
def upload(file: UploadFile = File(...), ctx: Ctx = Depends(owner_only)):
    name = file.filename or "upload.csv"
    if not name.lower().endswith(ALLOWED):
        raise HTTPException(400, "Only CSV or Excel (.xlsx) files are supported")
    job = UploadJob(tenant_id=ctx.tenant_id, file_name=name, status=UploadStatus.awaiting_mapping,
                    uploaded_by=ctx.user.id)
    ctx.db.add(job)
    ctx.db.flush()
    path = ingestion.UPLOAD_DIR / f"job_{job.id}_raw{'.xlsx' if name.lower().endswith(('.xlsx', '.xlsm')) else '.csv'}"
    with open(path, "wb") as out:
        shutil.copyfileobj(file.file, out)
    if path.stat().st_size > MAX_BYTES:
        path.unlink()
        ctx.db.rollback()
        raise HTTPException(413, "File too large (max 50 MB)")
    job.stored_path = str(path)
    try:
        headers, preview = ingestion.read_preview(path)
    except Exception as e:
        ctx.db.rollback()
        raise HTTPException(400, f"Could not read file: {e}")
    if not headers:
        ctx.db.rollback()
        raise HTTPException(400, "File has no header row")
    mapping = ingestion.suggest_mapping(headers)
    job.column_mapping = json.dumps(mapping)
    ctx.db.commit()
    return {**job_out(job, True), "headers": headers, "preview": preview, "suggested_mapping": mapping,
            "fields": {"required": ingestion.REQUIRED_FIELDS, "optional": ingestion.OPTIONAL_FIELDS},
            "date_formats": list(ingestion.DATE_FORMATS)}


def _get(ctx: Ctx, job_id: int) -> UploadJob:
    j = ctx.db.get(UploadJob, job_id)
    if not j or j.tenant_id != ctx.tenant_id:
        raise HTTPException(404, "Upload not found")
    return j


@router.get("/{job_id}")
def get_upload(job_id: int, ctx: Ctx = Depends(owner_only)):
    return job_out(_get(ctx, job_id), True)


@router.post("/{job_id}/validate")
def validate(job_id: int, body: UploadConfirmIn, ctx: Ctx = Depends(owner_only)):
    j = _get(ctx, job_id)
    if j.status not in (UploadStatus.awaiting_mapping, UploadStatus.awaiting_approval, UploadStatus.failed):
        raise HTTPException(400, f"Upload is {j.status.value}")
    missing = [f for f in ingestion.REQUIRED_FIELDS if not body.column_mapping.get(f)]
    if missing:
        raise HTTPException(422, f"Map the required columns: {', '.join(missing)}")
    if body.date_format not in ingestion.DATE_FORMATS:
        raise HTTPException(422, "Unknown date format")
    j.column_mapping = json.dumps({k: v for k, v in body.column_mapping.items() if v})
    j.date_format = body.date_format
    j.status = UploadStatus.processing
    j.error = ""
    ctx.db.commit()
    run_in_thread(validate_upload_job, j.id)
    return job_out(j)


@router.post("/{job_id}/approve")
def approve(job_id: int, ctx: Ctx = Depends(owner_only)):
    j = _get(ctx, job_id)
    if j.status != UploadStatus.awaiting_approval:
        raise HTTPException(400, "Upload must be validated before it can be imported")
    if j.rows_accepted == 0:
        raise HTTPException(400, "No valid rows to import")
    j.status = UploadStatus.importing
    ctx.db.commit()
    run_in_thread(import_upload_job, j.id)
    return job_out(j)


@router.post("/{job_id}/cancel")
def cancel(job_id: int, ctx: Ctx = Depends(owner_only)):
    j = _get(ctx, job_id)
    if j.status in (UploadStatus.importing, UploadStatus.completed):
        raise HTTPException(400, "Upload already imported")
    j.status = UploadStatus.cancelled
    ctx.db.commit()
    return job_out(j)


@router.get("/{job_id}/rejected")
def rejected_rows(job_id: int, ctx: Ctx = Depends(owner_only)):
    j = _get(ctx, job_id)
    p = ingestion.UPLOAD_DIR / f"job_{j.id}_rejected.csv"
    if not p.exists():
        raise HTTPException(404, "No rejected rows")
    return FileResponse(p, media_type="text/csv", filename=f"rejected_rows_{j.id}.csv")
