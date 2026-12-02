from pydantic import BaseModel, EmailStr, Field, field_validator
from datetime import date, datetime
from typing import Literal, Optional
from pydantic import BaseModel
from decimal import Decimal
from datetime import date, datetime

class UserOut(BaseModel):
    id: int
    email: EmailStr
    full_name: Optional[str] = None
    company: Optional[str] = None
    wage: Optional[float] = None
    is_calculator_enabled: bool = True
    employment_type: str = "employed"
    guild_tax: Optional[float] = None
    has_payslip: bool = False
    role: str
    created_date: datetime | None = None
    updated_date: datetime | None = None
    class Config: from_attributes = True

# Shared input limits: lengths match the DB columns so oversized input is a 422, not a DB error
Name = Field(min_length=1, max_length=255)
Text255 = Field(default=None, max_length=255)
Hours = Field(default=0.0, ge=0, le=24)
EmploymentType = Literal["employed", "self_employed"]
Wage = Field(default=None, ge=0, le=10000)

class UserUpdate(BaseModel):
    full_name: Optional[str] = Text255
    company: Optional[str] = Text255
    wage: Optional[float] = Wage
    is_calculator_enabled: Optional[bool] = None
    employment_type: Optional[EmploymentType] = None
    guild_tax: Optional[float] = Wage

class AdminUserUpdate(BaseModel):
    full_name: Optional[str] = Text255
    company: Optional[str] = Text255
    wage: Optional[float] = Wage
    is_calculator_enabled: Optional[bool] = None
    employment_type: Optional[EmploymentType] = None
    guild_tax: Optional[float] = Wage
    role: Optional[Literal["user", "admin"]] = None

class ProjectIn(BaseModel):
    name: str = Name
    client: str = Field(max_length=255)
    contract: Optional[str] = Field(default="", max_length=255)
    default_hours_worked: float = Field(default=8.0, ge=0, le=24)
    default_travel_time: float = Hours

class ProjectOut(ProjectIn):
    id: int
    archived: bool = False
    created_by: str
    created_date: datetime | None = None
    updated_date: datetime | None = None
    class Config: from_attributes = True

class HotelIn(BaseModel):
    name: str = Name
    address: Optional[str] = Field(default="", max_length=255)

class HotelOut(HotelIn):
    id: int
    created_by: str
    created_date: datetime | None = None
    updated_date: datetime | None = None
    class Config: from_attributes = True

class TimeEntryIn(BaseModel):
    date: date
    project_id: int
    project_name: str = Field(max_length=255)
    hours_worked: float = Hours
    travel_time: float = Hours
    hotel_id: Optional[int] = None
    hotel_name: Optional[str] = Text255
    notes: Optional[str] = Field(default=None, max_length=2000)

class TimeEntryOut(TimeEntryIn):
    id: int
    user_id: int
    created_by: str
    created_date: datetime | None = None
    updated_date: datetime | None = None
    class Config: from_attributes = True

class ReceiptOut(BaseModel):
    id: int
    time_entry_id: int | None
    entry_date: date
    original_filename: str | None
    mime_type: str | None
    size_bytes: int | None
    created_date: datetime
    class Config: from_attributes = True

class ExpenseIn(BaseModel):
    entry_date: date
    vendor: Optional[str] = Text255
    expense_type: Optional[str] = Text255
    total_amount: Decimal = Field(max_digits=10, decimal_places=2)
    receipt_id: Optional[int] = None

class ExpenseOut(BaseModel):
    id: int
    receipt_id: int | None
    receipt_filename: Optional[str] = None
    time_entry_id: int | None
    entry_date: date
    vendor: str | None
    expense_type: str | None
    total_amount: Decimal | None
    currency: str | None
    created_date: datetime
    class Config: from_attributes = True

class ExpenseDailyOut(BaseModel):
    date: date
    count: int
    total: Decimal | None

class ExpenseGroupOut(BaseModel):
    bucket: str
    count: int
    total: Decimal | None

class PayrollProfileOut(BaseModel):
    created_by: str
    tax_code: str | None
    created_date: datetime
    updated_date: datetime
    class Config: from_attributes = True

class WeeklyEarningsOut(BaseModel):
    id: int
    week_start: date
    gross_pay: Decimal | None
    paye_tax: Decimal | None
    national_insurance: Decimal | None
    pension: Decimal | None
    net_pay: Decimal | None
    hourly_wage: Decimal | None
    tax_week: Optional[int] = None
    employment_type: str = "employed"
    guild_tax: Decimal | None = None
    is_manual_wage: bool = False
    created_at: datetime
    class Config: from_attributes = True

class PayslipFileOut(BaseModel):
    id: int
    filename: str
    tax_year: str
    tax_week: int
    doc_type: str = "payslip"
    process_date: date
    created_at: datetime
    class Config: from_attributes = True

class TrainingOut(BaseModel):
    id: int
    name: str
    expiry_date: Optional[date] = None
    filename: str
    mime_type: str
    created_at: datetime
    class Config: from_attributes = True

class TrainingUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    expiry_date: Optional[date] = None

class NoteIn(BaseModel):
    date: date
    content: str = Field(max_length=2000)

class NoteOut(NoteIn):
    id: int
    created_by: str
    created_at: datetime
    updated_at: datetime
    class Config: from_attributes = True

class ManualPayslipIn(BaseModel):
    tax_code: str = ""
    total_gross_pay: Decimal = Decimal("0")
    gross_for_tax: Decimal = Decimal("0")
    paye_tax: Decimal = Decimal("0")
    national_insurance: Decimal = Decimal("0")
    pension: Decimal = Decimal("0")
    tax_period: int = 1
    ytd_gross: Decimal = Decimal("0")
    ytd_tax: Decimal = Decimal("0")
    ytd_ni: Decimal = Decimal("0")
    calculated_net_pay: Decimal = Decimal("0")
    deductions_total: Decimal = Decimal("0")
    process_date: Optional[str] = None

    @field_validator("process_date")
    @classmethod
    def validate_process_date(cls, v):
        if v is None:
            return v
        try:
            datetime.strptime(v, "%d/%m/%Y")
        except ValueError:
            raise ValueError("Process date must be in DD/MM/YYYY format")
        return v

class HolidayIn(BaseModel):
    date: date
    type: Literal["paid", "unpaid", "gift"]
    notes: Optional[str] = Field(default=None, max_length=1000)

class HolidayOut(HolidayIn):
    id: int
    created_by: str
    created_at: datetime
    class Config: from_attributes = True

class ConstructionDetailOut(BaseModel):
    id: int
    project_id: Optional[int] = None
    project_name: Optional[str] = None
    folder_path: Optional[str] = None
    name: str
    manufacturer: str
    details: Optional[str] = None
    filename: str
    mime_type: Optional[str] = None
    size_bytes: Optional[int] = None
    created_at: datetime
    updated_at: Optional[datetime] = None
    class Config: from_attributes = True

class ConstructionDetailUpdate(BaseModel):
    name: Optional[str] = Text255
    manufacturer: Optional[str] = Text255
    details: Optional[str] = Field(default=None, max_length=2000)
    project_id: Optional[int] = None
    folder_path: Optional[str] = Field(default=None, max_length=500)

class ProjectShareUpdate(BaseModel):
    user_ids: list[int]

class UserShareInfo(BaseModel):
    user_id: int
    email: str
    full_name: Optional[str] = None
    role: str
    is_shared: bool


