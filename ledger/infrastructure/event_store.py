"""Olay deposu (Event Store) — sistemin tek doğruluk kaynağı, yalnızca ekleme yapılır (append-only).

Observer deseni:
    - Subject  : EventStore (subscribe / _publish)
    - Observer : EventSubscriber (okuma tarafı projeksiyonları)

DIP: Üst katmanlar soyut EventStore'a bağımlıdır; InMemoryEventStore ve JsonFileEventStore
birbirinin yerine kullanılabilir (LSP).
"""
from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Iterable, Iterator, Protocol

from ..domain import DomainEvent, StoredEvent
from ..domain.exceptions import ConcurrencyError
from .serialization import event_from_dict, event_to_dict


class EventSubscriber(Protocol):
    def handle(self, stored: StoredEvent) -> None: ...


class EventStore(ABC):
    def __init__(self) -> None:
        self._subscribers: list[EventSubscriber] = []
        self._lock = threading.RLock()

    # ---- Observer (Subject)
    def subscribe(self, subscriber: EventSubscriber, replay: bool = True) -> None:
        """Abone ekler. replay=True ise mevcut tüm olaylar aboneye baştan oynatılır."""
        with self._lock:
            if replay:
                for stored in self.read_all():
                    subscriber.handle(stored)
            self._subscribers.append(subscriber)

    def _publish(self, stored_events: Iterable[StoredEvent]) -> None:
        for stored in stored_events:
            for subscriber in self._subscribers:
                subscriber.handle(stored)

    # ---- append-only API
    def append(self, events: list[DomainEvent], expected_version: int) -> list[StoredEvent]:
        """Olayları ekler. Optimistic concurrency: depo sürümü expected_version değilse hata."""
        with self._lock:
            if self.version != expected_version:
                raise ConcurrencyError(
                    f"Beklenen sürüm {expected_version}, depo sürümü {self.version}"
                )
            stored = [StoredEvent(self.version + i + 1, e) for i, e in enumerate(events)]
            self._persist(stored)
            self._publish(stored)
            return stored

    def events(self) -> Iterator[DomainEvent]:
        return (s.event for s in self.read_all())

    @property
    @abstractmethod
    def version(self) -> int: ...

    @abstractmethod
    def read_all(self, from_sequence: int = 1) -> list[StoredEvent]: ...

    @abstractmethod
    def _persist(self, stored: list[StoredEvent]) -> None: ...


class InMemoryEventStore(EventStore):
    def __init__(self) -> None:
        super().__init__()
        self._events: list[StoredEvent] = []

    @property
    def version(self) -> int:
        return len(self._events)

    def read_all(self, from_sequence: int = 1) -> list[StoredEvent]:
        with self._lock:
            return list(self._events[from_sequence - 1:])

    def _persist(self, stored: list[StoredEvent]) -> None:
        self._events.extend(stored)


class JsonFileEventStore(InMemoryEventStore):
    """Olayları JSON Lines dosyasına da yazan depo. Uygulama yeniden başlayınca durum
    dosyadan yeniden kurulur — denetim kaydı (audit log) olarak da okunabilir."""

    def __init__(self, path: str | Path) -> None:
        super().__init__()
        self._path = Path(path)
        if self._path.exists():
            import json
            with self._path.open(encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        d = json.loads(line)
                        self._events.append(StoredEvent(d["sequence"], event_from_dict(d["event"])))

    def _persist(self, stored: list[StoredEvent]) -> None:
        import json
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as fh:
            for s in stored:
                fh.write(json.dumps({"sequence": s.sequence, "event": event_to_dict(s.event)},
                                    ensure_ascii=False) + "\n")
        super()._persist(stored)
