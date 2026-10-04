import base64
from datetime import date, datetime
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

Password = Annotated[str, StringConstraints(strip_whitespace=False, min_length=12, max_length=128)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)


class Credentials(StrictModel):
    email: str = Field(min_length=3, max_length=254)
    password: Password

    @field_validator("email")
    @classmethod
    def email_format(cls, value):
        if "@" not in value or any(c.isspace() for c in value):
            raise ValueError("Enter a valid email")
        return value.lower()


class CustomerCreate(Credentials):
    name: str = Field(min_length=1, max_length=150)
    phone: str | None = Field(default=None, max_length=40)


class PasswordChange(StrictModel):
    current_password: Password
    new_password: Password


class PasswordReset(StrictModel):
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    new_password: Password


class PolicyCreate(StrictModel):
    claimant_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    policy_number: str = Field(min_length=3, max_length=80)
    policy_type: str = Field(min_length=1, max_length=100)
    status: Literal["active", "lapsed", "cancelled"] = "active"
    effective_start: date
    effective_end: date
    coverages: list[str] = Field(default_factory=list, max_length=30)
    deductibles: dict[str, float] = Field(default_factory=dict)

    @model_validator(mode="after")
    def period(self):
        if self.effective_end < self.effective_start:
            raise ValueError("Policy end must follow start")
        if any(v < 0 or v == float("inf") or v != v for v in self.deductibles.values()):
            raise ValueError("Deductibles must be finite positive amounts")
        return self


class ClaimCreate(StrictModel):
    policy_number: str = Field(min_length=3, max_length=80)
    idempotency_key: str = Field(min_length=8, max_length=100)


class ClaimPatch(StrictModel):
    version: int = Field(ge=0)
    contact_method: str | None = Field(default=None, min_length=3, max_length=254)
    date_of_loss: date | None = None
    time_of_loss: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    reported_date: date | None = None
    loss_location: str | None = Field(default=None, min_length=1, max_length=1000)
    loss_description: str | None = Field(default=None, min_length=1, max_length=8000)
    damage_description: str | None = Field(default=None, min_length=1, max_length=8000)
    safety_status: Literal["safe", "unsafe", "unknown"] | None = None

    @field_validator("date_of_loss", "reported_date")
    @classmethod
    def no_future(cls, value):
        if value and value > datetime.now().date():
            raise ValueError("Please confirm the date; it cannot be in the future")
        return value


class EvidenceUpload(StrictModel):
    idempotency_key: str = Field(min_length=8, max_length=100)
    image_base64: str = Field(min_length=1, max_length=7_000_000)
    description: str = Field(default="", max_length=1000)

    def decode(self):
        return base64.b64decode(self.image_base64, validate=True)


class UserView(BaseModel):
    id: str
    email: str
    role: Literal["claimant", "admin"]
    claimant_id: str | None


class CustomerView(BaseModel):
    id: str
    name: str
    phone: str | None
    email: str


class PolicyView(BaseModel):
    id: str
    found: bool
    claimant_id: str
    policy_number: str
    policyholder_name: str
    policy_line: str
    status: str
    effective_start: date
    effective_end: date
    effective_period: str
    coverages: list[str] = Field(default_factory=list)
    deductibles: dict[str, float] = Field(default_factory=dict)


class ClaimView(BaseModel):
    id: str
    claimant_id: str
    policy_id: str
    status: str
    version: int
    created_at: datetime
    updated_at: datetime
    facts: dict | None
    provenance: dict
    workflow_current: bool
    workflow_error: dict | None
    submitted: Literal[False] = False
    state: dict | None = None
    evidence: list[dict] | None = None
