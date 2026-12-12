"""Command deseni.

    - Command (arayüz)          : execute(ledger)
    - UndoableCommand (arayüz)  : + undo(ledger)  -> telafi işlemi (compensating transaction)
    - Somut komutlar            : OpenAccountCommand, DepositCommand, WithdrawCommand,
                                  TransferCommand, BatchTransferCommand, ReverseTransactionCommand
    - Receiver                  : Ledger
    - Invoker                   : CommandBus

ISP: Hesap açmak geri alınabilir bir işlem değildir, bu yüzden OpenAccountCommand yalnızca
Command arayüzünü uygular; undo() zorunluluğu taşımaz.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from ..domain import Account, AccountType, Money, TransactionBuilder
from ..domain.exceptions import InvalidAmountError, LedgerError
from .fees import FeePolicy, NoFeePolicy
from .ledger import Ledger

# Sistem hesapları: dış dünya ile para giriş/çıkışı ve ücret geliri için.
SYSTEM_CASH = "SYS-CASH"   # ASSET  : bankadaki gerçek para (müşteri yatırınca artar)
SYSTEM_FEES = "SYS-FEES"   # REVENUE: transfer ücretlerinden elde edilen gelir


@dataclass(frozen=True)
class CommandResult:
    transaction_ids: tuple[str, ...] = ()
    duplicate: bool = False  # Aynı idempotency anahtarıyla tekrar gönderildiyse True
    account_id: Optional[str] = None


class CommandStatus(str, Enum):
    """Komut yaşam döngüsü (durumları CommandBus günceller).

    PENDING -> EXECUTED -> UNDONE
    PENDING -> REJECTED      (doğrulama hatası, defterde hiçbir değişiklik olmadı)
    PENDING -> ROLLED_BACK   (kısmen uygulandı, memento ile önceki duruma dönüldü)
    """

    PENDING = "PENDING"
    EXECUTED = "EXECUTED"
    REJECTED = "REJECTED"
    ROLLED_BACK = "ROLLED_BACK"
    UNDONE = "UNDONE"


class Command(ABC):
    idempotency_key: Optional[str] = None
    status: CommandStatus = CommandStatus.PENDING

    @abstractmethod
    def execute(self, ledger: Ledger) -> CommandResult:
        ...


class UndoableCommand(Command):
    @abstractmethod
    def undo(self, ledger: Ledger) -> CommandResult:
        ...


def _positive(amount: Money) -> Money:
    if not amount.is_positive():
        raise InvalidAmountError("Tutar sıfırdan büyük olmalıdır")
    return amount


class _PostingCommand(UndoableCommand):
    """İşlem üreten komutlar için ortak undo: üretilen işlemleri ters sırayla telafi eder."""

    def __init__(self) -> None:
        self._executed: list[str] = []

    def undo(self, ledger: Ledger) -> CommandResult:
        ids = []
        for tx_id in reversed(self._executed):
            key = f"undo:{self.idempotency_key}" if self.idempotency_key else None
            ids.append(ledger.reverse(tx_id, idempotency_key=key).id)
        return CommandResult(tuple(ids))


# ---------------------------------------------------------------------- concrete commands
@dataclass
class OpenAccountCommand(Command):
    account_id: str
    name: str
    account_type: AccountType = AccountType.LIABILITY
    currency: str = "TRY"
    allow_negative: bool = False
    idempotency_key: Optional[str] = None

    def execute(self, ledger: Ledger) -> CommandResult:
        acc = ledger.open_account(
            Account(self.account_id, self.name, self.account_type, self.currency, self.allow_negative)
        )
        return CommandResult(account_id=acc.id)


class DepositCommand(_PostingCommand):
    """Para yatırma: Borç SYS-CASH (varlık artar) / Alacak müşteri cüzdanı (yükümlülük artar)."""

    def __init__(self, account_id: str, amount: Money, idempotency_key: Optional[str] = None) -> None:
        super().__init__()
        self.account_id, self.amount, self.idempotency_key = account_id, _positive(amount), idempotency_key

    def execute(self, ledger: Ledger) -> CommandResult:
        tx = (TransactionBuilder(f"Para yatırma -> {self.account_id}", self.idempotency_key)
              .debit(SYSTEM_CASH, self.amount)
              .credit(self.account_id, self.amount)
              .build())
        self._executed.append(ledger.post(tx).id)
        return CommandResult((tx.id,))


class WithdrawCommand(_PostingCommand):
    """Para çekme: Borç müşteri cüzdanı / Alacak SYS-CASH."""

    def __init__(self, account_id: str, amount: Money, idempotency_key: Optional[str] = None) -> None:
        super().__init__()
        self.account_id, self.amount, self.idempotency_key = account_id, _positive(amount), idempotency_key

    def execute(self, ledger: Ledger) -> CommandResult:
        tx = (TransactionBuilder(f"Para çekme <- {self.account_id}", self.idempotency_key)
              .debit(self.account_id, self.amount)
              .credit(SYSTEM_CASH, self.amount)
              .build())
        self._executed.append(ledger.post(tx).id)
        return CommandResult((tx.id,))


class TransferCommand(_PostingCommand):
    """Para transferi. ASLA `balance = balance - 50` yapılmaz; tek bir dengeli işlem üretilir:

        Borç   kaynak   (tutar + ücret)
        Alacak hedef    (tutar)
        Alacak SYS-FEES (ücret)        # ücret > 0 ise
    """

    def __init__(
        self,
        source_id: str,
        target_id: str,
        amount: Money,
        fee_policy: Optional[FeePolicy] = None,
        idempotency_key: Optional[str] = None,
        description: str = "",
    ) -> None:
        super().__init__()
        if source_id == target_id:
            raise LedgerError("Kaynak ve hedef hesap aynı olamaz")
        self.source_id, self.target_id = source_id, target_id
        self.amount = _positive(amount)
        self.fee_policy = fee_policy or NoFeePolicy()
        self.idempotency_key = idempotency_key
        self.description = description or f"Transfer {source_id} -> {target_id}"

    def execute(self, ledger: Ledger) -> CommandResult:
        fee = self.fee_policy.calculate(self.amount)
        builder = (TransactionBuilder(self.description, self.idempotency_key)
                   .debit(self.source_id, self.amount + fee)
                   .credit(self.target_id, self.amount))
        if fee.is_positive():
            builder.credit(SYSTEM_FEES, fee)
        tx = ledger.post(builder.build())
        self._executed.append(tx.id)
        return CommandResult((tx.id,))


class BatchTransferCommand(UndoableCommand):
    """Toplu transfer (örn. maaş ödemesi). Ya HEPSİ ya HİÇBİRİ (atomik).

    Adımlardan biri başarısız olursa CommandBus, komuttan önce aldığı memento ile defteri
    önceki tutarlı duruma geri döndürür; hiçbir olay depoya yazılmaz.
    """

    def __init__(self, transfers: list[TransferCommand], idempotency_key: Optional[str] = None) -> None:
        if not transfers:
            raise LedgerError("Toplu transfer boş olamaz")
        self.transfers = transfers
        self.idempotency_key = idempotency_key
        if idempotency_key:
            # Tüm bacaklar toplu komutun anahtarını taşır; tekrar gönderim tek anahtarla yakalanır
            for t in self.transfers:
                t.idempotency_key = idempotency_key

    def execute(self, ledger: Ledger) -> CommandResult:
        ids: list[str] = []
        for t in self.transfers:
            ids.extend(t.execute(ledger).transaction_ids)
        return CommandResult(tuple(ids))

    def undo(self, ledger: Ledger) -> CommandResult:
        ids: list[str] = []
        for t in reversed(self.transfers):
            ids.extend(t.undo(ledger).transaction_ids)
        return CommandResult(tuple(ids))


class ReverseTransactionCommand(Command):
    """Belirli bir işlemi id'si ile telafi eder (örn. API'den iade/chargeback)."""

    def __init__(self, transaction_id: str, idempotency_key: Optional[str] = None) -> None:
        self.transaction_id = transaction_id
        self.idempotency_key = idempotency_key

    def execute(self, ledger: Ledger) -> CommandResult:
        tx = ledger.reverse(self.transaction_id, self.idempotency_key)
        return CommandResult((tx.id,))
