# Aether-Strike Render

Standalone Flask service for **storm address intersection** (Oracle `openaddresses` + Shapely).  
**Not** Scrappy — deploy this from its **own** Git repository on Render.

## Endpoints

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/health` | Load balancer / uptime |
| POST | `/storm-intersection` | Polygon → addresses inside polygon |

## Render setup

1. Create a **new** GitHub repo from this folder, push.
2. Render → **New Web Service** → connect that repo.
3. **Runtime:** Python 3.11+ (Render auto-detects from `requirements.txt`).
4. **Start command** (if not using Procfile):  
   `gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --timeout 120`

### Environment variables

| Variable | Required | Notes |
|----------|----------|--------|
| `ORACLE_USER` | Yes | e.g. `ADMIN` |
| `ORACLE_PASSWORD` | Yes | |
| `ORACLE_DSN` | Yes | e.g. `yourdb_high` (match `tnsnames.ora`) |
| `ORACLE_WALLET_DIR` | Autonomous DB | e.g. `/etc/oracle/wallet` |
| `ORACLE_WALLET_PASSWORD` | If wallet encrypted | Often same as DB password |
| `INTERNAL_SECRET` | Recommended | Shared with Base44 (`storm_internal_secret` / `internal_secret`) |

Upload Oracle wallet files under **Environment → Secret Files** to `/etc/oracle/wallet/` (or your chosen path matching `ORACLE_WALLET_DIR`).

### Base44

Set org setting **`render_storm_url`** to this service’s origin (no trailing slash), e.g. `https://aether-strike-render.onrender.com`.

## Local run

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export ORACLE_USER=... ORACLE_PASSWORD=... ORACLE_DSN=...
# optional: export ORACLE_WALLET_DIR=... ORACLE_WALLET_PASSWORD=...
export INTERNAL_SECRET=dev-secret
python app.py
```

## One-time data load (local)

With the same env as above:

```bash
python -c "from storm_intersection import load_openaddresses_ca; load_openaddresses_ca('/path/to/ca-statewide.csv')"
```

Source: [OpenAddresses California](https://batch.openaddresses.io).

## Test intersection

```bash
curl -s -X POST "https://YOUR-SERVICE.onrender.com/storm-intersection" \
  -H "Content-Type: application/json" \
  -H "x-internal-secret: YOUR_INTERNAL_SECRET" \
  -d '{"polygon":[[-117.5,33.9],[-117.2,33.9],[-117.2,34.1],[-117.5,34.1],[-117.5,33.9]],"limit":100}'
```

Polygon coordinates are **`[longitude, latitude]`** in order.
