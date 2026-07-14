import frappe
from frappe import _

no_cache = 1


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.throw(_("You need to be logged in to access this page"), frappe.PermissionError)

	roles = frappe.get_roles()
	if "Accounts Office" not in roles and "School Head" not in roles and "System Manager" not in roles:
		frappe.throw(_("You are not permitted to access this page"), frappe.PermissionError)

	context.full_name = frappe.db.get_value("User", frappe.session.user, "full_name")
	context.school_name = (
		frappe.db.get_single_value("Education Settings", "school_college_name_abbreviation")
		or frappe.db.get_default("company")
		or "Edupro"
	)
	context.logo = frappe.db.get_value(
		"File", {"attached_to_doctype": "Company", "attached_to_name": frappe.db.get_default("company")},
		"file_url",
	) or "/files/gresham.png"

	if "School Head" in roles:
		context.back_url = "/school-dashboard"
		context.back_label = "Dashboard"
	else:
		context.back_url = "/fee-payment-portal"
		context.back_label = "Payments"
