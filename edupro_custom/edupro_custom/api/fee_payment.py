import frappe
from frappe import _
from frappe.utils import flt, nowdate, getdate


@frappe.whitelist()
def get_student_info(student):
	frappe.has_permission("Student", ptype="read", doc=student, throw=True)

	info = frappe.db.get_value(
		"Student", student, ["student_name", "student_email_id", "customer"], as_dict=True
	)
	if not info:
		frappe.throw(_("Student {0} not found").format(student))

	enrollment = frappe.db.get_value(
		"Program Enrollment",
		{"student": student},
		["program", "academic_year"],
		as_dict=True,
		order_by="creation desc",
	)
	info["program"] = enrollment.program if enrollment else None
	info["academic_year"] = enrollment.academic_year if enrollment else None
	return info


@frappe.whitelist()
def get_outstanding_fees(student):
	frappe.has_permission("Sales Invoice", ptype="read", throw=True)

	return frappe.get_list(
		"Sales Invoice",
		filters={"student": student, "docstatus": 1, "outstanding_amount": [">", 0]},
		fields=[
			"name",
			"fee_schedule",
			"due_date",
			"grand_total",
			"outstanding_amount",
			"company",
			"debit_to",
			"customer",
			"currency",
		],
		order_by="due_date asc",
	)


@frappe.whitelist()
def record_payment(student, mode_of_payment, allocations, reference_no=None, reference_date=None):
	frappe.has_permission("Payment Entry", ptype="create", throw=True)

	allocations = frappe.parse_json(allocations)
	if not allocations:
		frappe.throw(_("Select at least one fee to record a payment against."))

	invoice_names = [d.get("fee") for d in allocations]
	invoices = {
		d.name: d
		for d in frappe.get_list(
			"Sales Invoice",
			filters={"name": ["in", invoice_names], "student": student, "docstatus": 1},
			fields=[
				"name",
				"company",
				"debit_to",
				"customer",
				"outstanding_amount",
				"currency",
			],
		)
	}

	total_paid = 0.0
	for row in allocations:
		invoice = invoices.get(row.get("fee"))
		if not invoice:
			frappe.throw(_("Invoice {0} not found for this student.").format(row.get("fee")))
		amount = flt(row.get("amount"))
		if amount <= 0:
			frappe.throw(_("Amount for {0} must be greater than zero.").format(invoice.name))
		if amount - invoice.outstanding_amount > 0.005:
			frappe.throw(
				_("Amount for {0} cannot exceed the outstanding balance of {1}.").format(
					invoice.name, invoice.outstanding_amount
				)
			)
		total_paid += amount

	first_invoice = next(iter(invoices.values()))
	company = first_invoice.company
	customer = first_invoice.customer
	receivable_account = first_invoice.debit_to

	paid_to = frappe.db.get_value(
		"Mode of Payment Account",
		{"parent": mode_of_payment, "company": company},
		"default_account",
	)
	if not paid_to:
		frappe.throw(
			_("Mode of Payment {0} has no default account set up for company {1}.").format(
				mode_of_payment, company
			)
		)

	paid_from_account_type = frappe.db.get_value("Account", receivable_account, "account_type")
	paid_to_account_type = frappe.db.get_value("Account", paid_to, "account_type")
	if paid_from_account_type == "Bank" or paid_to_account_type == "Bank":
		if not reference_no:
			frappe.throw(_("Reference No is required for {0} payments.").format(mode_of_payment))

	pe = frappe.new_doc("Payment Entry")
	pe.payment_type = "Receive"
	pe.company = company
	pe.posting_date = nowdate()
	pe.mode_of_payment = mode_of_payment
	pe.party_type = "Customer"
	pe.party = customer
	pe.paid_from = receivable_account
	pe.paid_to = paid_to
	pe.paid_amount = total_paid
	pe.received_amount = total_paid
	pe.reference_no = reference_no or f"Fee Payment {nowdate()}"
	pe.reference_date = getdate(reference_date) if reference_date else getdate(nowdate())

	for row in allocations:
		invoice = invoices[row.get("fee")]
		pe.append(
			"references",
			{
				"reference_doctype": "Sales Invoice",
				"reference_name": invoice.name,
				"total_amount": invoice.outstanding_amount,
				"outstanding_amount": invoice.outstanding_amount,
				"allocated_amount": flt(row.get("amount")),
			},
		)

	pe.insert()
	pe.submit()

	return {"payment_entry": pe.name}


@frappe.whitelist()
def get_student_statement(student):
	frappe.has_permission("Sales Invoice", ptype="read", throw=True)

	student_info = frappe.db.get_value(
		"Student",
		student,
		["student_name", "student_email_id", "previous_years_outstanding_balance"],
		as_dict=True,
	)
	if not student_info:
		frappe.throw(_("Student {0} not found").format(student))
	opening_balance = flt(student_info.previous_years_outstanding_balance)

	enrollment = frappe.db.get_value(
		"Program Enrollment",
		{"student": student},
		["program", "academic_year"],
		as_dict=True,
		order_by="creation desc",
	)
	groups = frappe.get_all(
		"Student Group Student",
		filters={"student": student, "parenttype": "Student Group"},
		pluck="parent",
	)

	invoices = frappe.get_all(
		"Sales Invoice",
		filters={"student": student, "docstatus": ["!=", 2]},
		fields=[
			"name",
			"fee_schedule",
			"posting_date",
			"due_date",
			"grand_total",
			"outstanding_amount",
			"docstatus",
			"currency",
		],
		order_by="posting_date asc",
	)

	fee_schedules = list({d.fee_schedule for d in invoices if d.fee_schedule})
	term_map = {}
	if fee_schedules:
		for fs in frappe.get_all(
			"Fee Schedule", filters={"name": ["in", fee_schedules]}, fields=["name", "academic_term"]
		):
			term_map[fs.name] = fs.academic_term

	terms = {}
	invoice_rows = []
	for inv in invoices:
		term = term_map.get(inv.fee_schedule) or "Unassigned"
		bucket = terms.setdefault(term, {"term": term, "billed": 0.0, "collected": 0.0, "outstanding": 0.0})
		collected = flt(inv.grand_total) - flt(inv.outstanding_amount)
		bucket["billed"] += flt(inv.grand_total)
		bucket["collected"] += collected
		bucket["outstanding"] += flt(inv.outstanding_amount)

		if inv.docstatus == 0:
			status = "Draft"
		elif inv.outstanding_amount <= 0:
			status = "Paid"
		elif collected > 0:
			status = "Partial"
		else:
			status = "Unpaid"

		invoice_rows.append(
			{
				"name": inv.name,
				"term": term,
				"posting_date": inv.posting_date,
				"due_date": inv.due_date,
				"grand_total": inv.grand_total,
				"outstanding_amount": inv.outstanding_amount,
				"status": status,
			}
		)

	invoice_names = [d.name for d in invoices]
	payments = []
	if invoice_names:
		payment_refs = frappe.get_all(
			"Payment Entry Reference",
			filters={"reference_doctype": "Sales Invoice", "reference_name": ["in", invoice_names]},
			fields=["parent", "reference_name", "allocated_amount"],
		)
		pe_names = list({p.parent for p in payment_refs})
		pe_map = {}
		if pe_names:
			for pe in frappe.get_all(
				"Payment Entry",
				filters={"name": ["in", pe_names], "docstatus": 1},
				fields=["name", "posting_date", "mode_of_payment", "paid_amount", "reference_no"],
			):
				pe_map[pe.name] = pe
		for ref in payment_refs:
			pe = pe_map.get(ref.parent)
			if not pe:
				continue
			payments.append(
				{
					"payment_entry": pe.name,
					"posting_date": pe.posting_date,
					"mode_of_payment": pe.mode_of_payment,
					"reference_no": pe.reference_no,
					"invoice": ref.reference_name,
					"allocated_amount": ref.allocated_amount,
				}
			)
		payments.sort(key=lambda p: p["posting_date"] or "", reverse=True)

	current_outstanding = sum(flt(t["outstanding"]) for t in terms.values())

	return {
		"student": {
			"name": student,
			"student_name": student_info.student_name,
			"program": enrollment.program if enrollment else None,
			"academic_year": enrollment.academic_year if enrollment else None,
			"student_group": ", ".join(sorted(groups)) if groups else None,
		},
		"opening_balance": opening_balance,
		"terms": sorted(terms.values(), key=lambda t: t["term"]),
		"invoices": invoice_rows,
		"payments": payments,
		"total_outstanding_with_opening_balance": current_outstanding + opening_balance,
	}
