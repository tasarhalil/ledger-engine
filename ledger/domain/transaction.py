"""Transaction: birbirini dengeleyen kayıtlar kümesi + TransactionBuilder (Builder deseni)."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Optional

from .entry import EntrySide, LedgerEntry
from .exceptions import CurrencyMismatchError, InvalidAmountError, UnbalancedTransactionError
from .money import Money


@dataclass(frozen=True)
class Transaction:
    """Değiştirilemez muhasebe işlemi.

    Değişmez kural (invariant): sum(DEBIT) == sum(CREDIT). Kural bozuksa nesne OLUŞTURULAMAZ.
    """

    id: str
    entries: tuple[LedgerEntry, ...]
    description: str = ""
    idempotency_key: Optional[str] = None
    reverses: Optional[str] = None  # Telafi işlemiyse, geri aldığı işlemin id'si

    def __post_init__(self) -> None:
        if len(self.entries) < 2:
            raise UnbalancedTransactionError("Bir işlem en az iki kayıttan oluşmalıdır")
        currencies = {e.amount.currency for e in self.entries}
        if len(currencies) != 1:
            raise CurrencyMismatchError("Bir işlemdeki tüm kayıtlar aynı para biriminde olmalıdır")
        for e in self.entries:
            if not e.amount.is_positive():
                raise InvalidAmountError("Kayıt tutarları pozitif olmalıdır")
        if self.total(EntrySide.DEBIT) != self.total(EntrySide.CREDIT):
            raise UnbalancedTransactionError(
                f"Borç ({self.total(EntrySide.DEBIT)}) != Alacak ({self.total(EntrySide.CREDIT)})"
            )

    @property
    def currency(self) -> str:
        return self.entries[0].amount.currency

    def total(self, side: EntrySide) -> int:
        return sum(e.amount.amount for e in self.entries if e.side == side)

    def reversal(self, idempotency_key: Optional[str] = None) -> "Transaction":
        """Bu işlemi geri alan telafi işlemini üretir. Orijinal kayıt SİLİNMEZ (audit log)."""
        return Transaction(
            id=new_id("tx"),
            entries=tuple(e.reversed() for e in self.entries),
            description=f"Ters kayıt: {self.id}",
            idempotency_key=idempotency_key,
            reverses=self.id,
        )


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


@dataclass
class TransactionBuilder:
    """Builder deseni: çok bacaklı işlemleri adım adım kurar, build() anında doğrular.

    Örnek:
        tx = (TransactionBuilder("Kira ödemesi")
              .debit("ali", Money.of(100))
              .credit("veli", Money.of(100))
              .build())
    """

    description: str = ""
    idempotency_key: Optional[str] = None
    _entries: list[LedgerEntry] = field(default_factory=list)

    def debit(self, account_id: str, amount: Money) -> "TransactionBuilder":
        self._entries.append(LedgerEntry(account_id, EntrySide.DEBIT, amount))
        return self

    def credit(self, account_id: str, amount: Money) -> "TransactionBuilder":
        self._entries.append(LedgerEntry(account_id, EntrySide.CREDIT, amount))
        return self

    def build(self) -> Transaction:
        return Transaction(
            id=new_id("tx"),
            entries=tuple(self._entries),
            description=self.description,
            idempotency_key=self.idempotency_key,
        )
