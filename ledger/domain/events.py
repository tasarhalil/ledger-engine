"""Domain olayları (Event Sourcing). Sistemin tek doğruluk kaynağı bu olayların sıralı listesidir."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .account import Account
from .transaction import Transaction


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True, kw_only=True)
class DomainEvent:
    event_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    occurred_at: datetime = field(default_factory=_now)

    @property
    def event_type(self) -> str:
        return type(self).__name__


@dataclass(frozen=True, kw_only=True)
class AccountOpened(DomainEvent):
    account: Account


@dataclass(frozen=True, kw_only=True)
class TransactionPosted(DomainEvent):
    """Dengeli bir işlem deftere işlendi."""

    transaction: Transaction


@dataclass(frozen=True, kw_only=True)
class TransactionReversed(DomainEvent):
    """Telafi işlemi (compensating transaction) deftere işlendi.

    transaction.reverses -> geri alınan orijinal işlemin id'si.
    """

    transaction: Transaction

    @property
    def original_transaction_id(self) -> str:
        assert self.transaction.reverses is not None
        return self.transaction.reverses


@dataclass(frozen=True)
class StoredEvent:
    """Olay deposundaki zarf: global sıra numarası + olay."""

    sequence: int
    event: DomainEvent
