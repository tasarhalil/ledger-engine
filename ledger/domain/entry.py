"""Defter kaydı (LedgerEntry): bir hesaba yazılan tek bir borç ya da alacak satırı."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .money import Money


class EntrySide(str, Enum):
    DEBIT = "DEBIT"    # Borç
    CREDIT = "CREDIT"  # Alacak

    def opposite(self) -> "EntrySide":
        return EntrySide.CREDIT if self is EntrySide.DEBIT else EntrySide.DEBIT


@dataclass(frozen=True)
class LedgerEntry:
    account_id: str
    side: EntrySide
    amount: Money

    def reversed(self) -> "LedgerEntry":
        """Ters kayıt: borç <-> alacak. Telafi edici işlem (compensating transaction) için."""
        return LedgerEntry(self.account_id, self.side.opposite(), self.amount)
