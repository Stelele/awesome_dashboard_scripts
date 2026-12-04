import frappe
from frappe import _


@frappe.whitelist(allow_guest=False)
def search_suppliers(company: str, query: str = ""):
	"""Search suppliers by name.

	args:
	        company: Company name
	        query: (optional) Search term to filter supplier names
	"""
	if not company:
		frappe.throw(_("Company is required"))

	filters = {"disabled": 0}
	if query:
		filters["supplier_name"] = ["like", f"%{query}%"]

	suppliers = frappe.get_all(
		"Supplier", filters=filters, fields=["name", "supplier_name"], limit=20, order_by="supplier_name"
	)

	return [{"name": s.name, "supplier_name": s.supplier_name} for s in suppliers]


@frappe.whitelist(allow_guest=False)
def search_warehouses(company: str):
	"""List all non-group warehouses for a company.

	args:
	        company: Company name
	"""
	if not company:
		frappe.throw(_("Company is required"))

	warehouses = frappe.get_all(
		"Warehouse", filters={"company": company, "is_group": 0}, fields=["name"], order_by="name"
	)

	return [{"name": w.name} for w in warehouses]


@frappe.whitelist(allow_guest=False)
def search_cost_centers(company: str, query: str = ""):
	"""Search the leaf, enabled cost centres of a company by name.

	args:
	        company: Company name
	        query: (optional) Search term to filter cost centre names
	"""
	if not company:
		frappe.throw(_("Company is required"))

	filters = {"company": company, "is_group": 0, "disabled": 0}
	if query:
		filters["cost_center_name"] = ["like", f"%{query}%"]

	return frappe.get_all(
		"Cost Center",
		filters=filters,
		fields=["name", "cost_center_name"],
		limit=20,
		order_by="cost_center_name",
	)


@frappe.whitelist(allow_guest=False, methods=["POST"])
def create_cost_center(company: str, cost_center_name: str):
	"""Create a leaf cost centre under the company's root, or return the one with this name.

	args:
	        company: Company name
	        cost_center_name: Name of the new cost centre
	"""
	cost_center_name = (cost_center_name or "").strip()
	if not company:
		frappe.throw(_("Company is required"))
	if not cost_center_name:
		frappe.throw(_("Cost centre name is required"))

	existing = _usable_cost_center(company, cost_center_name)
	if not existing:
		root = frappe.db.get_value(
			"Cost Center",
			{"company": company, "is_group": 1, "parent_cost_center": ["in", ["", None]]},
			"name",
		)
		if not root:
			frappe.throw(_("Company {0} has no root cost centre").format(company))
		try:
			existing = (
				frappe.get_doc(
					{
						"doctype": "Cost Center",
						"cost_center_name": cost_center_name,
						"company": company,
						"parent_cost_center": root,
						"is_group": 0,
					}
				)
				.insert()
				.name
			)
		except frappe.DuplicateEntryError:
			# A concurrent create of the same name won; hand back its cost centre. This request's
			# snapshot may predate the winner's commit, so it can still be invisible here: refuse
			# rather than answer with no name.
			existing = _usable_cost_center(company, cost_center_name)
			if not existing:
				frappe.throw(
					_("Cost centre {0} was just created by someone else; try again.").format(cost_center_name)
				)
	return {"name": existing, "cost_center_name": cost_center_name}


def _usable_cost_center(company: str, cost_center_name: str) -> str | None:
	"""The cost centre of this name, if any; refuses a group or disabled one rather than hand it
	back as if it could take postings."""
	row = frappe.db.get_value(
		"Cost Center",
		{"company": company, "cost_center_name": cost_center_name},
		["name", "is_group", "disabled"],
		as_dict=True,
	)
	if not row:
		return None
	if row.is_group or row.disabled:
		frappe.throw(
			_("Cost centre {0} already exists and is a group or disabled; pick another name.").format(
				row.name
			)
		)
	return row.name
