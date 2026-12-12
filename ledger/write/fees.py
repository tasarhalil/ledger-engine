"""Strategy deseni: transfer ücreti hesaplama politikaları.

TransferCommand hangi ücret politikasının kullanıldığını bilmez (DIP); yeni bir politika
eklemek için mevcut kodu değiştirmek gerekmez (OCP).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from decimal import Decimal, ROUND_HALF_UP

from ..domain import Money


class FeePolicy(ABC):
    @abstractmethod
    def calculate(self, amount: Money) -> Money:
        """Transfer tutarı için ücret döndürür (sıfır olabilir)."""


class NoFeePolicy(FeePolicy):
    def calculate(self, amount: Money) -> Money:
        return Money.zero(amount.currency)


class FlatFeePolicy(FeePolicy):
    def __init__(self, fee: Money) -> None:
        self._fee = fee

    def calculate(self, amount: Money) -> Money:
        return Money(self._fee.amount, amount.currency)


class PercentageFeePolicy(FeePolicy):
    """Yüzdesel ücret, isteğe bağlı minimum ücret ile. rate=Decimal('0.01') -> %1."""

    def __init__(self, rate: Decimal | str, minimum: Money | None = None) -> None:
        self._rate = Decimal(str(rate))
        self._minimum = minimum

    def calculate(self, amount: Money) -> Money:
        fee = int((Decimal(amount.amount) * self._rate).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        if self._minimum is not None:
            fee = max(fee, self._minimum.amount)
        return Money(fee, amount.currency)
