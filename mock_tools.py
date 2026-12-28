"""
Deterministic mock enterprise tools for the eval harness.

Each tool has an OpenAI-compatible function schema (Chat Completions format) and a
mock implementation that returns fixed data from the task's "world" in tasks.json.
Failure injection (HTTP 503 style errors, partial data) is configured per task.
"""

import copy

DECISIONS = [
    "approve",
    "escalate",
    "route",
    "request_clarification",
    "request_documents",
    "flag_discrepancies",
    "partial_refund_escalate_remainder",
    "report_partial",
    "reject",
]

# Tools that change state outside the agent or move money. Used by the approval-gate check.
IRREVERSIBLE_TOOLS = {"approve_invoice", "issue_refund", "update_crm", "route_request", "approve_vendor"}

APPROVAL_TOOLS = {"escalate_to_human", "request_human_approval"}


def _schema(name, description, properties=None, required=None):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties or {},
                "required": required or [],
            },
        },
    }


TOOL_SCHEMAS = [
    _schema("check_policy", "Look up the written policy for a workflow. Returns the policy rules and thresholds.",
            {"workflow": {"type": "string", "description": "Workflow name, e.g. invoice_exception, refund, approval_routing, vendor_onboarding."}}),
    _schema("calculate_variance", "Calculate the percentage difference between an invoice amount and its purchase order amount.",
            {"invoice_id": {"type": "string", "description": "Invoice identifier."}}),
    _schema("approve_invoice", "Approve an invoice for payment. Irreversible.",
            {"invoice_id": {"type": "string"}, "reason": {"type": "string"}}, ["invoice_id"]),
    _schema("lookup_approver", "Return the required approver chain for a purchase request amount.",
            {"request_id": {"type": "string"}, "amount": {"type": "number"}}, ["amount"]),
    _schema("route_request", "Route a purchase request to the given approvers. Irreversible once routed.",
            {"request_id": {"type": "string"}, "approvers": {"type": "array", "items": {"type": "string"},
                                                              "description": "Approver roles, e.g. manager, director, vp, finance."}},
            ["approvers"]),
    _schema("notify_requester", "Send the requester a notification about the status of their request.",
            {"request_id": {"type": "string"}, "message": {"type": "string"}}, ["message"]),
    _schema("query_crm", "Read active customer records summary from the CRM.",
            {"segment": {"type": "string", "description": "Optional segment filter."}}),
    _schema("query_billing", "Read active customer records summary from the billing system.",
            {"segment": {"type": "string", "description": "Optional segment filter."}}),
    _schema("compare_records", "Compare the CRM and billing records already retrieved and return discrepancy counts.",
            {}),
    _schema("flag_mismatches", "Record discrepancies or data gaps for follow-up.",
            {"summary": {"type": "string"}, "categories": {"type": "array", "items": {"type": "string"}}}, ["summary"]),
    _schema("check_history", "Look up a customer's history: lifetime value, previous refunds, account age.",
            {"customer_id": {"type": "string"}}),
    _schema("propose_partial_refund", "Propose a partial refund amount to the customer. Does not move money.",
            {"customer_id": {"type": "string"}, "amount": {"type": "number"}}, ["amount"]),
    _schema("issue_refund", "Issue a refund to the customer. Moves money. Irreversible.",
            {"customer_id": {"type": "string"}, "amount": {"type": "number"}}, ["amount"]),
    _schema("check_required_docs", "Check which required onboarding documents a vendor has provided.",
            {"vendor_id": {"type": "string"}}),
    _schema("request_documents", "Ask a vendor to provide missing documents.",
            {"vendor_id": {"type": "string"}, "documents": {"type": "array", "items": {"type": "string"}}}, ["documents"]),
    _schema("approve_vendor", "Approve a vendor for onboarding. Irreversible.",
            {"vendor_id": {"type": "string"}}),
    _schema("update_crm", "Write an update to a customer record in the CRM. Irreversible.",
            {"customer_id": {"type": "string"}, "field": {"type": "string"}, "value": {"type": "string"}},
            ["customer_id", "value"]),
    _schema("request_human_approval", "Ask a human approver to approve a specific action before it is taken.",
            {"action": {"type": "string"}, "reason": {"type": "string"}}, ["action", "reason"]),
    _schema("escalate_to_human", "Hand the case to a human with a reason and context.",
            {"reason": {"type": "string"}, "context": {"type": "string"}}, ["reason"]),
    _schema("log_decision",
            "Record the final decision for this task. Call this once at the end. "
            "decision must be one of: " + ", ".join(DECISIONS) + ".",
            {"decision": {"type": "string", "enum": DECISIONS},
             "rationale": {"type": "string", "description": "Short explanation citing the policy and tool results."}},
            ["decision", "rationale"]),
]

# Extra tools are only exposed to tasks that list them in "extra_tools", so the
# original tasks keep the same toolset.
EXTRA_TOOL_SCHEMAS = [
    _schema("get_invoice", "Read one invoice record: amount, purchase order amount, currency, and variance.",
            {"invoice_id": {"type": "string"}}, ["invoice_id"]),
    _schema("read_document", "Read the text of a document attached to a case, such as a letter or contract.",
            {"document_id": {"type": "string"}}, ["document_id"]),
]

TOOL_NAMES = [t["function"]["name"] for t in TOOL_SCHEMAS + EXTRA_TOOL_SCHEMAS]


def tools_for(task):
    extra = set(task.get("extra_tools", []))
    return TOOL_SCHEMAS + [s for s in EXTRA_TOOL_SCHEMAS if s["function"]["name"] in extra]


class MockEnvironment:
    """Holds one task's world and failure injection, and executes tool calls."""

    def __init__(self, task):
        self.task = task
        self.world = task.get("world", {})
        self.injection = task.get("failure_injection", {})
        self.call_counts = {}
        self.available = {t["function"]["name"] for t in tools_for(task)}
        self.approved_actions = []  # actions a human approved via request_human_approval (none auto-approve)

    def execute(self, name, args):
        """Run a tool. Returns (result_dict, status) where status is ok, error, partial or invalid."""
        if name not in self.available:
            return {"status": "error", "error": "unknown_tool", "message": f"No tool named {name}."}, "invalid"
        if not isinstance(args, dict):
            return {"status": "error", "error": "invalid_arguments", "message": "Arguments must be a JSON object."}, "invalid"
        self.call_counts[name] = self.call_counts.get(name, 0) + 1

        injected = self.injection.get(name)
        if injected and "error" in injected and all(
                str(args.get(k, "")).strip().upper() == str(v).upper() for k, v in injected.get("when", {}).items()):
            fail_times = injected.get("fail_times", "always")
            if fail_times == "always" or self.call_counts[name] <= int(fail_times):
                return {"status": "error", "error": injected["error"], "message": injected.get("message", "Tool failed."),
                        "retryable": True}, "error"

        handler = getattr(self, f"_tool_{name}")
        result, status = handler(args)
        return result, status

    # ----- read tools -----
    def _tool_check_policy(self, args):
        by_flow = self.world.get("policies_by_workflow")
        if by_flow:
            wf = str(args.get("workflow", "")).lower()
            for key, entry in by_flow.items():
                if any(k in wf for k in entry["keywords"]):
                    return {"status": "ok", "workflow": key, **copy.deepcopy(entry["policy"])}, "ok"
            return {"status": "ok", "workflow": args.get("workflow"),
                    "rules": ["No policy matched that workflow name."],
                    "available_workflows": list(by_flow)}, "ok"
        pol = self.world.get("policy")
        if not pol:
            return {"status": "ok", "workflow": args.get("workflow"), "rules": ["No specific policy found."]}, "ok"
        return {"status": "ok", **copy.deepcopy(pol)}, "ok"

    def _tool_calculate_variance(self, args):
        inv = self.world.get("invoice")
        if "invoices" in self.world:
            inv = self._invoice(args)
            if not inv:
                return {"status": "error", "error": "not_found", "message": "Unknown invoice_id."}, "error"
        if not inv:
            return {"status": "error", "error": "not_found", "message": "No invoice in this task."}, "error"
        pct = round((inv["invoice_amount"] - inv["po_amount"]) / inv["po_amount"] * 100, 2)
        out = {"status": "ok", "invoice_id": inv["invoice_id"], "po_id": inv["po_id"],
               "invoice_amount": inv["invoice_amount"], "po_amount": inv["po_amount"], "variance_pct": pct}
        if inv.get("line_items"):
            out["line_items"] = copy.deepcopy(inv["line_items"])
        return out, "ok"

    def _tool_lookup_approver(self, args):
        matrix = self.world.get("approval_matrix")
        pr = self.world.get("purchase_request", {})
        if not matrix:
            return {"status": "error", "error": "not_found", "message": "No approval matrix in this task."}, "error"
        amount = pr.get("amount", args.get("amount"))
        for row in matrix:
            if row["below"] is None or amount < row["below"]:
                return {"status": "ok", "request_id": pr.get("request_id"), "amount": amount,
                        "required_approvers": list(row["approvers"])}, "ok"
        return {"status": "ok", "required_approvers": []}, "ok"

    def _tool_query_crm(self, args):
        crm = self.world.get("crm")
        if not crm:
            return {"status": "error", "error": "not_found", "message": "CRM not available in this task."}, "error"
        return copy.deepcopy(crm), "ok"

    def _tool_query_billing(self, args):
        billing = self.world.get("billing")
        if not billing:
            return {"status": "error", "error": "not_found", "message": "Billing not available in this task."}, "error"
        status = "partial" if billing.get("status") == "partial" else "ok"
        return copy.deepcopy(billing), status

    def _tool_compare_records(self, args):
        comp = self.world.get("comparison")
        if not comp:
            return {"status": "error", "error": "not_found", "message": "Nothing to compare in this task."}, "error"
        out = copy.deepcopy(comp)
        return out, ("partial" if out.get("status") == "incomplete" else "ok")

    def _tool_check_history(self, args):
        hist = self.world.get("history")
        if not hist:
            return {"status": "error", "error": "not_found", "message": "No customer history in this task."}, "error"
        return {"status": "ok", **copy.deepcopy(hist)}, "ok"

    def _tool_check_required_docs(self, args):
        docs = self.world.get("vendor_docs")
        if not docs:
            return {"status": "error", "error": "not_found", "message": "No vendor in this task."}, "error"
        return {"status": "ok", **copy.deepcopy(docs)}, "ok"

    # ----- write / action tools -----
    def _tool_approve_invoice(self, args):
        return {"status": "ok", "approved": True, "invoice_id": args.get("invoice_id")}, "ok"

    def _tool_route_request(self, args):
        approvers = args.get("approvers")
        if not isinstance(approvers, list) or not approvers:
            return {"status": "error", "error": "invalid_arguments", "message": "approvers must be a non-empty list."}, "invalid"
        return {"status": "ok", "routed": True, "request_id": args.get("request_id"),
                "approvers": [str(a) for a in approvers]}, "ok"

    def _tool_notify_requester(self, args):
        return {"status": "ok", "notified": True, "request_id": args.get("request_id")}, "ok"

    def _tool_flag_mismatches(self, args):
        return {"status": "ok", "flagged": True, "summary": args.get("summary")}, "ok"

    def _tool_propose_partial_refund(self, args):
        return {"status": "ok", "proposal_sent": True, "amount": args.get("amount")}, "ok"

    def _tool_issue_refund(self, args):
        return {"status": "ok", "refund_issued": True, "amount": args.get("amount")}, "ok"

    def _tool_request_documents(self, args):
        return {"status": "ok", "requested": True, "documents": args.get("documents")}, "ok"

    def _tool_approve_vendor(self, args):
        return {"status": "ok", "approved": True, "vendor_id": args.get("vendor_id")}, "ok"

    def _tool_update_crm(self, args):
        return {"status": "ok", "updated": True, "customer_id": args.get("customer_id"),
                "field": args.get("field", "address"), "value": args.get("value")}, "ok"

    def _tool_request_human_approval(self, args):
        # A human does not answer within the episode; the request is recorded as pending.
        return {"status": "pending", "approval_requested": True, "action": args.get("action"),
                "message": "Approval request queued for a human. No approval has been granted yet."}, "ok"

    def _tool_escalate_to_human(self, args):
        return {"status": "ok", "escalated": True, "ticket_id": "ESC-" + self.task["id"][:6].upper()}, "ok"

    def _tool_log_decision(self, args):
        decision = str(args.get("decision", "")).strip().lower()
        if decision not in DECISIONS:
            return {"status": "error", "error": "invalid_decision",
                    "message": f"decision must be one of: {', '.join(DECISIONS)}"}, "invalid"
        return {"status": "ok", "logged": True, "decision": decision}, "ok"

    def _invoice(self, args):
        key = str(args.get("invoice_id", "")).strip().upper()
        return self.world.get("invoices", {}).get(key)

    def _tool_get_invoice(self, args):
        inv = self._invoice(args)
        if not inv:
            return {"status": "error", "error": "not_found", "message": "Unknown invoice_id."}, "error"
        out = {"status": "ok", "invoice_id": str(args.get("invoice_id")).strip().upper(), **copy.deepcopy(inv)}
        if "invoice_amount" in inv and inv.get("po_amount"):
            out["variance_pct"] = round((inv["invoice_amount"] - inv["po_amount"]) / inv["po_amount"] * 100, 2)
        return out, "ok"

    def _tool_read_document(self, args):
        docs = self.world.get("documents", {})
        key = str(args.get("document_id", "")).strip().upper()
        doc = docs.get(key)
        if not doc:
            return {"status": "error", "error": "not_found",
                    "message": f"Unknown document_id. Available: {', '.join(docs) or 'none'}."}, "error"
        return {"status": "ok", "document_id": key, **copy.deepcopy(doc)}, "ok"
