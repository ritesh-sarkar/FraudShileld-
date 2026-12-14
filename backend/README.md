# FraudShield Backend

## Location

`D:\CloudCamp\fraudshield\backend`

## Start locally

```powershell
cd "D:\CloudCamp\fraudshield\backend"
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install pytest httpx
$env:FRAUDSHIELD_TRUSTED_REPLAY_CONTEXT_FILE = "D:\CloudCamp\fraudshield\backend\training_outputs\replay_contexts\replay_seed11_36419.json"
$env:FRAUDSHIELD_WRITE_TOKEN = "fraudshield-demo-local"
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Health: `http://127.0.0.1:8000/api/health`

## Test

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\verify_package.py
.\.venv\Scripts\python.exe scripts\validate_models.py
```

## Docker

The frontend project root contains `Dockerfile.backend`, `Dockerfile.frontend`, and `docker-compose.yml`.

```powershell
cd "D:\CloudCamp\fraudshield"
docker compose config
docker compose build
docker compose up
```

## Simulation boundaries

- IBM AMLSim labels are synthetic SAR/typology proxies.
- Risk scores are relative ranks, not calibrated probabilities.
- Guardian decisions are `SIMULATION_ONLY`.
- The local write token is not production authentication.
