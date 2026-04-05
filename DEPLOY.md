# Deployment-Anleitung

Trading Simulator – GitHub + Railway

---

## Warum nicht GitHub Pages?

GitHub Pages serviert nur statische HTML/CSS/JS-Dateien.
Der Trading Simulator braucht ein Python-Backend (FastAPI, SQLite, APScheduler).
**Die richtige Plattform ist Railway** – es hostet das komplette Backend inkl. UI
direkt aus dem GitHub-Repo, kostenlos im Starter-Plan.

---

## Schritt 1 – GitHub-Repo erstellen

```bash
# Im Wurzelverzeichnis trading-simulator/
git init
git add .
git commit -m "feat: Trading Simulator MVP"
```

Neues Repo auf github.com erstellen (ohne README, ohne .gitignore), dann:

```bash
git remote add origin https://github.com/DEIN_USERNAME/trading-simulator.git
git branch -M main
git push -u origin main
```

> `.env` wird durch `.gitignore` automatisch ausgeschlossen – API-Keys kommen nie ins Repo.

---

## Schritt 2 – Railway-Account

1. [railway.app](https://railway.app) öffnen
2. **"Start a New Project"** klicken
3. **"Deploy from GitHub repo"** wählen
4. GitHub-Account verbinden (einmalig)
5. Das Repo `trading-simulator` auswählen

Railway erkennt `railway.toml` und `nixpacks.toml` automatisch.

---

## Schritt 3 – Umgebungsvariablen setzen

Im Railway-Dashboard → Projekt → **Variables**:

| Variable | Wert | Pflicht |
|---|---|---|
| `INITIAL_CAPITAL` | `10000.0` | Nein (Default) |
| `REBALANCE_INTERVAL_MINUTES` | `30` | Nein (Default) |
| `TRADING_START` | `07:30` | Nein (Default) |
| `TRADING_END` | `23:00` | Nein (Default) |
| `EOD_CASHOUT_TIME` | `22:55` | Nein (Default) |
| `ALPACA_API_KEY` | `PK...` | Nein* |
| `ALPACA_SECRET_KEY` | `...` | Nein* |

> *Alpaca-Keys sind optional. Ohne Keys läuft der Simulator mit Scraping-Fallback.
> Keys können alternativ jederzeit über die Web-UI eingegeben werden.

---

## Schritt 4 – Deploy

Railway startet den Build automatisch nach dem Push.
Build-Log ist live im Dashboard sichtbar.

Der Build läuft so ab:
```
nixpacks: Python 3.12 installieren
pip install -r backend/requirements.txt
mkdir -p backend/data
cd backend && uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

Nach ca. 60–90 Sekunden ist die App unter einer Railway-URL erreichbar:
```
https://trading-simulator-XXXX.up.railway.app
```

Healthcheck: Railway prüft automatisch `GET /health` → `{"status":"ok"}`.

---

## Schritt 5 – Alpaca-Keys in der UI eingeben (optional)

Nach dem Deploy die Railway-URL öffnen.
Im **ALPACA API**-Panel:
1. API Key eingeben
2. Secret Key eingeben
3. **Verbinden** klicken

Der Server testet die Keys sofort gegen Alpaca.
Bei Erfolg: grüner Rahmen, Badge "VERBUNDEN".
Keys bleiben nur im RAM – bei Railway-Neustart neu eingeben
oder als Umgebungsvariablen in Railway hinterlegen (Schritt 3).

---

## Wichtig: SQLite auf Railway

Railway hat **kein persistentes Dateisystem** (ephemeral storage).
Die SQLite-Datenbank (`simulator.db`) wird bei jedem Neustart neu angelegt –
das Backlog geht verloren.

**Empfehlung für V1:**
Backlog vor einem Neustart über die UI herunterladen:
- **⬇ CSV** oder **⬇ JSON** Button in der Kontrollleiste

**Für dauerhaftes Speichern (V2):**
Railway bietet ein PostgreSQL-Plugin an.
SQLAlchemy-Connection-String in `.env` / Railway-Variables anpassen:
```
DATABASE_URL=postgresql://user:pass@host:5432/dbname
```
Dann `get_engine()` in `db_models.py` auf `DATABASE_URL` umstellen.

---

## Updates deployen

```bash
# Änderungen committen
git add .
git commit -m "fix: ..."
git push
```

Railway erkennt den Push und deployed automatisch.

---

## Lokaler Start (zur Kontrolle vor dem Push)

```bash
cd backend
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # optional: Keys eintragen
uvicorn app.main:app --reload --port 8000
```

UI:      http://localhost:8000
API-Docs: http://localhost:8000/docs

---

## Dateiübersicht Deploy-relevanter Dateien

```
trading-simulator/
├── railway.toml          ← Railway: Build + Start-Konfiguration
├── nixpacks.toml         ← Nixpacks: Python-Version + Install-Schritte
├── Procfile              ← Fallback für andere Plattformen (Render, Heroku)
├── .gitignore            ← .env und *.db werden NICHT committet
├── DEPLOY.md             ← Diese Anleitung
└── backend/
    ├── requirements.txt  ← Alle Python-Abhängigkeiten
    ├── .env.example      ← Vorlage für lokale .env
    └── data/.gitkeep     ← Stellt sicher dass data/ im Repo existiert
```
