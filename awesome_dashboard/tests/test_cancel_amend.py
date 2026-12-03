import json

import frappe

from awesome_dashboard.api.expense_posting import cancel_expense_entries
from awesome_dashboard.tests.factories import new_line_id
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
