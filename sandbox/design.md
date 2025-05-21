# Trading Simulation Account Management System — Engineering Design

## 1. Scope and Architecture

Build a small, single-user, in-memory account management system with:

- Account creation.
- Cash deposits and withdrawals.
- Whole-share purchases and sales at current market prices.
- Current cash, holdings, portfolio value, and profit/loss reporting.
- A complete chronological transaction ledger.
- Validation preventing overdrafts, unaffordable purchases, and overselling.
- A Gradio 6 browser interface.
- Backend unit tests using only the Python standard library.

### Flat file structure

All files reside in the same directory:

| File | Owner | Responsibility |
|---|---|---|
| `trading_account.py` | backend_engineer | Domain model, pricing, validation, transactions, valuation |
| `app.py` | frontend_engineer | Gradio 6 UI and adapters between UI values and backend objects |
| `test_trading_account.py` | test_engineer | Standard-library `unittest` backend tests |

The backend must not import Gradio. The frontend must not duplicate account or trading business rules. Tests must not import the frontend.

### Deliberate scope limits

- State is in memory and is lost when the browser session or process ends.
- There is one account per Gradio browser session, not a multi-user authentication system.
- Only integer share quantities are supported.
- There are no fees, taxes, interest, limit orders, or short selling.
- “At any point in time” means reports can be generated on demand using current prices. Historical portfolio reconstruction at arbitrary timestamps is not required.
- Deposits, withdrawals, and trades are synchronous and atomic from the caller’s perspective.

---

## 2. Financial and Reporting Semantics

Use `decimal.Decimal` for all backend monetary values and calculations. Do not use binary floats for ledger arithmetic.

### Account baselines

Track two related values:

- **Initial deposit:** the amount of the first successful deposit; remains unchanged thereafter.
- **Net deposits:** total successful deposits minus total successful withdrawals.

Define:

- **Holdings value:** sum of `quantity × current share price` for every held symbol.
- **Total portfolio value:** cash balance plus holdings value.
- **Profit/loss:** total portfolio value minus net deposits.

For an account funded only by its initial deposit, this is exactly:

`profit/loss = total portfolio value − initial deposit`

Using net deposits generalizes that calculation correctly when additional deposits or withdrawals occur: moving the user’s own cash into or out of the account must not itself appear as investment profit or loss. Net deposits may become negative if the user withdraws previously earned gains; the formula remains valid.

Before the first deposit:

- Initial deposit is `None`.
- Net deposits are zero.
- Cash, total portfolio value, and profit/loss are zero.

### Monetary rules

- Public cash operations accept `Decimal`, `int`, or `str`; strings avoid binary-float conversion problems.
- Convert inputs using decimal-safe construction, rejecting malformed values.
- Reject NaN, positive or negative infinity, zero, negative amounts, and values with fractional-cent precision.
- Do not silently round invalid user input.
- Prices must be finite and greater than zero.
- Share prices and calculated cash amounts are stored as `Decimal`.
- Reports expose exact `Decimal` values; formatting to two decimal places belongs in the frontend.

---

## 3. Backend Module: `trading_account.py`

**Assigned to: backend_engineer**

Use only standard-library modules such as `dataclasses`, `datetime`, `decimal`, `enum`, and `typing`.

### 3.1 Exceptions

Define the following exception hierarchy so the frontend can catch one base exception for expected user-facing failures:

- `TradingError(Exception)`: base class for expected domain failures.
- `ValidationError(TradingError)`: malformed owner, amount, quantity, price, or other input.
- `UnknownSymbolError(TradingError)`: no price is available for the requested symbol.
- `InsufficientFundsError(TradingError)`: withdrawal or purchase exceeds available cash.
- `InsufficientHoldingsError(TradingError)`: sale quantity exceeds current holdings, including attempts to sell an unowned symbol.

Exception messages should be concise and suitable for direct display in the UI.

### 3.2 Pricing API

Define a price-provider type as a callable accepting a canonical symbol and returning a `Decimal`-compatible current price.

#### `get_share_price`

`get_share_price(symbol: str) -> Decimal`

Behavior:

- Trim surrounding whitespace and convert the symbol to uppercase.
- Return fixed current prices:
  - `AAPL`: `150.00`
  - `TSLA`: `250.00`
  - `GOOGL`: `100.00`
- Raise `UnknownSymbolError` for unsupported or blank symbols.
- Return a new immutable `Decimal` value rather than exposing a mutable price structure.

Keep the fixed prices in a module-level private mapping. These values are part of the shared backend/frontend/test contract.

### 3.3 Enumerations and Immutable Records

#### `TransactionType`

A string-valued `Enum` with:

- `DEPOSIT`
- `WITHDRAWAL`
- `BUY`
- `SELL`

#### `Transaction`

A frozen dataclass representing one successful operation. Fields:

| Field | Type | Meaning |
|---|---|---|
| `transaction_id` | `int` | Per-account sequential identifier, starting at 1 |
| `recorded_at` | `datetime` | Timezone-aware UTC timestamp |
| `kind` | `TransactionType` | Operation type |
| `symbol` | `str \| None` | Canonical symbol for trades; otherwise `None` |
| `quantity` | `int \| None` | Share quantity for trades; otherwise `None` |
| `unit_price` | `Decimal \| None` | Execution price for trades; otherwise `None` |
| `cash_delta` | `Decimal` | Signed cash effect of the operation |
| `cash_balance_after` | `Decimal` | Cash balance immediately after the operation |

Cash-delta signs:

- Deposit: positive.
- Withdrawal: negative.
- Buy: negative, equal to total purchase cost.
- Sell: positive, equal to sale proceeds.

Only successful operations receive IDs and transaction records. Failed operations must not consume an ID.

#### `PositionValuation`

A frozen dataclass with:

- `symbol: str`
- `quantity: int`
- `current_price: Decimal`
- `market_value: Decimal`

#### `PortfolioSnapshot`

A frozen dataclass representing one internally consistent, on-demand report:

- `as_of: datetime`: timezone-aware UTC report time.
- `cash_balance: Decimal`
- `positions: tuple[PositionValuation, ...]`
- `holdings_value: Decimal`
- `total_value: Decimal`
- `initial_deposit: Decimal | None`
- `net_deposits: Decimal`
- `profit_or_loss: Decimal`

Positions must be sorted by symbol for deterministic display and testing. Each held symbol’s price should be obtained once while constructing a snapshot.

### 3.4 `TradingAccount`

The account object must remain deepcopy-able so it can be stored in `gr.State`. Do not give it locks, open files, or other non-deepcopy-able attributes.

#### Construction

`TradingAccount(owner: str, price_provider: Callable[[str], Decimal] | None = None) -> None`

- Owner must be nonempty after trimming.
- Store the trimmed owner.
- If no provider is supplied, use the module-level `get_share_price`.
- Initialize zero cash, empty holdings, an empty ledger, no initial deposit, zero net deposits, and transaction ID counter at zero.

The optional provider supports deterministic tests with changing prices without changing production behavior.

#### Read-only properties

`owner(self) -> str`

`cash_balance(self) -> Decimal`

`initial_deposit(self) -> Decimal | None`

`net_deposits(self) -> Decimal`

Return immutable values only.

#### Account factory

`create_account(owner: str, price_provider: Callable[[str], Decimal] | None = None) -> TradingAccount`

Validate and return a new empty account. This is the preferred frontend entry point for account creation.

#### Cash operations

`deposit(self, amount: Decimal | int | str) -> Transaction`

- Validate the amount before changing state.
- Increase cash and net deposits by the same amount.
- If this is the first successful deposit, set the initial deposit.
- Append a `DEPOSIT` transaction.
- Subsequent deposits do not change the initial deposit.

`withdraw(self, amount: Decimal | int | str) -> Transaction`

- Validate the amount.
- Reject the operation if `amount > cash_balance`.
- Withdrawing the exact cash balance is valid and leaves zero cash.
- Decrease cash and net deposits by the amount.
- Do not sell holdings automatically.
- Append a `WITHDRAWAL` transaction.

#### Trading operations

`buy_shares(self, symbol: str, quantity: int) -> Transaction`

- Canonicalize the symbol and validate quantity before changing state.
- Quantity must be an actual integer greater than zero; explicitly reject booleans.
- Obtain and validate the current price.
- Calculate total cost as `Decimal(quantity) × unit_price`.
- Reject the purchase if total cost exceeds current cash.
- A purchase costing exactly the available cash is valid.
- Deduct the cost, increase the holding, and append a `BUY` transaction containing the execution price and total cash effect.

`sell_shares(self, symbol: str, quantity: int) -> Transaction`

- Canonicalize the symbol and validate quantity.
- Reject the sale if the current holding is less than the requested quantity.
- Selling the entire position is valid.
- Obtain and validate the current price before mutating the account.
- Add sale proceeds to cash and decrease the holding.
- Remove positions whose quantity reaches zero.
- Append a `SELL` transaction.
- Do not alter initial deposit or net deposits for either trade type.

#### Holdings and history reports

`get_holdings(self) -> dict[str, int]`

Return a new dictionary containing only positive positions, ordered by symbol. Callers must not be able to mutate internal holdings through the result.

`get_transactions(self) -> tuple[Transaction, ...]`

Return all successful transactions in chronological recording order, which must also be ascending transaction-ID order. The immutable tuple and frozen records prevent accidental ledger modification.

#### Portfolio reports

`get_portfolio_snapshot(self) -> PortfolioSnapshot`

- Price current holdings using the configured price provider.
- Compute cash, holdings value, total value, net deposits, and profit/loss from the same account state.
- Return a snapshot even for an empty account.

`get_total_portfolio_value(self) -> Decimal`

Return current cash plus current holdings market value.

`get_profit_or_loss(self) -> Decimal`

Return current total portfolio value minus net deposits. Positive values are gains; negative values are losses.

### 3.5 State Integrity Requirements

Every mutating method must validate all user input, prices, affordability, and holdings before making any state change.

After every rejected operation, all of the following must remain unchanged:

- Cash balance.
- Holdings.
- Transaction history.
- Initial deposit.
- Net deposits.
- Next transaction ID.

No operation may create a negative cash balance or negative share position.

---

## 4. Frontend Module: `app.py`

**Assigned to: frontend_engineer**

Build the UI with `gradio` and import the backend only through its public contract.

### 4.1 UI Layout

Use one `gr.Blocks` application containing:

1. **Account**
   - Owner `gr.Textbox`.
   - “Create / Reset Account” `gr.Button`.

2. **Cash operations**
   - Amount `gr.Number`.
   - Deposit and Withdraw buttons.

3. **Share operations**
   - Symbol `gr.Dropdown` with `AAPL`, `TSLA`, and `GOOGL`.
   - Quantity `gr.Number`, initially `1`.
   - Buy and Sell buttons.

4. **Status**
   - A non-interactive `gr.Textbox` for success messages.
   - Expected validation failures displayed with `gr.Error`.

5. **Current portfolio**
   - A Refresh button.
   - A `gr.Markdown` summary showing owner, cash, initial deposit, net deposits, holdings value, total portfolio value, and signed profit/loss.
   - A holdings `gr.Dataframe` with columns:
     - Symbol
     - Quantity
     - Current price
     - Market value

6. **Transaction history**
   - A `gr.Dataframe` with columns:
     - ID
     - Timestamp UTC
     - Type
     - Symbol
     - Quantity
     - Unit price
     - Cash change
     - Cash balance after

All monetary values displayed in tables or Markdown should be formatted to two decimal places. Blank optional trade fields should be shown for cash transactions rather than misleading zeroes.

### 4.2 Session State

Create `account_state = gr.State(None)`.

- A created `TradingAccount` is stored in this state.
- Do not use a module-global account; that would leak state between browser users.
- Include `account_state` as an input and output of every account-mutating event.
- State persists within a page session but is not expected to survive a page reload or server restart.
- Create/reset replaces only the current session’s account after validating the new owner.

### 4.3 Frontend Types and Helpers

For handler annotations, define two conceptual tuple shapes:

- `DashboardView`: summary Markdown string, holdings row list, transaction row list.
- `ActionResult`: updated `TradingAccount`, status string, and the three dashboard values.

Use `list[list[str]]` for Dataframe results to avoid requiring pandas or other optional packages.

#### Input adapters

`parse_money(value: float | int | None) -> Decimal`

- Reject `None`.
- Convert through `str(value)` before constructing `Decimal`; do not use `Decimal(value)` directly on a float.
- Allow backend validation to provide the final domain checks.

`parse_quantity(value: float | int | None) -> int`

- Reject `None`, booleans, fractional values, and non-finite values.
- An integer-valued Gradio number such as `2.0` may become `2`.
- Never silently truncate `2.5` to `2`.

`require_account(account: TradingAccount | None) -> TradingAccount`

Raise a user-facing `gr.Error` instructing the user to create an account when state is `None`.

`format_money(value: Decimal | None) -> str`

Format monetary values consistently; render an unset initial deposit as `N/A`.

#### Rendering

`render_dashboard(account: TradingAccount | None) -> tuple[str, list[list[str]], list[list[str]]]`

- For `None`, return instructions to create an account and two empty tables.
- Otherwise, obtain one `PortfolioSnapshot` and build all summary and holdings values from that same snapshot.
- Obtain transaction rows from `get_transactions()`.
- Do not call separate valuation methods repeatedly and risk mixing different prices in one view.

`success_result(account: TradingAccount, message: str) -> tuple[TradingAccount, str, str, list[list[str]], list[list[str]]]`

Combine the account, success message, and refreshed dashboard in the exact output order used by event wiring.

### 4.4 Event Handlers

Each mutating handler must:

1. Require an existing account where applicable.
2. Convert UI values using the adapters.
3. Call exactly one backend operation.
4. Catch `TradingError` and raise `gr.Error` with its message.
5. On success, return the updated account state and a fully refreshed dashboard.

If a handler raises `gr.Error`, it must not return a partially updated view or claim success.

#### Handler signatures

`create_account_handler(owner: str) -> tuple[TradingAccount, str, str, list[list[str]], list[list[str]]]`

`deposit_handler(account: TradingAccount | None, amount: float | int | None) -> tuple[TradingAccount, str, str, list[list[str]], list[list[str]]]`

`withdraw_handler(account: TradingAccount | None, amount: float | int | None) -> tuple[TradingAccount, str, str, list[list[str]], list[list[str]]]`

`buy_handler(account: TradingAccount | None, symbol: str | None, quantity: float | int | None) -> tuple[TradingAccount, str, str, list[list[str]], list[list[str]]]`

`sell_handler(account: TradingAccount | None, symbol: str | None, quantity: float | int | None) -> tuple[TradingAccount, str, str, list[list[str]], list[list[str]]]`

`refresh_handler(account: TradingAccount | None) -> tuple[str, list[list[str]], list[list[str]]]`

### 4.5 App Construction and Startup

`build_app() -> gr.Blocks`

Construct components and wire all events, returning the Blocks instance without launching the server.

`main() -> None`

Launch the module-level app with `demo.launch(show_error=True)`.

Expose `demo` by calling `build_app()` at module scope, and invoke `main()` only under the standard main-entry guard so importing `app.py` does not start a server.

### 4.6 Required Gradio 6 API Guidance

The frontend engineer should follow these current API rules explicitly:

- Use `gr.Blocks`, `gr.Row`, and `gr.Column` as context managers.
- Use component classes directly: `gr.Textbox`, `gr.Number`, `gr.Dropdown`, `gr.Button`, `gr.Markdown`, `gr.Dataframe`, and `gr.State`.
- Construct Dataframes with `headers=[...]`, `value=[]`, `type="array"`, and `interactive=False`. Return plain row lists in the same column order; do not return pandas objects.
- Use `interactive=False` for output text components. Do not use obsolete update helpers merely to change values; return the new values directly.
- Wire buttons with `.click(fn=..., inputs=[...], outputs=[...])`.
- Callback positional parameters must exactly match `inputs`. Return one tuple item per entry in `outputs`.
- Use the Blocks instance’s `demo.load(...)` for initial rendering. Do not use `gr.Blocks.load(...)` as the older external-app loading pattern.
- A `gr.State` value must be included in both inputs and outputs when it is read and updated. The backend account and its frozen records are intentionally deepcopy-able for this reason.
- Use `gr.Error(message)` for expected backend validation failures. `show_error=True` on launch additionally makes unexpected callback exceptions visible during development.
- Do not pass removed or deprecated arguments such as `enable_queue`, `status_tracker`, or `show_tips`.
- Do not add a deprecated `Interface.load()` pattern or a class-level `Blocks.load()` call.
- `api_name=None` does not mean an event has no named API endpoint in current Gradio; no REST API is part of this task, so do not build or test against generated endpoint names.
- Leave host and port selection to Gradio unless runtime requirements later demand otherwise.

---

## 5. Backend Unit Tests: `test_trading_account.py`

**Assigned to: test_engineer**

Use `unittest` and `unittest.mock` only. Do not require `pytest`, pandas, or Gradio.

Run with:

`uv run python -m unittest -v test_trading_account.py`

### 5.1 Test Helpers

Define a mutable fake price provider for valuation tests:

`MutablePriceProvider(initial_prices: dict[str, Decimal]) -> None`

`__call__(self, symbol: str) -> Decimal`

`set_price(self, symbol: str, price: Decimal | int | str) -> None`

It should return configured prices and raise `UnknownSymbolError` for unknown symbols.

Use Decimal constants throughout expected-value assertions. Prefer `assertRaises` for exception types and compare complete state before and after rejected operations.

### 5.2 Required Test Coverage

#### Pricing tests

`test_fixed_prices(self) -> None`

Verify the three exact fixed prices.

`test_price_lookup_normalizes_symbol(self) -> None`

Verify whitespace and lowercase input resolve to the canonical symbol.

`test_unknown_or_blank_symbol_is_rejected(self) -> None`

Verify `UnknownSymbolError`.

#### Creation and deposit tests

`test_new_account_is_empty(self) -> None`

Verify zero cash, no initial deposit, zero net deposits, empty holdings/history, zero total value, and zero profit/loss.

`test_blank_owner_is_rejected(self) -> None`

`test_first_deposit_sets_initial_baseline(self) -> None`

Deposit `1000`; verify cash, initial deposit, net deposits, transaction type, positive cash delta, and balance after.

`test_later_deposits_do_not_replace_initial_deposit(self) -> None`

Verify initial deposit remains `1000` while net deposits and cash increase.

`test_invalid_deposits_do_not_change_state(self) -> None`

Cover zero, negative, malformed, NaN, infinity, and fractional-cent values.

#### Withdrawal tests

`test_withdrawal_updates_cash_and_net_deposits(self) -> None`

`test_withdrawing_exact_balance_is_allowed(self) -> None`

`test_overwithdrawal_is_rejected_atomically(self) -> None`

Verify balance, ledger, baseline fields, and next transaction ID remain unchanged.

`test_invalid_withdrawal_amounts_are_rejected(self) -> None`

#### Trading tests

`test_buy_updates_cash_holdings_and_transaction(self) -> None`

Starting with `1000`, buying two AAPL at `150` must leave:

- Cash `700`.
- Two AAPL.
- Holdings value `300`.
- Total portfolio value `1000`.
- Profit/loss `0`.
- A buy transaction with unit price `150` and cash delta `-300`.

`test_buy_with_exact_available_cash_is_allowed(self) -> None`

`test_unaffordable_buy_is_rejected_atomically(self) -> None`

`test_sell_updates_cash_and_holdings(self) -> None`

After the standard two-AAPL purchase, selling one must leave cash `850`, one AAPL, and a sale cash delta of `150`.

`test_selling_entire_position_removes_zero_holding(self) -> None`

`test_overselling_and_selling_unowned_symbol_are_rejected(self) -> None`

`test_invalid_trade_quantities_are_rejected(self) -> None`

Cover zero, negative, fractional, boolean, and non-integer values.

`test_unknown_symbol_purchase_is_rejected(self) -> None`

`test_rejected_trades_do_not_create_transactions(self) -> None`

#### Valuation and profit/loss tests

`test_price_increase_creates_unrealized_profit(self) -> None`

With two AAPL bought at `150` from a `1000` deposit, increase AAPL to `200`:

- Cash remains `700`.
- Holdings value becomes `400`.
- Total value becomes `1100`.
- Profit/loss becomes `100`.

`test_price_decrease_creates_loss(self) -> None`

Reduce AAPL to `100`; total value must be `900` and profit/loss `-100`.

`test_sale_realizes_gain_without_double_counting(self) -> None`

After the price rises to `200`, sell one share. Cash must be `900`, remaining holdings value `200`, total value `1100`, and profit/loss `100`.

`test_additional_deposit_is_not_reported_as_profit(self) -> None`

Starting from the gain scenario, deposit `500`. Total value becomes `1600`, net deposits `1500`, and profit/loss remains `100`.

`test_withdrawal_is_not_reported_as_a_loss(self) -> None`

Then withdraw `100`. Total value becomes `1500`, net deposits `1400`, and profit/loss remains `100`.

`test_empty_account_snapshot_is_consistent(self) -> None`

`test_snapshot_matches_individual_reporting_methods(self) -> None`

Verify cash, positions, holdings value, total value, initial deposit, net deposits, and profit/loss.

#### History and encapsulation tests

`test_transactions_are_complete_and_chronological(self) -> None`

Exercise deposit, buy, sell, withdrawal, and another deposit. Verify IDs, operation order, UTC timestamps, symbols, quantities, execution prices, signed cash deltas, and balances after.

`test_holdings_result_cannot_mutate_account(self) -> None`

Modify the returned dictionary and verify subsequent holdings are unchanged.

`test_transaction_history_is_immutable_and_positions_are_sorted(self) -> None`

Verify tuple/frozen-record behavior and deterministic snapshot ordering.

---

## 6. Integration and Acceptance Checks

After the three files are complete, run:

1. `uv run python -m unittest -v test_trading_account.py`
2. `uv run python app.py`
3. In the browser:
   - Create an account.
   - Deposit `1000`.
   - Buy two AAPL.
   - Sell one AAPL.
   - Attempt an overdraft, unaffordable purchase, fractional trade, and oversell; each must show an error without changing state.
   - Refresh and verify current holdings, total value, profit/loss, and all successful transactions.
   - Open a second browser session and verify it does not inherit the first session’s account.

### Requirement-to-implementation traceability

| Requirement | Implementation |
|---|---|
| Create account | `create_account`, `TradingAccount`, account UI |
| Deposit/withdraw funds | `deposit`, `withdraw`, cash operation handlers |
| Buy/sell a quantity of shares | `buy_shares`, `sell_shares`, trade handlers |
| Total portfolio value | `PortfolioSnapshot.total_value`, `get_total_portfolio_value` |
| Profit/loss from initial funding | Initial-deposit baseline plus net-deposit-adjusted `get_profit_or_loss` |
| Current holdings | `get_holdings`, snapshot positions, holdings table |
| Profit/loss on demand | Snapshot and Refresh/success dashboard rendering |
| Transactions over time | Immutable chronological ledger and transaction table |
| Prevent negative cash | Withdrawal and purchase affordability checks |
| Prevent overselling | Holding quantity checks |
| Fixed AAPL/TSLA/GOOGL prices | `get_share_price` |
| Backend verification | `unittest` suite with atomicity and valuation coverage |