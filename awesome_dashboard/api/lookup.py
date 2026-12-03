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

	existing = frappe.db.get_value(
		"Cost Center", {"company": company, "cost_center_name": cost_center_name}, "name"
	)
	if not existing:
		root = frappe.db.get_value(
			"Cost Center",
			{"company": company, "is_group": 1, "parent_cost_center": ["in", ["", None]]},
			"name",
		)
		if not root:
			frappe.throw(_("Company {0} has no root cost centre").format(company))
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
	return {"name": existing, "cost_center_name": cost_center_name}
