frappe.provide("edupro_custom");

frappe.pages["fee-payment"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Record Fee Payment"),
		single_column: true,
	});

	new edupro_custom.FeePayment(page);
};

edupro_custom.FeePayment = class FeePayment {
	constructor(page) {
		this.page = page;
		this.fees_by_name = {};
		this.make();
	}

	make() {
		this.$body = $(`
			<div class="fee-payment-page">
				<div class="frappe-card" style="padding: 20px; margin-bottom: 20px;">
					<div class="student-fields row"></div>
					<div class="student-info text-muted small" style="margin-top: 8px;"></div>
				</div>
				<div class="frappe-card fees-card" style="padding: 20px; display: none;">
					<h5>${__("Outstanding Fees")}</h5>
					<table class="table table-bordered fees-table">
						<thead>
							<tr>
								<th style="width: 30px;"></th>
								<th>${__("Invoice")}</th>
								<th>${__("Fee Schedule")}</th>
								<th>${__("Due Date")}</th>
								<th class="text-right">${__("Outstanding")}</th>
								<th class="text-right" style="width: 140px;">${__("Amount to Pay")}</th>
							</tr>
						</thead>
						<tbody></tbody>
					</table>
					<div class="no-fees text-muted" style="display:none;">${__("No outstanding fees for this student.")}</div>
				</div>
				<div class="frappe-card payment-fields-card" style="padding: 20px; display: none;">
					<h5>${__("Payment Details")}</h5>
					<div class="payment-fields row"></div>
					<div style="margin-top: 15px;">
						<span class="total-amount-label h5"></span>
					</div>
					<button class="btn btn-primary btn-record-payment" style="margin-top: 15px;">
						${__("Record Payment & Print Receipt")}
					</button>
				</div>
			</div>
		`).appendTo(this.page.body);

		this.make_student_field();
		this.make_payment_fields();

		this.$body.find(".btn-record-payment").on("click", () => this.record_payment());
	}

	make_student_field() {
		this.student_group = new frappe.ui.FieldGroup({
			fields: [
				{
					fieldtype: "Link",
					fieldname: "student",
					label: __("Student"),
					options: "Student",
					reqd: 1,
					get_query: () => {
						return { filters: { enabled: 1 } };
					},
					change: () => {
						const student = this.student_group.get_value("student");
						if (student) {
							this.on_student_selected(student);
						} else {
							this.reset();
						}
					},
				},
			],
			body: this.$body.find(".student-fields"),
		});
		this.student_group.make();
	}

	make_payment_fields() {
		this.payment_group = new frappe.ui.FieldGroup({
			fields: [
				{
					fieldtype: "Select",
					fieldname: "mode_of_payment",
					label: __("Mode of Payment"),
					options: ["Cash", "Bank Transfer", "Ecocash"],
					default: "Cash",
					reqd: 1,
					change: () => this.toggle_reference_fields(),
				},
				{
					fieldtype: "Column Break",
				},
				{
					fieldtype: "Data",
					fieldname: "reference_no",
					label: __("Reference No (Transaction/Receipt ID)"),
				},
				{
					fieldtype: "Date",
					fieldname: "reference_date",
					label: __("Reference Date"),
					default: "Today",
				},
			],
			body: this.$body.find(".payment-fields"),
		});
		this.payment_group.make();
		this.toggle_reference_fields();
	}

	toggle_reference_fields() {
		const mode = this.payment_group.get_value("mode_of_payment");
		const needs_ref = mode && mode !== "Cash";
		this.payment_group.get_field("reference_no").toggle(needs_ref);
		this.payment_group.get_field("reference_date").toggle(needs_ref);
	}

	reset() {
		this.$body.find(".fees-card").hide();
		this.$body.find(".payment-fields-card").hide();
		this.$body.find(".student-info").text("");
		this.fees_by_name = {};
	}

	on_student_selected(student) {
		frappe.run_serially([
			() =>
				frappe.call({
					method: "edupro_custom.edupro_custom.api.fee_payment.get_student_info",
					args: { student },
				}),
			(r) => {
				const info = r.message || {};
				let text = info.student_name || "";
				if (info.program) text += ` · ${info.program}`;
				if (info.academic_year) text += ` · ${info.academic_year}`;
				this.$body.find(".student-info").text(text);
			},
			() =>
				frappe.call({
					method: "edupro_custom.edupro_custom.api.fee_payment.get_outstanding_fees",
					args: { student },
				}),
			(r) => this.render_fees(r.message || []),
		]);
	}

	render_fees(fees) {
		this.fees_by_name = {};
		const $tbody = this.$body.find(".fees-table tbody").empty();
		this.$body.find(".fees-card").show();

		if (!fees.length) {
			this.$body.find(".no-fees").show();
			this.$body.find(".fees-table").hide();
			this.$body.find(".payment-fields-card").hide();
			return;
		}
		this.$body.find(".no-fees").hide();
		this.$body.find(".fees-table").show();
		this.$body.find(".payment-fields-card").show();

		fees.forEach((fee) => {
			this.fees_by_name[fee.name] = fee;
			const $row = $(`
				<tr data-fee="${fee.name}">
					<td><input type="checkbox" class="fee-select"></td>
					<td>${frappe.utils.escape_html(fee.name)}</td>
					<td>${frappe.utils.escape_html(fee.fee_schedule || "")}</td>
					<td>${frappe.datetime.str_to_user(fee.due_date) || ""}</td>
					<td class="text-right">${format_currency(fee.outstanding_amount, fee.currency)}</td>
					<td class="text-right">
						<input type="number" class="form-control input-sm fee-amount text-right"
							value="${flt(fee.outstanding_amount)}" min="0" max="${flt(fee.outstanding_amount)}"
							step="0.01" disabled>
					</td>
				</tr>
			`);
			$tbody.append($row);
		});

		$tbody.find(".fee-select").on("change", (e) => {
			const $row = $(e.target).closest("tr");
			const checked = e.target.checked;
			$row.find(".fee-amount").prop("disabled", !checked);
			this.update_total();
		});
		$tbody.find(".fee-amount").on("input", () => this.update_total());
		this.update_total();
	}

	update_total() {
		let total = 0;
		this.$body.find(".fees-table tbody tr").each((_, row) => {
			const $row = $(row);
			if ($row.find(".fee-select").is(":checked")) {
				total += flt($row.find(".fee-amount").val());
			}
		});
		this.$body
			.find(".total-amount-label")
			.text(`${__("Total to Collect")}: ${format_currency(total)}`);
	}

	get_allocations() {
		const allocations = [];
		this.$body.find(".fees-table tbody tr").each((_, row) => {
			const $row = $(row);
			if ($row.find(".fee-select").is(":checked")) {
				const amount = flt($row.find(".fee-amount").val());
				if (amount > 0) {
					allocations.push({ fee: $row.attr("data-fee"), amount });
				}
			}
		});
		return allocations;
	}

	record_payment() {
		const student = this.student_group.get_value("student");
		if (!student) {
			frappe.msgprint(__("Please select a student."));
			return;
		}
		const allocations = this.get_allocations();
		if (!allocations.length) {
			frappe.msgprint(__("Select at least one fee and enter an amount to pay."));
			return;
		}
		const mode_of_payment = this.payment_group.get_value("mode_of_payment");
		const reference_no = this.payment_group.get_value("reference_no");
		const reference_date = this.payment_group.get_value("reference_date");

		if (mode_of_payment !== "Cash" && !reference_no) {
			frappe.msgprint(__("Reference No is required for {0} payments.", [mode_of_payment]));
			return;
		}

		frappe.confirm(
			__("Record this payment? This cannot be undone from this page."),
			() => {
				frappe.call({
					method: "edupro_custom.edupro_custom.api.fee_payment.record_payment",
					args: {
						student,
						mode_of_payment,
						allocations,
						reference_no,
						reference_date,
					},
					freeze: true,
					freeze_message: __("Recording payment..."),
					callback: (r) => {
						if (r.message && r.message.payment_entry) {
							frappe.show_alert({
								message: __("Payment recorded: {0}", [r.message.payment_entry]),
								indicator: "green",
							});
							this.print_receipt(r.message.payment_entry);
							this.reset();
							this.student_group.set_value("student", "");
						}
					},
				});
			}
		);
	}

	print_receipt(payment_entry) {
		const url = frappe.urllib.get_full_url(
			`/printview?doctype=Payment%20Entry&name=${encodeURIComponent(
				payment_entry
			)}&format=Fee%20Receipt&no_letterhead=0&trigger_print=1`
		);
		window.open(url, "_blank");
	}
};
