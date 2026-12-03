"""Up-front checks for ops expense postings.

Every refusal a batch could meet in ERPNext is checked before anything is written, so the caller
learns every bad row at once and a batch never half-lands (spec §7). The date checks call
ERPNext's own validators, so "refused here" and "refused at submit" can't drift apart.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

import frappe
from erpnext.accounts.general_ledger import (
	check_freezing_date,
	validate_accounting_period,
	validate_against_pcv,
)
from erpnext.accounts.utils import get_fiscal_year
from frappe import _
from frappe.utils import getdate

CURRENCY = "USD"
CASH_MODE_OF_PAYMENT = "Cash"
# Measured on the bench (2026-12-03): about 0.15 s a line, so 300 lines commit in ~45 s. Ops
# entries have their own naming series (posting.OPS_JE_SERIES), so a running batch doesn't hold up
# other Journal Entries; the cap keeps one transaction, and one backfill, to a bounded size.
MAX_BATCH_ENTRIES = 300


@dataclass(frozen=True)
class ValidEntry:
	ops_line_id: str
	posting_date: date
	amount: Decimal
	expense_account: str
	cost_center: str
	user_remark: str


def resolve_cash_account(company: str) -> str:
	"""The company account on Mode of Payment Cash: where POS takings land. Never guessed."""
	account = frappe.db.get_value(
		"Mode of Payment Account",
		{"parent": CASH_MODE_OF_PAYMENT, "parenttype": "Mode of Payment", "company": company},
		"default_account",
	)
	if not account:
		frappe.throw(
			_(
				"Mode of Payment {0} has no account for {1}. Set one in ERPNext before posting expenses."
			).format(CASH_MODE_OF_PAYMENT, company)
		)
	problem = account_problem(company, account)
	if problem:
		frappe.throw(
			_("The {0} Mode of Payment account {1}: {2}").format(CASH_MODE_OF_PAYMENT, account, problem)
		)
	return account


def validate_entries(company: str, entries: list[dict]) -> list[ValidEntry]:
	"""Check every row; throw one ValidationError naming each bad row, or return them typed."""
	_check_company(company)
	if not entries:
		frappe.throw(_("No entries to post."))
	if len(entries) > MAX_BATCH_ENTRIES:
		frappe.throw(
			_("{0} entries is too many for one batch; the most is {1}.").format(
				len(entries), MAX_BATCH_ENTRIES
			)
		)

	problems: list[str] = []
	valid: list[ValidEntry] = []
	seen: set[str] = set()
	for raw in entries:
		line_id = str(raw.get("ops_line_id") or "").strip()
		reasons = _entry_problems(company, raw, line_id, seen)
		seen.add(line_id)
		if reasons:
			problems.extend(f"line {line_id or '(no id)'}: {r}" for r in reasons)
			continue
		valid.append(
			ValidEntry(
				ops_line_id=line_id,
				posting_date=getdate(raw["posting_date"]),
				amount=Decimal(raw["amount"]),
				expense_account=raw["expense_account"],
				cost_center=raw["cost_center"],
				user_remark=str(raw.get("user_remark") or ""),
			)
		)
	if problems:
		frappe.throw("\n".join(problems), title=_("Expenses not posted"))
	return valid


def account_problem(company: str, account: str | None) -> str | None:
	row = account and frappe.db.get_value(
		"Account", account, ["company", "is_group", "disabled", "account_currency"], as_dict=True
	)
	if not row:
		return _("account {0} doesn't exist").format(account or "")
	if row.company != company:
		return _("account {0} belongs to another company").format(account)
	if row.is_group:
		return _("account {0} is a group account").format(account)
	if row.disabled:
		return _("account {0} is disabled").format(account)
	if row.account_currency != CURRENCY:
		return _("account {0} is in {1}, not {2}").format(account, row.account_currency, CURRENCY)
	return None


def cost_center_problem(company: str, cost_center: str | None) -> str | None:
	row = cost_center and frappe.db.get_value(
		"Cost Center", cost_center, ["company", "is_group", "disabled"], as_dict=True
	)
	if not row:
		return _("cost centre {0} doesn't exist").format(cost_center or "")
	if row.company != company:
		return _("cost centre {0} belongs to another company").format(cost_center)
	if row.is_group:
		return _("cost centre {0} is a group").format(cost_center)
	if row.disabled:
		return _("cost centre {0} is disabled").format(cost_center)
	return None


def validate_posting_date(company: str, posting_date) -> str | None:
	"""The reason ERPNext would refuse a Journal Entry on this date, or None."""
	try:
		get_fiscal_year(posting_date, company=company)
		check_freezing_date(posting_date, company)
		validate_against_pcv(False, posting_date, company)
		validate_accounting_period(
			[frappe._dict(posting_date=posting_date, company=company, voucher_type="Journal Entry")]
		)
	except frappe.ValidationError as e:
		frappe.clear_last_message()
		return frappe.utils.strip_html(str(e)) or _("the date is closed for posting")
	return None


def _check_company(company: str) -> None:
	currency = company and frappe.db.get_value("Company", company, "default_currency")
	if not currency:
		frappe.throw(_("Company {0} doesn't exist").format(company or ""))
	if currency != CURRENCY:
		frappe.throw(
			_("Company {0} is in {1}; expenses post in {2} only.").format(company, currency, CURRENCY)
		)


def _entry_problems(company: str, raw: dict, line_id: str, seen: set[str]) -> list[str]:
	reasons: list[str] = []
	if not line_id:
		reasons.append(_("no ops_line_id"))
	elif line_id in seen:
		reasons.append(_("appears more than once in this batch"))

	amount_problem = _amount_problem(raw.get("amount"))
	if amount_problem:
		reasons.append(amount_problem)

	for problem in (
		account_problem(company, raw.get("expense_account")),
		cost_center_problem(company, raw.get("cost_center")),
	):
		if problem:
			reasons.append(problem)

	try:
		posting_date = getdate(raw.get("posting_date")) if raw.get("posting_date") else None
	except Exception:
		posting_date = None
	if not posting_date:
		reasons.append(_("posting date {0} isn't a date").format(raw.get("posting_date") or ""))
	else:
		date_problem = validate_posting_date(company, posting_date)
		if date_problem:
			reasons.append(date_problem)
	return reasons


def _amount_problem(amount) -> str | None:
	if not isinstance(amount, str):
		return _("amount must be a decimal string, got {0}").format(repr(amount))
	try:
		value = Decimal(amount)
	except InvalidOperation:
		return _("amount {0} isn't a number").format(repr(amount))
	if not value.is_finite() or "e" in amount.lower():
		return _("amount {0} isn't a plain decimal").format(repr(amount))
	if value <= 0:
		return _("amount {0} must be more than zero").format(amount)
	if value.as_tuple().exponent < -2:
		return _("amount {0} has more than two decimal places").format(amount)
	return None
