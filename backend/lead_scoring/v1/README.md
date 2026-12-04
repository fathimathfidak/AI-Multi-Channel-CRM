# Lead scoring v1

This directory contains a separate, versioned lead-priority model. The v1
dataset, labels, and evaluation are entirely synthetic; no CRM customer
records, names, contact details, messages, or identifiers are used.

## Synthetic label rules

The generator assigns HOT when a weighted intent score is at least 6.7, WARM
when it is at least 3.4 and below 6.7, and COLD below 3.4. The score uses
lead age, source, product/enquiry interest, verified inbound activity,
response measures, and manual follow-up activity. Gaussian score noise and a
3% adjacent-class flip make the labels non-deterministic from any one feature.
Sale status, sale amount, product sold, completion date, and sale association
do not contribute to labels or model features.

Each row represents one fictional lead at a scoring timestamp. Lead age,
event dates, follow-up dates, message counts, and other features are
generated before that timestamp. Outcome fields describe synthetic subsequent
sales and are kept out of the model pipeline. Identifiers are synthetic and
unique within the dataset.

## Interpretation and limitations

The displayed score is a provisional ML-based lead-priority/interest score,
not a validated purchase probability. Evaluation metrics measure agreement
with the synthetic HOT/WARM/COLD rules only. They are not real-world sales
accuracy, calibration, or evidence that the CRM model improves conversion.
The model must be retrained and independently evaluated against mature,
prospectively timestamped completed-sale outcomes before making those claims.

CRM-generated replies, outbound messages, reminders, notifications, and
delivery events are not customer engagement. Live WhatsApp counts and
recency remain unknown unless both event validity and complete time-window
coverage can be established. Unknown history is not converted into zero
engagement. Existing sale creation dates are not completion timestamps.

The selected pipeline and evaluation report are generated in this directory's
`artifacts` folder by `python -m backend.lead_scoring.v1.dataset` and
`python -m backend.lead_scoring.v1.train`.
