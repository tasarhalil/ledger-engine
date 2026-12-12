"""LedgerEngine: Facade deseni + Composition Root.

Tüm parçaları (olay deposu, yazma tarafı, okuma tarafı) birbirine bağlar ve istemcilere
(CLI, API, testler) basit bir arayüz sunar. Bağımlılıklar dışarıdan verilebilir (DI).
"""
from __future__ import annotations

from typing import Optional

from .domain import AccountType, Money
from .domain.exceptions import AccountAlreadyExistsError
from .infrastructure.event_store import EventStore, InMemoryEventStore
from .read import (
    BalanceProjection, LedgerQueryService, Reconciler, ReconciliationReport, StatementProjection,
    TrialBalanceProjection,
)
from .write import (
    SYSTEM_CASH, SYSTEM_FEES, BatchTransferCommand, CommandBus, CommandFactory, CommandResult,
    DepositCommand, FeePolicy, Ledger, NoFeePolicy, OpenAccountCommand, ReverseTransactionCommand,
    TransferCommand, WithdrawCommand,
)


class LedgerEngine:
    def __init__(self, event_store: Optional[EventStore] = None, fee_policy: Optional[FeePolicy] = None) -> None:
        self.event_store = event_store or InMemoryEventStore()
        self.fee_policy = fee_policy or NoFeePolicy()

        # --- Write side: aggregate olay geçmişinden yeniden kurulur
        self.ledger = Ledger.from_history(self.event_store.events())
        self.bus = CommandBus(self.ledger, self.event_store)
        self.factory = CommandFactory(self.fee_policy)

        # --- Read side: projeksiyonlar Observer olarak depoya abone olur
        self.balances = BalanceProjection()
        self.statements = StatementProjection()
        self.trial = TrialBalanceProjection()
        for projection in (self.balances, self.statements, self.trial):
            self.event_store.subscribe(projection)
        self.queries = LedgerQueryService(self.event_store, self.balances, self.statements, self.trial)
        self.reconciler = Reconciler(self.event_store, self.balances, self.rebuild_projections)

        self._ensure_system_accounts()

    def _ensure_system_accounts(self) -> None:
        for cmd in (
            OpenAccountCommand(SYSTEM_CASH, "Banka / Kasa", AccountType.ASSET, allow_negative=True),
            OpenAccountCommand(SYSTEM_FEES, "Ücret Gelirleri", AccountType.REVENUE),
        ):
            if not self.ledger.has_account(cmd.account_id):
                self.bus.execute(cmd)

    # ------------------------------------------------------------------ commands (write)
    def open_account(self, account_id: str, name: str = "", currency: str = "TRY") -> str:
        return self.bus.execute(OpenAccountCommand(account_id, name or account_id, currency=currency)).account_id

    def deposit(self, account_id: str, amount, idempotency_key: str | None = None) -> CommandResult:
        return self.bus.execute(DepositCommand(account_id, _money(amount), idempotency_key))

    def withdraw(self, account_id: str, amount, idempotency_key: str | None = None) -> CommandResult:
        return self.bus.execute(WithdrawCommand(account_id, _money(amount), idempotency_key))

    def transfer(self, source_id: str, target_id: str, amount, idempotency_key: str | None = None,
                 description: str = "") -> CommandResult:
        return self.bus.execute(TransferCommand(source_id, target_id, _money(amount), self.fee_policy,
                                                idempotency_key, description))

    def batch_transfer(self, transfers: list[tuple[str, str, object]],
                       idempotency_key: str | None = None) -> CommandResult:
        cmds = [TransferCommand(s, t, _money(a), self.fee_policy) for s, t, a in transfers]
        return self.bus.execute(BatchTransferCommand(cmds, idempotency_key))

    def reverse(self, transaction_id: str, idempotency_key: str | None = None) -> CommandResult:
        return self.bus.execute(ReverseTransactionCommand(transaction_id, idempotency_key))

    def undo_last(self) -> CommandResult:
        return self.bus.undo_last()

    def execute(self, kind: str, payload: dict) -> CommandResult:
        """Factory üzerinden genel komut çalıştırma (API/CLI için)."""
        return self.bus.execute(self.factory.create(kind, payload))

    # ------------------------------------------------------------------ queries (read)
    def balance(self, account_id: str) -> Money:
        return self.queries.balance(account_id)

    def total_debits(self) -> int:
        return self.queries.total_debits()

    def total_credits(self) -> int:
        return self.queries.total_credits()

    def reconcile(self) -> ReconciliationReport:
        """İşlem mutabakatı: replay + mizan kontrolü + projeksiyon karşılaştırma (+ gerekirse rebuild)."""
        return self.reconciler.reconcile()

    def rebuild_projections(self) -> None:
        """Okuma modellerini sıfırlayıp tüm olayları yeniden oynatır."""
        for p in (self.balances, self.statements, self.trial):
            p.reset()
            for stored in self.event_store.read_all():
                p.handle(stored)


def _money(amount) -> Money:
    return amount if isinstance(amount, Money) else Money.of(amount)


__all__ = ["LedgerEngine", "AccountAlreadyExistsError"]
