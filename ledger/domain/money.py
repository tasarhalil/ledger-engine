"""Money value object.

Para tutarları float ile DEĞİL, en küçük birim (kuruş) cinsinden tam sayı olarak tutulur.
Böylece yuvarlama hataları oluşmaz.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .exceptions import CurrencyMismatchError, InvalidAmountError


@dataclass(frozen=True)
class Money:
    """Değiştirilemez (immutable) para değer nesnesi. amount = kuruş cinsinden."""

    amount: int
    currency: str = "TRY"

    @classmethod
    def of(cls, value: str | int | float | Decimal, currency: str = "TRY") -> "Money":
        """'50.25' gibi bir değerden Money üretir (50.25 TRY -> 5025 kuruş)."""
        try:
            dec = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        except InvalidOperation as exc:
            raise InvalidAmountError(f"Geçersiz tutar: {value!r}") from exc
        return cls(int(dec * 100), currency)

    @classmethod
    def zero(cls, currency: str = "TRY") -> "Money":
        return cls(0, currency)

    def _check(self, other: "Money") -> None:
        if self.currency != other.currency:
            raise CurrencyMismatchError(f"{self.currency} ile {other.currency} birleştirilemez")

    def __add__(self, other: "Money") -> "Money":
        self._check(other)
        return Money(self.amount + other.amount, self.currency)

    def __sub__(self, other: "Money") -> "Money":
        self._check(other)
        return Money(self.amount - other.amount, self.currency)

    def __neg__(self) -> "Money":
        return Money(-self.amount, self.currency)

    def is_positive(self) -> bool:
        return self.amount > 0

    def is_negative(self) -> bool:
        return self.amount < 0

    def to_decimal(self) -> Decimal:
        return (Decimal(self.amount) / Decimal(100)).quantize(Decimal("0.01"))

    def __str__(self) -> str:
        return f"{self.to_decimal():.2f} {self.currency}"
