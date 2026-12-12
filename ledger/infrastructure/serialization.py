"""Olayların JSON'a / JSON'dan dönüştürülmesi."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from ..domain import (
    Account, AccountOpened, AccountType, DomainEvent, EntrySide, LedgerEntry, Money,
    Transaction, TransactionPosted, TransactionReversed,
)


def _tx_to_dict(tx: Transaction) -> dict[str, Any]:
    return {
        "id": tx.id,
        "description": tx.description,
        "idempotency_key": tx.idempotency_key,
        "reverses": tx.reverses,
        "entries": [
            {"account_id": e.account_id, "side": e.side.value,
             "amount": e.amount.amount, "currency": e.amount.currency}
            for e in tx.entries
        ],
    }


def _tx_from_dict(d: dict[str, Any]) -> Transaction:
    return Transaction(
        id=d["id"],
        description=d["description"],
        idempotency_key=d["idempotency_key"],
        reverses=d["reverses"],
        entries=tuple(
            LedgerEntry(e["account_id"], EntrySide(e["side"]), Money(e["amount"], e["currency"]))
            for e in d["entries"]
        ),
    )


def event_to_dict(event: DomainEvent) -> dict[str, Any]:
    base = {"type": event.event_type, "event_id": event.event_id,
            "occurred_at": event.occurred_at.isoformat()}
    if isinstance(event, AccountOpened):
        a = event.account
        base["account"] = {"id": a.id, "name": a.name, "type": a.type.value,
                           "currency": a.currency, "allow_negative": a.allow_negative}
    elif isinstance(event, (TransactionPosted, TransactionReversed)):
        base["transaction"] = _tx_to_dict(event.transaction)
    return base


def event_from_dict(d: dict[str, Any]) -> DomainEvent:
    meta = {"event_id": d["event_id"], "occurred_at": datetime.fromisoformat(d["occurred_at"])}
    if d["type"] == "AccountOpened":
        a = d["account"]
        return AccountOpened(account=Account(a["id"], a["name"], AccountType(a["type"]),
                                             a["currency"], a["allow_negative"]), **meta)
    if d["type"] == "TransactionPosted":
        return TransactionPosted(transaction=_tx_from_dict(d["transaction"]), **meta)
    if d["type"] == "TransactionReversed":
        return TransactionReversed(transaction=_tx_from_dict(d["transaction"]), **meta)
    raise ValueError(f"Bilinmeyen olay tipi: {d['type']}")
