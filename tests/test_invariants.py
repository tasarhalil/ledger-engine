"""Invariant testleri: sistemin ASLA bozulmaması gereken temel kurallar."""
import random
from concurrent.futures import ThreadPoolExecutor

from ledger import LedgerEngine, Money
from ledger.domain.exceptions import InsufficientFundsError
from ledger.write import SYSTEM_CASH

ACCOUNTS = [f"user-{i}" for i in range(20)]


def _setup_ledger() -> LedgerEngine:
    ledger = LedgerEngine()
    for acc in ACCOUNTS:
        ledger.open_account(acc)
        ledger.deposit(acc, "1000.00")
    return ledger


def run_concurrent_transfers(ledger: LedgerEngine, count: int, workers: int = 16, seed: int = 42) -> dict:
    rng = random.Random(seed)
    jobs = []
    for _ in range(count):
        src, dst = rng.sample(ACCOUNTS, 2)
        jobs.append((src, dst, Money(rng.randint(1, 50_000))))  # 0.01 - 500.00 TRY

    stats = {"ok": 0, "rejected": 0}

    def work(job):
        try:
            ledger.transfer(*job)
            return "ok"
        except InsufficientFundsError:
            return "rejected"

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for outcome in pool.map(work, jobs):
            stats[outcome] += 1
    return stats


def test_zero_sum_invariant():
    ledger = _setup_ledger()
    # Sistemde 1000 tane rastgele eşzamanlı transfer çalıştır
    stats = run_concurrent_transfers(ledger, count=1000)
    assert stats["ok"] + stats["rejected"] == 1000
    # Sistemin temel kuralı: Tüm borçlar toplamı tüm alacaklar toplamına eşit olmalı
    assert ledger.total_debits() == ledger.total_credits()


def test_money_is_conserved_under_concurrency():
    ledger = _setup_ledger()
    run_concurrent_transfers(ledger, count=1000, seed=7)
    customer_total = sum(ledger.balance(a).amount for a in ACCOUNTS)
    # Transferler para yaratmaz/yok etmez: müşteri bakiyeleri toplamı = bankaya yatan para
    assert customer_total == ledger.balance(SYSTEM_CASH).amount == 20 * 100_000


def test_balances_never_negative_under_concurrency():
    ledger = _setup_ledger()
    run_concurrent_transfers(ledger, count=1000, seed=3)
    assert all(ledger.balance(a).amount >= 0 for a in ACCOUNTS)


def test_projection_matches_event_replay():
    """Event Sourcing: okuma modeli ile olay listesinden baştan hesaplanan bakiye aynı olmalı."""
    ledger = _setup_ledger()
    run_concurrent_transfers(ledger, count=300, seed=11)
    for acc in ACCOUNTS:
        assert ledger.balance(acc) == ledger.queries.balance_from_events(acc)


def test_every_transaction_is_balanced():
    ledger = _setup_ledger()
    run_concurrent_transfers(ledger, count=200, seed=5)
    for tx in ledger.statements.transactions():
        debits = sum(e.amount.amount for e in tx.entries if e.side.value == "DEBIT")
        credits = sum(e.amount.amount for e in tx.entries if e.side.value == "CREDIT")
        assert debits == credits


def test_rebuild_from_event_store_gives_same_state():
    """Yeni bir motor aynı olay deposundan kurulduğunda birebir aynı bakiyeler çıkmalı."""
    ledger = _setup_ledger()
    run_concurrent_transfers(ledger, count=200, seed=9)
    rebuilt = LedgerEngine(event_store=ledger.event_store)
    for acc in ACCOUNTS:
        assert rebuilt.balance(acc) == ledger.balance(acc)
        assert rebuilt.ledger.position(acc) == ledger.balance(acc).amount


def test_reconciliation_detects_and_repairs_corrupted_projection():
    ledger = _setup_ledger()
    run_concurrent_transfers(ledger, count=100, seed=1)
    assert ledger.reconcile().ok

    ledger.balances._balances["user-3"] += 999  # okuma modelini bilerek boz
    report = ledger.reconcile()
    assert report.balanced and report.total_debits == report.total_credits
    assert report.mismatched_accounts == ("user-3",)
    assert report.projections_rebuilt
    assert ledger.reconcile().ok  # projeksiyon olaylardan yeniden kuruldu
