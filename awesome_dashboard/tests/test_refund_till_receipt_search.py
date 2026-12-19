"""Refund search by till receipt number and held outbox entries.

Self-skips when pos_outbox is not installed on the site.
"""

import random
import unittest

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import now_datetime

from awesome_dashboard.api.refunds import _ensure_dashboard_session, get_pos_invoices_for_refund
from awesome_dashboard.installer import get_dashboard_pos_profile, get_dashboard_user
from awesome_dashboard.tests.factories import make_ops_setup
from awesome_dashboard.tests.test_dashboard_pos_sessions import (
	CUSTOMER,
	ITEM,
	PRICE_LIST,
	_ensure_item_and_customer,
)


class RefundTillReceiptSearchTest(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if "pos_outbox" not in frappe.get_installed_apps():
			raise unittest.SkipTest("requires pos_outbox to be installed")
		if not frappe.get_meta("POS Invoice").has_field("till_receipt_no"):
			raise unittest.SkipTest("requires the POS Invoice till_receipt_no field")

	def setUp(self):
		self.setup = make_ops_setup()
		self.company = self.setup.company
		self.profile = get_dashboard_pos_profile(self.company)
		self.user = get_dashboard_user()
		_ensure_item_and_customer()
		frappe.set_user(self.user)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _sell(self, till_receipt_no):
		_ensure_dashboard_session(self.company)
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
				"posting_date": frappe.utils.today(),
				"posting_time": "10:00:00",
				"update_stock": 0,
				"till_receipt_no": till_receipt_no,
				"items": [{"item_code": ITEM, "qty": 1, "rate": 14}],
				"payments": [{"mode_of_payment": "Cash", "amount": 14}],
			}
		)
		inv.insert(ignore_permissions=True)
		inv.submit()
		return inv.name

	def _make_held_entry(self, till_receipt_no):
		device = frappe.get_doc(
			{
				"doctype": "POS Till Device",
				"code": f"T{random.randint(10, 99)}",
				"company": self.company,
				"pos_profile": self.profile,
				"status": "Active",
			}
		).insert(ignore_permissions=True)
		payload = {
			"doctype": "POS Invoice",
			"customer": CUSTOMER,
			"company": self.company,
			"pos_profile": self.profile,
			"is_pos": 1,
			"update_stock": 0,
			"items": [{"item_code": ITEM, "qty": 1, "rate": 14, "uom": "Nos", "conversion_factor": 1}],
			"payments": [{"mode_of_payment": "Cash", "amount": 14}],
		}
		return frappe.get_doc(
			{
				"doctype": "POS Outbox Entry",
				"device": device.name,
				"seq": 1,
				"till_receipt_no": till_receipt_no,
				"user": self.user,
				"pos_profile": self.profile,
				"schema_version": 1,
				"payload_hash": "test-hash",
				"payload": payload,
				"mode": "offline",
				"sale_time": now_datetime(),
				"status": "held",
				"message": "Payment does not match the server total",
			}
		).insert(ignore_permissions=True)

	def test_refund_search_matches_till_receipt_no(self):
		invoice = self._sell("T3-000123")

		rows = get_pos_invoices_for_refund(self.company, search_term="T3-000123")
		by_name = {row["name"]: row for row in rows}
		self.assertIn(invoice, by_name)
		self.assertEqual(by_name[invoice]["till_receipt_no"], "T3-000123")

		prefix_rows = get_pos_invoices_for_refund(self.company, search_term="T3-0001")
		self.assertIn(invoice, [row["name"] for row in prefix_rows])

		# Prefix match, not contains.
		suffix_rows = get_pos_invoices_for_refund(self.company, search_term="000123")
		self.assertNotIn(invoice, [row["name"] for row in suffix_rows])

	def test_refund_search_shows_held_entry(self):
		held = self._make_held_entry("T4-000555")

		rows = get_pos_invoices_for_refund(self.company, search_term="T4-0005")
		held_matches = [row for row in rows if row["name"] == held.name]
		self.assertEqual(len(held_matches), 1)
		self.assertEqual(held_matches[0]["status"], "Held (owner must release)")
		self.assertEqual(held_matches[0]["till_receipt_no"], "T4-000555")
