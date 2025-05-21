from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Callable, Optional, Tuple, Dict

# --- Exceptions ---

class TradingError(Exception):
    """Base class for expected domain failures."""
    pass

class ValidationError(TradingError):
    """Malformed owner, amount, quantity, price, or other input."""
    pass

class UnknownSymbolError(TradingError):
    """No price is available for the requested symbol."""
    pass

class InsufficientFundsError(TradingError):
    """Withdrawal or purchase exceeds available cash."""
    pass

class InsufficientHoldingsError(TradingError):
    """Sale quantity exceeds current holdings, including attempts to sell an unowned symbol."""
    pass

# --- Pricing API ---

_FIXED_PRICES = {
    "AAPL": Decimal("150.00"),
    "TSLA": Decimal("250.00"),
    "GOOGL": Decimal("100.00"),
}

def get_share_price(symbol: str) -> Decimal:
    """
    Returns the current price of a share for a given symbol.
    """
    if not symbol or not symbol.strip():
        raise UnknownSymbolError("Symbol cannot be blank.")
    
    canonical_symbol = symbol.strip().upper()
    if canonical_symbol not in _FIXED_PRICES:
        raise UnknownSymbolError(f"No price available for symbol: {canonical_symbol}")
    
    return _FIXED_PRICES[canonical_symbol]

# --- Enumerations and Records ---

class TransactionType(Enum):
    DEPOSIT = "DEPOSIT"
    WITHDRAWAL = "WITHDRAWAL"
    BUY = "BUY"
    SELL = "SELL"

@dataclass(frozen=True)
class Transaction:
    transaction_id: int
    recorded_at: datetime
    kind: TransactionType
    symbol: Optional[str]
    quantity: Optional[int]
    unit_price: Optional[Decimal]
    cash_delta: Decimal
    cash_balance_after: Decimal

@dataclass(frozen=True)
class PositionValuation:
    symbol: str
    quantity: int
    current_price: Decimal
    market_value: Decimal

@dataclass(frozen=True)
class PortfolioSnapshot:
    as_of: datetime
    cash_balance: Decimal
    positions: Tuple[PositionValuation, ...]
    holdings_value: Decimal
    total_value: Decimal
    initial_deposit: Optional[Decimal]
    net_deposits: Decimal
    profit_or_loss: Decimal

# --- Domain Model ---

class TradingAccount:
    def __init__(self, owner: str, price_provider: Optional[Callable[[str], Decimal]] = None):
        trimmed_owner = owner.strip()
        if not trimmed_owner:
            raise ValidationError("Owner name cannot be empty.")
        
        self._owner = trimmed_owner
        self._price_provider = price_provider if price_provider else get_share_price
        
        self._cash_balance = Decimal("0.00")
        self._holdings: Dict[str, int] = {}
        self._ledger: list[Transaction] = []
        self._initial_deposit: Optional[Decimal] = None
        self._net_deposits = Decimal("0.00")
        self._next_transaction_id = 1

    @property
    def owner(self) -> str:
        return self._owner

    @property
    def cash_balance(self) -> Decimal:
        return self._cash_balance

    @property
    def initial_deposit(self) -> Optional[Decimal]:
        return self._initial_deposit

    @property
    def net_deposits(self) -> Decimal:
        return self._net_deposits

    def _validate_amount(self, amount: Decimal | int | str) -> Decimal:
        try:
            d_amount = Decimal(str(amount))
        except (InvalidOperation, ValueError, TypeError):
            raise ValidationError("Invalid amount format.")

        if not d_amount.is_finite():
            raise ValidationError("Amount must be a finite number.")
        if d_amount <= 0:
            raise ValidationError("Amount must be positive.")
        
        if (d_amount * 100) % 1 != 0:
            raise ValidationError("Amount cannot have precision beyond two decimal places.")
            
        return d_amount

    def _validate_quantity(self, quantity: int) -> int:
        if isinstance(quantity, bool):
            raise ValidationError("Quantity must be an integer, not a boolean.")
        if not isinstance(quantity, int):
            raise ValidationError("Quantity must be an integer.")
        if quantity <= 0:
            raise ValidationError("Quantity must be greater than zero.")
        return quantity

    def _record_transaction(self, kind: TransactionType, symbol: Optional[str], 
                           quantity: Optional[int], unit_price: Optional[Decimal], 
                           cash_delta: Decimal) -> Transaction:
        txn = Transaction(
            transaction_id=self._next_transaction_id,
            recorded_at=datetime.now(timezone.utc),
            kind=kind,
            symbol=symbol,
            quantity=quantity,
            unit_price=unit_price,
            cash_delta=cash_delta,
            cash_balance_after=self._cash_balance
        )
        self._ledger.append(txn)
        self._next_transaction_id += 1
        return txn

    def deposit(self, amount: Decimal | int | str) -> Transaction:
        val = self._validate_amount(amount)
        if self._initial_deposit is None:
            self._initial_deposit = val
        self._cash_balance += val
        self._net_deposits += val
        return self._record_transaction(TransactionType.DEPOSIT, None, None, None, val)

    def withdraw(self, amount: Decimal | int | str) -> Transaction:
        val = self._validate_amount(amount)
        if val > self._cash_balance:
            raise InsufficientFundsError("Insufficient funds for withdrawal.")
        self._cash_balance -= val
        self._net_deposits -= val
        return self._record_transaction(TransactionType.WITHDRAWAL, None, None, None, -val)

    def buy_shares(self, symbol: str, quantity: int) -> Transaction:
        if not symbol or not symbol.strip():
            raise ValidationError("Symbol cannot be blank.")
        canonical_symbol = symbol.strip().upper()
        qty = self._validate_quantity(quantity)
        price = self._price_provider(canonical_symbol)
        total_cost = Decimal(qty) * price
        if total_cost > self._cash_balance:
            raise InsufficientFundsError("Insufficient funds to purchase shares.")
        self._cash_balance -= total_cost
        self._holdings[canonical_symbol] = self._holdings.get(canonical_symbol, 0) + qty
        return self._record_transaction(TransactionType.BUY, canonical_symbol, qty, price, -total_cost)

    def sell_shares(self, symbol: str, quantity: int) -> Transaction:
        if not symbol or not symbol.strip():
            raise ValidationError("Symbol cannot be blank.")
        canonical_symbol = symbol.strip().upper()
        qty = self._validate_quantity(quantity)
        current_qty = self._holdings.get(canonical_symbol, 0)
        if current_qty < qty:
            raise InsufficientHoldingsError(f"Insufficient shares of {canonical_symbol} to sell.")
        price = self._price_provider(canonical_symbol)
        proceeds = Decimal(qty) * price
        self._cash_balance += proceeds
        self._holdings[canonical_symbol] -= qty
        if self._holdings[canonical_symbol] == 0:
            del self._holdings[canonical_symbol]
        return self._record_transaction(TransactionType.SELL, canonical_symbol, qty, price, proceeds)

    def get_holdings(self) -> Dict[str, int]:
        return {s: self._holdings[s] for s in sorted(self._holdings.keys())}

    def get_transactions(self) -> Tuple[Transaction, ...]:
        return tuple(self._ledger)

    def get_portfolio_snapshot(self) -> PortfolioSnapshot:
        now = datetime.now(timezone.utc)
        positions = []
        total_holdings_value = Decimal("0.00")
        for symbol in sorted(self._holdings.keys()):
            qty = self._holdings[symbol]
            price = self._price_provider(symbol)
            market_val = Decimal(qty) * price
            positions.append(PositionValuation(symbol, qty, price, market_val))
            total_holdings_value += market_val
        total_value = self._cash_balance + total_holdings_value
        profit_loss = total_value - self._net_deposits
        return PortfolioSnapshot(
            as_of=now, cash_balance=self._cash_balance, positions=tuple(positions),
            holdings_value=total_holdings_value, total_value=total_value,
            initial_deposit=self._initial_deposit, net_deposits=self._net_deposits,
            profit_or_loss=profit_loss
        )

    def get_total_portfolio_value(self) -> Decimal:
        return self.get_portfolio_snapshot().total_value

    def get_profit_or_loss(self) -> Decimal:
        return self.get_portfolio_snapshot().profit_or_loss

def create_account(owner: str, price_provider: Optional[Callable[[str], Decimal]] = None) -> TradingAccount:
    return TradingAccount(owner, price_provider)
