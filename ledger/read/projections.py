"""CQRS OKUMA tarafı: projeksiyonlar (read models).

Her projeksiyon bir Observer'dır: EventStore'a abone olur, gelen her olayla kendi
sorgu-dostu modelini günceller. Projeksiyonlar istenildiği an sıfırlanıp olaylardan
yeniden kurulabilir (rebuild) — bakiyenin "tek bir sayı" olarak saklanmadığının kanıtı budur.
"""
from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from ..domain import (
    Account, AccountOpened, DomainEvent, EntrySide, StoredEvent, Transaction,
    TransactionPosted, TransactionReversed,
)


class Projection(ABC):
    """Template Method: handle() sırayı ve kilidi yönetir, alt sınıflar _when() ile olayı işler."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.last_sequence = 0

    def handle(self, stored: StoredEvent) -> None:
        with self._lock:
            if stored.sequence <= self.last_sequence:
                return  # aynı olay iki kez gelirse yok say (idempotent projeksiyon)
            self._when(stored.event, stored)
            self.last_sequence = stored.sequence

    def reset(self) -> None:
        with self._lock:
            self._reset()
            self.last_sequence = 0

    @abstractmethod
    def _when(self, event: DomainEvent, stored: StoredEvent) -> None: ...

    @abstractmethod
    def _reset(self) -> None: ...


class BalanceProjection(Projection):
    """Hesap -> güncel bakiye (kuruş). Sadece okuma amaçlı önbellek."""

    def __init__(self) -> None:
        super().__init__()
        self._reset()

    def _reset(self) -> None:
        self._accounts: dict[str, Account] = {}
        self._balances: dict[str, int] = {}

    def _when(self, event: DomainEvent, stored: StoredEvent) -> None:
        if isinstance(event, AccountOpened):
            self._accounts[event.account.id] = event.account
            self._balances[event.account.id] = 0
        elif isinstance(event, (TransactionPosted, TransactionReversed)):
            for e in event.transaction.entries:
                self._balances[e.account_id] += self._accounts[e.account_id].balance_effect(e)

    def balance(self, account_id: str) -> int:
        with self._lock:
            return self._balances[account_id]

    def accounts(self) -> list[Account]:
        with self._lock:
            return list(self._accounts.values())

    def has(self, account_id: str) -> bool:
        with self._lock:
            return account_id in self._accounts


@dataclass(frozen=True)
class StatementLine:
    sequence: int
    occurred_at: datetime
    transaction_id: str
    description: str
    side: EntrySide
    amount: int
    running_balance: int
    reverses: str | None


class StatementProjection(Projection):
    """Hesap ekstresi / denetim kaydı (audit log): her hesap için sıralı hareketler."""

    def __init__(self) -> None:
        super().__init__()
        self._reset()

    def _reset(self) -> None:
        self._accounts: dict[str, Account] = {}
        self._lines: dict[str, list[StatementLine]] = {}
        self._transactions: dict[str, Transaction] = {}

    def _when(self, event: DomainEvent, stored: StoredEvent) -> None:
        if isinstance(event, AccountOpened):
            self._accounts[event.account.id] = event.account
            self._lines[event.account.id] = []
        elif isinstance(event, (TransactionPosted, TransactionReversed)):
            tx = event.transaction
            self._transactions[tx.id] = tx
            for e in tx.entries:
                lines = self._lines[e.account_id]
                prev = lines[-1].running_balance if lines else 0
                lines.append(StatementLine(
                    stored.sequence, event.occurred_at, tx.id, tx.description, e.side,
                    e.amount.amount, prev + self._accounts[e.account_id].balance_effect(e), tx.reverses,
                ))

    def statement(self, account_id: str) -> list[StatementLine]:
        with self._lock:
            return list(self._lines[account_id])

    def transaction(self, transaction_id: str) -> Transaction | None:
        with self._lock:
            return self._transactions.get(transaction_id)

    def transactions(self) -> list[Transaction]:
        with self._lock:
            return list(self._transactions.values())


class TrialBalanceProjection(Projection):
    """Mizan (trial balance): tüm borç ve alacak toplamları. Çift taraflı kaydın kanıtı:
    total_debits == total_credits HER ZAMAN sağlanmalıdır."""

    def __init__(self) -> None:
        super().__init__()
        self._reset()

    def _reset(self) -> None:
        self._debits: dict[str, int] = {}
        self._credits: dict[str, int] = {}

    def _when(self, event: DomainEvent, stored: StoredEvent) -> None:
        if isinstance(event, (TransactionPosted, TransactionReversed)):
            for e in event.transaction.entries:
                bucket = self._debits if e.side == EntrySide.DEBIT else self._credits
                bucket[e.account_id] = bucket.get(e.account_id, 0) + e.amount.amount

    def total_debits(self) -> int:
        with self._lock:
            return sum(self._debits.values())

    def total_credits(self) -> int:
        with self._lock:
            return sum(self._credits.values())

    def rows(self) -> dict[str, tuple[int, int]]:
        with self._lock:
            keys = set(self._debits) | set(self._credits)
            return {k: (self._debits.get(k, 0), self._credits.get(k, 0)) for k in sorted(keys)}
