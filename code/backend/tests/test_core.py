"""Functional tests mapped to the report's test cases (UC-01 .. UC-15, NFRs)."""
import time

from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal
from app.models import InventoryAdjustment, Payment, Plan, Role, Subscription, Tenant, User
from app.security import hash_password

from .conftest import make_product, make_store, register, set_stock


def test_register_creates_tenant_free_plan_and_owner(client):
    h, email = register(client, "Rizwan Footwear")
    me = client.get("/api/auth/me", headers=h).json()
    assert me["role"] == "owner" and me["plan"] == "free" and me["business_name"] == "Rizwan Footwear"
    db = SessionLocal()
    subs = db.scalars(select(Subscription).where(Subscription.tenant_id == me["tenant_id"])).all()
    assert len(subs) == 1 and subs[0].plan.value == "free"
    db.close()


def test_duplicate_email_rejected(client):
    _, email = register(client)
    r = client.post("/api/auth/register", json={"business_name": "XY Shoes", "name": "Someone", "email": email,
                                                "password": "Secret@123"})
    assert r.status_code == 409


def test_password_is_hashed(client):
    _, email = register(client)
    db = SessionLocal()
    u = db.scalar(select(User).where(User.email == email))
    assert u.password_hash != "Secret@123" and u.password_hash.startswith("$2")
    db.close()


def test_login_and_wrong_password(client):
    _, email = register(client)
    assert client.post("/api/auth/login", json={"email": email, "password": "Secret@123"}).status_code == 200
    assert client.post("/api/auth/login", json={"email": email, "password": "wrong-pass"}).status_code == 401


def test_suspended_tenant_cannot_login(client):
    h, email = register(client)
    tid = client.get("/api/auth/me", headers=h).json()["tenant_id"]
    db = SessionLocal()
    db.add(User(name="Admin", email=f"admin{tid}@stocksense.pk", password_hash=hash_password("Admin@1234"),
                role=Role.admin))
    db.commit()
    db.close()
    ah = {"Authorization": "Bearer " + client.post("/api/auth/login", json={
        "email": f"admin{tid}@stocksense.pk", "password": "Admin@1234"}).json()["token"]}
    assert client.post(f"/api/admin/tenants/{tid}/suspend", headers=ah).status_code == 200
    r = client.post("/api/auth/login", json={"email": email, "password": "Secret@123"})
    assert r.status_code == 403
    assert client.get("/api/stores", headers=h).status_code == 403  # existing token also blocked
    # admin cannot read business data
    assert client.get("/api/stores", headers=ah).status_code == 403
    assert client.post(f"/api/admin/tenants/{tid}/reactivate", headers=ah).status_code == 200
    assert client.post("/api/auth/login", json={"email": email, "password": "Secret@123"}).status_code == 200


def test_tenant_isolation(client):
    a, _ = register(client, "Tenant A")
    b, _ = register(client, "Tenant B")
    sa = make_store(client, a)
    p = make_product(client, a, skus=("ISO-1",))
    vid = p["variants"][0]["id"]
    set_stock(client, a, sa, vid, 5)
    sale = client.post("/api/sales", headers=a, json={"store_id": sa, "items": [{"variant_id": vid, "quantity": 1}]})
    assert sale.status_code == 201
    # tenant B sees nothing of tenant A and cannot touch it
    assert client.get("/api/stores", headers=b).json() == []
    assert client.get("/api/products", headers=b).json()["total"] == 0
    assert client.get(f"/api/sales/{sale.json()['id']}", headers=b).status_code == 404
    assert client.put(f"/api/stores/{sa}", headers=b, json={"name": "Hacked"}).status_code == 404
    assert client.post("/api/sales", headers=b, json={"store_id": sa, "items": [
        {"variant_id": vid, "quantity": 1}]}).status_code == 404
    # same SKU is allowed in another tenant (unique per tenant only)
    make_product(client, b, skus=("ISO-1",))


def test_manager_limited_to_assigned_store(client, owner):
    s1 = make_store(client, owner, "Gulberg Branch")
    s2 = make_store(client, owner, "DHA Branch")
    r = client.post("/api/users/managers", headers=owner, json={"name": "Store Manager", "email":
                                                                f"mgr{time.time()}@test.pk", "store_id": s1})
    assert r.status_code == 201
    mh = {"Authorization": "Bearer " + client.post("/api/auth/login", json={
        "email": r.json()["email"], "password": r.json()["temporary_password"]}).json()["token"]}
    assert [s["id"] for s in client.get("/api/stores", headers=mh).json()] == [s1]
    p = make_product(client, owner, skus=(f"MGR-{int(time.time())}",))
    vid = p["variants"][0]["id"]
    set_stock(client, owner, s2, vid, 5)
    assert client.post("/api/sales", headers=mh, json={"store_id": s2, "items": [
        {"variant_id": vid, "quantity": 1}]}).status_code == 403
    assert client.post("/api/stores", headers=mh, json={"name": "New"}).status_code == 403
    # duplicate manager email rejected
    assert client.post("/api/users/managers", headers=owner, json={
        "name": "Dup", "email": r.json()["email"], "store_id": s1}).status_code == 409


def test_store_with_sales_is_archived(client, owner):
    s = make_store(client, owner, "Model Town Branch")
    empty = make_store(client, owner, "Temp Branch")
    p = make_product(client, owner, skus=("ARC-1",))
    vid = p["variants"][0]["id"]
    set_stock(client, owner, s, vid, 3)
    client.post("/api/sales", headers=owner, json={"store_id": s, "items": [{"variant_id": vid, "quantity": 1}]})
    assert client.delete(f"/api/stores/{s}", headers=owner).json()["archived"] is True
    assert client.delete(f"/api/stores/{empty}", headers=owner).json()["deleted"] is True
    names = [x["name"] for x in client.get("/api/stores?include_archived=true", headers=owner).json()]
    assert "Model Town Branch" in names and "Temp Branch" not in names


def test_duplicate_sku_rejected(client, owner):
    make_product(client, owner, skus=("DUP-40",))
    r = client.post("/api/products", headers=owner, json={"name": "Other", "cost_price": 1, "selling_price": 2,
                                                          "variants": [{"sku": "dup-40"}]})
    assert r.status_code == 409


def test_inventory_adjustment_negative_rejected_and_logged(client, owner):
    s = make_store(client, owner)
    vid = make_product(client, owner, skus=("ADJ-1",))["variants"][0]["id"]
    r = client.post("/api/inventory/adjust", headers=owner, json={"store_id": s, "variant_id": vid,
                                                                  "new_quantity": -2, "reason": "Damage"})
    assert r.status_code == 422
    set_stock(client, owner, s, vid, 10)
    client.post("/api/inventory/adjust", headers=owner, json={"store_id": s, "variant_id": vid,
                                                              "new_quantity": 8, "reason": "2 pairs damaged"})
    log = client.get("/api/inventory/adjustments", headers=owner).json()["rows"]
    assert log[0]["old_quantity"] == 10 and log[0]["new_quantity"] == 8 and log[0]["reason"] == "2 pairs damaged"


def test_pos_sale_transaction_speed_and_stock_warning(client, owner):
    s = make_store(client, owner)
    p = make_product(client, owner, skus=("POS-41", "POS-42"))
    v1, v2 = (v["id"] for v in p["variants"])
    set_stock(client, owner, s, v1, 5)
    set_stock(client, owner, s, v2, 1)
    t0 = time.perf_counter()
    r = client.post("/api/sales", headers=owner, json={"store_id": s, "items": [
        {"variant_id": v1, "quantity": 2}, {"variant_id": v2, "quantity": 1}]})
    assert r.status_code == 201
    assert time.perf_counter() - t0 < 2.0  # NFR: under 2 seconds
    assert r.json()["total_amount"] == 3 * 6500
    stock = {x["store_id"]: x["quantity"] for x in client.get(f"/api/inventory/stock/{v1}", headers=owner).json()}
    assert stock[s] == 3
    # insufficient stock -> warning, nothing saved
    r = client.post("/api/sales", headers=owner, json={"store_id": s, "items": [{"variant_id": v2, "quantity": 2}]})
    assert r.status_code == 409 and r.json()["insufficient"][0]["available"] == 0
    assert client.get("/api/sales", headers=owner).json()["total"] == 1
    r = client.post("/api/sales", headers=owner, json={"store_id": s, "allow_insufficient": True,
                                                       "items": [{"variant_id": v2, "quantity": 2}]})
    assert r.status_code == 201 and r.json()["warning"]


def test_free_plan_gating_and_subscription(client, owner):
    assert client.get("/api/forecasts", headers=owner).status_code == 402
    assert client.get("/api/recommendations", headers=owner).status_code == 402
    dash = client.get("/api/dashboard", headers=owner).json()
    assert any(a["level"] == "upgrade" for a in dash["alerts"])
    assert dash["has_data"] is False
    card = {"expiry": "12/30", "cvv": "123", "name_on_card": "Test Owner"}
    r = client.post("/api/subscription/upgrade", headers=owner, json={**card, "card_number": "4000000000000002"})
    assert r.status_code == 402
    assert client.get("/api/auth/me", headers=owner).json()["plan"] == "free"  # failed payment keeps plan
    r = client.post("/api/subscription/upgrade", headers=owner, json={**card, "card_number": "4242424242424242"})
    assert r.status_code == 200
    assert client.get("/api/forecasts", headers=owner).status_code == 200
    s = make_store(client, owner)
    assert client.post("/api/subscription/downgrade", headers=owner).status_code == 200
    assert client.get("/api/forecasts", headers=owner).status_code == 402
    assert any(x["id"] == s for x in client.get("/api/stores", headers=owner).json())  # data kept


def test_admin_earnings_include_only_successful_payments(client):
    admin_email = f"earnings-admin-{time.time_ns()}@stocksense.pk"
    db = SessionLocal()
    db.add(User(name="System Admin", email=admin_email, password_hash=hash_password("Admin@1234"),
                role=Role.admin))
    db.commit()
    db.close()
    admin = {"Authorization": "Bearer " + client.post("/api/auth/login", json={
        "email": admin_email, "password": "Admin@1234"}).json()["token"]}

    before = client.get("/api/admin/earnings", headers=admin)
    assert before.status_code == 200
    plan_price = get_settings().paid_plan_price

    seeded_owner, _ = register(client, "Seeded Paid Business")
    tenant_id = client.get("/api/auth/me", headers=seeded_owner).json()["tenant_id"]
    db = SessionLocal()
    current_subscription = db.scalar(select(Subscription).where(
        Subscription.tenant_id == tenant_id, Subscription.end_date.is_(None)))
    current_subscription.plan = Plan.paid
    db.add(Payment(tenant_id=tenant_id, amount=plan_price, card_last4="4242", success=True,
                   message="Demo payment approved"))
    db.commit()
    db.close()
    seeded = client.get("/api/admin/earnings", headers=admin).json()
    assert seeded["total_earnings"] == before.json()["total_earnings"] + plan_price
    assert seeded["successful_payments"] == before.json()["successful_payments"] + 1
    assert seeded["paying_businesses"] == before.json()["paying_businesses"] + 1
    assert seeded["payments"][0]["business_name"] == "Seeded Paid Business"

    owner, _ = register(client, "Earnings Test Business")
    card = {"expiry": "12/30", "cvv": "123", "name_on_card": "Test Owner"}
    declined = client.post("/api/subscription/upgrade", headers=owner, json={
        **card, "card_number": "4000000000000002"})
    assert declined.status_code == 402
    after_decline = client.get("/api/admin/earnings", headers=admin).json()
    assert after_decline["total_earnings"] == seeded["total_earnings"]
    assert after_decline["successful_payments"] == seeded["successful_payments"]

    upgraded = client.post("/api/subscription/upgrade", headers=owner, json={
        **card, "card_number": "4242424242424242"})
    assert upgraded.status_code == 200
    earnings = client.get("/api/admin/earnings", headers=admin)
    assert earnings.status_code == 200
    result = earnings.json()
    assert result["total_earnings"] == seeded["total_earnings"] + plan_price
    assert result["successful_payments"] == seeded["successful_payments"] + 1
    assert result["paying_businesses"] == seeded["paying_businesses"] + 1
    assert result["payments"][0]["business_name"] == "Earnings Test Business"
    assert client.get("/api/admin/earnings", headers=owner).status_code == 403
