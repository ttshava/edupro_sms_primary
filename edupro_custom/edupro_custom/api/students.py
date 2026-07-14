from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import flt, nowdate


@contextmanager
def as_administrator():
	"""Student.validate() auto-provisions a linked User (education app behavior) which requires
	User-create rights we deliberately don't grant to portal roles. Callers here have already
	been permission-checked at the API boundary above, so run just the mutation as Administrator.
	"""
	current_user = frappe.session.user
	frappe.set_user("Administrator")
	try:
		yield
	finally:
		frappe.set_user(current_user)


@frappe.whitelist()
def get_form_options():
	frappe.has_permission("Student", ptype="read", throw=True)

	genders = frappe.get_all("Gender", pluck="name")
	programs = frappe.get_all("Program", pluck="name", order_by="name")
	academic_years = frappe.get_all("Academic Year", pluck="name", order_by="year_start_date desc")
	groups = frappe.get_all(
		"Student Group", filters={"disabled": 0}, fields=["name", "program"], order_by="name"
	)
	return {
		"genders": genders,
		"programs": programs,
		"academic_years": academic_years,
		"student_groups": groups,
	}


@frappe.whitelist()
def get_student_detail(student):
	frappe.has_permission("Student", ptype="read", throw=True)

	doc = frappe.get_doc("Student", student)
	enrollment = frappe.db.get_value(
		"Program Enrollment",
		{"student": student},
		["name", "program", "academic_year"],
		as_dict=True,
		order_by="creation desc",
	)
	groups = frappe.get_all(
		"Student Group Student",
		filters={"student": student, "parenttype": "Student Group", "active": 1},
		pluck="parent",
	)

	return {
		"name": doc.name,
		"first_name": doc.first_name,
		"last_name": doc.last_name,
		"gender": doc.gender,
		"date_of_birth": doc.date_of_birth,
		"joining_date": doc.joining_date,
		"student_email_id": doc.student_email_id,
		"student_mobile_number": doc.student_mobile_number,
		"enabled": doc.enabled,
		"previous_years_outstanding_balance": flt(doc.previous_years_outstanding_balance),
		"program": enrollment.program if enrollment else None,
		"academic_year": enrollment.academic_year if enrollment else None,
		"student_groups": groups,
	}


@frappe.whitelist()
def create_student(data):
	frappe.has_permission("Student", ptype="create", throw=True)

	data = frappe.parse_json(data)
	first_name = (data.get("first_name") or "").strip()
	if not first_name:
		frappe.throw(_("First name is required."))

	email = (data.get("student_email_id") or "").strip()
	if not email:
		email = _generate_student_email(first_name)
	elif frappe.db.exists("Student", {"student_email_id": email}):
		frappe.throw(_("A student with email {0} already exists.").format(email))

	student = frappe.new_doc("Student")
	student.first_name = first_name
	student.last_name = data.get("last_name")
	student.gender = data.get("gender")
	student.date_of_birth = data.get("date_of_birth") or None
	student.joining_date = data.get("joining_date") or nowdate()
	student.student_email_id = email
	student.student_mobile_number = data.get("student_mobile_number")
	student.previous_years_outstanding_balance = flt(data.get("previous_years_outstanding_balance"))
	with as_administrator():
		student.insert(ignore_permissions=True)

	guardian_name = (data.get("guardian_name") or "").strip()
	if guardian_name:
		_attach_guardian(student.name, guardian_name, data.get("guardian_phone"))

	result = {"student": student.name}

	program = data.get("program")
	academic_year = data.get("academic_year")
	student_group = data.get("student_group")
	if program and academic_year:
		result["enrollment"] = enroll_student(
			student=student.name,
			program=program,
			academic_year=academic_year,
			student_group=student_group,
		)

	return result


@frappe.whitelist()
def update_student(student, data):
	frappe.has_permission("Student", ptype="write", throw=True)

	data = frappe.parse_json(data)
	doc = frappe.get_doc("Student", student)

	first_name = (data.get("first_name") or "").strip()
	if not first_name:
		frappe.throw(_("First name is required."))

	email = (data.get("student_email_id") or "").strip()
	if email and email != doc.student_email_id and frappe.db.exists(
		"Student", {"student_email_id": email, "name": ["!=", student]}
	):
		frappe.throw(_("A student with email {0} already exists.").format(email))

	doc.first_name = first_name
	doc.last_name = data.get("last_name")
	doc.gender = data.get("gender")
	doc.date_of_birth = data.get("date_of_birth") or None
	doc.joining_date = data.get("joining_date") or doc.joining_date
	if email:
		doc.student_email_id = email
	doc.student_mobile_number = data.get("student_mobile_number")
	if "previous_years_outstanding_balance" in data:
		doc.previous_years_outstanding_balance = flt(data.get("previous_years_outstanding_balance"))
	with as_administrator():
		doc.save(ignore_permissions=True)

	return {"student": doc.name}


@frappe.whitelist()
def enroll_student(student, program, academic_year, student_group=None):
	frappe.has_permission("Program Enrollment", ptype="create", throw=True)

	enrollment_name = frappe.db.get_value(
		"Program Enrollment",
		{"student": student, "program": program, "academic_year": academic_year, "docstatus": 1},
	)
	if enrollment_name:
		enrollment = frappe.get_doc("Program Enrollment", enrollment_name)
	else:
		enrollment = frappe.new_doc("Program Enrollment")
		enrollment.student = student
		enrollment.student_name = frappe.db.get_value("Student", student, "student_name")
		enrollment.program = program
		enrollment.academic_year = academic_year
		enrollment.enrollment_date = nowdate()
		enrollment.insert(ignore_permissions=True)
		enrollment.submit()

	added_to_group = False
	if student_group:
		frappe.has_permission("Student Group", ptype="write", throw=True)
		group = frappe.get_doc("Student Group", student_group)
		already_in_group = any(
			row.student == student and row.active for row in group.students
		)
		if not already_in_group:
			group.append(
				"students",
				{
					"student": student,
					"student_name": frappe.db.get_value("Student", student, "student_name"),
					"active": 1,
				},
			)
			group.save()
			added_to_group = True

	return {
		"program_enrollment": enrollment.name,
		"added_to_group": added_to_group,
	}


def _generate_student_email(first_name):
	base = "".join(ch for ch in first_name.lower() if ch.isalnum()) or "student"
	for _attempt in range(20):
		suffix = frappe.utils.random_string(4).lower()
		candidate = f"{base}.{suffix}@greshamprimary.ac.zw"
		if not frappe.db.exists("Student", {"student_email_id": candidate}):
			return candidate
	frappe.throw(_("Could not generate a unique student email, please provide one."))


def _attach_guardian(student_name, guardian_name, guardian_phone=None):
	frappe.has_permission("Guardian", ptype="create", throw=True)

	guardian = frappe.new_doc("Guardian")
	guardian.guardian_name = guardian_name
	if guardian_phone:
		guardian.mobile_number = guardian_phone
	guardian.insert(ignore_permissions=True)

	student = frappe.get_doc("Student", student_name)
	student.append("guardians", {"guardian": guardian.name})
	with as_administrator():
		student.save(ignore_permissions=True)
