# FinSphere — FraudShield

**Trace the Money. Detect the Network.**

FraudShield is a synthetic-data fraud and anomaly detection prototype combining XGBoost, Extra Trees, GraphSAGE, Isolation Forest, weighted relative-risk fusion, and a simulation-only Guardian policy.

## Local Development

### Backend

```powershell
cd "D:\CloudCamp\fraudshield\backend"
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install pytest httpx
$env:FRAUDSHIELD_TRUSTED_REPLAY_CONTEXT_FILE = "D:\CloudCamp\fraudshield\backend\training_outputs\replay_contexts\replay_seed11_36419.json"
$env:FRAUDSHIELD_WRITE_TOKEN = "fraudshield-demo-local"
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

### Frontend

```powershell
cd "D:\CloudCamp\fraudshield"
$env:NEXT_PUBLIC_API_URL = "http://127.0.0.1:8000"
$env:NEXT_PUBLIC_API_MODE = "backend"
$env:NEXT_PUBLIC_FRAUDSHIELD_WRITE_TOKEN = "fraudshield-demo-local"
npm run dev -- --hostname 127.0.0.1 --port 3000
```

Open `http://127.0.0.1:3000/dashboard`.

## Docker

```powershell
cd "D:\CloudCamp\fraudshield"
docker compose config
docker compose build
docker compose up
```

Frontend: `http://localhost:3000`

Backend: `http://localhost:8000`

Health: `http://localhost:8000/api/health`

## Tests

```powershell
cd "D:\CloudCamp\fraudshield\backend"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\verify_package.py
.\.venv\Scripts\python.exe scripts\validate_models.py
```

```powershell
cd "D:\CloudCamp\fraudshield"
npm run lint
npm run build
npm run test:e2e
```

## Limitations

- Synthetic AMLSim SAR/typology proxy labels are not real-world fraud ground truth.
- Risk scores are relative ranks, not calibrated fraud probabilities.
- Guardian decisions are `SIMULATION_ONLY`.
- The local write token is not production authentication.
- Do not expose the default token publicly.
