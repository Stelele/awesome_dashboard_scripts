"""Writing ops expense lines to ERPNext as Journal Entries.

A line is claimed before its Journal Entry exists: its `Ops Line Posting` row is inserted first
(the primary key is the line id) or locked if it is already there. A second job for the same line,
concurrent or replayed, therefore waits on that row and then reuses the entry instead of posting
again (spec §7, ledger 38).
"""

from decimal import Decimal

import frappe
from frappe import _
from frappe.model.naming import make_autoname

from awesome_dashboard.expense_posting.validation import (
	ValidEntry,
	account_problem,
	cost_center_problem,
	resolve_cash_account,
	validate_entries,
	validate_posting_date,
)

POSTING = "Ops Line Posting"
# Ops entries take their own naming series. A batch holds its series row until it commits; on the
# shared ACC-JV- series every other Journal Entry on the site would wait behind it and, under
# MariaDB 11.8 snapshot isolation, then fail with error 1020 instead of going through.
OPS_JE_SERIES = "ACC-JV-OPS-.YYYY.-.#####"
SUBMITTED = "Submitted"
CANCELLED = "Cancelled"


# A batch that loses a lock race to another job for the same lines starts over in a fresh
# transaction, where it sees the other job's committed postings and reuses them.
BATCH_ATTEMPTS = 3


def run_batch(company: str, key: str, entries: list[dict]) -> dict[str, str]:
	"""The background job behind post_expense_batch: post every line, or (on any error) none.

	No commit here: the job runner commits on success and rolls back on an exception, which is
	what makes the batch all or nothing. The only rollback is the one before a retry."""
	valid = validate_entries(company, entries)
	cash_account = resolve_cash_account(company)
	for attempt in range(1, BATCH_ATTEMPTS + 1):
		try:
			return {entry.ops_line_id: post_line(company, cash_account, entry) for entry in valid}
		except frappe.QueryDeadlockError, frappe.QueryTimeoutError:
			# Lost a race: a deadlock, a lock-wait timeout behind another batch, MariaDB 11.8
			# snapshot isolation's 1020 ("Record has changed since last read"), or _claim finding
			# a posting another job committed after this transaction began.
			if attempt == BATCH_ATTEMPTS:
				raise
			frappe.db.rollback()


def post_line(company: str, cash_account: str, entry: ValidEntry) -> str:
	"""The submitted Journal Entry for this line: the existing one, or a new one."""
	row = _claim(entry.ops_line_id)
	if row and row.status == SUBMITTED and _is_submitted(row.journal_entry):
		return row.journal_entry

	je = frappe.get_doc(
		{
			"doctype": "Journal Entry",
			"voucher_type": "Journal Entry",
			"company": company,
			"posting_date": entry.posting_date,
			# The same trail rides both remark fields: user_remark is the durable copy ERPNext never
			# touches, remark the visible one the form shows. ERPNext may regenerate remark if the
			# entry later gains references; user_remark keeps the trail whole.
			"user_remark": entry.user_remark,
			"remark": entry.user_remark,
			"ops_line_id": entry.ops_line_id,
			"accounts": [
				{
					"account": entry.expense_account,
					"cost_center": entry.cost_center,
					"debit_in_account_currency": entry.amount,
				},
				{
					"account": cash_account,
					"cost_center": entry.cost_center,
					"credit_in_account_currency": entry.amount,
				},
			],
		}
	)
	je.insert(set_name=make_autoname(OPS_JE_SERIES, "Journal Entry"))
	je.submit()
	frappe.db.set_value(POSTING, entry.ops_line_id, {"journal_entry": je.name, "status": SUBMITTED})
	return je.name


def _claim(line_id: str):
	"""Lock this line's posting row, inserting it if there is none. Returns the row as it was
	before this call (None when this call created it)."""
	if frappe.db.get_value(POSTING, line_id, "name"):
		return _locked(line_id)
	frappe.db.savepoint("ops_line_claim")
	try:
		frappe.get_doc({"doctype": POSTING, "ops_line_id": line_id, "status": SUBMITTED}).insert()
	except frappe.DuplicateEntryError:
		# Another job inserted it first and has committed. Its Journal Entry is invisible to this
		# transaction's snapshot, so start the batch over in a fresh one rather than read on.
		frappe.db.rollback(save_point="ops_line_claim")
		raise frappe.QueryDeadlockError(f"line {line_id}: posted by another job meanwhile") from None
	return None


def _locked(line_id: str):
	return frappe.db.get_value(POSTING, line_id, ["status", "journal_entry"], as_dict=True, for_update=True)


def _is_submitted(journal_entry: str | None) -> bool:
	# A locking read: a plain one answers from this transaction's snapshot and can miss an entry
	# another job committed since, which would post the line twice.
	return (
		bool(journal_entry)
		and frappe.db.get_value("Journal Entry", journal_entry, "docstatus", for_update=True) == 1
	)


def line_statuses(ops_line_ids: list[str]) -> dict[str, dict]:
	"""Each line's posting as ERPNext holds it now. A Journal Entry cancelled by hand in Desk
	reports Cancelled even while its posting row still says Submitted."""
	rows = (
		{
			r.name: r
			for r in frappe.get_all(
				POSTING, filters={"name": ["in", ops_line_ids]}, fields=["name", "status", "journal_entry"]
			)
		}
		if ops_line_ids
		else {}
	)
	docstatus = (
		dict(
			frappe.get_all(
				"Journal Entry",
				filters={"name": ["in", [r.journal_entry for r in rows.values() if r.journal_entry]]},
				fields=["name", "docstatus"],
				as_list=True,
			)
		)
		if rows
		else {}
	)
	result = {}
	for line_id in ops_line_ids:
		row = rows.get(line_id)
		if not row or not row.journal_entry:
			result[line_id] = {"status": "NotPosted", "journal_entry": None}
			continue
		cancelled = row.status == CANCELLED or docstatus.get(row.journal_entry) == 2
		result[line_id] = {
			"status": CANCELLED if cancelled else SUBMITTED,
			"journal_entry": row.journal_entry,
		}
	return result


def cancel_lines(ops_line_ids: list[str]) -> dict[str, str]:
	"""Cancel each line's Journal Entry; an entry already cancelled counts as done (retry-safe).

	Every line is checked before anything is cancelled, and the request is one transaction."""
	rows = {line_id: _locked(line_id) for line_id in ops_line_ids}
	never = [line_id for line_id, row in rows.items() if not row or not row.journal_entry]
	if never:
		frappe.throw("\n".join(f"line {line_id}: never posted" for line_id in never))

	for line_id, row in rows.items():
		if _is_submitted(row.journal_entry):
			frappe.get_doc("Journal Entry", row.journal_entry).cancel()
		if row.status != CANCELLED:
			frappe.db.set_value(POSTING, line_id, "status", CANCELLED)
	return {line_id: row.journal_entry for line_id, row in rows.items()}


def amend_line(ops_line_id: str, expense_account: str, cost_center: str) -> str:
	"""Re-point a posted line: cancel its entry and submit an amendment debiting the new account on
	the new cost centre, crediting Cash, keeping the date, amount, remark and line id.

	Retry-safe: if the current entry already debits this account on this cost centre, it is
	returned unchanged."""
	row = _locked(ops_line_id)
	if not row or not row.journal_entry:
		frappe.throw(_("line {0}: never posted").format(ops_line_id))
	if row.status == CANCELLED or not _is_submitted(row.journal_entry):
		frappe.throw(_("line {0}: voided, can't be re-pointed").format(ops_line_id))

	current = frappe.get_doc("Journal Entry", row.journal_entry)
	debit = next(r for r in current.accounts if r.debit_in_account_currency)
	if debit.account == expense_account and debit.cost_center == cost_center:
		return current.name

	company = current.company
	problems = [
		p
		for p in (
			account_problem(company, expense_account),
			cost_center_problem(company, cost_center),
			validate_posting_date(company, current.posting_date),
		)
		if p
	]
	if problems:
		frappe.throw("\n".join(f"line {ops_line_id}: {p}" for p in problems))
	cash_account = resolve_cash_account(company)
	amount = Decimal(str(debit.debit_in_account_currency))

	current.cancel()
	amended = frappe.get_doc(
		{
			"doctype": "Journal Entry",
			"voucher_type": current.voucher_type,
			"company": company,
			"posting_date": current.posting_date,
			# The visible remark copy travels with the amendment, as the durable one always has.
			"user_remark": current.user_remark,
			"remark": current.remark,
			"ops_line_id": ops_line_id,
			"amended_from": current.name,
			"accounts": [
				{"account": expense_account, "cost_center": cost_center, "debit_in_account_currency": amount},
				{"account": cash_account, "cost_center": cost_center, "credit_in_account_currency": amount},
			],
		}
	)
	amended.insert()
	amended.submit()
	frappe.db.set_value(POSTING, ops_line_id, {"journal_entry": amended.name, "status": SUBMITTED})
	return amended.name
