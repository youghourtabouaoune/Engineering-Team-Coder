import gradio as gr
from decimal import Decimal
from trading_account import (
    create_account, TradingAccount, TradingError, 
    TransactionType, PortfolioSnapshot
)

# --- Styling ---
# Palette: #ecad0a (Yellow), #209dd7 (Blue), #753991 (Purple)
CUSTOM_CSS = """
.gradio-container { font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; }
.primary-btn { background-color: #209dd7 !important; color: white !important; }
.secondary-btn { background-color: #753991 !important; color: white !important; }
.accent-btn { background-color: #ecad0a !important; color: #333 !important; }
"""

# --- Adapters & Helpers ---

def parse_money(value: float | int | None) -> Decimal:
    if value is None:
        raise gr.Error("Please enter an amount.")
    try:
        return Decimal(str(value))
    except Exception:
        raise gr.Error("Invalid amount format.")

def parse_quantity(value: float | int | None) -> int:
    if value is None:
        raise gr.Error("Please enter a quantity.")
    if not isinstance(value, (int, float)):
        raise gr.Error("Quantity must be a number.")
    if value != int(value):
        raise gr.Error("Quantity must be a whole number.")
    qty = int(value)
    if qty <= 0:
        raise gr.Error("Quantity must be greater than zero.")
    return qty

def require_account(account: TradingAccount | None) -> TradingAccount:
    if account is None:
        raise gr.Error("No account found. Please create an account first.")
    return account

def format_money(value: Decimal | None) -> str:
    if value is None:
        return "N/A"
    return f"{value:,.2f}"

def render_dashboard(account: TradingAccount | None) -> tuple[str, list[list[str]], list[list[str]]]:
    if account is None:
        return (
            "### No Account Active\nPlease provide a name and create an account to start trading.",
            [],
            []
        )
    
    snap = account.get_portfolio_snapshot()
    
    pl_color = "green" if snap.profit_or_loss >= 0 else "red"
    summary = (
        f"## Account: {account.owner}\n"
        f"| Metric | Value |\n"
        f"| :--- | :--- |\n"
        f"| **Cash Balance** | {format_money(snap.cash_balance)} |\n"
        f"| **Initial Deposit** | {format_money(snap.initial_deposit)} |\n"
        f"| **Net Deposits** | {format_money(snap.net_deposits)} |\n"
        f"| **Holdings Value** | {format_money(snap.holdings_value)} |\n"
        f"| **Total Portfolio Value** | **{format_money(snap.total_value)}** |\n"
        f"| **Profit / Loss** | <span style='color:{pl_color}'>{format_money(snap.profit_or_loss)}</span> |"
    )
    
    holdings_rows = [
        [p.symbol, str(p.quantity), format_money(p.current_price), format_money(p.market_value)]
        for p in snap.positions
    ]
    
    txn_rows = []
    for tx in account.get_transactions():
        txn_rows.append([
            str(tx.transaction_id),
            tx.recorded_at.strftime("%Y-%m-%d %H:%M:%S UTC"),
            tx.kind.value,
            tx.symbol or "-",
            str(tx.quantity) if tx.quantity is not None else "-",
            format_money(tx.unit_price) if tx.unit_price is not None else "-",
            format_money(tx.cash_delta),
            format_money(tx.cash_balance_after)
        ])
        
    return summary, holdings_rows, txn_rows

# --- Event Handlers ---

def create_account_handler(owner: str):
    try:
        account = create_account(owner)
        summary, holdings, txns = render_dashboard(account)
        return account, "Account created successfully!", summary, holdings, txns
    except TradingError as e:
        raise gr.Error(str(e))

def deposit_handler(account: TradingAccount | None, amount: float | int | None):
    account = require_account(account)
    try:
        val = parse_money(amount)
        account.deposit(val)
        summary, holdings, txns = render_dashboard(account)
        return account, f"Deposited {format_money(val)} successfully.", summary, holdings, txns
    except TradingError as e:
        raise gr.Error(str(e))

def withdraw_handler(account: TradingAccount | None, amount: float | int | None):
    account = require_account(account)
    try:
        val = parse_money(amount)
        account.withdraw(val)
        summary, holdings, txns = render_dashboard(account)
        return account, f"Withdrew {format_money(val)} successfully.", summary, holdings, txns
    except TradingError as e:
        raise gr.Error(str(e))

def buy_handler(account: TradingAccount | None, symbol: str | None, quantity: float | int | None):
    account = require_account(account)
    if not symbol:
        raise gr.Error("Please select a symbol.")
    try:
        qty = parse_quantity(quantity)
        account.buy_shares(symbol, qty)
        summary, holdings, txns = render_dashboard(account)
        return account, f"Bought {qty} shares of {symbol} successfully.", summary, holdings, txns
    except TradingError as e:
        raise gr.Error(str(e))

def sell_handler(account: TradingAccount | None, symbol: str | None, quantity: float | int | None):
    account = require_account(account)
    if not symbol:
        raise gr.Error("Please select a symbol.")
    try:
        qty = parse_quantity(quantity)
        account.sell_shares(symbol, qty)
        summary, holdings, txns = render_dashboard(account)
        return account, f"Sold {qty} shares of {symbol} successfully.", summary, holdings, txns
    except TradingError as e:
        raise gr.Error(str(e))

def refresh_handler(account: TradingAccount | None):
    return render_dashboard(account)

# --- UI Construction ---

def build_app():
    with gr.Blocks(css=CUSTOM_CSS, title="Trading Simulation Platform") as demo:
        account_state = gr.State(None)
        
        gr.Markdown("# Trading Simulation Platform")
        
        with gr.Row():
            with gr.Column(scale=1):
                with gr.Group():
                    gr.Markdown("### Account Management")
                    owner_input = gr.Textbox(label="Account Owner", placeholder="Enter your name...")
                    create_btn = gr.Button("Create / Reset Account", variant="primary", elem_classes=["primary-btn"])
                
                with gr.Group():
                    gr.Markdown("### Cash Operations")
                    cash_amount = gr.Number(label="Amount", value=0.0, precision=2)
                    with gr.Row():
                        dep_btn = gr.Button("Deposit", elem_classes=["secondary-btn"])
                        wit_btn = gr.Button("Withdraw", elem_classes=["secondary-btn"])
                
                with gr.Group():
                    gr.Markdown("### Trade Shares")
                    symbol_drop = gr.Dropdown(choices=["AAPL", "TSLA", "GOOGL"], label="Symbol")
                    trade_qty = gr.Number(label="Quantity", value=1, precision=0)
                    with gr.Row():
                        buy_btn = gr.Button("Buy", elem_classes=["accent-btn"])
                        sell_btn = gr.Button("Sell", elem_classes=["accent-btn"])
                
                status_msg = gr.Textbox(label="System Status", interactive=False, placeholder="Ready...")

            with gr.Column(scale=2):
                with gr.Group():
                    gr.Markdown("### Portfolio Summary")
                    refresh_btn = gr.Button("Refresh View")
                    summary_md = gr.Markdown("Please create an account to see your portfolio.")
                    
                with gr.Group():
                    gr.Markdown("### Current Holdings")
                    holdings_df = gr.Dataframe(
                        headers=["Symbol", "Quantity", "Price", "Market Value"],
                        value=[],
                        type="array",
                        interactive=False
                    )
                
                with gr.Group():
                    gr.Markdown("### Transaction History")
                    history_df = gr.Dataframe(
                        headers=["ID", "Timestamp (UTC)", "Type", "Symbol", "Qty", "Price", "Change", "Balance After"],
                        value=[],
                        type="array",
                        interactive=False
                    )

        outputs = [account_state, status_msg, summary_md, holdings_df, history_df]
        
        create_btn.click(fn=create_account_handler, inputs=[owner_input], outputs=outputs)
        dep_btn.click(fn=deposit_handler, inputs=[account_state, cash_amount], outputs=outputs)
        wit_btn.click(fn=withdraw_handler, inputs=[account_state, cash_amount], outputs=outputs)
        buy_btn.click(fn=buy_handler, inputs=[account_state, symbol_drop, trade_qty], outputs=outputs)
        sell_btn.click(fn=sell_handler, inputs=[account_state, symbol_drop, trade_qty], outputs=outputs)
        refresh_btn.click(fn=refresh_handler, inputs=[account_state], outputs=[summary_md, holdings_df, history_df])
        demo.load(fn=refresh_handler, inputs=[account_state], outputs=[summary_md, holdings_df, history_df])
        
    return demo

demo = build_app()

def main():
    demo.launch(show_error=True)

if __name__ == "__main__":
    main()
