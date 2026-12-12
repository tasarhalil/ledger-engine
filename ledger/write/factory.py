"""Factory deseni: dış dünyadan gelen (API/CLI) düz verilerden doğru Command nesnesini üretir.

OCP: Yeni bir komut türü eklemek için register() ile kayıt yeterlidir; mevcut kod değişmez.
"""
from __future__ import annotations

from typing import Any, Callable

from ..domain import AccountType, Money
from ..domain.exceptions import UnknownCommandError
from .commands import (
    BatchTransferCommand,
    Command,
    DepositCommand,
    OpenAccountCommand,
    ReverseTransactionCommand,
    TransferCommand,
    WithdrawCommand,
)
from .fees import FeePolicy, NoFeePolicy

Creator = Callable[[dict[str, Any], FeePolicy], Command]


class CommandFactory:
    def __init__(self, fee_policy: FeePolicy | None = None) -> None:
        self._fee_policy = fee_policy or NoFeePolicy()
        self._creators: dict[str, Creator] = {}
        self.register("open_account", lambda p, _: OpenAccountCommand(
            p["account_id"], p.get("name", p["account_id"]),
            AccountType(p.get("account_type", "LIABILITY")), p.get("currency", "TRY"),
            bool(p.get("allow_negative", False)), p.get("idempotency_key")))
        self.register("deposit", lambda p, _: DepositCommand(
            p["account_id"], Money.of(p["amount"], p.get("currency", "TRY")), p.get("idempotency_key")))
        self.register("withdraw", lambda p, _: WithdrawCommand(
            p["account_id"], Money.of(p["amount"], p.get("currency", "TRY")), p.get("idempotency_key")))
        self.register("transfer", lambda p, fee: TransferCommand(
            p["source_id"], p["target_id"], Money.of(p["amount"], p.get("currency", "TRY")),
            fee, p.get("idempotency_key"), p.get("description", "")))
        self.register("batch_transfer", lambda p, fee: BatchTransferCommand(
            [self.create("transfer", t) for t in p["transfers"]], p.get("idempotency_key")))
        self.register("reverse", lambda p, _: ReverseTransactionCommand(
            p["transaction_id"], p.get("idempotency_key")))

    def register(self, kind: str, creator: Creator) -> None:
        self._creators[kind] = creator

    def create(self, kind: str, payload: dict[str, Any]) -> Command:
        try:
            creator = self._creators[kind]
        except KeyError:
            raise UnknownCommandError(f"Bilinmeyen komut: {kind}") from None
        return creator(payload, self._fee_policy)
