"""Memento deseni: başarısız işlemde önceki tutarlı defter durumuna dönüş."""
import pytest

from ledger import Money
from ledger.domain import Account, AccountType, TransactionBuilder
from ledger.domain.exceptions import InsufficientFundsError
from ledger.write import Ledger


def test_batch_failure_restores_memento(engine):
    engine.deposit("ali", "100")
    version_before = engine.event_store.version
    ledger_version_before = engine.ledger.version

    # 1. ve 2. adım başarılı olur, 3. adım yetersiz bakiye -> HEPSİ geri alınmalı
    with pytest.raises(InsufficientFundsError):
        engine.batch_transfer([("ali", "veli", "30"), ("ali", "ayse", "30"), ("ali", "veli", "50")])

    assert engine.balance("ali") == Money.of("100")
    assert engine.balance("veli") == Money.of("0")
    assert engine.balance("ayse") == Money.of("0")
    assert engine.event_store.version == version_before        # hiçbir olay yazılmadı
    assert engine.ledger.version == ledger_version_before      # aggregate eski haline döndü
    assert engine.ledger.position("ali") == 100_00
    assert engine.ledger.pull_pending_events() == []


def test_successful_batch_is_atomic_and_undoable(engine):
    engine.deposit("ali", "100")
    engine.batch_transfer([("ali", "veli", "30"), ("ali", "ayse", "20")], idempotency_key="maas-ocak")
    assert engine.balance("ali") == Money.of("50")
    dup = engine.batch_transfer([("ali", "veli", "30"), ("ali", "ayse", "20")], idempotency_key="maas-ocak")
    assert dup.duplicate and engine.balance("ali") == Money.of("50")
    engine.undo_last()
    assert engine.balance("ali") == Money.of("100")
    assert engine.balance("veli") == engine.balance("ayse") == Money.of("0")


def test_memento_roundtrip_on_aggregate():
    ledger = Ledger()
    ledger.open_account(Account("cash", "Kasa", AccountType.ASSET, allow_negative=True))
    ledger.open_account(Account("a", "A", AccountType.LIABILITY))
    memento = ledger.create_memento()
    ledger.post(TransactionBuilder().debit("cash", Money.of(5)).credit("a", Money.of(5)).build())
    assert ledger.position("a") == 500
    ledger.restore(memento)
    assert ledger.position("a") == 0
    assert ledger.version == memento.version


def test_command_status_lifecycle(engine):
    from ledger.write import BatchTransferCommand, CommandStatus, TransferCommand
    engine.deposit("ali", "100")

    ok = TransferCommand("ali", "veli", Money.of(10))
    assert ok.status is CommandStatus.PENDING
    engine.bus.execute(ok)
    assert ok.status is CommandStatus.EXECUTED
    engine.undo_last()
    assert ok.status is CommandStatus.UNDONE

    rejected = TransferCommand("ali", "veli", Money.of(1000))
    with pytest.raises(InsufficientFundsError):
        engine.bus.execute(rejected)
    assert rejected.status is CommandStatus.REJECTED

    batch = BatchTransferCommand([TransferCommand("ali", "veli", Money.of(50)),
                                  TransferCommand("ali", "veli", Money.of(60))])
    with pytest.raises(InsufficientFundsError):
        engine.bus.execute(batch)
    assert batch.status is CommandStatus.ROLLED_BACK
