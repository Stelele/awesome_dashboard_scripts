from datetime import date
from decimal import Decimal

import frappe
from frappe.tests import IntegrationTestCase

from awesome_dashboard.expense_posting.validation import (
	MAX_BATCH_ENTRIES,
	ValidEntry,
	resolve_cash_account,
	validate_entries,
)
from awesome_dashboard.tests.factories import (
	ABBR,
	ensure_account,
	ensure_cash_mode_of_payment,
	make_ops_setup,
	remove_cash_mode_of_payment,
)


class TestValidation(IntegrationTestCase):
	def setUp(self):
		self.setup = make_ops_setup()
		frappe.set_user(self.setup.api_user)

	def tearDown(self):
		frappe.set_user("Administrator")

	def entry(self, ops_line_id="line-1", **over):
		return {
			"ops_line_id": ops_line_id,
			"posting_date": "2026-12-02",
			"amount": "85.50",
			"expense_account": self.setup.expense_account,
			"cost_center": self.setup.cost_center,
			"user_remark": "Feed for the broilers",
			**over,
		}

	def refused(self, entries) -> str:
		with self.assertRaises(frappe.ValidationError) as cm:
			validate_entries(self.setup.company, entries)
		return str(cm.exception)

	def test_a_valid_batch_comes_back_typed(self):
		self.assertEqual(
			validate_entries(self.setup.company, [self.entry()]),
			[
				ValidEntry(
					ops_line_id="line-1",
					posting_date=date(2026, 12, 2),
					amount=Decimal("85.50"),
					expense_account=self.setup.expense_account,
					cost_center=self.setup.cost_center,
					user_remark="Feed for the broilers",
				)
			],
		)

	def test_every_bad_row_is_named_in_one_error(self):
		amounts = ["12.345", "-5", "0", "1e3", "NaN", ""]
		message = self.refused([self.entry(f"bad-{i}", amount=a) for i, a in enumerate(amounts, 1)])
		for i in range(1, len(amounts) + 1):
			self.assertIn(f"line bad-{i}:", message)

	def test_a_numeric_amount_is_refused(self):
		# Amounts travel as decimal strings; a JSON number has already been through a float.
		self.assertIn("line num:", self.refused([self.entry("num", amount=85.5)]))

	def test_the_same_line_twice_is_refused(self):
		self.assertIn("line dup:", self.refused([self.entry("dup"), self.entry("dup")]))

	def test_group_disabled_foreign_or_non_usd_accounts_are_refused(self):
		frappe.set_user("Administrator")
		group = frappe.db.get_value(
			"Account", {"company": self.setup.company, "is_group": 1, "root_type": "Expense"}
		)
		disabled = ensure_account("Ops Test Disabled", disabled=1)
		eur = ensure_account("Ops Test EUR", account_currency="EUR")
		foreign = frappe.db.get_value("Account", {"company": ["!=", self.setup.company], "is_group": 0})
		frappe.set_user(self.setup.api_user)
		message = self.refused(
			[
				self.entry("group", expense_account=group),
				self.entry("disabled", expense_account=disabled),
				self.entry("eur", expense_account=eur),
				self.entry("foreign", expense_account=foreign),
				self.entry("missing", expense_account="No Such Account - TOC"),
			]
		)
		for line in ("group", "disabled", "eur", "foreign", "missing"):
			self.assertIn(f"line {line}:", message)

	def test_group_or_disabled_cost_centres_are_refused(self):
		frappe.set_user("Administrator")
		group = frappe.db.get_value("Cost Center", {"company": self.setup.company, "is_group": 1})
		disabled = f"Ops Test Closed Dept - {ABBR}"
		if not frappe.db.exists("Cost Center", disabled):
			frappe.get_doc(
				{
					"doctype": "Cost Center",
					"cost_center_name": "Ops Test Closed Dept",
					"company": self.setup.company,
					"parent_cost_center": group,
					"disabled": 1,
				}
			).insert()
		frappe.set_user(self.setup.api_user)
		message = self.refused(
			[self.entry("cc-group", cost_center=group), self.entry("cc-disabled", cost_center=disabled)]
		)
		self.assertIn("line cc-group:", message)
		self.assertIn("line cc-disabled:", message)

	def test_a_date_on_or_before_the_freeze_is_refused(self):
		frappe.db.set_value("Company", self.setup.company, "accounts_frozen_till_date", "2026-11-30")
		try:
			self.assertIn("line frozen:", self.refused([self.entry("frozen", posting_date="2026-11-30")]))
			validate_entries(self.setup.company, [self.entry("open", posting_date="2026-12-01")])
		finally:
			frappe.db.set_value("Company", self.setup.company, "accounts_frozen_till_date", None)

	def test_a_date_after_a_period_closing_voucher_is_refused(self):
		with self.patch_last_pcv("2026-11-30"):
			self.assertIn("line closed:", self.refused([self.entry("closed", posting_date="2026-11-15")]))

	def test_a_date_in_a_closed_accounting_period_is_refused(self):
		frappe.set_user("Administrator")
		period = frappe.get_doc(
			{
				"doctype": "Accounting Period",
				"period_name": "Ops Test Nov 2026",
				"company": self.setup.company,
				"start_date": "2026-11-01",
				"end_date": "2026-11-30",
				"closed_documents": [{"document_type": "Journal Entry", "closed": 1}],
			}
		).insert()
		frappe.set_user(self.setup.api_user)
		try:
			self.assertIn("line period:", self.refused([self.entry("period", posting_date="2026-11-15")]))
		finally:
			frappe.set_user("Administrator")
			period.delete()

	def test_a_date_with_no_fiscal_year_is_refused_up_front(self):
		self.assertIn("line no-fy:", self.refused([self.entry("no-fy", posting_date="2031-06-01")]))

	def test_a_bad_date_is_refused(self):
		self.assertIn("line date:", self.refused([self.entry("date", posting_date="2026-13-45")]))

	def test_more_than_the_cap_is_refused(self):
		entries = [self.entry(f"cap-{i}") for i in range(MAX_BATCH_ENTRIES + 1)]
		self.assertIn(str(MAX_BATCH_ENTRIES), self.refused(entries))

	def test_an_empty_batch_is_refused(self):
		self.refused([])

	def test_no_cash_account_is_refused_with_the_fix_named(self):
		remove_cash_mode_of_payment()
		try:
			with self.assertRaises(frappe.ValidationError) as cm:
				resolve_cash_account(self.setup.company)
			self.assertIn("Mode of Payment", str(cm.exception))
			self.assertIn("Cash", str(cm.exception))
		finally:
			ensure_cash_mode_of_payment(self.setup.cash_account)

	def test_a_non_usd_cash_account_is_refused(self):
		frappe.set_user("Administrator")
		eur_cash = ensure_account(
			"Ops Test Cash EUR", root_type="Asset", account_currency="EUR", account_type="Cash"
		)
		ensure_cash_mode_of_payment(eur_cash)
		frappe.set_user(self.setup.api_user)
		try:
			with self.assertRaises(frappe.ValidationError) as cm:
				resolve_cash_account(self.setup.company)
			self.assertIn("USD", str(cm.exception))
		finally:
			ensure_cash_mode_of_payment(self.setup.cash_account)

	def test_the_cash_account_comes_from_the_cash_mode_of_payment(self):
		self.assertEqual(resolve_cash_account(self.setup.company), self.setup.cash_account)

	def patch_last_pcv(self, period_end_date):
		from unittest.mock import patch

		real = frappe.db.get_value

		def get_value(doctype, *args, **kwargs):
			if doctype == "Period Closing Voucher":
				return period_end_date
			return real(doctype, *args, **kwargs)

		return patch.object(frappe.db, "get_value", side_effect=get_value)
