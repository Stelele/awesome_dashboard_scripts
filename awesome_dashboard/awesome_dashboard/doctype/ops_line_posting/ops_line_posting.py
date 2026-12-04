from frappe.model.document import Document


class OpsLinePosting(Document):
	"""One row per ops expense line that reached ERPNext.

	Named by the line id, so the database itself refuses a second live posting for a line."""
