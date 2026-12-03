import frappe
from frappe.tests import IntegrationTestCase

from awesome_dashboard.tests.factories import make_ops_setup, new_line_id


class TestOpsLinePosting(IntegrationTestCase):
	def setUp(self):
		self.setup = make_ops_setup()
		frappe.set_user(self.setup.api_user)

	def tearDown(self):
		frappe.set_user("Administrator")

	def _posting(self, line_id: str):
		return frappe.get_doc({"doctype": "Ops Line Posting", "ops_line_id": line_id, "status": "Submitted"})

	def test_posting_is_named_by_the_line_id(self):
		line_id = new_line_id()
		doc = self._posting(line_id).insert()
		self.assertEqual(doc.name, line_id)

	def test_a_second_posting_for_a_line_is_refused_by_the_database(self):
		line_id = new_line_id()
		self._posting(line_id).insert()
		with self.assertRaises(frappe.DuplicateEntryError):
			self._posting(line_id).insert()

	def test_ops_line_id_on_journal_entry_is_read_only_no_copy_indexed(self):
		field = frappe.get_meta("Journal Entry").get_field("ops_line_id")
		self.assertIsNotNone(field)
		self.assertEqual((field.read_only, field.no_copy, field.search_index), (1, 1, 1))

	def test_duplicating_a_journal_entry_does_not_carry_the_line_id(self):
		je = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"company": self.setup.company,
				"posting_date": "2026-12-02",
				"ops_line_id": "line-c",
				"accounts": [
					{"account": self.setup.expense_account, "debit_in_account_currency": 5},
					{"account": self.setup.cash_account, "credit_in_account_currency": 5},
				],
			}
		)
		# Desk "Duplicate" copies in JS and drops no_copy fields; ignore_no_copy=False is its server twin.
		self.assertFalse(frappe.copy_doc(je, ignore_no_copy=False).get("ops_line_id"))

	def test_the_dashboard_role_can_create_cost_centres(self):
		self.assertTrue(frappe.has_permission("Cost Center", "create"))
