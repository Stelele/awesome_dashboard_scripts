"""Test fixtures for the ops expense-posting endpoints.

Everything here is idempotent and committed: the all-or-nothing tests roll the transaction back
the way the job runner does, and must not roll the setup away with it.
"""

from dataclasses import dataclass

import frappe

from awesome_dashboard.installer import DASHBOARD_ROLE, ensure_dashboard_permissions

COMPANY = "_Test Ops Co"
ABBR = "TOC"
API_USER = "ops-api@example.com"


@dataclass(frozen=True)
class OpsSetup:
	company: str
	cash_account: str
	expense_account: str
	other_expense_account: str
	cost_center: str
	other_cost_center: str
	api_user: str


_setup: OpsSetup | None = None


def new_line_id() -> str:
	"""A fresh ops line id: tests that commit or roll back can't collide with an earlier run."""
	return f"line-{frappe.generate_hash(length=12)}"


def make_ops_setup() -> OpsSetup:
	global _setup
	if _setup is None or not frappe.db.exists("Company", COMPANY):
		_setup = _build()
	return _setup


def _build() -> OpsSetup:
	ensure_dashboard_permissions()
	_ensure_fiscal_year()
	_ensure_company()
	expense = _ensure_account("Ops Test Feed")
	other = _ensure_account("Ops Test Repairs")
	cost_center = _ensure_cost_center("Ops Test Dept")
	other_cost_center = _ensure_cost_center("Ops Test Other Dept")
	cash = f"Cash - {ABBR}"
	ensure_cash_mode_of_payment(cash)
	frappe.db.set_single_value(
		"Accounts Settings", "enable_immutable_ledger", 0
	)  # as in production (Frappe Cloud)
	_ensure_api_user()
	frappe.db.commit()
	return OpsSetup(
		company=COMPANY,
		cash_account=cash,
		expense_account=expense,
		other_expense_account=other,
		cost_center=cost_center,
		other_cost_center=other_cost_center,
		api_user=API_USER,
	)


def ensure_cash_mode_of_payment(account: str) -> None:
	if not frappe.db.exists("Mode of Payment", "Cash"):
		frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": "Cash", "type": "Cash"}).insert(
			ignore_permissions=True
		)
	mop = frappe.get_doc("Mode of Payment", "Cash")
	for row in mop.accounts:
		if row.company == COMPANY:
			if row.default_account != account:
				row.default_account = account
				mop.save(ignore_permissions=True)
			return
	mop.append("accounts", {"company": COMPANY, "default_account": account})
	mop.save(ignore_permissions=True)


def remove_cash_mode_of_payment() -> None:
	frappe.db.delete("Mode of Payment Account", {"parent": "Cash", "company": COMPANY})


def _ensure_fiscal_year():
	if frappe.db.exists("Fiscal Year", {"year_start_date": "2026-01-01"}):
		return
	frappe.get_doc(
		{
			"doctype": "Fiscal Year",
			"year": "2026",
			"year_start_date": "2026-01-01",
			"year_end_date": "2026-12-31",
		}
	).insert(ignore_permissions=True)


def _ensure_company():
	if frappe.db.exists("Company", COMPANY):
		return
	# Normally made by the setup wizard, which a fresh test site (CI) never runs; creating a
	# company's default warehouses needs it.
	if not frappe.db.exists("Warehouse Type", "Transit"):
		frappe.get_doc({"doctype": "Warehouse Type", "name": "Transit"}).insert(ignore_permissions=True)
	frappe.get_doc(
		{
			"doctype": "Company",
			"company_name": COMPANY,
			"abbr": ABBR,
			"default_currency": "USD",
			"country": "Zimbabwe",
			"create_chart_of_accounts_based_on": "Standard Template",
			"chart_of_accounts": "Standard",
		}
	).insert(ignore_permissions=True)


def _ensure_account(account_name: str) -> str:
	return ensure_account(account_name)


def ensure_account(account_name: str, root_type: str = "Expense", **fields) -> str:
	"""A leaf account under the company's first non-root group of `root_type`; `fields` override."""
	name = f"{account_name} - {ABBR}"
	if not frappe.db.exists("Account", name):
		parent = frappe.db.get_value(
			"Account",
			{"company": COMPANY, "root_type": root_type, "is_group": 1, "parent_account": ["is", "set"]},
		)
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": account_name,
				"company": COMPANY,
				"parent_account": parent,
				"account_currency": "USD",
				**fields,
			}
		).insert(ignore_permissions=True)
	return name


def company_root_cost_center() -> str:
	return frappe.db.get_value(
		"Cost Center", {"company": COMPANY, "is_group": 1, "parent_cost_center": ["in", ["", None]]}
	)


def _ensure_cost_center(cost_center_name: str) -> str:
	name = f"{cost_center_name} - {ABBR}"
	if not frappe.db.exists("Cost Center", name):
		frappe.get_doc(
			{
				"doctype": "Cost Center",
				"cost_center_name": cost_center_name,
				"company": COMPANY,
				"parent_cost_center": company_root_cost_center(),
			}
		).insert(ignore_permissions=True)
	return name


def _ensure_api_user():
	if not frappe.db.exists("User", API_USER):
		frappe.get_doc(
			{"doctype": "User", "email": API_USER, "first_name": "Ops API", "send_welcome_email": 0}
		).insert(ignore_permissions=True)
	user = frappe.get_doc("User", API_USER)
	if [r.role for r in user.roles] != [DASHBOARD_ROLE]:
		user.set("roles", [])
		user.append("roles", {"role": DASHBOARD_ROLE})
		user.save(ignore_permissions=True)
