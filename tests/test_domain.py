"""Domain kuralları: dengesiz işlem kurulamaz, Money doğru çalışır, ücret stratejileri."""
from decimal import Decimal

import pytest

from ledger import LedgerEngine, Money
from ledger.domain import EntrySide, LedgerEntry, Transaction, TransactionBuilder
from ledger.domain.exceptions import CurrencyMismatchError, UnbalancedTransactionError
from ledger.write import SYSTEM_FEES, FlatFeePolicy, PercentageFeePolicy


def test_unbalanced_transaction_rejected():
    with pytest.raises(UnbalancedTransactionError):
        TransactionBuilder().debit("a", Money.of(50)).credit("b", Money.of(49.99)).build()


def test_single_entry_transaction_rejected():
    with pytest.raises(UnbalancedTransactionError):
        Transaction("tx", (LedgerEntry("a", EntrySide.DEBIT, Money.of(1)),))


def test_mixed_currency_rejected():
    with pytest.raises(CurrencyMismatchError):
        TransactionBuilder().debit("a", Money.of(1, "TRY")).credit("b", Money.of(1, "USD")).build()


def test_money_has_no_float_errors():
    assert Money.of("0.1") + Money.of("0.2") == Money.of("0.3")
    assert str(Money.of("1234.5")) == "1234.50 TRY"


def test_reversal_swaps_sides():
    tx = TransactionBuilder().debit("a", Money.of(7)).credit("b", Money.of(7)).build()
    rev = tx.reversal()
    assert rev.reverses == tx.id
    assert [(e.account_id, e.side) for e in rev.entries] == [("a", EntrySide.CREDIT), ("b", EntrySide.DEBIT)]


def test_percentage_fee_strategy():
    engine = LedgerEngine(fee_policy=PercentageFeePolicy(Decimal("0.01"), minimum=Money.of("1")))
    engine.open_account("ali"); engine.open_account("veli")
    engine.deposit("ali", "1000")
    engine.transfer("ali", "veli", "500")  # %1 = 5.00 TRY ücret
    assert engine.balance("ali") == Money.of("495")
    assert engine.balance("veli") == Money.of("500")
    assert engine.balance(SYSTEM_FEES) == Money.of("5")
    engine.transfer("veli", "ali", "10")   # %1 = 0.10, minimum 1.00
    assert engine.balance(SYSTEM_FEES) == Money.of("6")
    assert engine.total_debits() == engine.total_credits()


def test_flat_fee_counts_towards_insufficient_funds():
    engine = LedgerEngine(fee_policy=FlatFeePolicy(Money.of("2")))
    engine.open_account("ali"); engine.open_account("veli")
    engine.deposit("ali", "10")
    from ledger.domain.exceptions import InsufficientFundsError
    with pytest.raises(InsufficientFundsError):
        engine.transfer("ali", "veli", "9")   # 9 + 2 ücret > 10
