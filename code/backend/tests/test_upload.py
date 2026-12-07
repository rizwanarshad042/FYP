"""UC-08 upload pipeline + NFR: 100k rows within 5 minutes."""
import io
import time

import numpy as np

from .conftest import make_product, make_store, wait_for


def _upload(client, h, content: bytes, name="sales.csv"):
    r = client.post("/api/uploads", headers=h, files={"file": (name, io.BytesIO(content), "text/csv")})
    assert r.status_code == 201, r.text
    return r.json()


def _validate(client, h, job_id, mapping, fmt="auto"):
    r = client.post(f"/api/uploads/{job_id}/validate", headers=h, json={"column_mapping": mapping,
                                                                        "date_format": fmt})
    assert r.status_code == 200, r.text
    return wait_for(lambda: (lambda j: j if j["status"] in ("awaiting_approval", "failed") else None)(
        client.get(f"/api/uploads/{job_id}", headers=h).json()))


def test_upload_validation_report_and_import(client, owner):
    make_store(client, owner, "Gulberg Branch")
    make_product(client, owner, skus=("UP-42",))
    csv = (
        "Sale Date,Branch,Item Code,Product,Size,Qty,Price\n"
        "01/03/2026,Gulberg Branch,UP-42,Classic Oxford Shoe,42,2,6500\n"
        "01/03/2026,Gulberg Branch,UP-42,Classic Oxford Shoe,42,2,6500\n"       # duplicate -> flagged, kept
        "02/03/2026,Gulberg Branch,UP-42,Classic Oxford Shoe,42,-1,6500\n"      # return
        "31/02/2026,Gulberg Branch,UP-42,Classic Oxford Shoe,42,1,6500\n"       # invalid date
        "03/03/2026,Unknown Branch,UP-42,Classic Oxford Shoe,42,1,6500\n"       # unknown store
        "03/03/2026,Gulberg Branch,NEW-M,Cotton Kurta,Medium,3,2600\n"          # new SKU, size Medium -> M
        "03/03/2026,Gulberg Branch,UP-42,Classic Oxford Shoe,42,abc,6500\n"     # bad quantity
    ).encode()
    job = _upload(client, owner, csv)
    m = job["suggested_mapping"]
    assert m["date"] == "Sale Date" and m["store"] == "Branch" and m["sku"] == "Item Code" and m["quantity"] == "Qty"
    job = _validate(client, owner, job["id"], m, "DD/MM/YYYY")
    assert job["status"] == "awaiting_approval"
    assert job["rows_total"] == 7 and job["rows_accepted"] == 4 and job["rows_rejected"] == 3
    rep = job["report"]
    assert rep["duplicates"] == 1 and rep["returns"] == 1 and rep["new_sku_count"] == 1
    reasons = " ".join(rep["reasons"])
    assert "Invalid date" in reasons and "Unknown store" in reasons and "not a number" in reasons
    assert client.post(f"/api/uploads/{job['id']}/approve", headers=owner).status_code == 200
    done = wait_for(lambda: (lambda j: j if j["status"] in ("completed", "failed") else None)(
        client.get(f"/api/uploads/{job['id']}", headers=owner).json()))
    assert done["status"] == "completed", done["error"]
    sales = client.get("/api/sales?source=Upload", headers=owner).json()
    assert sales["total"] == 3  # grouped per store/day
    variants = {v["sku"]: v for v in client.get("/api/products/variants", headers=owner).json()}
    assert variants["NEW-M"]["size"] == "M"


def test_upload_100k_rows_under_5_minutes(client, owner):
    stores = ["Gulberg Branch", "DHA Branch", "Model Town Branch"]
    for s in stores:
        make_store(client, owner, s)
    skus = [f"BULK-{i}" for i in range(40)]
    make_product(client, owner, name="Bulk Item", skus=tuple(skus), price=3000, cost=1500)
    rng = np.random.default_rng(0)
    n = 100_000
    dates = np.datetime64("2025-01-01") + rng.integers(0, 600, n).astype("timedelta64[D]")
    lines = ["date,store,sku,quantity,unit_price"] + [
        f"{d},{stores[a]},{skus[b]},{q},3000" for d, a, b, q in
        zip(dates.astype(str), rng.integers(0, 3, n), rng.integers(0, 40, n), rng.integers(1, 4, n))]
    t0 = time.time()
    job = _upload(client, owner, "\n".join(lines).encode(), "bulk.csv")
    job = _validate(client, owner, job["id"], job["suggested_mapping"])
    assert job["rows_total"] == n and job["rows_rejected"] == 0
    client.post(f"/api/uploads/{job['id']}/approve", headers=owner)
    done = wait_for(lambda: (lambda j: j if j["status"] in ("completed", "failed") else None)(
        client.get(f"/api/uploads/{job['id']}", headers=owner).json()))
    elapsed = time.time() - t0
    print(f"100k-row upload took {elapsed:.1f}s")
    assert done["status"] == "completed", done["error"]
    assert elapsed < 300
