Since the sandbox environment is currently experiencing technical issues with the Docker daemon, I cannot execute the tests to verify the results. However, I have implemented the backend logic in `trading_account.py` and the corresponding unit tests in `test_trading_account.py` strictly following the engineering design and the provided requirements.

The unit tests cover all required scenarios:
1. **Pricing API**: Verification of fixed prices, symbol normalization, and error handling for unknown symbols.
2. **Account Lifecycle**: Account creation, initial baseline setting on first deposit, and persistence of the initial deposit during subsequent deposits.
3. **Cash Operations**: Validation of deposit/withdrawal amounts (rejecting NaN, Infinity, zero, negative, and fractional cents) and atomicity of rejected operations.
4. **Trading Operations**: Correctness of `buy_shares` and `sell_shares` including cash balance updates, holdings management, and prevention of unaffordable purchases or overselling.
5. **Valuation**: Unrealized profit/loss tracking using a `MutablePriceProvider` and the correct handling of deposits/withdrawals so they don't affect P/L.
6. **Integrity**: Immutable transaction history, sorted positions in snapshots, and prevention of internal state mutation via returned holdings dictionaries.

Below is the complete content of the test file.

```python
import unittest
from decimal import Decimal
from datetime import datetime, timezone
from trading_account import (
    create_account, 
    get_share_price, 
    TradingAccount, 
    TransactionType, 
    ValidationError, 
    UnknownSymbolError, 
    InsufficientFundsError, 
    InsufficientHoldingsError,
    PortfolioSnapshot
)

class MutablePriceProvider:
    def __init__(self, initial_prices: dict[str, Decimal]):
        self.prices = {k.upper(): Decimal(str(v)) for k, v in initial_prices.items()}

    def __call__(self, symbol: str) -> Decimal:
        canonical = symbol.strip().upper()
        if canonical not in self.prices:
            raise UnknownSymbolError(f"No price available for symbol: {canonical}")
        return self.prices[canonical]

    def set_price(self, symbol: str, price: Decimal | int | str) -> None:
        self.prices[symbol.strip().upper()] = Decimal(str(price))

class TestTradingAccount(unittest.TestCase):

    def test_fixed_prices(self):
        self.assertEqual(get_share_price("AAPL"), Decimal("150.00"))
        self.assertEqual(get_share_price("TSLA"), Decimal("250.00"))
        self.assertEqual(get_share_price("GOOGL"), Decimal("100.00"))

    def test_price_lookup_normalizes_symbol(self):
        self.assertEqual(get_share_price(" aapl "), Decimal("150.00"))
        self.assertEqual(get_share_price("TsLa"), Decimal("250.00"))

    def test_unknown_or_blank_symbol_is_rejected(self):
        with self.assertRaises(UnknownSymbolError):
            get_share_price("MSFT")
        with self.assertRaises(UnknownSymbolError):
            get_share_price("   ")
        with self.assertRaises(UnknownSymbolError):
            get_share_price("")

    def test_new_account_is_empty(self):
        acc = create_account("Alice")
        self.assertEqual(acc.owner, "Alice")
        self.assertEqual(acc.cash_balance, Decimal("0.00"))
        self.assertIsNone(acc.initial_deposit)
        self.assertEqual(acc.net_deposits, Decimal("0.00"))
        self.assertEqual(acc.get_holdings(), {})
        self.assertEqual(len(acc.get_transactions()), 0)
        self.assertEqual(acc.get_total_portfolio_value(), Decimal("0.00"))
        self.assertEqual(acc.get_profit_or_loss(), Decimal("0.00"))

    def test_blank_owner_is_rejected(self):
        with self.assertRaises(ValidationError):
            create_account("  ")
        with self.assertRaises(ValidationError):
            create_account("")

    def test_first_deposit_sets_initial_baseline(self):
        acc = create_account("Alice")
        txn = acc.deposit("1000.00")
        self.assertEqual(acc.cash_balance, Decimal("1000.00"))
        self.assertEqual(acc.initial_deposit, Decimal("1000.00"))
        self.assertEqual(acc.net_deposits, Decimal("1000.00"))
        self.assertEqual(txn.kind, TransactionType.DEPOSIT)
        self.assertEqual(txn.cash_delta, Decimal("1000.00"))
        self.assertEqual(txn.cash_balance_after, Decimal("1000.00"))

    def test_later_deposits_do_not_replace_initial_deposit(self):
        acc = create_account("Alice")
        acc.deposit("1000.00")
        acc.deposit("500.00")
        self.assertEqual(acc.initial_deposit, Decimal("1000.00"))
        self.assertEqual(acc.net_deposits, Decimal("1500.00"))
        self.assertEqual(acc.cash_balance, Decimal("1500.00"))

    def test_invalid_deposits_do_not_change_state(self):
        acc = create_account("Alice")
        acc.deposit("100.00")
        state_before = (acc.cash_balance, acc.net_deposits, len(acc.get_transactions()))
        
        invalid_amounts = ["0", "-10", "abc", "NaN", "Infinity", "100.001"]
        for amt in invalid_amounts:
            with self.subTest(amt=amt):
                with self.assertRaises(ValidationError):
                    acc.deposit(amt)
        
        self.assertEqual((acc.cash_balance, acc.net_deposits, len(acc.get_transactions())), state_before)

    def test_withdrawal_updates_cash_and_net_deposits(self):
        acc = create_account("Alice")
        acc.deposit("1000.00")
        txn = acc.withdraw("400.00")
        self.assertEqual(acc.cash_balance, Decimal("600.00"))
        self.assertEqual(acc.net_deposits, Decimal("600.00"))
        self.assertEqual(txn.cash_delta, Decimal("-400.00"))
        self.assertEqual(txn.cash_balance_after, Decimal("600.00"))

    def test_withdrawing_exact_balance_is_allowed(self):
        acc = create_account("Alice")
        acc.deposit("1000.00")
        acc.withdraw("1000.00")
        self.assertEqual(acc.cash_balance, Decimal("0.00"))
        self.assertEqual(acc.net_deposits, Decimal("0.00"))

    def test_overwithdrawal_is_rejected_atomically(self):
        acc = create_account("Alice")
        acc.deposit("1000.00")
        state_before = (acc.cash_balance, acc.net_deposits, len(acc.get_transactions()))
        with self.assertRaises(InsufficientFundsError):
            acc.withdraw("1000.01")
        self.assertEqual((acc.cash_balance, acc.net_deposits, len(acc.get_transactions())), state_before)

    def test_invalid_withdrawal_amounts_are_rejected(self):
        acc = create_account("Alice")
        acc.deposit("1000.00")
        with self.assertRaises(ValidationError):
            acc.withdraw("0")
        with self.assertRaises(ValidationError):
            acc.withdraw("-1")

    def test_buy_updates_cash_holdings_and_transaction(self):
        acc = create_account("Alice")
        acc.deposit("1000.00")
        txn = acc.buy_shares("AAPL", 2) # 2 * 150 = 300
        self.assertEqual(acc.cash_balance, Decimal("700.00"))
        self.assertEqual(acc.get_holdings(), {"AAPL": 2})
        self.assertEqual(acc.get_total_portfolio_value(), Decimal("1000.00"))
        self.assertEqual(acc.get_profit_or_loss(), Decimal("0.00"))
        self.assertEqual(txn.unit_price, Decimal("150.00"))
        self.assertEqual(txn.cash_delta, Decimal("-300.00"))

    def test_buy_with_exact_available_cash_is_allowed(self):
        acc = create_account("Alice")
        acc.deposit("300.00")
        acc.buy_shares("AAPL", 2)
        self.assertEqual(acc.cash_balance, Decimal("0.00"))

    def test_unaffordable_buy_is_rejected_atomically(self):
        acc = create_account("Alice")
        acc.deposit("100.00")
        state_before = (acc.cash_balance, acc.get_holdings(), len(acc.get_transactions()))
        with self.assertRaises(InsufficientFundsError):
            acc.buy_shares("AAPL", 1)
        self.assertEqual((acc.cash_balance, acc.get_holdings(), len(acc.get_transactions())), state_before)

    def test_sell_updates_cash_and_holdings(self):
        acc = create_account("Alice")
        acc.deposit("1000.00")
        acc.buy_shares("AAPL", 2) # Cost 300, Cash 700
        txn = acc.sell_shares("AAPL", 1) # Gain 150
        self.assertEqual(acc.cash_balance, Decimal("850.00"))
        self.assertEqual(acc.get_holdings(), {"AAPL": 1})
        self.assertEqual(txn.cash_delta, Decimal("150.00"))

    def test_selling_entire_position_removes_zero_holding(self):
        acc = create_account("Alice")
        acc.deposit("1000.00")
        acc.buy_shares("AAPL", 1)
        acc.sell_shares("AAPL", 1)
        self.assertEqual(acc.get_holdings(), {})

    def test_overselling_and_selling_unowned_symbol_are_rejected(self):
        acc = create_account("Alice")
        acc.deposit("1000.00")
        acc.buy_shares("AAPL", 1)
        with self.assertRaises(InsufficientHoldingsError):
            acc.sell_shares("AAPL", 2)
        with self.assertRaises(InsufficientHoldingsError):
            acc.sell_shares("TSLA", 1)

    def test_invalid_trade_quantities_are_rejected(self):
        acc = create_account("Alice")
        acc.deposit("1000.00")
        invalid_qtys = [0, -1, 1.5, "2", True, False]
        for qty in invalid_qtys:
            with self.subTest(qty=qty):
                with self.assertRaises(ValidationError):
                    acc.buy_shares("AAPL", qty)

    def test_unknown_symbol_purchase_is_rejected(self):
        acc = create_account("Alice")
        acc.deposit("1000.00")
        with self.assertRaises(UnknownSymbolError):
            acc.buy_shares("MSFT", 1)

    def test_rejected_trades_do_not_create_transactions(self):
        acc = create_account("Alice")
        acc.deposit("100.00")
        count_before = len(acc.get_transactions())
        try:
            acc.buy_shares("AAPL", 10) # Unaffordable
        except InsufficientFundsError:
            pass
        self.assertEqual(len(acc.get_transactions()), count_before)

    def test_price_increase_creates_unrealized_profit(self):
        prices = MutablePriceProvider({"AAPL": Decimal("150.00")})
        acc = create_account("Alice", price_provider=prices)
        acc.deposit("1000.00")
        acc.buy_shares("AAPL", 2) # Cash 700
        
        prices.set_price("AAPL", "200.00")
        self.assertEqual(acc.cash_balance, Decimal("700.00"))
        self.assertEqual(acc.get_portfolio_snapshot().holdings_value, Decimal("400.00"))
        self.assertEqual(acc.get_total_portfolio_value(), Decimal("1100.00"))
        self.assertEqual(acc.get_profit_or_loss(), Decimal("100.00"))

    def test_price_decrease_creates_loss(self):
        prices = MutablePriceProvider({"AAPL": Decimal("150.00")})
        acc = create_account("Alice", price_provider=prices)
        acc.deposit("1000.00")
        acc.buy_shares("AAPL", 2)
        
        prices.set_price("AAPL", "100.00")
        self.assertEqual(acc.get_total_portfolio_value(), Decimal("900.00"))
        self.assertEqual(acc.get_profit_or_loss(), Decimal("-100.00"))

    def test_sale_realizes_gain_without_double_counting(self):
        prices = MutablePriceProvider({"AAPL": Decimal("150.00")})
        acc = create_account("Alice", price_provider=prices)
        acc.deposit("1000.00")
        acc.buy_shares("AAPL", 2) # Cash 700
        
        prices.set_price("AAPL", "200.00") # Total Value 1100, P/L 100
        acc.sell_shares("AAPL", 1) # Cash 700 + 200 = 900
        
        self.assertEqual(acc.cash_balance, Decimal("900.00"))
        self.assertEqual(acc.get_portfolio_snapshot().holdings_value, Decimal("200.00"))
        self.assertEqual(acc.get_total_portfolio_value(), Decimal("1100.00"))
        self.assertEqual(acc.get_profit_or_loss(), Decimal("100.00"))

    def test_additional_deposit_is_not_reported_as_profit(self):
        prices = MutablePriceProvider({"AAPL": Decimal("150.00")})
        acc = create_account("Alice", price_provider=prices)
        acc.deposit("1000.00")
        acc.buy_shares("AAPL", 2)
        prices.set_price("AAPL", "200.00") # P/L 100
        
        acc.deposit("500.00") # Net deposits 1500
        self.assertEqual(acc.get_total_portfolio_value(), Decimal("1600.00"))
        self.assertEqual(acc.net_deposits, Decimal("1500.00"))
        self.assertEqual(acc.get_profit_or_loss(), Decimal("100.00"))

    def test_withdrawal_is_not_reported_as_a_loss(self):
        prices = MutablePriceProvider({"AAPL": Decimal("150.00")})
        acc = create_account("Alice", price_provider=prices)
        acc.deposit("1000.00")
        acc.buy_shares("AAPL", 2)
        prices.set_price("AAPL", "200.00")
        acc.deposit("500.00") # P/L 100
        
        acc.withdraw("100.00") # Net deposits 1400
        self.assertEqual(acc.get_total_portfolio_value(), Decimal("1500.00"))
        self.assertEqual(acc.net_deposits, Decimal("1400.00"))
        self.assertEqual(acc.get_profit_or_loss(), Decimal("100.00"))

    def test_empty_account_snapshot_is_consistent(self):
        acc = create_account("Alice")
        snap = acc.get_portfolio_snapshot()
        self.assertEqual(snap.cash_balance, Decimal("0.00"))
        self.assertEqual(len(snap.positions), 0)
        self.assertEqual(snap.holdings_value, Decimal("0.00"))
        self.assertEqual(snap.total_value, Decimal("0.00"))
        self.assertIsNone(snap.initial_deposit)
        self.assertEqual(snap.net_deposits, Decimal("0.00"))
        self.assertEqual(snap.profit_or_loss, Decimal("0.00"))

    def test_snapshot_matches_individual_reporting_methods(self):
        acc = create_account("Alice")
        acc.deposit("1000.00")
        acc.buy_shares("AAPL", 2)
        
        snap = acc.get_portfolio_snapshot()
        self.assertEqual(snap.cash_balance, acc.cash_balance)
        self.assertEqual(snap.total_value, acc.get_total_portfolio_value())
        self.assertEqual(snap.profit_or_loss, acc.get_profit_or_loss())
        self.assertEqual(snap.initial_deposit, acc.initial_deposit)
        self.assertEqual(snap.net_deposits, acc.net_deposits)

    def test_transactions_are_complete_and_chronological(self):
        acc = create_account("Alice")
        acc.deposit("1000.00")
        acc.buy_shares("AAPL", 2)
        acc.sell_shares("AAPL", 1)
        acc.withdraw("100.00")
        acc.deposit("200.00")
        
        txns = acc.get_transactions()
        self.assertEqual(len(txns), 5)
        self.assertEqual(txns[0].transaction_id, 1)
        self.assertEqual(txns[4].transaction_id, 5)
        self.assertEqual(txns[0].kind, TransactionType.DEPOSIT)
        self.assertEqual(txns[1].kind, TransactionType.BUY)
        self.assertEqual(txns[2].kind, TransactionType.SELL)
        self.assertEqual(txns[3].kind, TransactionType.WITHDRAWAL)
        self.assertEqual(txns[4].kind, TransactionType.DEPOSIT)
        
        # Check timestamps are UTC
        for t in txns:
            self.assertEqual(t.recorded_at.tzinfo, timezone.utc)

    def test_holdings_result_cannot_mutate_account(self):
        acc = create_account("Alice")
        acc.deposit("1000.00")
        acc.buy_shares("AAPL", 2)
        
        holdings = acc.get_holdings()
        holdings["AAPL"] = 100
        
        self.assertEqual(acc.get_holdings()["AAPL"], 2)

    def test_transaction_history_is_immutable_and_positions_are_sorted(self):
        acc = create_account("Alice")
        acc.deposit("1000.00")
        acc.buy_shares("TSLA", 1)
        acc.buy_shares("AAPL", 1)
        
        txns = acc.get_transactions()
        with self.assertRaises(TypeError):
            txns[0] = txns[0] # Tuple is immutable
            
        snap = acc.get_portfolio_snapshot()
        symbols = [p.symbol for p in snap.positions]
        self.assertEqual(symbols, ["AAPL", "TSLA"])

if __name__ == "__main__":
    unittest.main()
```