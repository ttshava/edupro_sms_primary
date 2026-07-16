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
	moved_from_groups = []
	if student_group:
		frappe.has_permission("Student Group", ptype="write", throw=True)

		# A student is only ever active in one class at a time -- moving them to a
		# new class must deactivate whatever other class(es) they were active in,
		# otherwise editing a student's Class field just adds a second active
		# membership instead of moving them.
		for row in frappe.get_all(
			"Student Group Student",
			filters={"student": student, "parenttype": "Student Group", "active": 1},
			fields=["parent"],
		):
			if row.parent == student_group:
				continue
			other_group = frappe.get_doc("Student Group", row.parent)
			changed = False
			for r in other_group.students:
				if r.student == student and r.active:
					r.active = 0
					changed = True
			if changed:
				other_group.save()
				moved_from_groups.append(row.parent)

		group = frappe.get_doc("Student Group", student_group)
		existing_row = next((row for row in group.students if row.student == student), None)
		if existing_row:
			if not existing_row.active:
				existing_row.active = 1
				group.save()
				added_to_group = True
		else:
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
		"moved_from_groups": moved_from_groups,
	}


@frappe.whitelist()
def unenroll_student(student, student_group=None, withdraw_program=False):
	"""Remove a student from a class (student_group) and/or fully withdraw them
	from their program for the year (cancels their Program Enrollment(s) and
	deactivates every class membership tied to them). At least one of
	student_group / withdraw_program must be given.
	"""
	withdraw_program = frappe.parse_json(withdraw_program) if isinstance(withdraw_program, str) else bool(withdraw_program)
	if not student_group and not withdraw_program:
		frappe.throw(_("Specify a class to remove the student from, or withdraw them from the program."))

	removed_from_group = False
	if student_group:
		frappe.has_permission("Student Group", ptype="write", throw=True)
		group = frappe.get_doc("Student Group", student_group)
		changed = False
		for row in group.students:
			if row.student == student and row.active:
				row.active = 0
				changed = True
		if changed:
			group.save()
			removed_from_group = True

	cancelled_enrollments = []
	if withdraw_program:
		frappe.has_permission("Program Enrollment", ptype="cancel", throw=True)
		frappe.has_permission("Student Group", ptype="write", throw=True)

		for enrollment_name in frappe.get_all(
			"Program Enrollment", filters={"student": student, "docstatus": 1}, pluck="name"
		):
			enrollment = frappe.get_doc("Program Enrollment", enrollment_name)
			enrollment.cancel()
			cancelled_enrollments.append(enrollment_name)

		for row in frappe.get_all(
			"Student Group Student",
			filters={"student": student, "parenttype": "Student Group", "active": 1},
			fields=["parent"],
		):
			group = frappe.get_doc("Student Group", row.parent)
			changed = False
			for r in group.students:
				if r.student == student and r.active:
					r.active = 0
					changed = True
			if changed:
				group.save()

	return {
		"removed_from_group": removed_from_group,
		"cancelled_enrollments": cancelled_enrollments,
	}


@frappe.whitelist()
def delete_student(student):
	frappe.has_permission("Student", ptype="delete", throw=True)

	if not frappe.db.exists("Student", student):
		frappe.throw(_("Student {0} not found.").format(student))

	billing_docs = frappe.get_all("Sales Invoice", filters={"student": student}, limit_page_length=1)
	if not billing_docs:
		customer = frappe.db.get_value("Student", student, "customer")
		if customer:
			billing_docs = frappe.get_all(
				"Payment Entry", filters={"party_type": "Customer", "party": customer}, limit_page_length=1
			)
	if billing_docs:
		frappe.throw(
			_(
				"{0} has billing history (invoices or payments) and cannot be deleted, "
				"to keep financial records intact. Disable the student instead if they've left the school."
			).format(student)
		)

	frappe.has_permission("Program Enrollment", ptype="delete", throw=True)

	doc = frappe.get_doc("Student", student)
	user_email = doc.student_email_id
	customer = doc.customer
	guardian_names = [g.guardian for g in doc.guardians]

	with as_administrator():
		for enrollment_name in frappe.get_all(
			"Program Enrollment", filters={"student": student}, pluck="name"
		):
			enrollment = frappe.get_doc("Program Enrollment", enrollment_name)
			if enrollment.docstatus == 1:
				enrollment.cancel()
			frappe.delete_doc("Program Enrollment", enrollment_name, ignore_permissions=True, force=True)

		for row in frappe.get_all(
			"Student Group Student", filters={"student": student, "parenttype": "Student Group"}, fields=["parent"]
		):
			group = frappe.get_doc("Student Group", row.parent)
			group.students = [s for s in group.students if s.student != student]
			group.save(ignore_permissions=True)

		frappe.delete_doc("Student", student, ignore_permissions=True, force=True)

		for guardian in guardian_names:
			other_students = frappe.get_all("Student Guardian", filters={"guardian": guardian}, limit_page_length=1)
			if not other_students and frappe.db.exists("Guardian", guardian):
				frappe.delete_doc("Guardian", guardian, ignore_permissions=True, force=True)

		if user_email and frappe.db.exists("User", user_email):
			frappe.delete_doc("User", user_email, ignore_permissions=True, force=True)

		if customer and frappe.db.exists("Customer", customer):
			frappe.delete_doc("Customer", customer, ignore_permissions=True, force=True)

	return {"deleted": student}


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
