import inspect
import json
from decimal import Decimal

import frappe

from awesome_dashboard.api.expense_posting import amend_expense_entry, cancel_expense_entries
from awesome_dashboard.api.finance import amend_expense_journal_entry
from awesome_dashboard.tests.factories import (
	ensure_cash_mode_of_payment,
	new_line_id,
	remove_cash_mode_of_payment,
)
from awesome_dashboard.tests.test_post_batch import PostingTestCase


class TestCancel(PostingTestCase):
	def test_cancel_cancels_the_entry_and_marks_the_posting(self):
		line = self.entry()
		je = self.post(line)[line["ops_line_id"]]

		result = cancel_expense_entries(json.dumps([line["ops_line_id"]]))

		self.assertEqual(result, {line["ops_line_id"]: je})
		self.assertEqual(frappe.db.get_value("Journal Entry", je, "docstatus"), 2)
		self.assertEqual(frappe.db.get_value("Ops Line Posting", line["ops_line_id"], "status"), "Cancelled")

	def test_cancelling_twice_succeeds(self):
		line = self.entry()
		self.post(line)
		first = cancel_expense_entries([line["ops_line_id"]])
		self.assertEqual(cancel_expense_entries([line["ops_line_id"]]), first)

	def test_cancelling_an_entry_already_cancelled_in_desk_succeeds_and_flips_the_row(self):
		line = self.entry()
		je = self.post(line)[line["ops_line_id"]]
		self.cancel_je(je)

		self.assertEqual(cancel_expense_entries([line["ops_line_id"]]), {line["ops_line_id"]: je})
		self.assertEqual(frappe.db.get_value("Ops Line Posting", line["ops_line_id"], "status"), "Cancelled")

	def test_one_unknown_line_cancels_nothing(self):
		line, never = self.entry(), new_line_id()
		je = self.post(line)[line["ops_line_id"]]
		frappe.db.commit()
		try:
			with self.assertRaises(frappe.ValidationError) as cm:
				cancel_expense_entries([line["ops_line_id"], never])
			frappe.db.rollback()
			self.assertIn(f"line {never}:", str(cm.exception))
			self.assertEqual(frappe.db.get_value("Journal Entry", je, "docstatus"), 1)
		finally:
			cancel_expense_entries([line["ops_line_id"]])
			frappe.db.commit()


class TestAmend(PostingTestCase):
	def amend(self, line_id, account=None, cost_center=None):
		return amend_expense_entry(
			line_id,
			account or self.setup.other_expense_account,
			cost_center or self.setup.other_cost_center,
		)["journal_entry"]

	def test_amend_credits_cash_and_keeps_date_line_id_and_amount(self):
		line = self.entry()
		old = self.post(line)[line["ops_line_id"]]

		new = self.amend(line["ops_line_id"])

		je = frappe.get_doc("Journal Entry", new)
		self.assertEqual((je.docstatus, je.amended_from), (1, old))
		self.assertEqual(new, f"{old}-1")
		self.assertEqual(frappe.db.get_value("Journal Entry", old, "docstatus"), 2)
		self.assertEqual(str(je.posting_date), "2026-12-02")
		self.assertEqual(je.ops_line_id, line["ops_line_id"])
		self.assertEqual(je.user_remark, "Feed for the broilers")
		# The visible copy travels with the amendment too.
		self.assertEqual(je.remark, "Feed for the broilers")
		self.assertEqual(Decimal(str(je.total_debit)), Decimal("85.50"))
		debit = [r.account for r in je.accounts if r.debit_in_account_currency]
		credit = [r.account for r in je.accounts if r.credit_in_account_currency]
		self.assertEqual((debit, credit), ([self.setup.other_expense_account], [self.setup.cash_account]))
		self.assertEqual({r.cost_center for r in je.accounts}, {self.setup.other_cost_center})
		row = frappe.db.get_value(
			"Ops Line Posting", line["ops_line_id"], ["status", "journal_entry"], as_dict=True
		)
		self.assertEqual((row.status, row.journal_entry), ("Submitted", new))

	def test_replaying_an_amend_returns_the_amended_entry(self):
		line = self.entry()
		self.post(line)
		first = self.amend(line["ops_line_id"])
		self.assertEqual(self.amend(line["ops_line_id"]), first)
		self.assertEqual(frappe.db.count("Journal Entry", {"ops_line_id": line["ops_line_id"]}), 2)

	def test_a_second_different_repoint_amends_again(self):
		line = self.entry()
		self.post(line)
		first = self.amend(line["ops_line_id"])
		second = self.amend(line["ops_line_id"], account=self.setup.expense_account)
		self.assertEqual(frappe.db.get_value("Journal Entry", second, "amended_from"), first)

	def test_amending_a_voided_line_is_refused(self):
		line = self.entry()
		self.post(line)
		cancel_expense_entries([line["ops_line_id"]])
		with self.assertRaises(frappe.ValidationError) as cm:
			self.amend(line["ops_line_id"])
		self.assertIn(f"line {line['ops_line_id']}:", str(cm.exception))
		self.assertEqual(
			frappe.db.count("Journal Entry", {"ops_line_id": line["ops_line_id"], "docstatus": 1}), 0
		)

	def test_amending_a_line_cancelled_in_desk_is_refused(self):
		line = self.entry()
		self.cancel_je(self.post(line)[line["ops_line_id"]])
		with self.assertRaises(frappe.ValidationError):
			self.amend(line["ops_line_id"])

	def test_amending_a_line_never_posted_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.amend(new_line_id())

	def test_amending_to_a_bad_account_is_refused(self):
		line = self.entry()
		self.post(line)
		group = frappe.db.get_value(
			"Account", {"company": self.setup.company, "is_group": 1, "root_type": "Expense"}
		)
		with self.assertRaises(frappe.ValidationError):
			self.amend(line["ops_line_id"], account=group)

	def test_amend_with_no_cash_account_is_refused_and_changes_nothing(self):
		line = self.entry()
		old = self.post(line)[line["ops_line_id"]]
		frappe.db.commit()
		remove_cash_mode_of_payment()
		try:
			with self.assertRaises(frappe.ValidationError):
				self.amend(line["ops_line_id"])
			frappe.db.rollback()
			self.assertEqual(frappe.db.get_value("Journal Entry", old, "docstatus"), 1)
		finally:
			ensure_cash_mode_of_payment(self.setup.cash_account)
			cancel_expense_entries([line["ops_line_id"]])
			frappe.db.commit()

	def test_the_dashboard_amend_still_takes_its_old_arguments(self):
		params = inspect.signature(amend_expense_journal_entry).parameters
		self.assertIn("journal_entry", params)
		self.assertIn("income_account", params)
