"""FastAPI REST arayüzü (ince adaptör katmanı; iş kuralı içermez).

Çalıştırma:  uvicorn ledger.api.app:app --reload
    http://127.0.0.1:8000/       -> web arayüzü (static/index.html; yalnızca bu REST API'yi çağırır)
    http://127.0.0.1:8000/docs   -> Swagger dokümantasyonu
"""
from __future__ import annotations

import os
from pathlib import Path
from decimal import Decimal
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from ..domain.exceptions import (
    AccountAlreadyExistsError, AccountNotFoundError, AlreadyReversedError, InsufficientFundsError,
    LedgerError, TransactionNotFoundError,
)
from ..engine import LedgerEngine
from ..infrastructure import InMemoryEventStore, JsonFileEventStore
from ..infrastructure.serialization import event_to_dict
from ..write import CommandResult

WEB_UI = Path(__file__).parent / "static" / "index.html"


class OpenAccountIn(BaseModel):
    account_id: str = Field(examples=["ali"])
    name: str = Field("", examples=["Ali Yılmaz"])
    currency: str = "TRY"


class AmountIn(BaseModel):
    account_id: str
    amount: Decimal = Field(gt=0, examples=["100.00"])


class TransferIn(BaseModel):
    source_id: str = Field(examples=["ali"])
    target_id: str = Field(examples=["veli"])
    amount: Decimal = Field(gt=0, examples=["50.00"])
    description: str = ""


class BatchIn(BaseModel):
    transfers: list[TransferIn]


def _result(r: CommandResult) -> dict:
    return {"transaction_ids": list(r.transaction_ids), "duplicate": r.duplicate}


def create_app(engine: Optional[LedgerEngine] = None) -> FastAPI:
    if engine is None:
        path = os.environ.get("LEDGER_EVENTS_FILE")
        engine = LedgerEngine(JsonFileEventStore(path) if path else InMemoryEventStore())
    app = FastAPI(title="Double-Entry Ledger Engine", version="1.0.0")
    app.state.engine = engine

    @app.exception_handler(LedgerError)
    async def ledger_error(_, exc: LedgerError):
        status = 422
        if isinstance(exc, (AccountNotFoundError, TransactionNotFoundError)):
            status = 404
        elif isinstance(exc, (AccountAlreadyExistsError, AlreadyReversedError)):
            status = 409
        elif isinstance(exc, InsufficientFundsError):
            status = 402
        return JSONResponse(status_code=status, content={"error": type(exc).__name__, "detail": str(exc)})

    # ---------------- Web arayüzü (ince sunum adaptörü: yalnızca aşağıdaki REST uç noktalarını çağırır)
    @app.get("/", include_in_schema=False)
    def web_ui():
        return FileResponse(WEB_UI, media_type="text/html; charset=utf-8")

    # ---------------- Commands (write side)
    @app.post("/accounts", status_code=201, tags=["commands"])
    def open_account(body: OpenAccountIn):
        return {"account_id": engine.open_account(body.account_id, body.name, body.currency)}

    @app.post("/deposits", tags=["commands"])
    def deposit(body: AmountIn, idempotency_key: Optional[str] = Header(None)):
        return _result(engine.deposit(body.account_id, body.amount, idempotency_key))

    @app.post("/withdrawals", tags=["commands"])
    def withdraw(body: AmountIn, idempotency_key: Optional[str] = Header(None)):
        return _result(engine.withdraw(body.account_id, body.amount, idempotency_key))

    @app.post("/transfers", tags=["commands"])
    def transfer(body: TransferIn, idempotency_key: Optional[str] = Header(None)):
        return _result(engine.transfer(body.source_id, body.target_id, body.amount,
                                       idempotency_key, body.description))

    @app.post("/transfers/batch", tags=["commands"])
    def batch(body: BatchIn, idempotency_key: Optional[str] = Header(None)):
        return _result(engine.batch_transfer(
            [(t.source_id, t.target_id, t.amount) for t in body.transfers], idempotency_key))

    @app.post("/transactions/{transaction_id}/reverse", tags=["commands"])
    def reverse(transaction_id: str, idempotency_key: Optional[str] = Header(None)):
        return _result(engine.reverse(transaction_id, idempotency_key))

    @app.post("/undo", tags=["commands"])
    def undo():
        return _result(engine.undo_last())

    # ---------------- Queries (read side)
    @app.get("/accounts", tags=["queries"])
    def accounts():
        return [{"account_id": a.id, "name": a.name, "type": a.type.value,
                 "balance": str(engine.balance(a.id).to_decimal())} for a in engine.queries.accounts()]

    @app.get("/accounts/{account_id}/balance", tags=["queries"])
    def balance(account_id: str):
        b = engine.balance(account_id)
        return {"account_id": account_id, "balance": str(b.to_decimal()), "currency": b.currency,
                "balance_replayed_from_events": str(engine.queries.balance_from_events(account_id).to_decimal())}

    @app.get("/accounts/{account_id}/statement", tags=["queries"])
    def statement(account_id: str):
        return [{"sequence": l.sequence, "at": l.occurred_at.isoformat(), "transaction_id": l.transaction_id,
                 "description": l.description, "side": l.side.value, "amount": l.amount / 100,
                 "running_balance": l.running_balance / 100, "reverses": l.reverses}
                for l in engine.queries.statement(account_id)]

    @app.get("/ledger/trial-balance", tags=["queries"])
    def trial_balance():
        d, c = engine.total_debits(), engine.total_credits()
        return {"total_debits": d / 100, "total_credits": c / 100, "balanced": d == c,
                "accounts": {k: {"debit": v[0] / 100, "credit": v[1] / 100}
                             for k, v in engine.queries.trial_balance().items()}}

    @app.get("/ledger/reconcile", tags=["queries"])
    def reconcile():
        r = engine.reconcile()
        return {"ok": r.ok, "balanced": r.balanced, "total_debits": r.total_debits / 100,
                "total_credits": r.total_credits / 100, "mismatched_accounts": list(r.mismatched_accounts),
                "projections_rebuilt": r.projections_rebuilt}

    @app.get("/events", tags=["queries"])
    def events():
        return [{"sequence": s.sequence, **event_to_dict(s.event)} for s in engine.event_store.read_all()]

    return app


app = create_app()
