import pytest

from ledger import LedgerEngine


@pytest.fixture
def engine() -> LedgerEngine:
    e = LedgerEngine()
    for acc in ("ali", "veli", "ayse"):
        e.open_account(acc)
    return e
