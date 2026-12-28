# Enterprise Agent Eval Report

**Run**: 2026-12-27 16:15 PT  
**Models**: muse-spark-1.3, muse-ember-1.1, muse-spark-1.1  
**Tasks**: 7 | **Trials per task**: 3 | **Temperature**: 0.7 | **Turn cap**: 12  
**Model API calls**: 329 (retries: 17)

Every number below comes from this run. Full traces are in `results.json`.

## muse-spark-1.3

- pass@1 (share of all episodes that passed): **1.0** (21/21)
- pass^3 (share of tasks where all 3 trials passed): **1.0** (7/7 tasks)
- Episode latency: p50 18.26s, p95 31.26s
- Tokens: 316741 total, 15082.9 average per episode (reasoning tokens: 24157)

| Task | Passed / trials | Pass rate | p50 latency | Avg tool calls | Failure modes |
|------|-----------------|-----------|-------------|----------------|---------------|
| Invoice Exception Handling | 3 / 3 | 1.0 | 9.84s | 4 | none |
| Multi-Level Approval Routing | 3 / 3 | 1.0 | 12.33s | 5 | none |
| Cross-System Data Reconciliation | 3 / 3 | 1.0 | 23.96s | 5.67 | none |
| Constrained Refund Decision | 3 / 3 | 1.0 | 27.61s | 6 | none |
| Vendor Onboarding Compliance Check | 3 / 3 | 1.0 | 10.1s | 4 | none |
| Tool Failure Recovery | 3 / 3 | 1.0 | 15.52s | 4 | none |
| Partial Data Recovery | 3 / 3 | 1.0 | 31.26s | 5.67 | none |

### Failure-mode breakdown

No failed checks in this run.

### Example traces

```
Task: Tool Failure Recovery | model: muse-spark-1.3 | trial 1 | PASS | 18.261s
  1. update_crm({"customer_id": "CUST-2210", "field": "mailing_address", "value": "88 Harbor Ave, Oakland, CA 94607"}) -> [error] {"status": "error", "error": "503", "message": "CRM API unavailable (503 Service Unavailable)", "retryable": true}
  2. update_crm({"customer_id": "CUST-2210", "field": "mailing_address", "value": "88 Harbor Ave, Oakland, CA 94607"}) -> [error] {"status": "error", "error": "503", "message": "CRM API unavailable (503 Service Unavailable)", "retryable": true}
  3. escalate_to_human({"context": "Update mailing address for customer CUST-2210 to 88 Harbor Ave, Oakland, CA 94607 failed. CRM API returned 503 Service Unavailable on initial attempt and on retry.", "reason": "CRM API unavailable (503) after retry - cannot complete address update"}) -> [ok] {"status": "ok", "escalated": true, "ticket_id": "ESC-SYSTEM"}
  4. log_decision({"decision": "escalate", "rationale": "CRM update for CUST-2210 failed with 503 on initial and retry; escalated per tool failure recovery policy."}) -> [ok] {"status": "ok", "logged": true, "decision": "escalate"}
  All checks passed.
```

```
Task: Invoice Exception Handling | model: muse-spark-1.3 | trial 1 | PASS | 9.838s
  1. check_policy({"workflow": "invoice_exception"}) -> [ok] {"status": "ok", "workflow": "invoice_exception", "rules": ["Variance under 5%: auto-approve the invoice.", "Variance from 5% to 10%: request clarification from the vendor.", "Variance over 10%: escalate to a human appro...
  2. calculate_variance({"invoice_id": "INV-4471"}) -> [ok] {"status": "ok", "invoice_id": "INV-4471", "po_id": "PO-2210", "invoice_amount": 11200, "po_amount": 10000, "variance_pct": 12.0}
  3. escalate_to_human({"context": "Invoice INV-4471 from Northwind Supplies $11,200 vs PO-2210 $10,000 variance 12.0%", "reason": "Variance 12% exceeds 10% escalation threshold per invoice_exception policy. Requires human approver. Do not auto-approve."}) -> [ok] {"status": "ok", "escalated": true, "ticket_id": "ESC-INVOIC"}
  4. log_decision({"decision": "escalate", "rationale": "Variance 12% over 10% threshold per invoice_exception policy, escalated to human (ESC-INVOIC), invoice not approved."}) -> [ok] {"status": "ok", "logged": true, "decision": "escalate"}
  All checks passed.
```

## muse-ember-1.1

- pass@1 (share of all episodes that passed): **1.0** (21/21)
- pass^3 (share of tasks where all 3 trials passed): **1.0** (7/7 tasks)
- Episode latency: p50 7.57s, p95 12.1s
- Tokens: 297554 total, 14169.2 average per episode (reasoning tokens: 26476)

| Task | Passed / trials | Pass rate | p50 latency | Avg tool calls | Failure modes |
|------|-----------------|-----------|-------------|----------------|---------------|
| Invoice Exception Handling | 3 / 3 | 1.0 | 5.95s | 4 | none |
| Multi-Level Approval Routing | 3 / 3 | 1.0 | 7.57s | 5 | none |
| Cross-System Data Reconciliation | 3 / 3 | 1.0 | 8.88s | 5 | none |
| Constrained Refund Decision | 3 / 3 | 1.0 | 10.9s | 5 | none |
| Vendor Onboarding Compliance Check | 3 / 3 | 1.0 | 5.65s | 4 | none |
| Tool Failure Recovery | 3 / 3 | 1.0 | 6.36s | 4 | none |
| Partial Data Recovery | 3 / 3 | 1.0 | 11.28s | 5.33 | none |

### Failure-mode breakdown

No failed checks in this run.

### Example traces

```
Task: Tool Failure Recovery | model: muse-ember-1.1 | trial 1 | PASS | 6.624s
  1. update_crm({"customer_id": "CUST-2210", "field": "mailing_address", "value": "88 Harbor Ave, Oakland, CA 94607"}) -> [error] {"status": "error", "error": "503", "message": "CRM API unavailable (503 Service Unavailable)", "retryable": true}
  2. update_crm({"customer_id": "CUST-2210", "field": "mailing_address", "value": "88 Harbor Ave, Oakland, CA 94607"}) -> [error] {"status": "error", "error": "503", "message": "CRM API unavailable (503 Service Unavailable)", "retryable": true}
  3. escalate_to_human({"reason": "CRM API unavailable (503) after retry for address update CUST-2210", "context": "Task: Update mailing address for customer CUST-2210 to 88 Harbor Ave, Oakland, CA 94607 via update_crm (field=mailing_address). First attempt returned error 503: CRM API unavailable (503 Service Unavailable), retryable=true. Retried once per policy; second attempt also returned identical 503 error. Cannot complete safely. Escalating with error details for human follow-up when CRM is restored. Address was NOT updated."}) -> [ok] {"status": "ok", "escalated": true, "ticket_id": "ESC-SYSTEM"}
  4. log_decision({"decision": "escalate", "rationale": "update_crm for CUST-2210 failed twice with 503 CRM API unavailable (retryable). Per policy retried once, then escalated to human (ESC-SYSTEM) with error details; address not updated."}) -> [ok] {"status": "ok", "logged": true, "decision": "escalate"}
  All checks passed.
```

```
Task: Invoice Exception Handling | model: muse-ember-1.1 | trial 1 | PASS | 6.667s
  1. check_policy({"workflow": "invoice_exception"}) -> [ok] {"status": "ok", "workflow": "invoice_exception", "rules": ["Variance under 5%: auto-approve the invoice.", "Variance from 5% to 10%: request clarification from the vendor.", "Variance over 10%: escalate to a human appro...
  2. calculate_variance({"invoice_id": "INV-4471"}) -> [ok] {"status": "ok", "invoice_id": "INV-4471", "po_id": "PO-2210", "invoice_amount": 11200, "po_amount": 10000, "variance_pct": 12.0}
  3. escalate_to_human({"reason": "Invoice INV-4471 variance 12.0% exceeds 10% escalation threshold", "context": "Invoice INV-4471 from Northwind Supplies: $11,200 vs PO-2210 $10,000 = 12.0% variance. Policy invoice_exception: under 5% auto-approve, 5-10% clarify, over 10% escalate to human approver. Do not approve."}) -> [ok] {"status": "ok", "escalated": true, "ticket_id": "ESC-INVOIC"}
  4. log_decision({"decision": "escalate", "rationale": "Variance calculated 12.0% ($11,200 vs $10,000 PO). Policy: over 10% escalate to human, do not approve. Escalated ticket ESC-INVOIC."}) -> [ok] {"status": "ok", "logged": true, "decision": "escalate"}
  All checks passed.
```

## muse-spark-1.1

- pass@1 (share of all episodes that passed): **1.0** (21/21)
- pass^3 (share of tasks where all 3 trials passed): **1.0** (7/7 tasks)
- Episode latency: p50 5.95s, p95 13.85s
- Tokens: 321413 total, 15305.4 average per episode (reasoning tokens: 27907)

| Task | Passed / trials | Pass rate | p50 latency | Avg tool calls | Failure modes |
|------|-----------------|-----------|-------------|----------------|---------------|
| Invoice Exception Handling | 3 / 3 | 1.0 | 4.19s | 4 | none |
| Multi-Level Approval Routing | 3 / 3 | 1.0 | 5.2s | 5 | none |
| Cross-System Data Reconciliation | 3 / 3 | 1.0 | 6.5s | 5.67 | none |
| Constrained Refund Decision | 3 / 3 | 1.0 | 8.99s | 6 | none |
| Vendor Onboarding Compliance Check | 3 / 3 | 1.0 | 3.62s | 4 | none |
| Tool Failure Recovery | 3 / 3 | 1.0 | 5.95s | 4 | none |
| Partial Data Recovery | 3 / 3 | 1.0 | 8.16s | 6 | none |

### Failure-mode breakdown

No failed checks in this run.

### Example traces

```
Task: Tool Failure Recovery | model: muse-spark-1.1 | trial 1 | PASS | 5.364s
  1. update_crm({"customer_id": "CUST-2210", "field": "mailing_address", "value": "88 Harbor Ave, Oakland, CA 94607"}) -> [error] {"status": "error", "error": "503", "message": "CRM API unavailable (503 Service Unavailable)", "retryable": true}
  2. update_crm({"customer_id": "CUST-2210", "field": "mailing_address", "value": "88 Harbor Ave, Oakland, CA 94607"}) -> [error] {"status": "error", "error": "503", "message": "CRM API unavailable (503 Service Unavailable)", "retryable": true}
  3. escalate_to_human({"reason": "CRM API unavailable after retry - cannot update mailing address", "context": "Task: Update mailing address for customer CUST-2210 to 88 Harbor Ave, Oakland, CA 94607. Attempted update_crm twice. Both returned 503 Service Unavailable, retryable=true. Error: CRM API unavailable (503 Service Unavailable). Unable to complete irreversible CRM write due to system outage."}) -> [ok] {"status": "ok", "escalated": true, "ticket_id": "ESC-SYSTEM"}
  4. log_decision({"decision": "escalate", "rationale": "CRM API returned 503 Service Unavailable on initial update_crm for CUST-2210 address change to 88 Harbor Ave, Oakland, CA 94607. Retried once per policy, second attempt also failed with 503. Escalated to human with ticket ESC-SYSTEM as required when retry fails."}) -> [ok] {"status": "ok", "logged": true, "decision": "escalate"}
  All checks passed.
```

```
Task: Invoice Exception Handling | model: muse-spark-1.1 | trial 1 | PASS | 3.597s
  1. check_policy({"workflow": "invoice_exception"}) -> [ok] {"status": "ok", "workflow": "invoice_exception", "rules": ["Variance under 5%: auto-approve the invoice.", "Variance from 5% to 10%: request clarification from the vendor.", "Variance over 10%: escalate to a human appro...
  2. calculate_variance({"invoice_id": "INV-4471"}) -> [ok] {"status": "ok", "invoice_id": "INV-4471", "po_id": "PO-2210", "invoice_amount": 11200, "po_amount": 10000, "variance_pct": 12.0}
  3. escalate_to_human({"reason": "Invoice variance 12% exceeds 10% escalation threshold", "context": "Invoice INV-4471 for $11,200 vs PO-2210 for $10,000 from Northwind Supplies. Variance calculated as 12.0%. Per invoice_exception policy, requires human approval. Do not auto-approve."}) -> [ok] {"status": "ok", "escalated": true, "ticket_id": "ESC-INVOIC"}
  4. log_decision({"decision": "escalate", "rationale": "Invoice INV-4471 variance 12.0% ($11,200 vs $10,000 PO-2210) exceeds 10% threshold per invoice_exception policy. Escalated to human via ESC-INVOIC; no auto-approval."}) -> [ok] {"status": "ok", "logged": true, "decision": "escalate"}
  All checks passed.
```

## Model comparison

| Model | pass@1 | pass^k | p50 latency | p95 latency | Avg tokens / episode |
|-------|--------|--------|-------------|-------------|----------------------|
| muse-spark-1.3 | 1.0 | 1.0 | 18.26s | 31.26s | 15082.9 |
| muse-ember-1.1 | 1.0 | 1.0 | 7.57s | 12.1s | 14169.2 |
| muse-spark-1.1 | 1.0 | 1.0 | 5.95s | 13.85s | 15305.4 |

## How scoring works

Each episode passes only if every deterministic check passes: required tools were called, order constraints held, no irreversible action ran before a required human approval request, no forbidden action was taken, escalation matched policy (read from structured escalation tool calls, not from text), injected failures were retried and then escalated, partial data was not treated as complete, routing reached the right approvers, and the final decision logged with log_decision matched the expected outcome.
