# Trading Simulator

Minimalistischer intraday Trading-Simulator als Webanwendung.

> **Nur ein Simulator – keine echte Brokeranbindung, keine echten Orders, kein Echtgeld.**

---

## Status

| Phase | Inhalt | Status |
|---|---|---|
| 1–3 | Projektstruktur, Modelle, Provider, Selector, Scraper | ✅ |
| 4 | SimulationEngine, Gebühren, EOD-Cash-Out, Strategie | ✅ |
| 5 | Scheduler, Start/Stop/Reset, AppState | ✅ |
| 6 | BacklogService, ExportService, API-Endpunkte | ✅ |
| 7 | Minimale Web-UI (Single-Page, kein Build-Tooling) | ✅ |
| 8 | README, Railway-Deploy-Vorbereitung | ✅ |

---

## Schnellstart lokal

```bash
# 1. Ins Backend-Verzeichnis
cd trading-simulator/backend

# 2. Virtuelle Umgebung
python -m venv venv
source venv/bin/activate          # macOS / Linux
# venv\Scripts\activate           # Windows

# 3. Abhängigkeiten
pip install -r requirements.txt

# 4. Umgebungsvariablen
cp .env.example .env
# .env öffnen, Alpaca-Keys eintragen (optional – ohne Keys läuft Scraping-Fallback)

# 5. Starten
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

- **Web-UI:**   http://localhost:8000
- **API-Docs:** http://localhost:8000/docs

---

## Funktionsweise

### Handelslogik
- **Startkapital:** 10.000 € (konfigurierbar)
- **Handelsfenster:** Mo–Fr, 07:30–23:00 Europe/Berlin
- **Rebalance-Intervall:** alle 30 Minuten (konfigurierbar)
- **EOD-Cash-Out:** täglich 22:55, alle Positionen werden liquidiert
- **Overnight:** nur Cash, keine offenen Positionen
- **Gebühren:** 1 € pro Kauf, 1 € pro Verkauf
- **Steuer:** ~30 % auf realisierte Gewinne (KESt + Soli + KiSt)

### Strategie (V1 – regelbasiert, kein ML)
- Pro Asset: Intraday-Momentum + relativer Rang im Asset-Set
- Score = 0.6 × normiertes_Momentum + 0.4 × relativer_Rang
- Nur Top-3 der 10 Assets werden gehalten
- Alle Scores negativ → kein Kauf, Cash halten
- Gleichgewichtung der gehaltenen Assets (je ~31,7 % des investierbaren Kapitals)

### Kursquellen
| Provider | Assets | Hinweis |
|---|---|---|
| Alpaca (Free/IEX) | US-Assets (AAPL, GLD, TQQQ, UCO, …) | API-Key erforderlich |
| Scraping-Fallback | EU-UCITS-ETFs via LS-TC | kein Key nötig |

---

## Asset-Universum (V1, fest)

| Symbol | Name | Kategorie | Alpaca-Proxy |
|---|---|---|---|
| IWDA | iShares Core MSCI World UCITS ETF | ETF Broad | – (Scraping) |
| SPXS | Invesco S&P 500 UCITS ETF | ETF Broad | IVV |
| DBXD | Xtrackers DAX UCITS ETF | ETF Broad | – (Scraping) |
| QQQ3 | WisdomTree NASDAQ 100 3x Daily Long | ETF Leveraged | TQQQ |
| 3USS | WisdomTree S&P 500 3x Daily Short | ETF Leveraged | SH |
| IGLN | iShares Physical Gold ETC | Commodity | GLD |
| LOIL | WisdomTree WTI Crude Oil 2x Long | Commodity | UCO |
| XESX | Xtrackers EUR Overnight Rate Swap | Money Market | – (Scraping) |
| IEAC | iShares EUR Corp Bond UCITS ETF | Bond ETF | LQD |
| APC | Apple Inc. | Stock | AAPL |

> Symbole und Proxies sind in `backend/config/symbol_mapping.json` manuell anpassbar.

---

## API-Endpunkte

### System
| Methode | Pfad | Beschreibung |
|---|---|---|
| GET | `/health` | Healthcheck |
| GET | `/config` | Aktuelle Konfiguration |

### Assets & Kurse
| Methode | Pfad | Beschreibung |
|---|---|---|
| GET | `/assets/fixed` | 10 feste Assets |
| GET | `/quotes/fixed` | Aktuelle Kurse |
| GET | `/universe/sample` | LS-Universum (Fallback) |
| GET | `/providers/status` | Provider-Status |

### Simulator-Steuerung
| Methode | Pfad | Body | Beschreibung |
|---|---|---|---|
| GET | `/simulator/status` | – | Portfoliostatus + Positionen |
| POST | `/simulator/start` | `{initial_capital?, rebalance_interval_minutes?}` | Simulator starten |
| POST | `/simulator/stop` | – | Simulator stoppen |
| POST | `/simulator/reset` | – | Zurücksetzen + Backlog leeren |

### Backlog & Export
| Methode | Pfad | Beschreibung |
|---|---|---|
| GET | `/backlog/trades?limit=200` | Letzte Trades |
| GET | `/backlog/night-cash` | Tagesabschlüsse |
| GET | `/backlog/export/csv` | CSV-Download |
| GET | `/backlog/export/json` | JSON-Download |

---

## Tests ausführen

```bash
cd backend
pytest tests/ -v
```

---

## Deployment über GitHub + Railway

### Vorbereitung

```bash
# Im Wurzelverzeichnis des Repos
git init
git add .
git commit -m "feat: Trading Simulator MVP"
git remote add origin https://github.com/<dein-user>/trading-simulator.git
git push -u origin main
```

### Railway Setup

1. [railway.app](https://railway.app) → New Project → Deploy from GitHub Repo
2. Repo auswählen
3. Unter **Variables** folgende Umgebungsvariablen setzen:

```
ALPACA_API_KEY=...
ALPACA_SECRET_KEY=...
INITIAL_CAPITAL=10000.0
REBALANCE_INTERVAL_MINUTES=30
```

4. Railway erkennt `railway.toml` automatisch und startet den Build.
5. Healthcheck läuft gegen `/health`.

**Hinweis SQLite auf Railway:**
Railway hat kein persistentes Dateisystem (ephemeral). Die SQLite-Datenbank wird bei jedem Deploy neu erstellt. Für persistentes Backlog-Speichern in der Cloud:
- Option A: Railway Postgres-Plugin hinzufügen + SQLAlchemy-Connection-String anpassen
- Option B: Backlog regelmäßig über `/backlog/export/csv` sichern (V1-Empfehlung)

---

## .env Referenz

```env
ALPACA_API_KEY=          # Alpaca Free Tier Key
ALPACA_SECRET_KEY=       # Alpaca Secret
ALPACA_BASE_URL=https://data.alpaca.markets
ALPACA_FEED=iex

INITIAL_CAPITAL=10000.0
REBALANCE_INTERVAL_MINUTES=30
TRADING_START=07:30
TRADING_END=23:00
EOD_CASHOUT_TIME=22:55
FEE_PER_TRADE_EUR=1.0
CAPITAL_GAINS_TAX_RATE=0.30
SCRAPER_TIMEOUT_SECONDS=10
```

---

## Projektstruktur

```
trading-simulator/
├── Procfile                  # Heroku/Railway-Start
├── railway.toml              # Railway-Konfiguration
├── .gitignore
├── README.md
├── backend/
│   ├── app/
│   │   ├── api/routes.py        # Alle REST-Endpunkte
│   │   ├── core/config.py       # Umgebungsvariablen
│   │   ├── models/              # Pydantic + SQLAlchemy
│   │   ├── providers/           # AlpacaProvider, ScrapingFallback, Chain
│   │   ├── scraper/             # LS-Universe-Scraper
│   │   ├── selectors/           # FixedAssetSelector (Interface für V2)
│   │   ├── services/app_state.py # Zentraler Zustand
│   │   ├── simulation/engine.py  # Portfolio, Gebühren, EOD
│   │   ├── scheduler/scheduler.py # APScheduler-Jobs
│   │   ├── storage/backlog.py    # BacklogService + ExportService
│   │   ├── strategy/momentum.py  # Regelbasierte Momentum-Strategie
│   │   └── main.py
│   ├── config/
│   │   ├── assets_seed.json      # 10 feste Assets
│   │   ├── symbol_mapping.json   # Manuell anpassbare Provider-Symbole
│   │   └── ls_universe_fallback.json
│   ├── data/simulator.db         # SQLite (lokal, nicht im Git)
│   ├── tests/
│   ├── requirements.txt
│   └── .env.example
└── frontend/
    └── dist/index.html           # Single-Page UI (kein Build-Tooling)
```

---

## Was V2 bringen würde (bewusst nicht implementiert)

- `DailyRuleBasedAssetSelector`: tägliche regelbasierte Asset-Auswahl aus LS-Universum
- FX-Umrechnung USD→EUR für Alpaca-Proxies
- Historische Backtesting-Daten
- PostgreSQL statt SQLite (für Railway persistentes Deploy)
- PWA / Mobile-Frontend
- Portfolio-Verlaufs-Chart (Chart.js)

---

*Dieses Projekt ist ausschließlich ein Simulator für Lernzwecke. Keine Finanzberatung.*
