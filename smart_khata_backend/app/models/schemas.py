from typing import List, Optional, Any, Union, Dict
import json
from pydantic import BaseModel, ConfigDict, Field, field_validator
from datetime import datetime, timezone

def utc_now_iso():
    return datetime.now(timezone.utc).isoformat()

class ApiModel(BaseModel):
    """Every model here takes only finite numbers. A program other than the app could send NaN or Infinity, which
    would be saved as a price or a stock that no list or report can show again (8 Dec 2026)."""
    model_config = ConfigDict(allow_inf_nan=False)


# User & Auth
class UserRegister(ApiModel):
    username: str
    password: str
    name: str
    # Registration always creates a new shop and its owner account (SRS UC-01).
    # Employee accounts are created by the owner through /api/employees.
    role: str = "owner"
    employee_id: Optional[str] = None
    store_name: Optional[str] = None
    store_type: Optional[str] = "Kiryana / General Store"
    phone: Optional[str] = None
    city: Optional[str] = "Sahiwal"

class UserLogin(ApiModel):
    username: str
    password: str

class PasswordChange(ApiModel):
    current_password: str
    new_password: str

class TokenResponse(ApiModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    username: str
    name: str
    store_name: Optional[str] = "Smart Khata Store"
    shop_id: Optional[str] = None
    employee_id: Optional[str] = None
    # Only on sign-up: shown once so the owner can reset a forgotten password.
    recovery_code: Optional[str] = None

class PasswordReset(ApiModel):
    username: str
    recovery_code: str
    new_password: str

class PartnerCreate(ApiModel):
    name: str
    username: str
    password: str

# Product & Stock
def clean_aliases(names: Optional[List[str]]) -> Optional[List[str]]:
    """Other names a product is asked for by ('chol', 'sella', 'ٹوٹا چاول'): trimmed, at most 40 characters each,
    no repeats (case ignored), at most 30."""
    if names is None:
        return None
    out: List[str] = []
    seen = set()
    for n in names:
        n = " ".join(str(n or "").split())[:40]
        if n and n.lower() not in seen:
            seen.add(n.lower())
            out.append(n)
    return out[:30]


class ProductCreate(ApiModel):
    name: str
    urdu_name: Optional[str] = None
    category: str
    unit: str # kg, litre, piece, box, etc.
    buying_price: float
    selling_price: float
    current_stock: float = 0.0
    low_stock_threshold: float = 5.0
    supplier_id: Optional[str] = None
    aliases: List[str] = Field(default_factory=list, max_length=60)  # other names for voice (22 Dec 2026)

    @field_validator("aliases")
    @classmethod
    def _aliases(cls, v):
        return clean_aliases(v)

class ProductUpdate(ApiModel):
    name: Optional[str] = None
    urdu_name: Optional[str] = None
    category: Optional[str] = None
    unit: Optional[str] = None
    buying_price: Optional[float] = None
    selling_price: Optional[float] = None
    current_stock: Optional[float] = None
    low_stock_threshold: Optional[float] = None
    supplier_id: Optional[str] = None
    aliases: Optional[List[str]] = Field(None, max_length=60)  # replaces the list when sent

    @field_validator("aliases")
    @classmethod
    def _aliases(cls, v):
        return clean_aliases(v)


class ProductAlias(ApiModel):
    """One more name for a product, learnt when the shopkeeper picks the product a spoken word meant."""
    alias: str = Field(..., min_length=1, max_length=40)

class StockAdjustment(ApiModel):
    product_id: str
    quantity_change: float # + for add, - for spoilage/reduction
    reason: str = "manual_correction"
    # Only when adding stock (all optional, so older app versions keep working):
    buying_price: Optional[float] = None   # paid per unit for the added stock; averaged into the buying price
    selling_price: Optional[float] = None  # one new selling price for all the stock
    paid_from: Optional[str] = None        # wallet that paid; empty or "not_paid" = not paid yet

class ProductResponse(ApiModel):
    id: str
    name: str
    urdu_name: Optional[str] = ""
    category: Optional[str] = "General"
    unit: Optional[str] = "kg"
    buying_price: float = 0.0
    selling_price: float = 0.0
    current_stock: float = 0.0
    low_stock_threshold: float = 5.0
    supplier_id: Optional[str] = None
    barcode: Optional[str] = None
    updated_at: Optional[str] = ""
    aliases: List[str] = []

# Supplier & Purchase Orders
class SupplierCreate(ApiModel):
    name: str
    phone: str
    address: Optional[str] = ""
    notes: Optional[str] = ""

class SupplierResponse(SupplierCreate):
    id: str
    total_purchased: float = 0.0
    total_paid: float = 0.0
    balance_owed: float = 0.0
    updated_at: Optional[str] = ""

class SupplierPaymentCreate(ApiModel):
    amount: float
    wallet: str = "cash"
    note: Optional[str] = None
    client_id: Optional[str] = None

class POLineItem(ApiModel):
    product_id: str
    quantity: float
    unit_cost: float

class PurchaseOrderCreate(ApiModel):
    supplier_id: str
    line_items: List[POLineItem]
    amount_paid_now: float = 0.0
    date: Optional[str] = None
    wallet: Optional[str] = "cash" # wallet the amount paid now came from

# Customer & Khata
class CustomerCreate(ApiModel):
    name: str
    phone: Optional[str] = ""
    address: Optional[str] = ""
    type: Optional[str] = "regular" # regular, farmer, business
    opening_balance: Optional[float] = 0.0
    credit_limit: Optional[float] = 0.0 # 0 = no limit

class CustomerUpdate(ApiModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    type: Optional[str] = None
    credit_limit: Optional[float] = None

class CustomerResponse(ApiModel):
    id: str
    name: str
    phone: Optional[str] = ""
    address: Optional[str] = ""
    type: Optional[str] = "regular"
    balance_due: float = 0.0
    credit_limit: Optional[float] = 0.0
    updated_at: Optional[str] = ""

class CustomerPayment(ApiModel):
    customer_id: str
    amount: float
    payment_method: str = "cash" # cash, jazzcash, easypaisa, nayapay, bank
    note: Optional[str] = "Khata payment received"
    date: Optional[str] = None
    client_id: Optional[str] = None

# Orders & Sales
class OrderLineItem(ApiModel):
    product_id: str
    quantity: float

class OrderCreate(ApiModel):
    line_items: List[OrderLineItem]
    discount: float = 0.0
    payment_method: str # cash, jazzcash, easypaisa, nayapay, bank, credit, partial
    amount_paid_now: float = 0.0
    customer_id: Optional[str] = None
    client_id: Optional[str] = None
    wallet: Optional[str] = None # wallet that received the amount paid now (credit/partial sales)
    # A one-time (walk-in) customer's name, typed or said at the counter. Used only when there is no customer_id:
    # no customer record is made, and the order must be paid in full.
    customer_name: Optional[str] = None  # cut to 80 characters when saved

class OrderResponse(ApiModel):
    id: str
    line_items: List[dict]
    subtotal: float
    discount: float
    total_amount: float
    payment_method: str
    amount_paid_now: float
    amount_added_to_khata: float
    customer_id: Optional[str] = None
    customer_name: Optional[str] = None
    created_at: str
    client_id: Optional[str] = None
    invoice_no: Optional[int] = None
    wallet: Optional[str] = None
    total_returned: Optional[float] = 0.0

class ReturnLine(ApiModel):
    product_id: str
    quantity: float

class ReturnCreate(ApiModel):
    order_id: str
    lines: List[ReturnLine]
    refund_wallet: str = "cash"
    client_id: Optional[str] = None
    note: Optional[str] = None

# Employees, Attendance, Payroll
class EmployeeCreate(ApiModel):
    name: str
    role_title: str
    salary_type: str # monthly, daily
    salary_rate: float
    phone: str
    casual_leave_quota: int = 12
    sick_leave_quota: int = 8
    create_login: bool = False
    username: Optional[str] = None
    password: Optional[str] = None

class EmployeeResponse(ApiModel):
    id: str
    name: str
    role_title: str
    salary_type: str
    salary_rate: float
    phone: str
    casual_leave_quota: int = 12
    sick_leave_quota: int = 8
    leaves_taken: int = 0
    remaining_casual_leaves: int = 12
    remaining_sick_leaves: int = 8
    active: bool = True
    user_account_id: Optional[str] = None
    username: Optional[str] = None
    updated_at: str

class EmployeeUpdate(ApiModel):
    name: Optional[str] = None
    role_title: Optional[str] = None
    salary_type: Optional[str] = None
    salary_rate: Optional[float] = None
    phone: Optional[str] = None
    casual_leave_quota: Optional[int] = None
    sick_leave_quota: Optional[int] = None

class EmployeeLogin(ApiModel):
    username: Optional[str] = None  # required only when the employee has no login yet
    password: str

class LeaveRequestCreate(ApiModel):
    employee_id: str
    leave_type: str # casual, sick
    start_date: str # YYYY-MM-DD
    end_date: str # YYYY-MM-DD
    reason: str

class LeaveRequestResponse(ApiModel):
    id: str
    employee_id: str
    employee_name: str
    leave_type: str
    start_date: str
    end_date: str
    days_requested: int
    paid_days: Optional[int] = None
    unpaid_days: Optional[int] = None
    status: str # approved (recorded by the owner)
    reason: str
    created_at: str

class AttendanceMark(ApiModel):
    employee_id: str
    date: str # YYYY-MM-DD
    status: str # present, absent, half_day, leave, off
    leave_type: Optional[str] = None # casual or sick (for status leave)

class AttendanceResponse(ApiModel):
    id: str
    employee_id: str
    date: str
    status: str
    leave_type: Optional[str] = None
    is_paid: Optional[bool] = None
    updated_at: Optional[str] = ""

class PayrollRunRequest(ApiModel):
    month: str # YYYY-MM

class EmployeePayrollLine(ApiModel):
    employee_id: str
    employee_name: str
    salary_type: str
    salary_rate: float
    days_worked: float
    leave_days: float
    absence_days: float
    half_days: float
    calculated_salary: float
    present_days: Optional[float] = 0
    paid_leave_days: Optional[float] = 0
    unpaid_leave_days: Optional[float] = 0
    off_days: Optional[float] = 0
    unmarked_days: Optional[int] = 0
    deductions: Optional[float] = 0
    # Each salary is marked paid on its own (UC-07), from the Payroll screen or by voice (pay_salary).
    paid: bool = False
    paid_at: Optional[str] = None
    paid_wallet: Optional[str] = None

class PayrollRunResponse(ApiModel):
    id: str
    month: str
    lines: List[EmployeePayrollLine]
    total_payout: float
    status: str = "calculated" # calculated, finalized, paid
    paid: bool = False
    paid_at: Optional[str] = None
    paid_wallet: Optional[str] = None
    finalized_at: Optional[str] = None
    created_at: str

class PayrollPayRequest(ApiModel):
    wallet: str = "cash"

# CashBook & Expenses
class ExpenseCreate(ApiModel):
    category: str # rent, utilities, salary, supplier_payment, misc
    amount: float
    payment_method: str = "cash" # cash, jazzcash, easypaisa, nayapay, bank
    note: str
    date: Optional[str] = None
    override: bool = False # owner allows an expense larger than the wallet balance
    client_id: Optional[str] = None

class ExpenseResponse(ExpenseCreate):
    id: str

class WalletTransferCreate(ApiModel):
    from_wallet: str
    to_wallet: str
    amount: float
    note: Optional[str] = None
    override: bool = False

class CashBookEntry(ApiModel):
    type: str # inflow, outflow
    category: str
    description: str
    amount: float
    payment_method: str
    date: str
    running_balance: float

class CashBookLedgerResponse(ApiModel):
    entries: List[CashBookEntry]
    total_inflow: float
    total_outflow: float
    running_balance: float
    wallet_balances: Dict[str, float] # cash, jazzcash, easypaisa, nayapay, bank balances

# Financial Summary & Dashboard
class DashboardResponse(ApiModel):
    today_revenue: float
    today_profit: float
    cash_collected: float
    order_count: int
    total_products: int
    low_stock_count: int
    pending_khata_count: int
    pending_khata_total: float
    employees_present_today: int
    wallet_balances: Dict[str, float]

class FinancialReportResponse(ApiModel):
    start_date: str
    end_date: str
    total_revenue: float
    cost_of_goods_sold: float
    gross_profit: float
    total_expenses: float
    net_profit: float
    total_returns: float = 0.0
    wallet_balances: Dict[str, float]
    order_count: int = 0  # every order in the period (the dashboard's period cards)
    paid_at_sale: float = 0.0  # cash and wallet sales, and the paid part of partial sales

# Restock Forecast
class ForecastItem(ApiModel):
    product_id: str
    product_name: str
    current_stock: float
    low_stock_threshold: float
    historical_days_with_sales: int
    avg_daily_sales: float
    predicted_7day_demand: float
    needs_restock: bool
    suggested_reorder_qty: float
    method_used: str

class ForecastResponse(ApiModel):
    forecasts: List[ForecastItem]
    generated_at: str

# AI Voice Intent
class VoiceIntentRequest(ApiModel):
    text: str = Field(..., max_length=1000)  # a spoken command is a sentence or two
    context: Optional[dict] = None

    @field_validator("context")
    @classmethod
    def _small_context(cls, v):
        if v is not None and len(json.dumps(v, default=str)) > 2000:
            raise ValueError("context is too large")
        return v

class CartLine(ApiModel):
    product_id: str = Field(..., max_length=100)
    quantity: float = Field(..., ge=0)


class CartVoiceRequest(ApiModel):
    """A spoken command for the open cart on the New Sale screen, with the cart as it is now."""
    text: str = Field(..., max_length=1000)
    cart: List[CartLine] = Field(default_factory=list, max_length=200)
    customer_id: Optional[str] = None
    walk_in_name: Optional[str] = Field(None, max_length=80)  # the walk-in name the app already has
    discount: float = Field(0.0, ge=0)  # the discount already on the bill (Rs.)
    # The product a spoken word meant, picked by the shopkeeper after "did you mean ...?" / "which one?"
    prefer: Optional["PreferProduct"] = None


class PreferProduct(ApiModel):
    word: str = Field(..., min_length=1, max_length=40)
    product_id: str


class CartVoiceResponse(ApiModel):
    action: str  # add, set, remove, clear, discount, payment, customer, new_customer, checkout, none
    ok: bool
    reply: str
    cart: List[dict]
    total: float
    customer: Optional[dict] = None
    walk_in_name: Optional[str] = None
    walk_in: bool = False
    payment_method: Optional[str] = None
    paid_now: Optional[float] = None
    needs_customer: bool = False
    options: List[dict] = []
    new_customer: Optional[dict] = None  # name and phone for the app's Add Customer form (action new_customer)
    discount: Optional[float] = None  # the new discount on the bill (action discount), else unchanged
    unknown_word: Optional[str] = None  # the spoken word no product was sure for (options: what it may mean)
    learn: bool = False  # the app should offer to remember unknown_word as a name of the product picked


class VoiceIntentResponse(ApiModel):
    intent: str
    entities: dict
    reply: str
    raw_text: str
    needs_confirmation: Optional[bool] = False
    confirm_message: Optional[str] = None
    whatsapp_url: Optional[str] = None
    phone_url: Optional[str] = None
    follow_up_prompt: Optional[str] = None
    action_token: Optional[str] = None
    refused: Optional[bool] = False
    confidence: Optional[float] = None # classifier confidence; below 0.60 the user is asked to repeat
    ok: Optional[bool] = None  # True: answered, ready to confirm, or saved; False: refused, unclear, not found or a question

class VoiceConfirmRequest(ApiModel):
    action_token: str

# Offline Sync & Backup
class SyncPullResponse(ApiModel):
    products: List[dict]
    suppliers: List[dict]
    customers: List[dict]
    employees: List[dict]
    server_timestamp: str

class SyncPushPayload(ApiModel):
    orders: List[OrderCreate] = []
    attendance: List[AttendanceMark] = []
    khata_payments: List[CustomerPayment] = []
    returns: List[ReturnCreate] = []
    expenses: List[ExpenseCreate] = []

class SyncPushItemResult(ApiModel):
    client_id: Optional[str] = None
    entity_type: str
    status: str
    message: str
    data: Optional[dict] = None

class SyncPushResponse(ApiModel):
    results: List[SyncPushItemResult]

class BackupExportData(ApiModel):
    version: str = "1.1"
    exported_at: str
    shop_id: Optional[str] = None
    checksum: Optional[str] = None
    counts: Optional[dict] = None
    products: List[dict]
    suppliers: List[dict]
    customers: List[dict]
    orders: List[dict]
    employees: List[dict]
    attendance: List[dict]
    expenses: List[dict]
    customer_payments: List[dict] = []
    returns: List[dict] = []
    purchase_orders: List[dict] = []
    supplier_payments: List[dict] = []
    payroll_runs: List[dict] = []
    leave_requests: List[dict] = []
    wallet_transfers: List[dict] = []


CartVoiceRequest.model_rebuild()
