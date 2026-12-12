"""Domain hataları. Hepsi LedgerError'dan türer."""


class LedgerError(Exception):
    """Defter motorunun temel hata sınıfı."""


class InvalidAmountError(LedgerError):
    pass


class CurrencyMismatchError(LedgerError):
    pass


class UnbalancedTransactionError(LedgerError):
    """Borç toplamı alacak toplamına eşit değil (çift taraflı kayıt kuralı ihlali)."""


class AccountNotFoundError(LedgerError):
    pass


class AccountAlreadyExistsError(LedgerError):
    pass


class InsufficientFundsError(LedgerError):
    pass


class TransactionNotFoundError(LedgerError):
    pass


class AlreadyReversedError(LedgerError):
    pass


class ConcurrencyError(LedgerError):
    """Olay deposuna beklenen sürümden farklı bir sürümde yazılmaya çalışıldı."""


class CommandNotUndoableError(LedgerError):
    pass


class UnknownCommandError(LedgerError):
    pass
