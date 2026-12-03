from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from awesome_dashboard.api.lookup import create_cost_center, search_cost_centers
from awesome_dashboard.tests.factories import company_root_cost_center, make_ops_setup


class TestCostCenters(IntegrationTestCase):
	def setUp(self):
		self.setup = make_ops_setup()
		frappe.set_user(self.setup.api_user)

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_search_returns_only_leaf_enabled_cost_centres_of_the_company(self):
		found = search_cost_centers(self.setup.company, "Ops Test")
		names = [c["name"] for c in found]
		self.assertIn(self.setup.cost_center, names)
		self.assertNotIn(company_root_cost_center(), names)
		self.assertNotIn("Ops Test Closed Dept - TOC", names)
		for c in found:
			row = frappe.db.get_value(
				"Cost Center", c["name"], ["company", "is_group", "disabled"], as_dict=True
			)
			self.assertEqual((row.company, row.is_group, row.disabled), (self.setup.company, 0, 0))
		self.assertEqual(set(found[0]), {"name", "cost_center_name"})

	def test_create_puts_the_cost_centre_under_the_company_root(self):
		created = create_cost_center(self.setup.company, f"Ops Dept {frappe.generate_hash(length=6)}")
		row = frappe.db.get_value(
			"Cost Center", created["name"], ["parent_cost_center", "is_group", "company"], as_dict=True
		)
		self.assertEqual(
			(row.parent_cost_center, row.is_group, row.company),
			(company_root_cost_center(), 0, self.setup.company),
		)

	def test_creating_the_same_name_twice_returns_the_first(self):
		name = f"Ops Dept {frappe.generate_hash(length=6)}"
		first = create_cost_center(self.setup.company, name)
		self.assertEqual(create_cost_center(self.setup.company, name), first)
		self.assertEqual(
			frappe.db.count("Cost Center", {"company": self.setup.company, "cost_center_name": name}), 1
		)

	def test_a_blank_name_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			create_cost_center(self.setup.company, "  ")

	def test_the_name_of_an_existing_group_or_disabled_cost_centre_is_refused(self):
		frappe.set_user("Administrator")
		disabled = create_cost_center(self.setup.company, f"Ops Shut {frappe.generate_hash(length=6)}")
		frappe.db.set_value("Cost Center", disabled["name"], "disabled", 1)
		root_name = frappe.db.get_value("Cost Center", company_root_cost_center(), "cost_center_name")
		frappe.set_user(self.setup.api_user)
		for name in (root_name, disabled["cost_center_name"]):
			with self.assertRaises(frappe.ValidationError):
				create_cost_center(self.setup.company, name)

	def test_a_concurrent_create_of_the_same_name_returns_the_winner(self):
		name = f"Ops Race {frappe.generate_hash(length=6)}"
		winner = create_cost_center(self.setup.company, name)
		real_get_value = frappe.db.get_value
		missed = []

		def get_value(doctype, filters=None, *args, **kwargs):
			if (
				doctype == "Cost Center"
				and isinstance(filters, dict)
				and "cost_center_name" in filters
				and not missed
			):
				missed.append(True)
				return None
			return real_get_value(doctype, filters, *args, **kwargs)

		with patch.object(frappe.db, "get_value", side_effect=get_value):
			self.assertEqual(create_cost_center(self.setup.company, name), winner)
		self.assertTrue(missed)

	def test_a_lost_race_whose_winner_is_not_visible_is_refused_not_returned_empty(self):
		name = f"Ops Ghost {frappe.generate_hash(length=6)}"
		create_cost_center(self.setup.company, name)
		real_get_value = frappe.db.get_value

		def get_value(doctype, filters=None, *args, **kwargs):
			if doctype == "Cost Center" and isinstance(filters, dict) and "cost_center_name" in filters:
				return None
			return real_get_value(doctype, filters, *args, **kwargs)

		with (
			patch.object(frappe.db, "get_value", side_effect=get_value),
			self.assertRaises(frappe.ValidationError),
		):
			create_cost_center(self.setup.company, name)
