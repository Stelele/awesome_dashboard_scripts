"""Endpoints the Njeremoto Operations backend posts approved expenses through (spec §7)."""

import re

import frappe
from frappe import _
from frappe.utils.background_jobs import get_job

from awesome_dashboard.expense_posting.posting import amend_line, cancel_lines, line_statuses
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
	if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
		frappe.throw(_("entries must be a list of objects"))
	validate_entries(company, entries)
	resolve_cash_account(company)
	job_id = f"ops-{key}"
	# None when a job with this id is still queued or running: deduplicate skipped this one.
	job = frappe.enqueue(
		"awesome_dashboard.expense_posting.posting.run_batch",
		queue="long",
		job_id=job_id,
		deduplicate=True,
		company=company,
		key=key,
		entries=entries,
	)
	return {"job_id": job_id, "queued": job is not None}


@frappe.whitelist()
def expense_batch_status(ops_line_ids: list | str, key: str | None = None) -> dict:
	"""Where each line stands in ERPNext, read from Ops Line Posting (RQ forgets results after
	10 minutes), plus the state of job ops-{key} while RQ still remembers it.

	args:
	        ops_line_ids: the lines to report on
	        key: (optional) the key the batch was posted with
	"""
	ids = frappe.parse_json(ops_line_ids) if isinstance(ops_line_ids, str) else ops_line_ids
	return {"lines": line_statuses(list(ids or [])), "job": _job_state(key)}


def _job_state(key: str | None) -> dict:
	job = get_job(f"ops-{key}") if key else None
	if not job:
		return {"status": "none", "exc_type": None, "error": None}
	status = job.get_status(refresh=False)
	status = getattr(status, "value", status)
	exc_type, error = None, None
	if status == "failed":
		result = job.latest_result()
		if result and result.exc_string:
			exc_type, error = _exception_of(result.exc_string)
	return {"status": status, "exc_type": exc_type, "error": error}


_EXCEPTION_LINE = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt)): ?(.*)$")


def _exception_of(traceback: str) -> tuple[str | None, str]:
	"""The exception class and its whole message (which may run over several lines) from a
	formatted traceback."""
	lines = traceback.strip().splitlines()
	for i in range(len(lines) - 1, -1, -1):
		match = _EXCEPTION_LINE.match(lines[i])
		if match:
			return match.group(1), "\n".join([match.group(2), *lines[i + 1 :]]).strip()
	return None, lines[-1] if lines else ""


@frappe.whitelist(methods=["POST"])
def cancel_expense_entries(ops_line_ids: list | str) -> dict[str, str]:
	"""Cancel the Journal Entries for these lines, all or none. Already cancelled is success.

	args:
	        ops_line_ids: the lines whose entries to cancel
	"""
	ids = frappe.parse_json(ops_line_ids) if isinstance(ops_line_ids, str) else ops_line_ids
	return cancel_lines(list(ids or []))


@frappe.whitelist(methods=["POST"])
def amend_expense_entry(ops_line_id: str, expense_account: str, cost_center: str) -> dict:
	"""Re-point a posted ops line to another expense account and cost centre (spec §7).

	Not amend_expense_journal_entry: the erpnext-dashboard still calls that one with its own
	arguments for other companies.

	args:
	        ops_line_id: the line to re-point
	        expense_account: the new expense account
	        cost_center: the new cost centre
	"""
	return {"journal_entry": amend_line(ops_line_id, expense_account, cost_center)}
