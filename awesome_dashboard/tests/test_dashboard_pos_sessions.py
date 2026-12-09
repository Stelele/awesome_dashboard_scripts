"""Dashboard POS session lifecycle behind refunds (api/refunds.py).

Regression: POS Opening Entry.period_start_date is a Datetime, so today's session was never
recognised as today's — every refund closed it with an empty POS Closing Entry and opened a new
one. Earlier refunds were left unconsolidated, and once ERPNext started refusing closings that
leave out session invoices, the second refund of a day failed outright.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from awesome_dashboard.api import refunds
from awesome_dashboard.api.refunds import _ensure_dashboard_session, close_stale_dashboard_sessions
from awesome_dashboard.installer import get_dashboard_pos_profile, get_dashboard_user
from awesome_dashboard.tests.factories import make_ops_setup

ITEM = "_Test Dashboard Refund Service"
CUSTOMER = "_Test Dashboard Refund Customer"
PRICE_LIST = "_Test Dashboard Selling"


class TestDashboardPosSessions(IntegrationTestCase):
	def setUp(self):
		self.setup = make_ops_setup()
		self.company = self.setup.company
		self.profile = get_dashboard_pos_profile(self.company)
		self.user = get_dashboard_user()
		# Production runs POS Invoice mode (ACC-PSINV-…); the closing check only bites there.
		frappe.db.set_single_value("POS Settings", "invoice_type", "POS Invoice")
		frappe.db.set_value(
			"POS Opening Entry",
			{"pos_profile": self.profile, "status": "Open", "docstatus": 1},
			"status",
			"Closed",
		)
		_ensure_item_and_customer()
		frappe.set_user(self.user)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def open_session(self, start: str) -> str:
		ope = frappe.get_doc(
			{
				"doctype": "POS Opening Entry",
				"pos_profile": self.profile,
				"company": self.company,
				"user": self.user,
				"period_start_date": start,
				"posting_date": start[:10],
				"balance_details": [{"mode_of_payment": "Cash", "opening_amount": 0}],
			}
		)
		ope.insert(ignore_permissions=True)
		ope.submit()
		return ope.name

	def sell(self, posting_date: str, posting_time: str) -> str:
		inv = frappe.get_doc(
			{
				"doctype": "POS Invoice",
				"company": self.company,
				"customer": CUSTOMER,
				"pos_profile": self.profile,
				"is_pos": 1,
				"currency": "USD",
				"conversion_rate": 1,
				"selling_price_list": PRICE_LIST,
				"price_list_currency": "USD",
				"plc_conversion_rate": 1,
				"set_posting_time": 1,
				"posting_date": posting_date,
				"posting_time": posting_time,
				"update_stock": 0,
				"items": [{"item_code": ITEM, "qty": 1, "rate": 14}],
				"payments": [{"mode_of_payment": "Cash", "amount": 14}],
			}
		)
		inv.insert(ignore_permissions=True)
		inv.submit()
		return inv.name

	def test_same_day_calls_reuse_todays_session(self):
		first = _ensure_dashboard_session(self.company)
		second = _ensure_dashboard_session(self.company)

		self.assertEqual(second, first)
		self.assertEqual(frappe.db.get_value("POS Opening Entry", first, "status"), "Open")

	def test_session_holding_todays_refund_survives_the_next_refund(self):
		ope = _ensure_dashboard_session(self.company)
		self.sell(today(), "00:00:01")

		self.assertEqual(_ensure_dashboard_session(self.company), ope)

	def test_refund_path_closes_stale_session_with_its_invoices(self):
		yesterday = add_days(today(), -1)
		stale = self.open_session(f"{yesterday} 08:00:00")
		sold = self.sell(yesterday, "09:00:00")

		fresh = _ensure_dashboard_session(self.company)

		self.assertNotEqual(fresh, stale)
		self.assert_closed_with(stale, sold)
		# The close runs as Administrator; the refund must carry on as the caller.
		self.assertEqual(frappe.session.user, self.user)

	def test_scheduler_closes_stale_session_with_its_invoices(self):
		yesterday = add_days(today(), -1)
		stale = self.open_session(f"{yesterday} 08:00:00")
		sold = self.sell(yesterday, "09:00:00")
		frappe.set_user("Administrator")

		close_stale_dashboard_sessions()

		self.assert_closed_with(stale, sold)

	def test_scheduler_failed_close_leaves_nothing_behind_and_retries_cleanly(self):
		yesterday = add_days(today(), -1)
		stale = self.open_session(f"{yesterday} 08:00:00")
		sold = self.sell(yesterday, "09:00:00")
		frappe.set_user("Administrator")

		real_make = refunds.make_closing_entry_from_opening

		def make_closing_that_fails_on_submit(ope):
			closing = real_make(ope)
			closing.submit = _raise_submit_failure
			return closing

		with patch.object(refunds, "make_closing_entry_from_opening", make_closing_that_fails_on_submit):
			close_stale_dashboard_sessions()

		# The inserted draft is rolled back: a leftover would block every later closing.
		self.assertFalse(frappe.db.exists("POS Closing Entry", {"pos_opening_entry": stale}))
		self.assertEqual(frappe.db.get_value("POS Opening Entry", stale, "status"), "Open")

		close_stale_dashboard_sessions()

		self.assert_closed_with(stale, sold)

	def assert_closed_with(self, opening_entry: str, invoice: str):
		self.assertEqual(frappe.db.get_value("POS Opening Entry", opening_entry, "status"), "Closed")
		closing = frappe.db.get_value(
			"POS Closing Entry", {"pos_opening_entry": opening_entry, "docstatus": 1}, "name"
		)
		self.assertTrue(closing, "stale session has no submitted POS Closing Entry")
		included = frappe.get_all("POS Invoice Reference", filters={"parent": closing}, pluck="pos_invoice")
		self.assertIn(invoice, included)
		self.assertTrue(
			frappe.db.get_value("POS Invoice", invoice, "consolidated_invoice"),
			"session invoice was not consolidated into a Sales Invoice",
		)


def _raise_submit_failure():
	raise frappe.ValidationError("simulated failure after the closing entry was inserted")


def _ensure(doctype: str, name: str, **fields):
	"""A bare test site (no setup wizard) lacks the usual root masters."""
	if not frappe.db.exists(doctype, name):
		frappe.get_doc({"doctype": doctype, **fields}).insert(ignore_permissions=True)


def _ensure_item_and_customer():
	_ensure("UOM", "Nos", uom_name="Nos")
	_ensure("Party Type", "Customer", party_type="Customer", account_type="Receivable")
	_ensure("Item Group", "All Item Groups", item_group_name="All Item Groups", is_group=1)
	_ensure("Customer Group", "All Customer Groups", customer_group_name="All Customer Groups", is_group=1)
	_ensure(
		"Customer Group",
		"_Test Dashboard Customers",
		customer_group_name="_Test Dashboard Customers",
		parent_customer_group="All Customer Groups",
	)
	_ensure("Territory", "All Territories", territory_name="All Territories", is_group=1)
	_ensure(
		"Territory",
		"_Test Dashboard Territory",
		territory_name="_Test Dashboard Territory",
		parent_territory="All Territories",
	)
	_ensure("Price List", PRICE_LIST, price_list_name=PRICE_LIST, currency="USD", selling=1)
	_ensure(
		"Item",
		ITEM,
		item_code=ITEM,
		item_group="All Item Groups",
		stock_uom="Nos",
		is_stock_item=0,
	)
	_ensure(
		"Customer",
		CUSTOMER,
		customer_name=CUSTOMER,
		customer_type="Individual",
		customer_group="_Test Dashboard Customers",
		territory="_Test Dashboard Territory",
	)
