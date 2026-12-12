"""İşlem mutabakatı (reconciliation).

Adımlar (aktivite diyagramı ile birebir):
    1. Olay deposundaki tüm olayları baştan oynat (replay) ve hesap bakiyelerini yeniden hesapla.
    2. Mizan kontrolü: toplam borç == toplam alacak mı?
    3. Projeksiyon bakiyelerini replay sonucu ile karşılaştır.
    4. Fark varsa projeksiyonları yeniden kur (rebuild).
    5. ReconciliationReport döndür.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from ..domain import AccountOpened, EntrySide, TransactionPosted, TransactionReversed
from ..infrastructure.event_store import EventStore
from .projections import BalanceProjection


@dataclass(frozen=True)
class ReconciliationReport:
    balanced: bool                      # toplam borç == toplam alacak
    total_debits: int                   # kuruş
    total_credits: int                  # kuruş
    mismatched_accounts: tuple[str, ...] = field(default=())
    projections_rebuilt: bool = False

    @property
    def ok(self) -> bool:
        return self.balanced and not self.mismatched_accounts


class Reconciler:
    def __init__(self, event_store: EventStore, balances: BalanceProjection,
                 rebuild: Callable[[], None]) -> None:
        self._store = event_store
        self._balances = balances
        self._rebuild = rebuild

    def reconcile(self) -> ReconciliationReport:
        accounts, replayed = {}, {}
        debits = credits = 0
        for event in self._store.events():                                   # 1. replay
            if isinstance(event, AccountOpened):
                accounts[event.account.id] = event.account
                replayed[event.account.id] = 0
            elif isinstance(event, (TransactionPosted, TransactionReversed)):
                for e in event.transaction.entries:
                    replayed[e.account_id] += accounts[e.account_id].balance_effect(e)
                    if e.side == EntrySide.DEBIT:
                        debits += e.amount.amount
                    else:
                        credits += e.amount.amount

        mismatched = tuple(sorted(                                           # 3. karşılaştır
            acc for acc, amount in replayed.items()
            if not self._balances.has(acc) or self._balances.balance(acc) != amount
        ))
        if mismatched:                                                       # 4. yeniden kur
            self._rebuild()
        return ReconciliationReport(debits == credits, debits, credits,      # 2 + 5
                                    mismatched, bool(mismatched))
