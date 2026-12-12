"""FastAPI uç noktaları (ince adaptör) için duman testleri."""
from fastapi.testclient import TestClient

from ledger import LedgerEngine
from ledger.api.app import create_app


def test_api_flow():
    client = TestClient(create_app(LedgerEngine()))
    assert client.post("/accounts", json={"account_id": "ali"}).status_code == 201
    client.post("/accounts", json={"account_id": "veli"})
    client.post("/deposits", json={"account_id": "ali", "amount": "100"})

    r = client.post("/transfers", json={"source_id": "ali", "target_id": "veli", "amount": "40"},
                    headers={"Idempotency-Key": "abc"})
    assert r.status_code == 200
    r2 = client.post("/transfers", json={"source_id": "ali", "target_id": "veli", "amount": "40"},
                     headers={"Idempotency-Key": "abc"})
    assert r2.json()["duplicate"] is True

    bal = client.get("/accounts/ali/balance").json()
    assert bal["balance"] == "60.00" == bal["balance_replayed_from_events"]

    r = client.post("/transfers", json={"source_id": "ali", "target_id": "veli", "amount": "1000"})
    assert r.status_code == 402 and r.json()["error"] == "InsufficientFundsError"

    tb = client.get("/ledger/trial-balance").json()
    assert tb["balanced"] is True
    assert client.get("/ledger/reconcile").json()["ok"] is True
    assert client.get("/accounts/nobody/balance").status_code == 404
    assert len(client.get("/accounts/ali/statement").json()) == 2


def test_web_ui_served_at_root():
    """Kök adres (/) web arayüzünü döndürür; arayüz yalnızca REST uç noktalarını çağırır."""
    client = TestClient(create_app(LedgerEngine()))
    r = client.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    html = r.text
    assert "Hesap aç" in html and "Transfer" in html and "Mizan" in html
    for endpoint in ("/accounts", "/deposits", "/withdrawals", "/transfers", "/undo",
                     "/ledger/trial-balance", "/events"):
        assert endpoint in html
