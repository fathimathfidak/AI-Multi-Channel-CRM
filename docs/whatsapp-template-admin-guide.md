# WhatsApp approved-template administrator guide

**Status: configuration guide only. No template names, languages, approval
references, or Meta approvals are supplied by this repository. Do not set
`approved: true` until the Meta administrator has verified the exact template
in the production WhatsApp Business Account and retained evidence.**

## What the parser accepts

Set `WHATSAPP_CUSTOMER_FOLLOWUP_APPROVED_TEMPLATES_JSON` in the protected
worker environment to a JSON object keyed by `"1"` and/or `"2"`. Each stage
entry must have exactly:

- `name`: lowercase Meta template name matching `[a-z][a-z0-9_]{0,255}`.
- `language`: locale matching the parser's `xx`, `xxx`, `xx_YY`, or `xxx_YY`
  syntax. Use the actual Meta-approved locale.
- `approval_reference`: internal evidence key, 1–512 ASCII letters/digits or
  `._:/-`; `..` and `://` are rejected.
- `approved`: the JSON boolean `true`. This is an administrator attestation;
  the application does not call Meta to check approval status.
- `components`: ordered component list. `body` and `header` are supported
  once each. Each contains ordered parameters in the same order as the
  approved template.

Each parameter is exactly `{"source": "..."}`. Allowed sources are:

| Source | Value sent |
|---|---|
| `business_display_name` | Campaign's configured business display name |
| `customer_first_name` | First token of the CRM lead's `name` |
| `followup_message` | Fixed configured stage message text |
| `salesperson_first_name` | Active assigned salesperson's first name |

Every mapped value must be a non-empty string at send preparation time.
Parameters are sent as Meta text parameters. The application does not support
media headers, buttons, URL parameters, or other component types through this
configuration. Ensure the actual approved Meta template's layout and expected
parameter order match exactly; parser validity is not proof of Meta
compatibility.

## Administrator's verification procedure

For each stage separately:

1. In Meta Business Manager, confirm the exact template belongs to the
   production WABA/phone, is approved and usable, and record its current
   status, language, category, components, and approval evidence.
2. Compare the template against the approved campaign purpose and consent
   disclosures. Do not use a template for an unapproved purpose.
3. Map each placeholder position to exactly one allowed source above. Verify
   empty/missing names and campaign business display name behavior with
   synthetic fixtures.
4. Record the approval artifact under a controlled internal evidence key.
   Never paste access tokens or customer data into the reference.
5. Test using the local-only parser tests below, then review the rendered
   request shape without calling Meta.
6. Store the configuration in an access-controlled secret/configuration
   system. Keep `WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED=false` until rollout
   approval. Configuration alone must not enable the worker.

## Shape to populate after real approval

The following is intentionally **not valid** and must not be activated. Replace
every placeholder only after approval and set `approved` to the JSON boolean
`true` only with verified Meta evidence. It illustrates the accepted shape,
not actual template names, approval data, or safe wording:

```json
{
  "1": {
    "name": "REPLACE_WITH_VERIFIED_META_TEMPLATE_NAME",
    "language": "REPLACE_WITH_META_LOCALE",
    "approval_reference": "REPLACE_WITH_INTERNAL_APPROVAL_EVIDENCE_KEY",
    "approved": false,
    "components": [
      {
        "type": "body",
        "parameters": [
          {"source": "customer_first_name"},
          {"source": "followup_message"}
        ]
      }
    ]
  },
  "2": {
    "name": "REPLACE_WITH_VERIFIED_META_TEMPLATE_NAME",
    "language": "REPLACE_WITH_META_LOCALE",
    "approval_reference": "REPLACE_WITH_INTERNAL_APPROVAL_EVIDENCE_KEY",
    "approved": false,
    "components": [
      {
        "type": "body",
        "parameters": [
          {"source": "business_display_name"},
          {"source": "followup_message"}
        ]
      }
    ]
  }
}
```

The sample names and locale are placeholders and fail validation. Do not
change `approved` to `true` to make the sample pass.

## Fail-closed send behavior

- Inside the verified 24-hour customer service window, the worker sends the
  configured free-form stage text; template configuration is not required.
- Outside the window, missing stage entry, malformed configuration, invalid
  approval evidence format, or missing mapped data skips the stage. There is
  no free-form fallback.
- A confirmed Meta response requires a valid provider message ID. Definite
  structured rejection records failure; timeout, HTTP 408/5xx, missing ID, or
  ambiguous response records unknown. Unknown outcomes are never retried.
- The database stage stores template name, language, approval reference,
  provider ID, and outcome. CRM conversation history records that an approved
  template was sent, rather than inventing the template's rendered content.
- The application parser does not verify a reference against an approval
  system or query Meta. Human verification is required.

## Local-only synthetic validation

From the repository root, with both flags explicitly disabled:

```powershell
$env:WHATSAPP_INITIAL_AUTO_REPLY_ENABLED = "false"
$env:WHATSAPP_CUSTOMER_FOLLOWUP_ENABLED = "false"
python -m pytest -q test_whatsapp_customer_followups.py -k "approved_template or service_window"
```

These tests use synthetic local configuration and mocked Meta calls. They do
not send messages. The suite covers valid synthetic parsing, explicit
attestation, missing/invalid configuration, in-window text, and outside-window
template paths. A passing test does not approve any real template.
