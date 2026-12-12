"""CommandBus: Command deseninde Invoker, Memento deseninde Caretaker.

Akış (her komut için, tek yazıcı kilidi altında):
    1. Idempotency kontrolü: aynı anahtar daha önce işlendiyse önceki sonucu döndür.
    2. memento = ledger.create_memento()
    3. command.execute(ledger)      -> ledger yeni olaylar üretir (henüz depoda değil)
    4. event_store.append(olaylar, expected_version)
    5. Hata olursa: ledger.restore(memento)  -> önceki tutarlı duruma dönülür.
    6. Başarılıysa geri alınabilir komut geçmiş yığınına (undo stack) eklenir.

Komut durumu (CommandStatus): PENDING -> EXECUTED | REJECTED | ROLLED_BACK; undo sonrası UNDONE.
"""
from __future__ import annotations

import threading

from ..domain.exceptions import CommandNotUndoableError
from ..infrastructure.event_store import EventStore
from .commands import Command, CommandResult, CommandStatus, UndoableCommand
from .ledger import Ledger


class CommandBus:
    def __init__(self, ledger: Ledger, event_store: EventStore) -> None:
        self._ledger = ledger
        self._store = event_store
        self._history: list[UndoableCommand] = []
        self._lock = threading.RLock()  # Single-writer: yazmalar sıralanır (serializable)

    def execute(self, command: Command) -> CommandResult:
        with self._lock:
            key = command.idempotency_key
            if key:
                previous = self._ledger.transactions_for_key(key)
                if previous:
                    return CommandResult(tuple(previous), duplicate=True)
            result = self._run_atomically(command, lambda: command.execute(self._ledger))
            command.status = CommandStatus.EXECUTED
            if isinstance(command, UndoableCommand):
                self._history.append(command)
            return result

    def undo_last(self) -> CommandResult:
        with self._lock:
            if not self._history:
                raise CommandNotUndoableError("Geri alınacak komut yok")
            command = self._history[-1]
            result = self._run_atomically(None, lambda: command.undo(self._ledger))
            self._history.pop()
            command.status = CommandStatus.UNDONE
            return result

    @property
    def history_size(self) -> int:
        return len(self._history)

    def _run_atomically(self, command: Command | None, action) -> CommandResult:
        memento = self._ledger.create_memento()
        try:
            result = action()
            events = self._ledger.pull_pending_events()
            self._store.append(events, expected_version=memento.version)
            return result
        except Exception:
            partially_applied = self._ledger.version != memento.version
            self._ledger.restore(memento)
            if command is not None:
                command.status = CommandStatus.ROLLED_BACK if partially_applied else CommandStatus.REJECTED
            raise
