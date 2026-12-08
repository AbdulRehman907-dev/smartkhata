# Add Stock: buying price, selling price and where the money came from

Short design, 7 Dec 2026. Small change (backend endpoint plus one app dialog).

## Why

When the owner restocks a product, the new stock often costs a different price. Today:

- Inventory → Adjust Stock → Add Stock changes only the quantity. The buying price stays as it was.
- A supplier delivery (Suppliers → Delivery) replaces the buying price with the newest one.

Either way the cost of the stock on hand is wrong, so the profit of every later sale is wrong. On 7 Dec 2026 the owner asked for Add Stock to take the buying price and work out a new average from the old stock and the new stock.

## Decided by the owner (7 Dec 2026)

1. **Buying price:** the average of the stock on hand and the new stock, weighted by quantity.
2. **Selling price:** the owner types one new price. The box starts at the current selling price. A changed price applies to all the stock (it is not averaged).
3. **Supplier deliveries** keep the newest buying price, as SDD 6.2 says. (On 7 Dec they were to use the same average; on 8 Dec 2026 the owner kept the newest price, so the SDD and acceptance test TC-03 do not change.)
4. **Paid from:** Add Stock asks which wallet paid. The money is recorded in the Cash Book as a stock purchase. It is not counted again in profit, because the cost is counted when the goods are sold.

## Approaches considered

- **A. The server works out the average while it adds the stock (chosen).** The rule lives in one place (it was to serve deliveries too, until the owner kept the newest price for them on 8 Dec). The stock, the price and the Cash Book entry change together, in one database transaction.
- **B. The app works out the average and then sends a product update.** That is two requests: if the second fails, the stock and the price disagree. Deliveries would need the same code again. Rejected.
- **C. Keep the newest buying price.** Rejected by the owner.

## The rule (details are my call)

new average = (old stock × old buying price + added quantity × new buying price) ÷ (old stock + added quantity), rounded to 2 decimals.

- Old stock below 0 counts as 0.
- When the old stock or the old buying price is 0, the new buying price is used as it is.
- With no buying price given, the buying price does not change (voice stock additions and customer returns stay as they are).

Example: 10 kg at Rs. 80, then 50 kg at Rs. 100 → (800 + 5000) ÷ 60 = Rs. 96.67.

## API (my call)

`POST /api/products/adjust-stock` takes three new optional fields. App versions that send none of them keep working.

| Field | Meaning |
|---|---|
| `buying_price` | price paid per unit for the added stock, 0 or more |
| `selling_price` | new selling price for all the stock, 0 or more |
| `paid_from` | `cash`, `jazzcash`, `easypaisa`, `nayapay` or `bank`; empty or `not_paid` = not paid yet |

- Prices are only accepted with an addition. A deduction with a price is refused (400).
- An unknown wallet or a negative price is refused (400).

## Cash Book entry (my call)

- When `paid_from` is a wallet, one outflow is saved in the same transaction: category `purchases`, amount = added quantity × the buying price used (the one given, else the current one), note "Stock bought: 50 kg Basmati Rice".
- No entry when that amount is 0 or the stock is not paid for yet.
- No wallet balance check, the same as a supplier delivery.
- The category `purchases` is already left out of profit (`NON_PROFIT_EXPENSE_CATEGORIES`).

## App (my call)

On Add Stock, the Adjust Stock dialog shows, under the quantity:

- **Buying price per unit (Rs.)**, starting at the current buying price.
- **Selling price per unit (Rs.)**, starting at the current selling price.
- **Paid from:** Cash (first), JazzCash, Easypaisa, NayaPay, Bank, Not paid yet.
- A live line, for example "New average buying price: Rs. 96.67 (was Rs. 80.00) · Profit per kg: Rs. 3.33".
- A hint: "Bought from one of your suppliers? Use Suppliers → Delivery, so what you owe them is kept too."

Deduct / Wastage stays as it is.

## Not changing

Voice stock additions, customer returns, deductions, the product edit screen.

## Release

The backend part goes live when it is pushed to `main` (Render). The dialog needs a new APK (build 7), which the owner decides on.
