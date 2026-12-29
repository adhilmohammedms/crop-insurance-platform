"""What the forms may send. Anything else is refused."""

from __future__ import annotations

import datetime as dt
import re
import uuid
from typing import Annotated, Any, List, Optional

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field


def clean(value: Any) -> Any:
    return re.sub(r"\s+", " ", value).strip() if isinstance(value, str) else value


def long_text(value: Any) -> Any:
    """Keeps line breaks and removes invisible control characters, which the database cannot store."""
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", value.replace("\r\n", "\n")).strip() if isinstance(value, str) else value


def digits(value: Any) -> Any:
    return re.sub(r"[\s\-()]", "", value) if isinstance(value, str) else value


def phone_number(value: str) -> str:
    value = re.sub(r"^(\+?91|0)(?=\d{10}$)", "", value)
    # 555… numbers do not exist in India. The made-up demo farmers use them.
    if not re.fullmatch(r"[6-9]\d{9}|555\d{7}", value):
        raise ValueError("Please enter a 10-digit mobile number.")
    return value


def printable(value: str) -> str:
    if any(ord(ch) < 32 for ch in value):
        raise ValueError("Please remove special characters.")
    return value


Name = Annotated[str, BeforeValidator(clean), AfterValidator(printable), Field(min_length=2, max_length=80)]
Short = Annotated[str, BeforeValidator(clean), AfterValidator(printable), Field(min_length=1, max_length=60)]
Phone = Annotated[str, BeforeValidator(digits), AfterValidator(phone_number)]
Password = Annotated[str, Field(min_length=8, max_length=128)]
Seen = Annotated[str, Field(min_length=1, max_length=64)]                       # the version of the evidence the officer looked at
Outline = Annotated[List[Annotated[List[float], Field(min_length=2, max_length=2)]], Field(min_length=3, max_length=200)]


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FarmerLogin(Form):
    phone: Phone
    password: Annotated[str, Field(min_length=1, max_length=128)]


class OfficerLogin(Form):
    officer_id: Annotated[str, BeforeValidator(clean), AfterValidator(printable), Field(min_length=1, max_length=40)]
    password: Annotated[str, Field(min_length=1, max_length=128)]


class PlotForm(Form):
    name: Short
    survey_number: Annotated[str, BeforeValidator(clean), AfterValidator(printable), Field(min_length=1, max_length=30)]
    crop: Short
    area_hectares: Annotated[float, Field(ge=0.01, le=100)]
    village: Optional[Name] = None
    latitude: Annotated[Optional[float], Field(ge=-90, le=90)] = None
    longitude: Annotated[Optional[float], Field(ge=-180, le=180)] = None


class RegisterForm(Form):
    name: Name
    phone: Phone
    password: Password
    village: Name
    district: Name
    state: Name
    account_name: Name
    account_number: Annotated[str, BeforeValidator(digits), Field(pattern=r"^\d{9,18}$")]
    bank_code: Annotated[str, BeforeValidator(lambda v: digits(v).upper() if isinstance(v, str) else v), Field(pattern=r"^[A-Z]{4}0[A-Z0-9]{6}$")]
    plot: PlotForm
    product_code: Short


class PolicyForm(Form):
    plot_id: uuid.UUID
    product_code: Short


class ScanForm(Form):
    outline: Optional[Outline] = None


class OfficerScanForm(ScanForm):
    file_id: uuid.UUID
    ground_cm: Annotated[Optional[float], Field(ge=0.1, le=1000)] = None        # how much ground one pixel shows


class ClaimForm(Form):
    key: uuid.UUID
    policy_id: uuid.UUID
    crop: Short
    cause: Short
    damage_at: dt.datetime
    description: Annotated[str, BeforeValidator(long_text), Field(min_length=10, max_length=2000)]
    files: Annotated[List[uuid.UUID], Field(max_length=12)]
    previous_code: Annotated[Optional[str], Field(max_length=24)] = None


class ApproveForm(Form):
    amount: Annotated[int, Field(gt=0, le=10**13, description="paise")]
    seen: Seen


class RejectForm(Form):
    reason_type: Short
    reason_text: Annotated[str, BeforeValidator(long_text), Field(min_length=1, max_length=1000)]
    seen: Seen


class PushForm(Form):
    model_config = ConfigDict(extra="ignore")
    endpoint: Annotated[str, Field(pattern=r"^https://", max_length=2000)]
    keys: dict[str, Annotated[str, Field(max_length=200)]]


class EndpointForm(Form):
    endpoint: Annotated[str, Field(max_length=2000)]
