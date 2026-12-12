"""Hesap (Account) ve hesap türleri.

Muhasebe kuralı: ASSET (varlık) ve EXPENSE (gider) hesapları "borç-normal"dir,
yani borç (debit) bakiyeyi artırır. LIABILITY (yükümlülük), EQUITY ve REVENUE (gelir)
hesapları "alacak-normal"dir, yani alacak (credit) bakiyeyi artırır.

Bir cüzdan/ödeme sisteminde müşteri cüzdanları platform açısından LIABILITY'dir:
platform müşteriye o parayı borçludur.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .entry import EntrySide, LedgerEntry


class AccountType(str, Enum):
    ASSET = "ASSET"
    LIABILITY = "LIABILITY"
    EQUITY = "EQUITY"
    REVENUE = "REVENUE"
    EXPENSE = "EXPENSE"

    @property
    def normal_side(self) -> EntrySide:
        if self in (AccountType.ASSET, AccountType.EXPENSE):
            return EntrySide.DEBIT
        return EntrySide.CREDIT


@dataclass(frozen=True)
class Account:
    """Hesap. DİKKAT: Hesap nesnesi bakiye TUTMAZ. Bakiye olaylardan hesaplanır."""

    id: str
    name: str
    type: AccountType
    currency: str = "TRY"
    allow_negative: bool = False

    def balance_effect(self, entry: LedgerEntry) -> int:
        """Bir kaydın bu hesabın bakiyesine etkisi (kuruş, işaretli)."""
        sign = 1 if entry.side == self.type.normal_side else -1
        return sign * entry.amount.amount
