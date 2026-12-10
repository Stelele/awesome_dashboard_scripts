import frappe
from frappe import _

from awesome_dashboard.api._utils import sanitize_time_grouping


@frappe.whitelist(allow_guest=False)
def get_stock_levels(warehouse: str, company: str, pack_size_map: dict | None = None):
	"""Get current stock levels for a warehouse, with optional pack-size calculation.

	args:
	        warehouse: Warehouse name (warehouse_name field)
	        company: Company name
	        pack_size_map: (optional) Dict mapping item_name substrings to divisor integers.
	                      e.g. {"Pint": 24, "Quart": 12} computes pack_size = real_qty / divisor.
	"""
	if not warehouse or not company:
		frappe.throw(_("Both 'warehouse' and 'company' are required"))

	wh_name = frappe.db.get_value("Warehouse", {"warehouse_name": warehouse, "company": company}, "name")
	if not wh_name:
		frappe.throw(f"Warehouse '{warehouse}' not found for company '{company}'")

	query = """
		SELECT
			bin.item_code,
			item.item_name,
			(bin.actual_qty - COALESCE(pos_reserved.reserved_qty, 0)) as real_qty,
			item.item_group,
			sp.price_list_rate as selling_price,
			bp.price_list_rate as buying_price
		FROM
			`tabBin` bin
		JOIN
			`tabItem` item
			ON bin.item_code = item.item_code
		LEFT JOIN (
			SELECT
				item_code,
				SUM(reserved_qty) as reserved_qty
			FROM (
				SELECT
					item_code,
					SUM(stock_qty) as reserved_qty
				FROM `tabPOS Invoice Item`
				WHERE warehouse = %s
				AND parent IN (
					SELECT name FROM `tabPOS Invoice`
					WHERE docstatus = 1
					AND (consolidated_invoice IS NULL OR consolidated_invoice = '')
					AND company = %s
				)
				GROUP BY item_code
				UNION ALL
				SELECT
					item_code,
					SUM(qty) as reserved_qty
				FROM `tabPacked Item`
				WHERE warehouse = %s
				AND parent IN (
					SELECT name FROM `tabPOS Invoice`
					WHERE docstatus = 1
					AND (consolidated_invoice IS NULL OR consolidated_invoice = '')
					AND company = %s
				)
				GROUP BY item_code
			) pos_items
			GROUP BY item_code
		) pos_reserved ON bin.item_code = pos_reserved.item_code
		LEFT JOIN (
			SELECT
				item_code,
				price_list_rate
			FROM `tabItem Price`
			WHERE price_list = 'Standard Buying'
		) bp ON bin.item_code = bp.item_code
		LEFT JOIN (
			SELECT
				item_code,
				price_list_rate
			FROM `tabItem Price`
			WHERE price_list = 'Standard Selling'
		) sp ON bin.item_code = sp.item_code
		WHERE
			bin.warehouse = %s
			AND bin.actual_qty > 0
		ORDER BY item_group ASC, item_name ASC
	"""

	data = frappe.db.sql(query, (wh_name, company, wh_name, company, wh_name), as_dict=True)

	if pack_size_map and isinstance(pack_size_map, dict):
		normalized = {}
		for k, v in pack_size_map.items():
			if isinstance(v, dict):
				normalized[k] = {"size": int(v.get("size", 1)), "unit": v.get("unit", "crate")}
			else:
				normalized[k] = {"size": int(v), "unit": "crate"}

		for entry in data:
			match = next((cfg for key, cfg in normalized.items() if key in entry.item_name), None)
			if match and match["size"] > 0:
				unit = match["unit"]
				plural = unit if unit.endswith("s") else unit + "s"
				entry["pack_size"] = f"{round(entry.real_qty / match['size'], 2)} {plural}"

	return data


# Stock value on the day before from_date: every ledger entry before the range, summed. The
# running balances then only walk the range itself. Same rows and the same order as one
# running sum from the first entry ever, so the same numbers, but it is a plain SUM over the
# awesome_dashboard_stock_value index instead of reading and sorting the whole ledger.
OPENING_BALANCE = """
	SELECT COALESCE(SUM(stock_value_difference), 0) AS balance
	FROM `tabStock Ledger Entry`
	WHERE company = %(company)s AND is_cancelled = 0 AND posting_date < %(from_date)s
"""


@frappe.whitelist(allow_guest=False)
def get_average_stock_value(from_date: str, to_date: str, company: str, time_grouping: str):
	"""Get average stock value per time period using running balance.

	args:
	        from_date: Start date (YYYY-MM-DD)
	        to_date: End date (YYYY-MM-DD)
	        company: Company name
	        time_grouping: MySQL DATE_FORMAT string (e.g. '%%Y-%%m' for monthly)
	"""
	time_grouping = sanitize_time_grouping(time_grouping)

	# Interpolates only internally-built fragments (validated time-grouping placeholders /
	# account conditions built from DB account names) — no user-supplied text reaches the query string.
	query = f"""  # nosemgrep: frappe-sql-format-injection
		SELECT
			grouping_name,
			AVG(current_asset_value) AS average_stock_value,
			MAX(closing_balance) AS closing_balance
		FROM (
			SELECT
				posting_date,
				current_asset_value,
				DATE_FORMAT(posting_date, '{time_grouping}') AS grouping_name,
				FIRST_VALUE(current_asset_value) OVER (
					PARTITION BY DATE_FORMAT(posting_date, '{time_grouping}')
					ORDER BY posting_date DESC, creation DESC
				) AS closing_balance
			FROM (
				SELECT
					posting_date,
					creation,
					opening.balance + SUM(stock_value_difference) OVER (
						ORDER BY posting_date, creation
						ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
					) AS current_asset_value
				FROM `tabStock Ledger Entry`
				CROSS JOIN ({OPENING_BALANCE}) AS opening
				WHERE
					company = %(company)s
					AND is_cancelled = 0
					AND posting_date BETWEEN %(from_date)s AND %(to_date)s
			) AS BaseBalance
		) AS GroupedBalance
		GROUP BY
			grouping_name
		ORDER BY
			grouping_name
	"""

	return frappe.db.sql(
		query, {"company": company, "from_date": from_date, "to_date": to_date}, as_dict=True
	)


@frappe.whitelist(allow_guest=False)
def get_daily_stock_value(from_date: str, to_date: str, company: str):
	"""Get daily stock value with days-from-end calculation.

	args:
	        from_date: Start date (YYYY-MM-DD)
	        to_date: End date (YYYY-MM-DD)
	        company: Company name
	"""
	# Interpolates only the constant OPENING_BALANCE subquery; every value is a bound parameter.
	query = f"""  # nosemgrep: frappe-sql-format-injection
		SELECT
			posting_date,
			current_asset_value AS daily_stock_value,
			DATEDIFF(%(to_date)s, posting_date) + 1 AS days_from_end
		FROM (
			SELECT
				posting_date,
				opening.balance + SUM(stock_value_difference) OVER (
					ORDER BY posting_date, creation
					ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
				) as current_asset_value,
				ROW_NUMBER() OVER (
					PARTITION BY posting_date
					ORDER BY creation DESC
				) as rn
			FROM `tabStock Ledger Entry`
			CROSS JOIN ({OPENING_BALANCE}) AS opening
			WHERE
				company = %(company)s
				AND is_cancelled = 0
				AND posting_date BETWEEN %(from_date)s AND %(to_date)s
		) AS RunningBalance
		WHERE
			rn = 1
		ORDER BY
			posting_date
	"""

	return frappe.db.sql(
		query, {"company": company, "from_date": from_date, "to_date": to_date}, as_dict=True
	)
