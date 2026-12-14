# FraudShield Prototype Handoff — সহজ নির্দেশনা

**Engineering update (2026-12-03):** পাঁচটি model-এর জন্য typed inference,
health/readiness, replay/live boundary এবং frontend contract যোগ করা হয়েছে। কোনো
model retrain করা হয়নি এবং `artifacts/`-এর ফাইল পরিবর্তন করা হয়নি। Runtime
validation status (`PASS`/`PARTIAL`/`BLOCKED`) এবং static `TRAINED_BASELINE` এক
জিনিস নয়। Full replay parity এখনো blocked, কারণ original account deposit ও
complete historical context package-এ নেই। সব score relative risk; কোনো score
calibrated fraud probability নয়। Guardian decision শুধুই `SIMULATION_ONLY`।


এই folder শুধু **frontend prototype design**-এর জন্য। তোমার বর্তমান research folder `FraudShield_Transaction`-এ কিছু পরিবর্তন করবে না। এই package আলাদা Drive folder-এ রাখবে।

## 1. Google Drive-এ আলাদা folder বানাও

My Drive-এ নতুন folder বানাও:

`FraudShield_Prototype_Handoff`

এটা `FraudShield_Transaction` folder-এর ভেতরে রাখবে না। দুইটা folder পাশাপাশি থাকবে।

## 2. ZIP upload ও extract করো

1. এই ZIP file Drive-এ upload করো।
2. ZIP extract করো (Computer-এ extract করে extracted folder Drive-এ upload করলেও হবে)।
3. extracted folder-এর নাম `FraudShield_Prototype_Handoff` রাখো।
4. Folder-এর মধ্যে `README_BN.md`, `docs`, `backend`, `artifacts`, `demo_data` আছে কি না দেখো।

## 3. Frontend developer-কে কী দেবে?

এই তিনটি জিনিস দেখাবে:
- `docs/FRONTEND_HANDOFF.md` — কোন page, card, table, chart ও API লাগবে।
- `docs/MODEL_CATALOG.md` — কোন model কী কাজ করে।
- `demo_data/` — frontend-এ দেখানোর sample transactions এবং account risk।

## 4. Local API চালাতে চাইলে

Computer-এ Python 3.10+ install করে extracted folder open করো। Terminal-এ:

```bash
pip install -r requirements.txt
uvicorn backend.app.main:app --reload
```

তারপর browser-এ খোলো:
- API: `http://localhost:8000`
- Swagger documentation: `http://localhost:8000/docs`
- Health: `http://localhost:8000/api/health`

Frontend developer চাইলে এই API contract দেখে UI বানাতে পারবে।

## 5. Folder-গুলো কী কাজে লাগে?

- `artifacts/` — ইতোমধ্যে train করা baseline model files।
- `backend/app/models/` — প্রতিটি model-এর আলাদা code/class।
- `backend/app/feature_engineering/` — model-এর জন্য transaction, account ও anomaly features তৈরি করার code।
- `backend/app/services/` — Risk Fusion, Guardian ও explanation logic।
- `demo_data/` — prototype-এ দেখানোর test predictions।
- `docs/` — frontend developer-এর design specification।
- `scripts/` — validation ও utility scripts।

## 6. কোনটা research folder আর কোনটা prototype folder?

| Folder | কাজ |
|---|---|
| `FraudShield_Transaction` | তোমার আসল research, notebooks, নতুন experiment — আগের মতোই থাকবে |
| `FraudShield_Prototype_Handoff` | Frontend developer-এর prototype design ও baseline models |

**সতর্কতা:** Prototype-এর ALLOW / VERIFY / HOLD demo decision। এটা real bank transaction আটকাবে না। AMLSim SAR labels synthetic proxy; verified real fraud labels নয়।

## 7. এখন তোমার করণীয়

1. ZIP download করো।
2. আলাদা Drive folder-এ রাখো।
3. Frontend developer-কে `FRONTEND_HANDOFF.md`, `MODEL_CATALOG.md` ও `demo_data` দেখাও।
4. Developer UI design করলে তোমার research folder-এ আগের মতো deep model improvement চালিয়ে যাবে।
