import frappe
from frappe import _
from frappe.utils import flt


def execute(filters=None):
	filters = frappe._dict(filters or {})
	columns = get_columns()
	data = get_data(filters)
	return columns, data


def get_columns():
	return [
		{"label": _("Student"), "fieldname": "student", "fieldtype": "Link", "options": "Student", "width": 130},
		{"label": _("Student Name"), "fieldname": "student_name", "fieldtype": "Data", "width": 160},
		{"label": _("Class"), "fieldname": "student_group", "fieldtype": "Data", "width": 160},
		{"label": _("Academic Term"), "fieldname": "academic_term", "fieldtype": "Data", "width": 130},
		{"label": _("Fees Billed"), "fieldname": "billed", "fieldtype": "Currency", "width": 120},
		{"label": _("Fees Collected"), "fieldname": "collected", "fieldtype": "Currency", "width": 120},
		{"label": _("Outstanding"), "fieldname": "outstanding", "fieldtype": "Currency", "width": 120},
	]


def get_data(filters):
	invoice_filters = {"docstatus": 1, "student": ["is", "set"]}
	if filters.get("student"):
		search = filters.student
		matches = frappe.get_all(
			"Student",
			or_filters={"name": ["like", f"%{search}%"], "student_name": ["like", f"%{search}%"]},
			fields=["name"],
			limit_page_length=0,
		)
		matching_ids = [d.name for d in matches]
		if search not in matching_ids:
			matching_ids.append(search)
		invoice_filters["student"] = ["in", matching_ids]
	if filters.get("from_date") and filters.get("to_date"):
		invoice_filters["posting_date"] = ["between", [filters.from_date, filters.to_date]]
	elif filters.get("from_date"):
		invoice_filters["posting_date"] = [">=", filters.from_date]
	elif filters.get("to_date"):
		invoice_filters["posting_date"] = ["<=", filters.to_date]

	invoices = frappe.get_all(
		"Sales Invoice",
		filters=invoice_filters,
		fields=["name", "student", "fee_schedule", "grand_total", "outstanding_amount", "posting_date"],
	)
	if not invoices:
		return []

	student_names = list({d.student for d in invoices})

	# Term / academic year per fee schedule
	fee_schedules = list({d.fee_schedule for d in invoices if d.fee_schedule})
	schedule_term_map = {}
	if fee_schedules:
		for fs in frappe.get_all(
			"Fee Schedule", filters={"name": ["in", fee_schedules]}, fields=["name", "academic_term"]
		):
			schedule_term_map[fs.name] = fs.academic_term

	# Class (Student Group) per student
	student_group_map = {}
	group_rows = frappe.get_all(
		"Student Group Student",
		filters={"student": ["in", student_names], "parenttype": "Student Group"},
		fields=["student", "parent as student_group"],
	)
	for row in group_rows:
		student_group_map.setdefault(row.student, set()).add(row.student_group)

	# Student names
	student_name_map = {
		d.name: d.student_name
		for d in frappe.get_all("Student", filters={"name": ["in", student_names]}, fields=["name", "student_name"])
	}

	student_group_filter = filters.get("student_group")
	academic_term_filter = filters.get("academic_term")

	buckets = {}
	for inv in invoices:
		term = schedule_term_map.get(inv.fee_schedule)
		if academic_term_filter and term != academic_term_filter:
			continue

		groups = student_group_map.get(inv.student, set())
		if student_group_filter and student_group_filter not in groups:
			continue

		key = (inv.student, term)
		bucket = buckets.setdefault(
			key,
			{
				"student": inv.student,
				"student_name": student_name_map.get(inv.student),
				"student_group": ", ".join(sorted(groups)),
				"academic_term": term,
				"billed": 0.0,
				"collected": 0.0,
				"outstanding": 0.0,
			},
		)
		bucket["billed"] += flt(inv.grand_total)
		bucket["outstanding"] += flt(inv.outstanding_amount)
		bucket["collected"] += flt(inv.grand_total) - flt(inv.outstanding_amount)

	return sorted(buckets.values(), key=lambda r: (r["student_name"] or "", r["academic_term"] or ""))
