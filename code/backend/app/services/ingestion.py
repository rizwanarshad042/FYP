"""UC-08 Upload Historical Sales Data.

Pipeline: read file (CSV chunked / Excel) -> column mapping -> validation & normalisation
-> upload report (accepted / rejected with reasons / flagged) -> owner approval
-> import in ONE transaction (rolled back on any failure).
"""
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from ..config import BASE_DIR, get_settings
from ..models import (
    Product, ProductVariant, Sale, SaleItem, SaleSource, Store, UploadJob, UploadStatus,
)
from .common import notify
from ..models import utcnow

settings = get_settings()
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

REQUIRED_FIELDS = ["date", "store", "sku", "quantity"]
OPTIONAL_FIELDS = ["unit_price", "product_name", "size", "color", "category", "receipt_id"]
ALL_FIELDS = REQUIRED_FIELDS + OPTIONAL_FIELDS

SYNONYMS = {
    "date": ["date", "sale_date", "saledate", "transaction_date", "day", "order_date", "invoice_date"],
    "store": ["store", "branch", "store_name", "branch_name", "outlet", "location", "shop"],
    "sku": ["sku", "item_code", "product_code", "barcode", "code", "variant_sku", "item_id"],
    "quantity": ["quantity", "qty", "units", "units_sold", "sold", "pieces"],
    "unit_price": ["unit_price", "price", "selling_price", "rate", "sale_price", "unitprice"],
    "product_name": ["product_name", "product", "item", "item_name", "description", "name"],
    "size": ["size", "sz"],
    "color": ["color", "colour"],
    "category": ["category", "cat", "department", "type"],
    "receipt_id": ["receipt_id", "receipt", "invoice", "invoice_no", "bill_no", "order_id", "transaction_id"],
}

DATE_FORMATS = {
    "auto": None,
    "YYYY-MM-DD": "%Y-%m-%d",
    "DD/MM/YYYY": "%d/%m/%Y",
    "MM/DD/YYYY": "%m/%d/%Y",
    "DD-MM-YYYY": "%d-%m-%Y",
    "DD.MM.YYYY": "%d.%m.%Y",
}

SIZE_MAP = {
    "extra small": "XS", "x-small": "XS", "xsmall": "XS", "xs": "XS",
    "small": "S", "sm": "S", "s": "S",
    "medium": "M", "med": "M", "m": "M",
    "large": "L", "lg": "L", "l": "L",
    "extra large": "XL", "x-large": "XL", "xlarge": "XL", "xl": "XL",
    "xx-large": "XXL", "xxlarge": "XXL", "2xl": "XXL", "xxl": "XXL",
    "free size": "FREE", "one size": "FREE", "freesize": "FREE",
}


def normalise_size(v) -> str:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return ""
    s = str(v).strip()
    if not s:
        return ""
    key = s.lower()
    if key in SIZE_MAP:
        return SIZE_MAP[key]
    # "42.0" -> "42", "EU 42" -> "42"
    m = re.fullmatch(r"(?:eu|uk|us)?\s*(\d+(?:\.5)?)(?:\.0)?", key)
    if m:
        return m.group(1)
    return s.upper()


def _norm_header(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(h).strip().lower()).strip("_")


def suggest_mapping(headers: list[str]) -> dict[str, str]:
    normed = {_norm_header(h): h for h in headers}
    mapping: dict[str, str] = {}
    used = set()
    for field in ALL_FIELDS:
        for syn in SYNONYMS[field]:
            if syn in normed and normed[syn] not in used:
                mapping[field] = normed[syn]
                used.add(normed[syn])
                break
    return mapping


def _is_excel(path: Path) -> bool:
    return path.suffix.lower() in (".xlsx", ".xlsm", ".xls")


def read_preview(path: Path, n: int = 5) -> tuple[list[str], list[dict]]:
    if _is_excel(path):
        df = pd.read_excel(path, engine="openpyxl", nrows=n, dtype=str)
    else:
        df = pd.read_csv(path, nrows=n, dtype=str, encoding_errors="replace", skipinitialspace=True)
    df = df.fillna("")
    return [str(c) for c in df.columns], df.to_dict(orient="records")


def iter_chunks(path: Path):
    """NFR: chunked reading so 100k-row files stay within memory/time budgets."""
    if _is_excel(path):
        df = pd.read_excel(path, engine="openpyxl", dtype=str)
        for start in range(0, len(df), settings.upload_chunk_rows):
            yield df.iloc[start:start + settings.upload_chunk_rows]
    else:
        yield from pd.read_csv(
            path, dtype=str, chunksize=settings.upload_chunk_rows,
            encoding_errors="replace", skipinitialspace=True, keep_default_na=False,
        )


def _parse_dates(s: pd.Series, date_format: str) -> pd.Series:
    fmt = DATE_FORMATS.get(date_format)
    s = s.astype(str).str.strip()
    if fmt:
        return pd.to_datetime(s, format=fmt, errors="coerce")
    iso = pd.to_datetime(s, format="%Y-%m-%d", errors="coerce")
    rest = iso.isna()
    if rest.any():
        iso[rest] = pd.to_datetime(s[rest], format="mixed", dayfirst=True, errors="coerce")
    return iso


def validate_job(db: Session, job: UploadJob) -> None:
    """Validate & normalise every row; writes clean rows to disk and a JSON report on the job."""
    mapping: dict = json.loads(job.column_mapping or "{}")
    missing = [f for f in REQUIRED_FIELDS if not mapping.get(f)]
    if missing:
        raise ValueError(f"Required columns not mapped: {', '.join(missing)}")

    tid = job.tenant_id
    stores = {s.name.strip().lower(): s.id for s in db.scalars(select(Store).where(Store.tenant_id == tid))}
    variants = {
        v.sku: (v.id, float(v.current_price))
        for v in db.scalars(select(ProductVariant).where(ProductVariant.tenant_id == tid))
    }
    # existing imported/POS line keys for cross-upload duplicate detection
    existing = set()
    for sd, st, vid, qty in db.execute(
        select(Sale.sale_date, Sale.store_id, SaleItem.variant_id, SaleItem.quantity)
        .join(SaleItem, SaleItem.sale_id == Sale.id)
        .where(Sale.tenant_id == tid)
    ):
        existing.add((sd.date().isoformat(), st, vid, int(qty)))

    clean_path = UPLOAD_DIR / f"job_{job.id}_clean.csv"
    rejected_path = UPLOAD_DIR / f"job_{job.id}_rejected.csv"
    total = accepted = rejected = 0
    reason_counts: dict[str, int] = {}
    rejected_sample: list[dict] = []
    seen_keys: set = set()
    new_products: set = set()
    returns = 0
    clean_frames = []
    rejected_frames = []
    today = pd.Timestamp(utcnow().date() + timedelta(days=1))

    for chunk_no, chunk in enumerate(iter_chunks(Path(job.stored_path))):
        chunk = chunk.reset_index(drop=True)
        n = len(chunk)
        total += n
        row_no = pd.Series(np.arange(n) + 2 + chunk_no * settings.upload_chunk_rows)  # header = row 1
        get = lambda f: (chunk[mapping[f]].astype(str).str.strip() if mapping.get(f) in chunk.columns
                         else pd.Series([""] * n))
        df = pd.DataFrame({
            "row": row_no,
            "date_raw": get("date"),
            "store_raw": get("store"),
            "sku": get("sku").str.upper(),
            "qty_raw": get("quantity"),
            "price_raw": get("unit_price"),
            "product_name": get("product_name"),
            "size": get("size").map(normalise_size),
            "color": get("color"),
            "category": get("category"),
            "receipt_id": get("receipt_id"),
        })
        reason = pd.Series([""] * n, dtype=object)

        def reject(mask, text):
            nonlocal reason
            m = mask & (reason == "")
            reason[m] = text

        for f, col in (("date", "date_raw"), ("store", "store_raw"), ("sku", "sku"), ("quantity", "qty_raw")):
            reject(df[col].isin(["", "nan", "NaN", "None"]), f"Missing {f}")

        dates = _parse_dates(df["date_raw"], job.date_format)
        reject(dates.isna(), "Invalid date (check date format)")
        reject(dates >= today, "Date is in the future")
        df["date"] = dates.dt.strftime("%Y-%m-%d")

        qty = pd.to_numeric(df["qty_raw"].str.replace(",", ""), errors="coerce")
        reject(qty.isna(), "Quantity is not a number")
        reject((qty.notna()) & (qty != qty.round()), "Quantity must be a whole number")
        reject(qty == 0, "Quantity is zero")
        df["quantity"] = qty.fillna(0).astype(int)

        price = pd.to_numeric(df["price_raw"].str.replace(",", "").str.replace("Rs", "", case=False),
                              errors="coerce")
        has_price = ~df["price_raw"].isin(["", "nan"])
        reject(has_price & (price.isna() | (price <= 0)), "Invalid unit price")

        store_ids = df["store_raw"].str.lower().map(stores)
        reject(store_ids.isna(), "Unknown store (create it under Stores first)")
        df["store_id"] = store_ids.fillna(0).astype(int)

        known = df["sku"].map(lambda s: variants.get(s, (None, None))[0])
        unknown = known.isna()
        can_create = unknown & (df["product_name"] != "") & (df["product_name"] != "nan")
        reject(unknown & ~can_create, "Unknown SKU and no product name to create it")
        reject(can_create & ~has_price, "New SKU needs a unit price")
        df["variant_id"] = known.fillna(0).astype(int)
        df["new_variant"] = can_create

        default_price = df["sku"].map(lambda s: variants.get(s, (None, None))[1])
        df["unit_price"] = pd.to_numeric(price.where(has_price, default_price), errors="coerce")

        ok = reason == ""
        good = df[ok].copy()
        bad = df[~ok].copy()
        bad["reason"] = reason[~ok]

        # flags (kept, not rejected)
        keys = list(zip(good["date"], good["store_id"], good["sku"], good["quantity"], good["unit_price"].round(2)))
        dup = []
        for k, vid in zip(keys, good["variant_id"]):
            in_db = vid and (k[0], k[1], int(vid), int(k[3])) in existing
            dup.append(k in seen_keys or bool(in_db))
            seen_keys.add(k)
        good["is_duplicate"] = dup
        good["is_return"] = good["quantity"] < 0
        returns += int(good["is_return"].sum())
        new_products.update(good.loc[good["new_variant"], "sku"].tolist())

        accepted += len(good)
        rejected += len(bad)
        for r, c in bad["reason"].value_counts().items():
            reason_counts[r] = reason_counts.get(r, 0) + int(c)
        if len(rejected_sample) < 200:
            rejected_sample += bad[["row", "date_raw", "store_raw", "sku", "qty_raw", "reason"]].head(
                200 - len(rejected_sample)).to_dict(orient="records")
        clean_frames.append(good)
        rejected_frames.append(bad)

    clean = pd.concat(clean_frames) if clean_frames else pd.DataFrame()
    # outliers: per-SKU robust rule (quantity far above that SKU's usual line quantity)
    outliers = 0
    if len(clean):
        q = clean["quantity"].clip(lower=0)
        grp = q.groupby(clean["sku"])
        q3 = grp.transform(lambda x: x.quantile(0.75))
        q1 = grp.transform(lambda x: x.quantile(0.25))
        thr = np.maximum(q3 + 3 * (q3 - q1), 10)
        clean["is_outlier"] = q > thr
        outliers = int(clean["is_outlier"].sum())
        clean.to_csv(clean_path, index=False)
    if rejected_frames:
        pd.concat(rejected_frames).to_csv(rejected_path, index=False)

    duplicates = int(clean["is_duplicate"].sum()) if len(clean) else 0
    date_range = [clean["date"].min(), clean["date"].max()] if len(clean) else [None, None]
    job.rows_total = total
    job.rows_accepted = accepted
    job.rows_rejected = rejected
    job.rows_flagged = duplicates + outliers
    job.report = json.dumps({
        "reasons": reason_counts,
        "rejected_sample": rejected_sample,
        "duplicates": duplicates,
        "outliers": outliers,
        "returns": returns,
        "new_skus": sorted(new_products)[:100],
        "new_sku_count": len(new_products),
        "date_range": date_range,
        "stores": sorted(clean["store_raw"].unique().tolist()) if len(clean) else [],
    }, default=str)
    job.status = UploadStatus.awaiting_approval
    db.commit()


def import_job(db: Session, job: UploadJob) -> None:
    """Import validated rows in a single transaction; any error rolls everything back."""
    clean_path = UPLOAD_DIR / f"job_{job.id}_clean.csv"
    if not clean_path.exists():
        raise ValueError("No validated rows to import")
    df = pd.read_csv(clean_path, dtype={"sku": str, "receipt_id": str, "product_name": str, "size": str,
                                        "color": str, "category": str}, keep_default_na=False)
    tid = job.tenant_id
    try:
        # 1. create missing products / variants
        variants = {v.sku: v.id for v in db.scalars(select(ProductVariant).where(ProductVariant.tenant_id == tid))}
        new = df[(df["new_variant"].astype(str) == "True") & (~df["sku"].isin(variants.keys()))]
        products: dict[str, Product] = {}
        for sku, g in new.groupby("sku"):
            r = g.iloc[0]
            pname = str(r["product_name"]).strip()
            price = float(g["unit_price"].astype(float).median())
            p = products.get(pname.lower())
            if p is None:
                p = db.scalar(select(Product).where(Product.tenant_id == tid, Product.name == pname))
            if p is None:
                p = Product(tenant_id=tid, name=pname, category=(r["category"] or "General"),
                            cost_price=round(price * 0.6, 2), selling_price=price)
                db.add(p)
                db.flush()
            products[pname.lower()] = p
            v = ProductVariant(tenant_id=tid, product_id=p.id, sku=sku, size=str(r["size"] or ""),
                               color=str(r["color"] or ""), current_price=price)
            db.add(v)
            db.flush()
            variants[sku] = v.id
        df["variant_id"] = df["sku"].map(variants)

        # 2. one Sale per receipt (or per store/day when no receipt id)
        df["receipt_id"] = df["receipt_id"].astype(str)
        df["grp"] = np.where(df["receipt_id"].isin(["", "nan"]),
                             df["store_id"].astype(str) + "|" + df["date"],
                             df["store_id"].astype(str) + "|" + df["date"] + "|" + df["receipt_id"])
        df["amount"] = df["quantity"] * df["unit_price"].astype(float)
        heads = df.groupby("grp").agg(store_id=("store_id", "first"), date=("date", "first"),
                                      total=("amount", "sum")).reset_index()
        sale_ids = db.execute(
            insert(Sale).returning(Sale.id, sort_by_parameter_order=True),
            [{"tenant_id": tid, "store_id": int(h.store_id), "sale_date": datetime.fromisoformat(h.date),
              "source": SaleSource.upload, "total_amount": round(float(h.total), 2), "upload_job_id": job.id}
             for h in heads.itertuples()],
        ).scalars().all()
        gid = dict(zip(heads["grp"], sale_ids))
        items = [{
            "tenant_id": tid, "sale_id": gid[r.grp], "variant_id": int(r.variant_id), "quantity": int(r.quantity),
            "unit_price": float(r.unit_price), "is_duplicate": str(r.is_duplicate) == "True",
            "is_outlier": str(r.is_outlier) == "True",
        } for r in df.itertuples()]
        for i in range(0, len(items), 5000):
            db.execute(insert(SaleItem), items[i:i + 5000])
        job.status = UploadStatus.completed
        notify(db, tid, f"Upload '{job.file_name}' imported: {len(df)} rows into {len(heads)} sales.")
        db.commit()
    except Exception:
        db.rollback()
        raise


def sample_template_csv() -> str:
    return (
        "date,store,sku,product_name,size,color,quantity,unit_price,receipt_id\n"
        "2026-01-05,Gulberg Branch,OXF-BLK-42,Classic Oxford Shoe,42,Black,2,6500,R-1001\n"
        "2026-01-05,Gulberg Branch,SNK-WHT-41,Casual Sneaker,41,White,1,4800,R-1001\n"
        "2026-01-06,DHA Branch,LOF-BRN-40,Formal Loafer,40,Brown,1,5500,R-1002\n"
        "2026-01-06,DHA Branch,OXF-BLK-42,Classic Oxford Shoe,42,Black,-1,6500,R-1003\n"
    )
