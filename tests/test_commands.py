"""Command deseni: transfer, geri alma (telafi işlemi), idempotency ve iş kuralları."""
import pytest

from ledger import Money
from ledger.domain import TransactionPosted, TransactionReversed
from ledger.domain.exceptions import (
    AccountNotFoundError, AlreadyReversedError, CommandNotUndoableError, InsufficientFundsError,
    InvalidAmountError, LedgerError,
)


def test_transfer_creates_paired_debit_and_credit(engine):
    engine.deposit("ali", "100")
    tx_id = engine.transfer("ali", "veli", "40").transaction_ids[0]
    tx = engine.queries.transaction(tx_id)
    sides = {(e.account_id, e.side.value, e.amount.amount) for e in tx.entries}
    assert sides == {("ali", "DEBIT", 4000), ("veli", "CREDIT", 4000)}
    assert engine.balance("ali") == Money.of("60")
    assert engine.balance("veli") == Money.of("40")


def test_insufficient_funds(engine):
    engine.deposit("ali", "10")
    events_before = len(engine.queries.events())
    with pytest.raises(InsufficientFundsError):
        engine.transfer("ali", "veli", "10.01")
    assert engine.balance("ali") == Money.of("10")
    assert len(engine.queries.events()) == events_before  # hiçbir olay yazılmadı


def test_undo_compensating_transaction(engine):
    engine.deposit("ali", "100")
    original = engine.transfer("ali", "veli", "30").transaction_ids[0]
    reversal = engine.undo_last().transaction_ids[0]

    assert engine.balance("ali") == Money.of("100")
    assert engine.balance("veli") == Money.of("0")
    # Orijinal kayıt silinmez: audit log'da hem işlem hem ters kaydı vardır
    events = engine.queries.events()
    assert any(isinstance(e, TransactionPosted) and e.transaction.id == original for e in events)
    assert any(isinstance(e, TransactionReversed) and e.transaction.id == reversal
               and e.original_transaction_id == original for e in events)
    assert engine.total_debits() == engine.total_credits()


def test_undo_fails_if_receiver_already_spent_money(engine):
    engine.deposit("ali", "100")
    engine.transfer("ali", "veli", "30")
    engine.transfer("veli", "ayse", "30")
    engine.bus._history.pop()  # son komutu (veli->ayse) atla; ali->veli'yi geri almayı dene
    with pytest.raises(InsufficientFundsError):
        engine.undo_last()
    assert engine.balance("veli") == Money.of("0")


def test_undo_with_empty_history_raises():
    from ledger import LedgerEngine
    with pytest.raises(CommandNotUndoableError):
        LedgerEngine().undo_last()


def test_reverse_twice_is_rejected(engine):
    engine.deposit("ali", "100")
    tx = engine.transfer("ali", "veli", "30").transaction_ids[0]
    engine.reverse(tx)
    with pytest.raises(AlreadyReversedError):
        engine.reverse(tx)


def test_idempotency(engine):
    engine.deposit("ali", "100")
    first = engine.transfer("ali", "veli", "25", idempotency_key="req-123")
    second = engine.transfer("ali", "veli", "25", idempotency_key="req-123")  # ağ hatası sonrası tekrar
    assert second.duplicate is True
    assert second.transaction_ids == first.transaction_ids
    assert engine.balance("ali") == Money.of("75")  # para yalnızca BİR kez çekildi


def test_idempotent_deposit(engine):
    engine.deposit("ali", "50", idempotency_key="dep-1")
    engine.deposit("ali", "50", idempotency_key="dep-1")
    assert engine.balance("ali") == Money.of("50")


@pytest.mark.parametrize("amount", ["0", "-5"])
def test_non_positive_amount_rejected(engine, amount):
    with pytest.raises(InvalidAmountError):
        engine.transfer("ali", "veli", amount)


def test_self_transfer_rejected(engine):
    with pytest.raises(LedgerError):
        engine.transfer("ali", "ali", "1")


def test_unknown_account(engine):
    engine.deposit("ali", "10")
    with pytest.raises(AccountNotFoundError):
        engine.transfer("ali", "nobody", "1")


def test_withdraw(engine):
    engine.deposit("ali", "100")
    engine.withdraw("ali", "40")
    assert engine.balance("ali") == Money.of("60")
    assert engine.balance("SYS-CASH") == Money.of("60")
    with pytest.raises(InsufficientFundsError):
        engine.withdraw("ali", "61")


def test_command_factory(engine):
    engine.execute("deposit", {"account_id": "ali", "amount": "20"})
    engine.execute("transfer", {"source_id": "ali", "target_id": "ayse", "amount": "5"})
    assert engine.balance("ayse") == Money.of("5")
    with pytest.raises(LedgerError):
        engine.execute("launch_rocket", {})
