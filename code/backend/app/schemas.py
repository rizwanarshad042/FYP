"""Request bodies (validated with Pydantic)."""
from pydantic import BaseModel, EmailStr, Field, field_validator


class RegisterIn(BaseModel):
    business_name: str = Field(min_length=2, max_length=200)
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class StoreIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    city: str = ""
    address: str = ""


class ManagerIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    store_id: int
    password: str | None = Field(default=None, min_length=8)


class ManagerUpdate(BaseModel):
    name: str | None = None
    store_id: int | None = None
    is_active: bool | None = None


class VariantIn(BaseModel):
    sku: str = Field(min_length=1, max_length=80)
    size: str = ""
    color: str = ""
    current_price: float | None = Field(default=None, gt=0)

    @field_validator("sku")
    @classmethod
    def strip_sku(cls, v: str) -> str:
        return v.strip().upper()


class ProductIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    category: str = "General"
    cost_price: float = Field(ge=0)
    selling_price: float = Field(gt=0)
    variants: list[VariantIn] = []


class ProductUpdate(BaseModel):
    name: str | None = None
    category: str | None = None
    cost_price: float | None = Field(default=None, ge=0)
    selling_price: float | None = Field(default=None, gt=0)


class VariantUpdate(BaseModel):
    size: str | None = None
    color: str | None = None
    current_price: float | None = Field(default=None, gt=0)
    is_active: bool | None = None


class AdjustIn(BaseModel):
    store_id: int
    variant_id: int
    new_quantity: int
    reason: str = Field(min_length=3, max_length=255)


class SaleItemIn(BaseModel):
    variant_id: int
    quantity: int = Field(gt=0)
    unit_price: float | None = Field(default=None, gt=0)


class SaleIn(BaseModel):
    store_id: int
    items: list[SaleItemIn] = Field(min_length=1)
    allow_insufficient: bool = False  # manager confirmed after the warning


class UploadConfirmIn(BaseModel):
    column_mapping: dict[str, str]
    date_format: str = "auto"


class PaymentIn(BaseModel):
    card_number: str = Field(min_length=12, max_length=19)
    expiry: str = Field(pattern=r"^\d{2}/\d{2}$")
    cvv: str = Field(min_length=3, max_length=4)
    name_on_card: str = Field(min_length=2)


class TransferComplete(BaseModel):
    pass


class RecommendationAction(BaseModel):
    quantity: int | None = Field(default=None, gt=0)  # optional override
