"""Komut satırı demosu: python demo.py

Senaryo adım adım desenleri gösterir: çift taraflı kayıt, Strategy (ücret), Command + undo,
idempotency, Memento ile rollback, Event Sourcing (olaylardan bakiye), mizan (zero-sum).
"""
from decimal import Decimal

from ledger import LedgerEngine, Money
from ledger.domain.exceptions import LedgerError
from ledger.write import SYSTEM_CASH, SYSTEM_FEES, PercentageFeePolicy

ACCOUNTS = ("ali", "veli", "ayse")


def title(text: str) -> None:
    print(f"\n{'=' * 70}\n  {text}\n{'=' * 70}")


def show_balances(engine: LedgerEngine) -> None:
    for acc in (*ACCOUNTS, SYSTEM_CASH, SYSTEM_FEES):
        print(f"  {acc:<10} {str(engine.balance(acc)):>14}")
    d, c = engine.total_debits(), engine.total_credits()
    print(f"  Mizan: toplam borç {d / 100:,.2f} | toplam alacak {c / 100:,.2f} | "
          f"{'DENGEDE ✔' if d == c else 'BOZUK ✘'}")


def main() -> None:
    engine = LedgerEngine(fee_policy=PercentageFeePolicy(Decimal("0.01"), minimum=Money.of("1")))

    title("1) Hesap açma ve para yatırma")
    for acc in ACCOUNTS:
        engine.open_account(acc, acc.capitalize())
    engine.deposit("ali", "1000")
    engine.deposit("veli", "250")
    show_balances(engine)

    title("2) Transfer: ali -> veli 200 TRY (%1 ücret, Strategy deseni)")
    tx_id = engine.transfer("ali", "veli", "200", idempotency_key="istek-001").transaction_ids[0]
    for e in engine.queries.transaction(tx_id).entries:
        print(f"  {e.side.value:<6} {e.account_id:<10} {e.amount}")
    show_balances(engine)

    title("3) Idempotency: aynı istek (istek-001) ağ hatası sonrası tekrar gönderildi")
    r = engine.transfer("ali", "veli", "200", idempotency_key="istek-001")
    print(f"  duplicate={r.duplicate}, aynı işlem id: {r.transaction_ids[0] == tx_id} -> para tekrar çekilmedi")

    title("4) Yetersiz bakiye: ayse -> ali 50 TRY")
    try:
        engine.transfer("ayse", "ali", "50")
    except LedgerError as exc:
        print(f"  REDDEDİLDİ: {type(exc).__name__}: {exc}")

    title("5) Memento: toplu transfer, 3. adım başarısız -> tüm adımlar geri alınır")
    before = engine.event_store.version
    try:
        engine.batch_transfer([("veli", "ayse", "100"), ("veli", "ali", "100"), ("veli", "ayse", "999")])
    except LedgerError as exc:
        print(f"  Toplu işlem başarısız: {exc}")
    print(f"  Olay deposu sürümü önce={before}, sonra={engine.event_store.version} (hiçbir olay yazılmadı)")
    show_balances(engine)

    title("6) Command undo: son transfer telafi işlemiyle (compensating transaction) geri alınıyor")
    engine.transfer("veli", "ayse", "50")
    show_balances(engine)
    r = engine.undo_last()
    print(f"  Ters kayıt oluşturuldu: {r.transaction_ids[0]} (orijinal kayıt SİLİNMEDİ)")
    show_balances(engine)

    title("7) Event Sourcing: veli'nin hesap ekstresi (audit log)")
    for line in engine.queries.statement("veli"):
        print(f"  #{line.sequence:<3} {line.side.value:<6} {line.amount / 100:>9.2f}  "
              f"bakiye {line.running_balance / 100:>9.2f}  {line.description}")
    print(f"\n  Projeksiyondan bakiye : {engine.balance('veli')}")
    print(f"  Olaylardan yeniden hesap: {engine.queries.balance_from_events('veli')}")

    title("8) İşlem mutabakatı (reconciliation)")
    r = engine.reconcile()
    print(f"  Mizan dengede: {r.balanced} | borç {r.total_debits / 100:,.2f} = alacak {r.total_credits / 100:,.2f}")
    print(f"  Projeksiyon ile replay farkı olan hesaplar: {list(r.mismatched_accounts) or 'yok'}")

    title("9) Olay deposu")
    for s in engine.event_store.read_all():
        print(f"  #{s.sequence:<3} {s.event.event_type}")
    print()


if __name__ == "__main__":
    main()
