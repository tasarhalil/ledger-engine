"""LedgerQueryService: CQRS okuma tarafının giriş noktası. Hiçbir zaman durum DEĞİŞTİRMEZ."""
from __future__ import annotations

from ..domain import Account, DomainEvent, Money, Transaction, TransactionPosted, TransactionReversed
from ..domain.exceptions import AccountNotFoundError, TransactionNotFoundError
from ..infrastructure.event_store import EventStore
from .projections import BalanceProjection, StatementLine, StatementProjection, TrialBalanceProjection


class LedgerQueryService:
    def __init__(
        self,
        event_store: EventStore,
        balances: BalanceProjection,
        statements: StatementProjection,
        trial_balance: TrialBalanceProjection,
    ) -> None:
        self._store = event_store
        self._balances = balances
        self._statements = statements
        self._trial = trial_balance

    def _require(self, account_id: str) -> Account:
        for acc in self._balances.accounts():
            if acc.id == account_id:
                return acc
        raise AccountNotFoundError(f"Hesap bulunamadı: {account_id}")

    def balance(self, account_id: str) -> Money:
        acc = self._require(account_id)
        return Money(self._balances.balance(account_id), acc.currency)

    def balance_from_events(self, account_id: str) -> Money:
        """Bakiyeyi projeksiyon kullanmadan, olay listesini baştan katlayarak (fold) hesaplar."""
        acc = self._require(account_id)
        total = 0
        for event in self._store.events():
            if isinstance(event, (TransactionPosted, TransactionReversed)):
                total += sum(acc.balance_effect(e) for e in event.transaction.entries
                             if e.account_id == account_id)
        return Money(total, acc.currency)

    def accounts(self) -> list[Account]:
        return self._balances.accounts()

    def statement(self, account_id: str) -> list[StatementLine]:
        self._require(account_id)
        return self._statements.statement(account_id)

    def transaction(self, transaction_id: str) -> Transaction:
        tx = self._statements.transaction(transaction_id)
        if tx is None:
            raise TransactionNotFoundError(f"İşlem bulunamadı: {transaction_id}")
        return tx

    def total_debits(self) -> int:
        return self._trial.total_debits()

    def total_credits(self) -> int:
        return self._trial.total_credits()

    def trial_balance(self) -> dict[str, tuple[int, int]]:
        return self._trial.rows()

    def events(self) -> list[DomainEvent]:
        return list(self._store.events())
