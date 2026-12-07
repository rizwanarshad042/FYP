"""UC-05 Manage Products and Variants (SKU unique per tenant)."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from ..deps import Ctx, owner_only, tenant_user
from ..models import Inventory, Product, ProductVariant, SaleItem
from ..schemas import ProductIn, ProductUpdate, VariantIn, VariantUpdate
from ..services.common import money, paginate

router = APIRouter(prefix="/api/products", tags=["products"])


def variant_out(v: ProductVariant, stock: int | None = None) -> dict:
    d = {"id": v.id, "sku": v.sku, "size": v.size, "color": v.color, "current_price": money(v.current_price),
         "is_active": v.is_active, "product_id": v.product_id}
    if stock is not None:
        d["stock"] = stock
    return d


def product_out(p: Product, stock: dict | None = None) -> dict:
    stock = stock or {}
    return {"id": p.id, "name": p.name, "category": p.category, "cost_price": money(p.cost_price),
            "selling_price": money(p.selling_price), "is_active": p.is_active,
            "variants": [variant_out(v, stock.get(v.id, 0)) for v in sorted(p.variants, key=lambda v: (v.size, v.sku))
                         if v.is_active]}


def _check_skus(ctx: Ctx, skus: list[str], exclude_id: int | None = None):
    if len(set(skus)) != len(skus):
        raise HTTPException(409, "Duplicate SKU in request")
    q = select(ProductVariant.sku).where(ProductVariant.tenant_id == ctx.tenant_id, ProductVariant.sku.in_(skus))
    if exclude_id:
        q = q.where(ProductVariant.id != exclude_id)
    dup = ctx.db.scalars(q).all()
    if dup:
        raise HTTPException(409, f"SKU already exists: {', '.join(dup)}")


@router.get("")
def list_products(search: str = "", category: str = "", page: int = 1, page_size: int = 25,
                  ctx: Ctx = Depends(tenant_user)):
    q = select(Product).where(Product.tenant_id == ctx.tenant_id, Product.is_active)
    if search:
        like = f"%{search.lower()}%"
        q = q.where(or_(func.lower(Product.name).like(like), Product.id.in_(
            select(ProductVariant.product_id).where(ProductVariant.tenant_id == ctx.tenant_id,
                                                    func.lower(ProductVariant.sku).like(like)))))
    if category:
        q = q.where(Product.category == category)
    q = q.options(selectinload(Product.variants)).order_by(Product.name)
    res = paginate(ctx.db, q, page, page_size)
    sq = select(Inventory.variant_id, func.sum(Inventory.quantity)).where(Inventory.tenant_id == ctx.tenant_id)
    allowed = ctx.allowed_store_ids()
    if allowed is not None:
        sq = sq.where(Inventory.store_id.in_(allowed))
    stock = dict(ctx.db.execute(sq.group_by(Inventory.variant_id)).all())
    res["rows"] = [product_out(r[0], stock) for r in res["rows"]]
    res["categories"] = sorted(c for c in ctx.db.scalars(
        select(Product.category).where(Product.tenant_id == ctx.tenant_id).distinct()) if c)
    return res


@router.get("/variants")
def list_variants(ctx: Ctx = Depends(tenant_user)):
    """Flat list used by POS / inventory pickers."""
    rows = ctx.db.execute(
        select(ProductVariant, Product.name, Product.category)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(ProductVariant.tenant_id == ctx.tenant_id, ProductVariant.is_active, Product.is_active)
        .order_by(Product.name, ProductVariant.size)).all()
    return [{**variant_out(v), "product_name": n, "category": c} for v, n, c in rows]


@router.post("", status_code=201)
def create_product(body: ProductIn, ctx: Ctx = Depends(owner_only)):
    _check_skus(ctx, [v.sku for v in body.variants])
    p = Product(tenant_id=ctx.tenant_id, name=body.name.strip(), category=body.category.strip() or "General",
                cost_price=body.cost_price, selling_price=body.selling_price)
    ctx.db.add(p)
    ctx.db.flush()
    for v in body.variants:
        ctx.db.add(ProductVariant(tenant_id=ctx.tenant_id, product_id=p.id, sku=v.sku, size=v.size.strip(),
                                  color=v.color.strip(), current_price=v.current_price or body.selling_price))
    try:
        ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "SKU already exists")
    ctx.db.refresh(p)
    return product_out(p)


@router.put("/{product_id}")
def update_product(product_id: int, body: ProductUpdate, ctx: Ctx = Depends(owner_only)):
    p = _get(ctx, product_id)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(p, k, v)
    ctx.db.commit()
    return product_out(p)


@router.delete("/{product_id}")
def delete_product(product_id: int, ctx: Ctx = Depends(owner_only)):
    p = _get(ctx, product_id)
    used = ctx.db.scalar(select(func.count()).select_from(SaleItem).join(
        ProductVariant, ProductVariant.id == SaleItem.variant_id).where(ProductVariant.product_id == p.id))
    if used:
        p.is_active = False
        for v in p.variants:
            v.is_active = False
        ctx.db.commit()
        return {"archived": True}
    for v in p.variants:
        ctx.db.query(Inventory).filter(Inventory.variant_id == v.id).delete()
        ctx.db.delete(v)
    ctx.db.delete(p)
    ctx.db.commit()
    return {"deleted": True}


@router.post("/{product_id}/variants", status_code=201)
def add_variant(product_id: int, body: VariantIn, ctx: Ctx = Depends(owner_only)):
    p = _get(ctx, product_id)
    _check_skus(ctx, [body.sku])
    v = ProductVariant(tenant_id=ctx.tenant_id, product_id=p.id, sku=body.sku, size=body.size.strip(),
                       color=body.color.strip(), current_price=body.current_price or p.selling_price)
    ctx.db.add(v)
    try:
        ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "SKU already exists")
    return variant_out(v)


@router.put("/variants/{variant_id}")
def update_variant(variant_id: int, body: VariantUpdate, ctx: Ctx = Depends(owner_only)):
    v = ctx.db.get(ProductVariant, variant_id)
    if not v or v.tenant_id != ctx.tenant_id:
        raise HTTPException(404, "Variant not found")
    for k, val in body.model_dump(exclude_none=True).items():
        setattr(v, k, val)
    ctx.db.commit()
    return variant_out(v)


def _get(ctx: Ctx, product_id: int) -> Product:
    p = ctx.db.get(Product, product_id)
    if not p or p.tenant_id != ctx.tenant_id:
        raise HTTPException(404, "Product not found")
    return p
