import frappe
from frappe.utils import flt


@frappe.whitelist()
def get_overview():
	frappe.has_permission("Student", ptype="read", throw=True)
	frappe.has_permission("Sales Invoice", ptype="read", throw=True)
	return {
		"total_students": total_students()["value"],
		"fees_collected": fees_collected()["value"],
		"outstanding_balance": outstanding_balance()["value"],
	}


@frappe.whitelist()
def get_filter_options():
	frappe.has_permission("Sales Invoice", ptype="read", throw=True)
	terms = frappe.get_all("Academic Term", fields=["name"], order_by="name desc")
	groups = frappe.get_all(
		"Student Group", filters={"disabled": 0}, fields=["name"], order_by="name asc"
	)
	return {
		"academic_terms": [t.name for t in terms],
		"student_groups": [g.name for g in groups],
	}


@frappe.whitelist()
def get_fee_table(filters=None, limit_start=0, limit_page_length=25):
	frappe.has_permission("Sales Invoice", ptype="read", throw=True)

	from edupro_custom.edupro_custom.report.fee_collection_overview.fee_collection_overview import (
		get_data,
	)

	filters = frappe.parse_json(filters) if filters else frappe._dict()
	limit_start = frappe.utils.cint(limit_start)
	limit_page_length = frappe.utils.cint(limit_page_length) or 25

	all_rows = get_data(frappe._dict(filters))
	total = len(all_rows)
	page = all_rows[limit_start : limit_start + limit_page_length]

	return {"rows": page, "total": total}


@frappe.whitelist()
def get_class_breakdown(student_group):
	frappe.has_permission("Sales Invoice", ptype="read", throw=True)

	from edupro_custom.edupro_custom.report.fee_collection_overview.fee_collection_overview import (
		get_data,
	)

	rows = get_data(frappe._dict({"student_group": student_group}))

	paid = partial = unpaid = 0
	billed = collected = outstanding = 0.0
	for row in rows:
		billed += flt(row["billed"])
		collected += flt(row["collected"])
		outstanding += flt(row["outstanding"])
		if row["outstanding"] <= 0:
			paid += 1
		elif row["collected"] > 0:
			partial += 1
		else:
			unpaid += 1

	return {
		"student_group": student_group,
		"student_count": len(rows),
		"paid": paid,
		"partial": partial,
		"unpaid": unpaid,
		"billed": billed,
		"collected": collected,
		"outstanding": outstanding,
	}


@frappe.whitelist()
def total_students():
	frappe.has_permission("Student", ptype="read", throw=True)
	value = frappe.db.count("Student", {"enabled": 1})
	return {"value": value, "fieldtype": "Int"}


@frappe.whitelist()
def fees_collected():
	frappe.has_permission("Sales Invoice", ptype="read", throw=True)
	row = frappe.db.sql(
		"""
		select sum(grand_total) - sum(outstanding_amount) as collected
		from `tabSales Invoice`
		where docstatus = 1 and student is not null
		""",
		as_dict=True,
	)
	value = flt(row[0].collected) if row and row[0].collected else 0
	return {"value": value, "fieldtype": "Currency"}


@frappe.whitelist()
def outstanding_balance():
	frappe.has_permission("Sales Invoice", ptype="read", throw=True)
	row = frappe.db.sql(
		"""
		select sum(outstanding_amount) as outstanding
		from `tabSales Invoice`
		where docstatus = 1 and student is not null
		""",
		as_dict=True,
	)
	value = flt(row[0].outstanding) if row and row[0].outstanding else 0
	return {"value": value, "fieldtype": "Currency"}
