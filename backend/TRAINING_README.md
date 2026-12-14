# FraudShield Reproducible Training

Training is fail-closed. The package's held-out demo score CSVs are evaluation
data and must not be used to fit models or normalization.

The training preflight records a `BLOCKED` report if independent raw datasets
are not supplied:

```powershell
cd "D:\CloudCamp\fraudshield\backend"
.\.venv\Scripts\python.exe scripts\train_models.py --model all
```

When independent, authorized raw split files exist:

```powershell
.\.venv\Scripts\python.exe scripts\train_models.py --model all `
  --train-data C:\path\train.csv `
  --validation-data C:\path\validation.csv `
  --test-data C:\path\test.csv `
  --seed 73 `
  --output training_outputs\candidates
```

Candidate artifacts must not replace active artifacts until:

- independent train/validation/test fingerprints are recorded;
- no test rows overlap training or preprocessing fitting;
- artifact hashes and companion schemas pass integrity checks;
- supervised metrics and proxy-label limitations are documented;
- GraphSAGE message passing and Edge MLP embedding consumption are verified;
- candidate replay inference passes the API contract tests.
