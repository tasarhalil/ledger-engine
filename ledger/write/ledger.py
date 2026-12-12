"""Ledger aggregate (CQRS'in YAZMA tarafı) + Memento deseni.

Ledger, iş kurallarını uygular ve değişiklikleri doğrudan bir bakiye alanına yazmak yerine
OLAY üretir (TransactionPosted vb.). Kendi iç durumu da yalnızca bu olaylar uygulanarak
(_apply) değişir; dolayısıyla durum her zaman olay geçmişinden yeniden kurulabilir
(Ledger.from_history).

Memento deseni:
    - Originator : Ledger           (create_memento / restore)
    - Memento    : LedgerMemento    (durumun değiştirilemez anlık görüntüsü)
    - Caretaker  : CommandBus       (komuttan önce memento alır, hata olursa geri yükler)
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Iterable, Optional

from ..domain import (
    Account,
    AccountOpened,
    DomainEvent,
    Transaction,
    TransactionPosted,
    TransactionReversed,
)
from ..domain.exceptions import (
    AccountAlreadyExistsError,
    AccountNotFoundError,
    AlreadyReversedError,
    CurrencyMismatchError,
    InsufficientFundsError,
    TransactionNotFoundError,
)


@dataclass(frozen=True)
class LedgerMemento:
    """Ledger durumunun anlık görüntüsü. Dışarıdan içeriği okunmaz/değiştirilmez (opak)."""

    _state: dict
    version: int


class Ledger:
    """Event-sourced aggregate. Bakiye alanı YOKTUR; doğrulama için gereken durum olaylardan türetilir."""

    def __init__(self) -> None:
        self._accounts: dict[str, Account] = {}
        self._positions: dict[str, int] = {}          # yalnızca doğrulama için, olaylardan türetilir
        self._transactions: dict[str, Transaction] = {}
        self._reversed: set[str] = set()
        self._idempotency: dict[str, list[str]] = {}  # anahtar -> işlem id'leri
        self._pending: list[DomainEvent] = []          # henüz depoya yazılmamış olaylar
        self.version = 0                               # uygulanan olay sayısı

    # ------------------------------------------------------------------ rehydration
    @classmethod
    def from_history(cls, events: Iterable[DomainEvent]) -> "Ledger":
        """Olay geçmişini baştan oynatarak (replay) aggregate'i yeniden kurar."""
        ledger = cls()
        for event in events:
            ledger._apply(event)
        return ledger

    # ------------------------------------------------------------------ behaviour
    def open_account(self, account: Account) -> Account:
        if account.id in self._accounts:
            raise AccountAlreadyExistsError(f"Hesap zaten var: {account.id}")
        self._raise(AccountOpened(account=account))
        return account

    def post(self, transaction: Transaction) -> Transaction:
        """Dengeli bir işlemi deftere işler. Tüm kontroller olay üretilmeden ÖNCE yapılır."""
        self._validate(transaction)
        event_cls = TransactionReversed if transaction.reverses else TransactionPosted
        self._raise(event_cls(transaction=transaction))
        return transaction

    def reverse(self, transaction_id: str, idempotency_key: Optional[str] = None) -> Transaction:
        """Telafi işlemi üretir ve işler. Orijinal kayıt silinmez."""
        original = self.get_transaction(transaction_id)
        if original.reverses is not None:
            raise AlreadyReversedError("Bir ters kayıt tekrar geri alınamaz")
        if transaction_id in self._reversed:
            raise AlreadyReversedError(f"İşlem zaten geri alınmış: {transaction_id}")
        return self.post(original.reversal(idempotency_key))

    # ------------------------------------------------------------------ queries used by the write side
    def account(self, account_id: str) -> Account:
        try:
            return self._accounts[account_id]
        except KeyError:
            raise AccountNotFoundError(f"Hesap bulunamadı: {account_id}") from None

    def has_account(self, account_id: str) -> bool:
        return account_id in self._accounts

    def get_transaction(self, transaction_id: str) -> Transaction:
        try:
            return self._transactions[transaction_id]
        except KeyError:
            raise TransactionNotFoundError(f"İşlem bulunamadı: {transaction_id}") from None

    def transactions_for_key(self, idempotency_key: str) -> list[str]:
        return list(self._idempotency.get(idempotency_key, []))

    def position(self, account_id: str) -> int:
        """Doğrulama amaçlı anlık pozisyon (kuruş). Okuma tarafı için BalanceProjection kullanılır."""
        return self._positions.get(account_id, 0)

    # ------------------------------------------------------------------ memento
    def create_memento(self) -> LedgerMemento:
        state = {
            "accounts": dict(self._accounts),
            "positions": dict(self._positions),
            "transactions": dict(self._transactions),
            "reversed": set(self._reversed),
            "idempotency": copy.deepcopy(self._idempotency),
            "pending": list(self._pending),
        }
        return LedgerMemento(_state=state, version=self.version)

    def restore(self, memento: LedgerMemento) -> None:
        s = memento._state
        self._accounts = dict(s["accounts"])
        self._positions = dict(s["positions"])
        self._transactions = dict(s["transactions"])
        self._reversed = set(s["reversed"])
        self._idempotency = copy.deepcopy(s["idempotency"])
        self._pending = list(s["pending"])
        self.version = memento.version

    # ------------------------------------------------------------------ event plumbing
    def pull_pending_events(self) -> list[DomainEvent]:
        events, self._pending = self._pending, []
        return events

    def _raise(self, event: DomainEvent) -> None:
        self._apply(event)
        self._pending.append(event)

    def _apply(self, event: DomainEvent) -> None:
        if isinstance(event, AccountOpened):
            self._accounts[event.account.id] = event.account
            self._positions.setdefault(event.account.id, 0)
        elif isinstance(event, (TransactionPosted, TransactionReversed)):
            tx = event.transaction
            for entry in tx.entries:
                acc = self._accounts[entry.account_id]
                self._positions[acc.id] = self._positions.get(acc.id, 0) + acc.balance_effect(entry)
            self._transactions[tx.id] = tx
            if tx.idempotency_key:
                self._idempotency.setdefault(tx.idempotency_key, []).append(tx.id)
            if tx.reverses:
                self._reversed.add(tx.reverses)
        self.version += 1

    def _validate(self, tx: Transaction) -> None:
        projected = dict()
        for entry in tx.entries:
            acc = self.account(entry.account_id)
            if acc.currency != entry.amount.currency:
                raise CurrencyMismatchError(
                    f"{acc.id} hesabı {acc.currency}, kayıt {entry.amount.currency}"
                )
            projected[acc.id] = projected.get(acc.id, self.position(acc.id)) + acc.balance_effect(entry)
        for account_id, new_position in projected.items():
            acc = self._accounts[account_id]
            if new_position < 0 and not acc.allow_negative:
                raise InsufficientFundsError(
                    f"Yetersiz bakiye: {account_id} (mevcut {self.position(account_id) / 100:.2f}, "
                    f"işlem sonrası {new_position / 100:.2f})"
                )
