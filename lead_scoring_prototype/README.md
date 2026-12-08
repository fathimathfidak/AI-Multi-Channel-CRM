# Isolated Synthetic Lead-Scoring Prototype

This directory is a standalone experiment. It does not import CRM modules, query
the CRM database, or read existing lead/customer records. Generated files stay
under this directory's `artifacts/` folder.

## Run

Use the already available Python environment containing NumPy, pandas,
scikit-learn, joblib, and pytest. No dependency manifest or CRM application
files need to be changed.

```powershell
python .\generate_data.py
python .\train_evaluate.py
python -m pytest .\test_prototype.py -q
```

By default the generator writes exactly 5,000 deterministic snapshots to
`artifacts\synthetic_leads.csv`. The trainer can also generate that default
dataset if it is missing. Both models use a 75/25 stratified train/holdout split
and five-fold stratified cross-validation within the training partition.
Preprocessing is fitted in each model pipeline, so imputers, one-hot encoding,
and scaling do not learn from the holdout partition.

## Features

`lead_source`, `product_interest`, `enquiry_type`, `price_enquiry`,
`discount_enquiry`, `test_drive_interest`, `purchase_readiness`,
`customer_response_frequency`, `follow_up_activity`, `engagement_level`, and
`days_since_last_interaction`.

The generated `snapshot_id` exists only to identify synthetic rows. It is
excluded from model features along with the `label` target. No names, contact
details, customer IDs, or CRM identifiers are generated.

## Synthetic label rules

An additive intent score is calculated from the observed snapshot:

- Purchase readiness: researching 0, comparing 1.5, shortlisting 3, ready to
  buy 4.5.
- Lead source: referral/walk-in 1.4; website/social 0.7; phone 0.6;
  marketplace 0.4.
- Known product interest: 0.5.
- Enquiry type: product information 0.3, price quote 1.2, discount offer 1.1,
  test drive 1.3, financing 1.0, availability 0.6.
- Price, discount, and test-drive flags: 0.65, 0.65, and 0.9 respectively.
- Responses and follow-ups: 0.2 per activity, capped at 2.4 and 1.6.
- Engagement: low 0, medium 0.8, high 1.6.
- Last interaction: within 1 day 1.5, within 7 days 1.0, within 21 days 0.4,
  otherwise 0.

Missing values contribute zero. Gaussian score noise is added before thresholds:
scores below 6 are Cold, scores from 6 to below 10 are Warm, and scores of 10 or
more are Hot. An additional 3.5% of labels are moved to an adjacent class to
create intentional overlap. Labels therefore represent the documented synthetic
rules plus ambiguity, not observed purchases.

## Evaluation and artifacts

Logistic Regression and Random Forest are compared on the same held-out test
set. The selected model is chosen using training-only five-fold macro F1, not
holdout results. Reports include macro/weighted and per-class precision,
recall, F1, a 3x3 confusion matrix, Hot-vs-rest average precision (PR-AUC),
ROC-AUC, Brier score, and ten-bin expected calibration error/reliability data.

The output buying-interest score is the expected score from model class
probabilities (Cold 15, Warm 55, Hot 90), bounded from 0 to 100. The associated
classification is the highest-probability class.

Artifacts:

- `artifacts\synthetic_leads.csv`
- `artifacts\logistic_regression.joblib`
- `artifacts\random_forest.joblib`
- `artifacts\evaluation_report.json`
- `artifacts\test_predictions.csv`

All reported performance measures agreement with synthetic labels. It is not
real-world purchase accuracy and must not be used as evidence of production
performance.
