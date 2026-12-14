# Source data provenance

These are the processed, multi-seed AMLSim 1K source datasets actually used in the V5 benchmark and V7 main XGBoost experiment, not raw production-bank data.

Upstream simulator: IBM AMLSim repository `https://github.com/IBM/AMLSim`
Commit recorded by the dataset manifest: `7338a4bcb1af9bcfea2201ad7daccfe2a4d569ca`
Parameter set: 1K; horizon: 720 steps.

Seeds: train = 11, 23, 37, 42; validation = 51; held-out test = 73, 97.
Historical context cutoff: `2017-06-07T00:00:00Z`. IDs are namespaced as `seed{n}::{original_id}`.

Labels are AMLSim synthetic SAR/typology proxy labels, not verified real-world fraud or money-mule ground truth.
