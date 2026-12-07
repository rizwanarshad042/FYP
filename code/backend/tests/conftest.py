import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

_tmp = tempfile.mkdtemp(prefix="stocksense_test_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmp, 'test.db').as_posix()}"
os.environ["JWT_SECRET"] = "test-secret"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.database import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as c:
        yield c


_counter = {"n": 0}


def register(client, business="Test Shoes"):
    _counter["n"] += 1
    email = f"owner{_counter['n']}_{int(time.time() * 1000)}@test.pk"
    r = client.post("/api/auth/register", json={"business_name": business, "name": "Owner Test",
                                                "email": email, "password": "Secret@123"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}, email


@pytest.fixture
def owner(client):
    h, _ = register(client)
    return h


def make_store(client, h, name="Gulberg Branch", city="Lahore"):
    r = client.post("/api/stores", json={"name": name, "city": city}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def make_product(client, h, name="Classic Oxford Shoe", skus=("OXF-42",), price=6500, cost=3500):
    r = client.post("/api/products", headers=h, json={
        "name": name, "category": "Footwear", "cost_price": cost, "selling_price": price,
        "variants": [{"sku": s, "size": s.split("-")[-1]} for s in skus]})
    assert r.status_code == 201, r.text
    return r.json()


def set_stock(client, h, store_id, variant_id, qty):
    r = client.post("/api/inventory/adjust", headers=h, json={"store_id": store_id, "variant_id": variant_id,
                                                              "new_quantity": qty, "reason": "Opening stock"})
    assert r.status_code == 200, r.text


def wait_for(fn, timeout=300, every=0.3):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = fn()
        if v:
            return v
        time.sleep(every)
    raise TimeoutError("condition not met")
