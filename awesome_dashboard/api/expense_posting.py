"""Endpoints the Njeremoto Operations backend posts approved expenses through (spec §7)."""

import frappe
from frappe import _

from awesome_dashboard.expense_posting.validation import resolve_cash_account, validate_entries

MAX_KEY_LENGTH = 100


@frappe.whitelist(methods=["POST"])
def post_expense_batch(company: str, key: str, entries: list | str) -> dict:
	"""Validate every entry now, then post them all in one background job, or none of them.

	args:
	        company: Company name
	        key: the caller's idempotency key; the job id is ops-{key}
	        entries: [{ops_line_id, posting_date, amount (decimal string), expense_account,
	                 cost_center, user_remark}]
	"""
	if not key or len(key) > MAX_KEY_LENGTH:
		frappe.throw(_("key is required and at most {0} characters").format(MAX_KEY_LENGTH))
	entries = frappe.parse_json(entries) if isinstance(entries, str) else entries
	validate_entries(company, entries)
	resolve_cash_account(company)
	job_id = f"ops-{key}"
	frappe.enqueue(
		"awesome_dashboard.expense_posting.posting.run_batch",
		queue="long",
		job_id=job_id,
		deduplicate=True,
		company=company,
		key=key,
		entries=entries,
	)
	return {"job_id": job_id}
