import time

import frappe

COMPANY = "Gresham Primary School"
RECEIVABLE_ACCOUNT = "Debtors - GPS"
COST_CENTER = "Main - GPS"
ACADEMIC_YEAR = "2026"
TERM_NAME = "2026 (Term 2)"
TERM_START = "2026-04-02"
TERM_END = "2026-07-01"
DUE_DATE = "2026-04-15"

PROGRAM_GROUPS = {
	"ECD A": ["ECD A A", "ECD A B", "ECD A C"],
	"ECD B": ["ECD B A", "ECD B B", "ecd b c"],
	"Grade 1": ["1 A", "1 B", "1 C", "1 D", "1 E", "1 F"],
	"Grade 2": ["2 A", "2 B", "2 C", "2 D", "2 E", "2 F"],
	"Grade 3": ["3 A", "3 B", "3 C", "3 D", "3 E", "3 F"],
	"Grade 4": ["4 A", "4 B", "4 C", "4 D", "4 E", "4 F"],
	"Grade 5": ["5 A", "5 B", "5 C", "5 D", "5 E", "5 F"],
	"Grade 6": ["6 A", "6 B", "6 C", "6 D", "6 E", "6 F"],
	"Grade 7": ["7 A", "7 B", "7 C", "7 D", "7 E", "7 F", "7 G"],
}

COMPONENTS = [
	("Tuition Fee", 10.0),
	("General Levy", 30.0),
	("Building Fund", 20.0),
]


def ensure_academic_term():
	if frappe.db.exists("Academic Term", TERM_NAME):
		print("Academic Term exists:", TERM_NAME)
		return
	doc = frappe.new_doc("Academic Term")
	doc.academic_year = ACADEMIC_YEAR
	doc.term_name = "Term 2"
	doc.title = TERM_NAME
	doc.term_start_date = TERM_START
	doc.term_end_date = TERM_END
	doc.insert(ignore_permissions=True)
	frappe.db.commit()
	print("Created Academic Term:", doc.name)


def create_fee_structures():
	names = {}
	for program in PROGRAM_GROUPS:
		existing = frappe.db.exists(
			"Fee Structure", {"program": program, "academic_term": TERM_NAME}
		)
		if existing:
			names[program] = existing
			continue
		doc = frappe.new_doc("Fee Structure")
		doc.program = program
		doc.academic_year = ACADEMIC_YEAR
		doc.academic_term = TERM_NAME
		doc.receivable_account = RECEIVABLE_ACCOUNT
		doc.cost_center = COST_CENTER
		doc.company = COMPANY
		for fees_category, amount in COMPONENTS:
			doc.append(
				"components", {"fees_category": fees_category, "item": fees_category, "amount": amount}
			)
		doc.insert(ignore_permissions=True)
		doc.submit()
		names[program] = doc.name
		print("Created Fee Structure", doc.name, "for", program)
	frappe.db.commit()
	return names


def create_fee_schedules(structure_by_program):
	names = {}
	for program, groups in PROGRAM_GROUPS.items():
		existing = frappe.db.exists(
			"Fee Schedule", {"program": program, "fee_structure": structure_by_program[program]}
		)
		if existing:
			names[program] = existing
			continue
		doc = frappe.new_doc("Fee Schedule")
		doc.fee_structure = structure_by_program[program]
		doc.program = program
		doc.academic_year = ACADEMIC_YEAR
		# academic_term intentionally left unset here: Fee Schedule's population query
		# (get_students) filters by Program Enrollment.academic_term when set, and most
		# enrollments are tagged "2026 (Term 1)" -- leaving it blank picks up everyone
		# currently enrolled. We tag the schedule with the correct term afterwards.
		doc.posting_date = TERM_START
		doc.due_date = DUE_DATE
		for fees_category, amount in COMPONENTS:
			doc.append(
				"components", {"fees_category": fees_category, "amount": amount, "total": amount}
			)
		for group in groups:
			doc.append("student_groups", {"student_group": group})
		doc.insert(ignore_permissions=True)
		doc.submit()
		names[program] = doc.name
		print("Created Fee Schedule", doc.name, "for", program, "grand_total", doc.grand_total)
	frappe.db.commit()
	return names


def trigger_generation(schedule_names):
	skipped_empty = []
	for program, name in schedule_names.items():
		doc = frappe.get_doc("Fee Schedule", name)
		if doc.status in ("Invoice Created", "In Process"):
			print("Skip (already", doc.status + "):", name)
			continue
		total_students = sum(int(d.total_students or 0) for d in doc.student_groups)
		if not total_students:
			print("SKIP (no students in any student group):", name, program)
			frappe.db.set_value("Fee Schedule", name, "status", "Failed")
			frappe.db.set_value(
				"Fee Schedule", name, "error_log", "No students found in linked Student Group(s)."
			)
			skipped_empty.append((program, name))
			continue
		try:
			doc.create_fees()
			print("Triggered create_fees for", name, program)
		except Exception as e:
			print("ERROR triggering create_fees for", name, program, "-", e)
	frappe.db.commit()
	return skipped_empty


def wait_for_completion(schedule_names, timeout_seconds=1800, poll_seconds=10):
	pending = set(schedule_names.values())
	elapsed = 0
	while pending and elapsed < timeout_seconds:
		time.sleep(poll_seconds)
		elapsed += poll_seconds
		frappe.db.commit()  # refresh read view
		still_pending = set()
		for name in pending:
			status = frappe.db.get_value("Fee Schedule", name, "status")
			if status in ("Invoice Created", "Failed"):
				print(name, "->", status)
			else:
				still_pending.add(name)
		pending = still_pending
		print(f"[{elapsed}s] {len(pending)} schedule(s) still processing...")
	return pending


def submit_draft_invoices(schedule_names):
	total_submitted = 0
	total_amount = 0.0
	failures = []
	for program, name in schedule_names.items():
		draft_invoices = frappe.get_all(
			"Sales Invoice", filters={"fee_schedule": name, "docstatus": 0}, pluck="name"
		)
		for inv_name in draft_invoices:
			try:
				inv = frappe.get_doc("Sales Invoice", inv_name)
				inv.submit()
				total_submitted += 1
				total_amount += inv.grand_total
			except Exception as e:
				failures.append((inv_name, str(e)))
		frappe.db.commit()
		print(program, "submitted", len(draft_invoices), "invoices")
	return total_submitted, total_amount, failures


def tag_schedules_with_term(schedule_names):
	for name in schedule_names.values():
		frappe.db.set_value("Fee Schedule", name, "academic_term", TERM_NAME)
	frappe.db.commit()


def run():
	ensure_academic_term()
	structures = create_fee_structures()
	schedules = create_fee_schedules(structures)
	skipped_empty = trigger_generation(schedules)
	pending = wait_for_completion(schedules)
	if pending:
		print("WARNING: still pending after timeout:", pending)

	failed = [
		n for n in schedules.values() if frappe.db.get_value("Fee Schedule", n, "status") == "Failed"
	]
	if failed:
		for n in failed:
			print("FAILED schedule", n, "error_log:", frappe.db.get_value("Fee Schedule", n, "error_log"))

	submitted, amount, failures = submit_draft_invoices(schedules)
	tag_schedules_with_term(schedules)

	print("=" * 40)
	print("Academic Term:", TERM_NAME)
	print("Fee Structures created/reused:", len(structures))
	print("Fee Schedules created/reused:", len(schedules))
	print("Skipped (no roster):", skipped_empty)
	print("Failed schedules:", failed)
	print("Invoices submitted this run:", submitted, "total amount", amount)
	print("Invoice submit failures:", failures[:10], "..." if len(failures) > 10 else "")

	total_invoices = frappe.db.count(
		"Sales Invoice", {"fee_schedule": ["in", list(schedules.values())]}
	)
	total_submitted_all = frappe.db.count(
		"Sales Invoice", {"fee_schedule": ["in", list(schedules.values())], "docstatus": 1}
	)
	print("Total Term 2 invoices:", total_invoices, "submitted:", total_submitted_all)
