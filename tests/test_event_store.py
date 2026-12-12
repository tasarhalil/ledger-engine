"""Event Store + Observer + kalıcılık testleri."""
import pytest

from ledger import LedgerEngine, Money
from ledger.domain import AccountOpened
from ledger.domain.exceptions import ConcurrencyError
from ledger.infrastructure import InMemoryEventStore, JsonFileEventStore


def test_optimistic_concurrency():
    store = InMemoryEventStore()
    store.append([AccountOpened(account=_acc("x"))], expected_version=0)
    with pytest.raises(ConcurrencyError):
        store.append([AccountOpened(account=_acc("y"))], expected_version=0)


def test_events_are_ordered_and_observers_notified():
    store = InMemoryEventStore()
    seen = []

    class Spy:
        def handle(self, stored):
            seen.append(stored.sequence)

    store.subscribe(Spy())
    store.append([AccountOpened(account=_acc("a")), AccountOpened(account=_acc("b"))], 0)
    assert seen == [1, 2]
    assert [s.sequence for s in store.read_all()] == [1, 2]


def test_projection_rebuild(engine):
    engine.deposit("ali", "100")
    engine.transfer("ali", "veli", "25")
    engine.rebuild_projections()
    assert engine.balance("veli") == Money.of("25")
    assert engine.total_debits() == engine.total_credits()


def test_json_event_store_persists_and_replays(tmp_path):
    path = tmp_path / "events.jsonl"
    e1 = LedgerEngine(JsonFileEventStore(path))
    e1.open_account("ali"); e1.open_account("veli")
    e1.deposit("ali", "80")
    tx = e1.transfer("ali", "veli", "30", idempotency_key="k1").transaction_ids[0]
    e1.reverse(tx)

    e2 = LedgerEngine(JsonFileEventStore(path))  # "uygulama yeniden başladı"
    assert e2.balance("ali") == Money.of("80")
    assert e2.balance("veli") == Money.of("0")
    assert e2.transfer("ali", "veli", "30", idempotency_key="k1").duplicate  # idempotency de korunur
    assert e2.event_store.version == e1.event_store.version


def _acc(i):
    from ledger.domain import Account, AccountType
    return Account(i, i, AccountType.LIABILITY)
