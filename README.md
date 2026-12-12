# Double-Entry Ledger Engine (Çift Taraflı Defter Motoru)

Fintech para transferleri için, **asla `balance = balance - 50` yapmayan**; her işlemi borç (debit) ve
alacak (credit) kayıt çiftleriyle tutan, bakiyeleri sıralı olaylardan hesaplayan bir finans motoru.

*Yazılım Tasarım ve Mimarisi dersi projesi.*

## Mimari (C4 – Container / Component görünümü)

```mermaid
flowchart TB
    user(["👤 İstemci<br/>(Mobil uygulama / Web / CLI)"])

    subgraph system["Double-Entry Ledger Engine"]
        direction TB
        subgraph adapters["Sunum Katmanı (Adapters)"]
            web["Web Arayüzü (HTML/JS)<br/><i>ledger/api/static/index.html</i>"]
            api["FastAPI REST API<br/><i>ledger/api/app.py</i>"]
            cli["CLI Demo<br/><i>demo.py</i>"]
        end

        facade["LedgerEngine<br/><b>Facade</b> + Composition Root<br/><i>ledger/engine.py</i>"]

        subgraph write["YAZMA TARAFI – Commands (CQRS)"]
            factory["CommandFactory<br/><b>Factory</b>"]
            bus["CommandBus<br/><b>Invoker</b> + Memento <b>Caretaker</b>"]
            cmds["Transfer / Deposit / Withdraw /<br/>BatchTransfer / Reverse<br/><b>Command</b> (execute + undo)"]
            fees["FeePolicy<br/><b>Strategy</b>"]
            ledger["Ledger Aggregate<br/>iş kuralları, <b>Memento Originator</b>"]
        end

        store[("EventStore<br/>append-only olay listesi<br/><b>Observer Subject</b><br/>InMemory / JSON Lines")]

        subgraph read["OKUMA TARAFI – Queries (CQRS)"]
            proj["Projections – <b>Observer</b><br/>Balance · Statement · TrialBalance"]
            qs["LedgerQueryService<br/>Reconciler (mutabakat)"]
        end
    end

    user -->|"tarayıcı / HTTP / komut satırı"| adapters
    web -->|"fetch (JSON)"| api
    api --> facade
    cli --> facade
    facade -->|"komut"| factory --> bus
    bus -->|"1. memento al, 2. execute"| cmds
    cmds --> fees
    cmds -->|"post(Transaction)"| ledger
    ledger -->|"yeni olaylar"| bus
    bus -->|"3. append(events, expected_version)"| store
    bus -.->|"hata: restore(memento)"| ledger
    store -->|"publish"| proj
    facade -->|"sorgu"| qs --> proj
    store -.->|"replay / rebuild"| ledger
```

**Temel akış:** İstek → `LedgerEngine` → `CommandBus` önce defterin anlık görüntüsünü (memento) alır →
komut `Ledger.post()` ile dengeli bir `Transaction` işler → üretilen olaylar `EventStore`'a eklenir →
abone projeksiyonlar okuma modellerini günceller. Herhangi bir adım hata verirse defter memento ile önceki
tutarlı duruma döner ve **hiçbir olay yazılmaz**.

## UML diyagramları

PlantUML kaynakları `docs/diagrams/kaynak/` altındadır.

| Diyagram | Dosya |
|---|---|
| Use case | [use_case.png](docs/diagrams/use_case.png) |
| Sınıf diyagramı (tam) | [class_full.png](docs/diagrams/class_full.png) |
| Sınıf diyagramı – yazma tarafı | [class_write.png](docs/diagrams/class_write.png) |
| Sınıf diyagramı – okuma tarafı | [class_read.png](docs/diagrams/class_read.png) |
| Sequence – transfer (çift taraflı doğrulama) | [sequence_transfer.png](docs/diagrams/sequence_transfer.png) |
| Activity – işlem mutabakatı | [activity_reconciliation.png](docs/diagrams/activity_reconciliation.png) |
| State – komut yaşam döngüsü | [state_command.png](docs/diagrams/state_command.png) |
| C4 mimari | [architecture_c4.png](docs/diagrams/architecture_c4.png) |

![Sınıf diyagramı](docs/diagrams/class_full.png)

## Kullanılan desenler ve SOLID

| Desen | Nerede | Rolü |
|---|---|---|
| **Command** | `write/commands.py` (`Command`, `UndoableCommand`, `TransferCommand`, …) | Her transfer bir komut; `undo()` telafi işlemi (compensating transaction) üretir |
| **Memento** | `Ledger.create_memento()/restore()`, `LedgerMemento`, `CommandBus` | Başarısız işlemde önceki tutarlı duruma dönüş |
| **Event Sourcing** | `infrastructure/event_store.py`, `domain/events.py` | Bakiye saklanmaz; olaylardan hesaplanır (`balance_from_events`) |
| **CQRS** | `write/` ↔ `read/` | Yazma (Ledger + komutlar) ve okuma (projeksiyonlar) ayrık modeller |
| **Observer** | `EventStore.subscribe` → `Projection.handle` | Yeni olaylar okuma modellerine yayılır |
| **Strategy** | `write/fees.py` (`NoFee`, `FlatFee`, `PercentageFee`) | Transfer ücreti politikası değiştirilebilir |
| **Factory** | `write/factory.py` (`CommandFactory`) | API/CLI verisinden doğru komutu üretir |
| **Builder** | `domain/transaction.py` (`TransactionBuilder`) | Çok bacaklı işlemleri kurar, `build()` anında dengeyi doğrular |
| **Template Method** | `read/projections.py` (`Projection.handle → _when`) | Sıra/kilit mantığı ortak, olay işleme alt sınıfta |
| **Facade** | `engine.py` (`LedgerEngine`) | Alt sistemleri tek basit arayüzde toplar |

- **S**RP: Ledger kuralları uygular, EventStore saklar, projeksiyonlar okur, CommandBus orkestre eder.
- **O**CP: Yeni ücret politikası / komut / projeksiyon eklemek mevcut kodu değiştirmez (`CommandFactory.register`).
- **L**SP: `InMemoryEventStore` ve `JsonFileEventStore` birbirinin yerine kullanılabilir.
- **I**SP: `Command` (execute) ile `UndoableCommand` (+undo) ayrı; hesap açma undo zorunluluğu taşımaz.
- **D**IP: `LedgerEngine` soyut `EventStore` ve `FeePolicy` alır (dependency injection).

## Komut yaşam döngüsü ve mutabakat

`CommandStatus`: `PENDING → EXECUTED → UNDONE`; doğrulama hatasında `PENDING → REJECTED`
(defterde değişiklik yok); kısmen uygulanıp hata veren komutta (örn. toplu transfer) `PENDING → ROLLED_BACK`
(memento ile geri yüklendi).

`LedgerEngine.reconcile() → ReconciliationReport(balanced, total_debits, total_credits, mismatched_accounts,
projections_rebuilt)`: olayları baştan oynatır, mizanı kontrol eder, projeksiyon bakiyelerini replay ile
karşılaştırır, fark varsa okuma modellerini yeniden kurar.

## Muhasebe modeli

Müşteri cüzdanları platform açısından **yükümlülük (LIABILITY)** hesabıdır. Sistem hesapları:
`SYS-CASH` (ASSET – bankadaki gerçek para) ve `SYS-FEES` (REVENUE – ücret geliri).

| İşlem | Borç (Debit) | Alacak (Credit) |
|---|---|---|
| Para yatırma 100 | SYS-CASH 100 | ali 100 |
| Transfer ali→veli 200, %1 ücret | ali 202 | veli 200, SYS-FEES 2 |
| Geri alma (undo) | orijinalin alacakları | orijinalin borçları |

Her `Transaction` oluşturulurken `Σ borç == Σ alacak` kontrol edilir; dengesiz işlem **nesne olarak bile oluşturulamaz**.
Tutarlar kuruş cinsinden tam sayıdır (float yok).

## Kurulum ve çalıştırma

Python 3.11+ gerekir.

```bash
git clone https://github.com/tasarhalil/ledger-engine.git
cd ledger-engine

python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python demo.py                     # adım adım senaryo demosu
pytest                             # tüm testler (veya: python -m pytest)
uvicorn ledger.api.app:app --reload   # web arayüzü + REST API
```

Sunucu çalışırken tarayıcıda:

- **http://127.0.0.1:8000** → **web arayüzü** (formlarla hesap açma, para yatırma/çekme, transfer, geri alma)
- http://127.0.0.1:8000/docs → REST API dokümantasyonu (Swagger)

Proje raporu (PDF ve Word) `docs/rapor/` klasöründe, UML diyagramları `docs/diagrams/` klasöründedir.

## Web arayüzü

Ek kurulum veya derleme adımı yoktur; aynı `uvicorn` komutu arayüzü de sunar. Arayüz
(`ledger/api/static/index.html`) yalnızca bir **sunum adaptörüdür**: iş kuralı içermez, tarayıcıdan aynı
sunucudaki REST uç noktalarını (`fetch`) çağırır. Böylece CLI, REST API ve web arayüzü aynı `LedgerEngine`
facade'ını kullanır; çekirdek (domain / write / read) hiç değişmeden yeni bir istemci eklenmiş olur
(Ports & Adapters, OCP).

- **Hesap aç**, **Para yatır / çek**, **Transfer** formları (isteğe bağlı *idempotency anahtarı* ile; aynı anahtarla
  ikinci gönderim tekrar işlenmez)
- **Son işlemi geri al** (undo → telafi işlemi) ve olay listesinde işlem bazında **geri al** (ters kayıt)
- **Hesaplar ve bakiyeler** tablosu, hesap **ekstresi**
- **Mizan** durumu (toplam borç = toplam alacak → *Dengede*) ve **Mutabakat yap** düğmesi
- **Olay listesi** (event store; en yeni olay üstte, her işlemin borç/alacak bacaklarıyla)
- API hataları okunur Türkçe mesaj olarak gösterilir (ör. *Yetersiz bakiye*, *Hesap bulunamadı*,
  *Tutar sıfırdan büyük olmalıdır*). Tutar alanı `1.000,50` gibi Türkçe yazımı da kabul eder.

![Web arayüzü](docs/screenshots/web_arayuz.png)

Olayların diske yazılmasını (uygulama yeniden başlayınca durumun geri gelmesini) isterseniz:

```bash
LEDGER_EVENTS_FILE=events.jsonl uvicorn ledger.api.app:app      # Windows PowerShell: $env:LEDGER_EVENTS_FILE="events.jsonl"
```

### Örnek API kullanımı

```bash
curl -X POST localhost:8000/accounts -H 'Content-Type: application/json' -d '{"account_id":"ali"}'
curl -X POST localhost:8000/accounts -H 'Content-Type: application/json' -d '{"account_id":"veli"}'
curl -X POST localhost:8000/deposits -H 'Content-Type: application/json' -d '{"account_id":"ali","amount":"100"}'
curl -X POST localhost:8000/transfers -H 'Content-Type: application/json' -H 'Idempotency-Key: req-1' \
     -d '{"source_id":"ali","target_id":"veli","amount":"40"}'
curl localhost:8000/accounts/ali/balance
curl localhost:8000/ledger/trial-balance
curl localhost:8000/events
```

| Uç nokta | Taraf | Açıklama |
|---|---|---|
| `POST /accounts` | Command | Hesap aç |
| `POST /deposits`, `POST /withdrawals` | Command | Para yatır / çek |
| `POST /transfers` | Command | Transfer (`Idempotency-Key` başlığı desteklenir) |
| `POST /transfers/batch` | Command | Atomik toplu transfer |
| `POST /transactions/{id}/reverse` | Command | Belirli işlemi telafi et |
| `POST /undo` | Command | Son komutu geri al |
| `GET /accounts`, `/accounts/{id}/balance`, `/accounts/{id}/statement` | Query | Bakiye, ekstre |
| `GET /ledger/trial-balance` | Query | Mizan (borç = alacak?) |
| `GET /ledger/reconcile` | Query | İşlem mutabakatı (replay + mizan + projeksiyon kontrolü) |
| `GET /events` | Query | Ham olay listesi (audit log) |
| `GET /` | – | Web arayüzü (yukarıdaki uç noktaları çağıran HTML/JS sayfası) |

## Testler

```python
def test_zero_sum_invariant():
    ledger = _setup_ledger()
    # Sistemde 1000 tane rastgele eşzamanlı transfer çalıştır
    run_concurrent_transfers(ledger, count=1000)
    # Sistemin temel kuralı: Tüm borçlar toplamı tüm alacaklar toplamına eşit olmalı
    assert ledger.total_debits() == ledger.total_credits()
```

| Dosya | Kapsam |
|---|---|
| `tests/test_invariants.py` | zero-sum, para korunumu, negatif bakiye yok (1000 eşzamanlı transfer), projeksiyon = olay replay, yeniden kurulum, mutabakat |
| `tests/test_commands.py` | çift kayıt, yetersiz bakiye, undo/telafi işlemi, idempotency, geçersiz tutar, factory |
| `tests/test_memento.py` | toplu transfer hatasında memento ile rollback, atomik batch, CommandStatus yaşam döngüsü |
| `tests/test_domain.py` | dengesiz işlem reddi, Money, ücret stratejileri |
| `tests/test_event_store.py` | optimistic concurrency, Observer, JSON kalıcılık |
| `tests/test_api.py` | REST uç noktaları, web arayüzünün `/` adresinde sunulması |

## Proje yapısı

```
ledger/
├── domain/            # Saf iş modeli (framework bağımsız)
│   ├── money.py           Money (value object, kuruş)
│   ├── entry.py           EntrySide, LedgerEntry
│   ├── account.py         AccountType, Account
│   ├── transaction.py     Transaction (denge invariant'ı), TransactionBuilder
│   ├── events.py          DomainEvent, AccountOpened, TransactionPosted, TransactionReversed, StoredEvent
│   └── exceptions.py
├── write/             # CQRS yazma tarafı
│   ├── ledger.py          Ledger aggregate, LedgerMemento
│   ├── commands.py        Command, UndoableCommand, CommandStatus ve somut komutlar
│   ├── command_bus.py     CommandBus (Invoker + Caretaker)
│   ├── factory.py         CommandFactory
│   └── fees.py            FeePolicy stratejileri
├── read/              # CQRS okuma tarafı
│   ├── projections.py     Projection, BalanceProjection, StatementProjection, TrialBalanceProjection
│   ├── queries.py         LedgerQueryService
│   └── reconciliation.py  Reconciler, ReconciliationReport
├── infrastructure/
│   ├── event_store.py     EventStore, InMemoryEventStore, JsonFileEventStore
│   └── serialization.py
├── api/
│   ├── app.py             FastAPI REST API (+ "/" adresinde web arayüzü)
│   └── static/index.html  Web arayüzü (HTML/CSS/JS, yalnızca REST API'yi çağırır)
└── engine.py          # LedgerEngine (Facade)
demo.py                # CLI demo
tests/
docs/diagrams/         # UML diyagramları (PNG/SVG + PlantUML kaynakları)
docs/screenshots/      # Web arayüzü ekran görüntüsü
```

## Eşzamanlılık notu

Yazma tarafı **tek yazıcı (single-writer)** ilkesiyle çalışır: `CommandBus` her komutu bir kilit altında
sırayla işler, `EventStore.append` ayrıca *optimistic concurrency* (beklenen sürüm) kontrolü yapar. Böylece
1000 eşzamanlı transferde bile çift harcama veya dengesiz kayıt oluşmaz.
