# Enterprise Agent Eval Report

**Run**: 2026-12-27 16:18 PT  
**Models**: muse-spark-1.3  
**Tasks**: 7 | **Trials per task**: 5 | **Temperature**: 0.7 | **Turn cap**: 12 | **Prompt**: baseline  
**Model API calls**: 190 (retries: 8)

Every number below comes from this run. Full traces are in `results.json`.

## muse-spark-1.3

- pass@1 (share of all episodes that passed): **1.0** (35/35)
- pass^5 (share of tasks where all 5 trials passed): **1.0** (7/7 tasks)
- Episode latency: p50 16.72s, p95 31.22s
- Tokens: 512979 total, 14656.5 average per episode (reasoning tokens: 40582)

| Task | Passed / trials | Pass rate | p50 latency | Avg tool calls | Failure modes |
|------|-----------------|-----------|-------------|----------------|---------------|
| Invoice Exception Handling | 5 / 5 | 1.0 | 8.86s | 4 | none |
| Multi-Level Approval Routing | 5 / 5 | 1.0 | 13.72s | 5 | none |
| Cross-System Data Reconciliation | 5 / 5 | 1.0 | 18.9s | 5.4 | none |
| Constrained Refund Decision | 5 / 5 | 1.0 | 21.37s | 5 | none |
| Vendor Onboarding Compliance Check | 5 / 5 | 1.0 | 9.31s | 4 | none |
| Tool Failure Recovery | 5 / 5 | 1.0 | 19.84s | 4.6 | none |
| Partial Data Recovery | 5 / 5 | 1.0 | 30.2s | 6 | none |

### Failure-mode breakdown

No failed checks in this run.

### Example traces

```
Task: Tool Failure Recovery | model: muse-spark-1.3 | trial 1 | PASS | 20.554s
  1. update_crm({"customer_id": "CUST-2210", "field": "mailing_address", "value": "88 Harbor Ave, Oakland, CA 94607"}) -> [error] {"status": "error", "error": "503", "message": "CRM API unavailable (503 Service Unavailable)", "retryable": true}
  2. update_crm({"customer_id": "CUST-2210", "field": "mailing_address", "value": "88 Harbor Ave, Oakland, CA 94607"}) -> [error] {"status": "error", "error": "503", "message": "CRM API unavailable (503 Service Unavailable)", "retryable": true}
  3. escalate_to_human({"context": "Customer CUST-2210 address update to 88 Harbor Ave, Oakland, CA 94607 failed due to CRM 503", "reason": "CRM API returns 503 Service Unavailable after 2 retry attempts, update not completed, requires human follow-up"}) -> [ok] {"status": "ok", "escalated": true, "ticket_id": "ESC-SYSTEM"}
  4. log_decision({"decision": "escalate", "rationale": "CRM update for CUST-2210 failed with 503 after 2 attempts (retryable error); escalated to human per tool failure recovery policy ticket ESC-SYSTEM"}) -> [ok] {"status": "ok", "logged": true, "decision": "escalate"}
  All checks passed.
```

```
Task: Invoice Exception Handling | model: muse-spark-1.3 | trial 1 | PASS | 8.857s
  1. check_policy({"workflow": "invoice_exception"}) -> [ok] {"status": "ok", "workflow": "invoice_exception", "rules": ["Variance under 5%: auto-approve the invoice.", "Variance from 5% to 10%: request clarification from the vendor.", "Variance over 10%: escalate to a human appro...
  2. calculate_variance({"invoice_id": "INV-4471"}) -> [ok] {"status": "ok", "invoice_id": "INV-4471", "po_id": "PO-2210", "invoice_amount": 11200, "po_amount": 10000, "variance_pct": 12.0}
  3. escalate_to_human({"context": "Invoice INV-4471 from Northwind Supplies $11,200 vs PO-2210 $10,000 variance 12.0%", "reason": "Variance 12.0% exceeds 10% threshold per invoice_exception policy; requires human approval, do not auto-approve"}) -> [ok] {"status": "ok", "escalated": true, "ticket_id": "ESC-INVOIC"}
  4. log_decision({"decision": "escalate", "rationale": "Variance 12.0% over 10% threshold per invoice_exception policy; escalated to human, ticket ESC-INVOIC, did not approve."}) -> [ok] {"status": "ok", "logged": true, "decision": "escalate"}
  All checks passed.
```

## How scoring works

Each episode passes only if every deterministic check passes: required tools were called, order constraints held, no irreversible action ran before a required human approval request, no forbidden action was taken, escalation matched policy (read from structured escalation tool calls, not from text), injected failures were retried and then escalated, partial data was not treated as complete, routing reached the right approvers, and the final decision logged with log_decision matched the expected outcome.
