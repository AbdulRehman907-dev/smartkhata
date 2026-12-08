# Add Stock Average Price Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Stock takes the buying price paid, the selling price and the wallet that paid; the server keeps a quantity-weighted average buying price (also for supplier deliveries) and records the payment in the Cash Book as a stock purchase.

**Architecture:** One helper in `inventory_service.py` works out the average. `_adjust_stock_tx` applies it, sets the selling price and saves the Cash Book entry inside the transaction it already runs in. Deliveries pass their unit cost through the same path. The app dialog only collects the values and shows a preview made with the same formula.

**Tech Stack:** FastAPI + Motor (Python 3.13, `py -3.13 -m pytest`), Flutter (`C:/Users/aar25/Flutter/flutter/bin/flutter test`), in-memory database for tests.

**Spec:** `docs/superpowers/specs/2026-12-07-add-stock-average-price-design.md`

## Global Constraints

- New request fields are optional: an app that sends none of them behaves exactly as today.
- Average = (old stock × old price + added qty × new price) ÷ (old stock + added qty), rounded to 2 decimals; old stock below 0 counts as 0; old stock 0 or old price 0 → the new price as it is; no price given → price unchanged.
- Wallets: `cash`, `jazzcash`, `easypaisa`, `nayapay`, `bank`. Empty or `not_paid` = not paid yet.
- Cash Book entry: category `purchases`, amount = added qty × the buying price used (given, else current), rounded to 2 decimals, note `Stock bought: {qty:g} {unit} {name}`; none when the amount is 0 or not paid; no wallet balance check.
- Keep each file's own line endings (CRLF: `schemas.py`, `routers/inventory.py`, `acceptance_test.py`, `inventory_screen.dart`; LF: `inventory_service.py`; `test_transactions.py` already mixes both, so change only the one line). Use the scratchpad `eol_edit.py` for CRLF files.
- No commits while executing: the owner approves every commit. Never commit `smart_khata_backend/.env` or `Smart_Khata_Session_Report.docx`.
- Acceptance tests run against the in-memory backend, never Atlas.

## Review Focus

1. A decimal quantity (2.5 kg at Rs. 81 onto 10 kg at Rs. 80) gives Rs. 80.20 and a Cash Book amount of Rs. 202.50, not a long float. Test in Task 1.
2. The buying price box emptied while a wallet is chosen: the price stays and the Cash Book uses the current price. Test in Task 1 (server) and Task 3 (app sends no `buying_price`).
3. An old product saved with stock below 0 or a buying price of 0: the new price is used as it is. Test in Task 1.
4. The same product twice in one delivery: averaged one line after the other. Test in Task 2.
5. Text that is not a number in a price box ("abc", "1,200"): nothing is sent and the box says so. Test in Task 3.

---

### Task 1: Server — average price, selling price and paid-from on Add Stock

**Files:**
- Modify: `smart_khata_backend/app/models/schemas.py` (`StockAdjustment`, line 76)
- Modify: `smart_khata_backend/app/services/inventory_service.py` (`_adjust_stock_tx`, line 81)
- Modify: `smart_khata_backend/app/routers/inventory.py` (`adjust_product_stock`, line 57)
- Test: `smart_khata_backend/tests/test_add_stock_average.py` (new)

**Interfaces:**
- Produces: `_average_cost(old_stock: float, old_cost: float, added_qty: float, new_cost: float) -> float` in `inventory_service.py`.
- Produces: `_adjust_stock_tx(product_id: str, quantity_change: float, reason: str, buying_price: Optional[float] = None, selling_price: Optional[float] = None, paid_from: Optional[str] = None) -> Dict[str, Any]`; `adjust_stock(...)` passes keywords through unchanged.
- Produces: `StockAdjustment.buying_price: Optional[float] = None`, `.selling_price: Optional[float] = None`, `.paid_from: Optional[str] = None`.

- [ ] **Step 1: Write the failing tests** (product made through `POST /api/products`: Basmati Rice, kg, buy 80, sell 100, stock 10; stock added through `POST /api/products/adjust-stock`)

```python
async def test_add_stock_averages_the_buying_price(...):   # +50 at 100 -> buying_price 96.67, stock 60
async def test_a_decimal_quantity_rounds_to_paisa(...):     # +2.5 at 81 -> 80.2; with paid_from cash the purchases entry is 202.5
async def test_no_buying_price_keeps_the_price(...):        # +5, no price -> 80.0
async def test_old_stock_or_price_of_zero_uses_the_new_price(...):  # product stock 0 -> +10 at 90 -> 90.0; product buy 0, stock 10 -> +10 at 90 -> 90.0
async def test_old_stock_below_zero_counts_as_zero(...):    # plant current_stock -3 directly -> +10 at 90 -> 90.0
async def test_a_typed_selling_price_applies_to_all_stock(...):    # selling_price 110 -> product selling_price 110.0
async def test_paid_stock_is_a_purchase_in_the_cash_book_not_a_cost_in_profit(...):
    # +50 at 100, paid_from "jazzcash" -> one expense: category "purchases", amount 5000.0, payment_method "jazzcash",
    # note "Stock bought: 50 kg Basmati Rice"; ledger wallet_balances["jazzcash"] == -5000.0;
    # today's /api/reports/summary total_expenses == 0.0
async def test_paid_without_a_price_uses_the_current_price(...):   # +5, paid_from cash, no price -> entry 400.0, price 80.0
async def test_not_paid_saves_no_cash_book_entry(...):      # paid_from None and "not_paid" -> no expenses
async def test_refused_inputs(...):  # 400 each, stock unchanged: deduction with buying_price; paid_from "wallet9"; buying_price -1; selling_price -1
```

- [ ] **Step 2: Run them and watch them fail**

Run: `cd smart_khata_backend && py -3.13 -m pytest tests/test_add_stock_average.py -q -p no:cacheprovider`
Expected: the price and Cash Book tests FAIL (price stays 80, no expense); the refused-input test FAILS with 200.

- [ ] **Step 3: Implement** `_average_cost`, the three `StockAdjustment` fields, the new `_adjust_stock_tx` parameters and the router call `adjust_stock(data.product_id, data.quantity_change, data.reason, buying_price=data.buying_price, selling_price=data.selling_price, paid_from=data.paid_from)`.

Validate before any write (raise `ValueError`, which the router turns into 400). Put `buying_price` / `selling_price` in the same `$set` as `updated_at`, so the stock and prices change in one update. Insert the expense with `"source_type": "stock_purchase"`, `"source_id": product id` and `"date": now`. Take `WALLETS` from `cashbook_service`.

- [ ] **Step 4: Run the new tests and the stock tests**

Run: `py -3.13 -m pytest tests/test_add_stock_average.py tests/test_inventory.py tests/test_returns_cashbook_sync.py -q -p no:cacheprovider`
Expected: all pass.

### Task 2: Server — supplier deliveries use the same average

**Files:**
- Modify: `smart_khata_backend/app/services/inventory_service.py` (`_create_purchase_order_tx`, lines 170–172)
- Modify: `smart_khata_backend/tests/test_transactions.py:49`
- Modify: `smart_khata_backend/scripts/acceptance_test.py:118-120` (TC-03)
- Test: `smart_khata_backend/tests/test_add_stock_average.py`

**Interfaces:**
- Consumes: `adjust_stock(product_id, quantity_change, reason=..., buying_price=...)` from Task 1.

- [ ] **Step 1: Write the failing tests and change the expected values**

```python
async def test_a_delivery_averages_the_buying_price(...):          # stock 10 at 80, delivery 50 at 100 -> 96.67
async def test_the_same_product_twice_in_a_delivery_averages_in_turn(...):  # 10 at 80, lines 10 at 100 then 20 at 70 -> 90.0 then 80.0
```

`test_transactions.py:49`: `assert prod["buying_price"] == 96.67`. TC-03 label: `"Purchase: stock +50, buying price averaged to 96.67, supplier balance +2000"`, check `== 96.67`.

- [ ] **Step 2: Run them and watch them fail**

Run: `py -3.13 -m pytest tests/test_add_stock_average.py -k delivery tests/test_transactions.py -q -p no:cacheprovider`
Expected: FAIL with 100.0 (and 70.0 for the two-line delivery).

- [ ] **Step 3: Implement**: call `adjust_stock(..., buying_price=item.unit_cost)` and delete the separate `update_one` that sets `buying_price`. Change the comment to say the price is averaged (SDD 6.2 wording is the owner's to update).

- [ ] **Step 4: Run the delivery tests and the acceptance suite**

Run: `py -3.13 -m pytest tests/test_add_stock_average.py tests/test_transactions.py tests/test_suppliers_and_numbers.py -q -p no:cacheprovider`, then the acceptance suite in memory (`py -3.13 scripts/acceptance_test.py` with the in-memory backend, as in earlier runs).
Expected: all pass; acceptance 97 of 97 (any other check that depended on the newest price is fixed to the averaged value, and listed in the report).

### Task 3: App — the Add Stock dialog

**Files:**
- Create: `smart_khata_app/lib/core/stock_math.dart`
- Modify: `smart_khata_app/lib/screens/inventory_screen.dart` (`_showStockAdjustmentDialog`, line 576)
- Test: `smart_khata_app/test/add_stock_dialog_test.dart` (new)

**Interfaces:**
- Consumes: the request fields from Task 1.
- Produces: `double averageBuyingPrice({required double oldStock, required double oldPrice, required double addedQty, required double newPrice})`, the same rule as `_average_cost`.

- [ ] **Step 1: Write the failing tests** (MockClient serves one product, Basmati Rice, kg, buy 80, sell 100, stock 10, and records the body posted to `/api/products/adjust-stock`; open the dialog through the product's sheet → "Adjust Stock / مال میں کمی بیشی")

```dart
test('averageBuyingPrice follows the server rule')  // (10,80,50,100) -> 96.67; (0,80,10,90) -> 90; (10,0,10,90) -> 90; (-3,80,10,90) -> 90
testWidgets('Add Stock shows the new average and sends both prices and the wallet')
  // qty 50, buying 100 -> finds 'Rs. 96.67' and 'Profit per kg: Rs. 3.33'; SAVE -> body
  // {product_id, quantity_change: 50, buying_price: 100, selling_price: 100, paid_from: 'cash'}
testWidgets('Not paid yet sends no wallet')         // choose 'Not paid yet' -> body['paid_from'] isNull
testWidgets('An emptied buying price is not sent')  // clear the box -> body has no 'buying_price'
testWidgets('A price that is not a number is not sent')  // 'abc' -> no request, error text under the box
testWidgets('Deduct shows no price boxes')          // tap Deduct -> no 'Buying price' text; body has no prices, no paid_from
```

- [ ] **Step 2: Run them and watch them fail**

Run: `cd smart_khata_app && C:/Users/aar25/Flutter/flutter/bin/flutter test test/add_stock_dialog_test.dart`
Expected: FAIL (no `stock_math.dart`; no price boxes).

- [ ] **Step 3: Implement** `stock_math.dart` and the dialog: two price boxes starting at the product's prices, a "Paid from" dropdown (Cash, JazzCash, Easypaisa, NayaPay, Bank, Not paid yet; values `cash`…`bank`, `null`), the live line "New average buying price: Rs. X (was Rs. Y) · Profit per {unit}: Rs. Z" (shown as "Loss per {unit}" in red when below 0), and the hint "Bought from one of your suppliers? Use Suppliers → Delivery, so what you owe them is kept too." Wrap the content in a `SingleChildScrollView` so the keyboard cannot push it off a small phone.

- [ ] **Step 4: Run the tests and the analyzer**

Run: `flutter test` (whole app) and `flutter analyze`
Expected: all tests pass; analyze reports nothing new.
