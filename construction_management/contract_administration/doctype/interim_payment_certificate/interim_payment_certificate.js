// Copyright (c) 2026, Friends ERP and contributors
// For license information, please see license.txt

(() => {
	// Row amounts update live; the bill summary and the payment summary are rebuilt on save
	// (server side, where the previous IPC is read).
	frappe.ui.form.on("Interim Payment Certificate", {
		setup(frm) {
			frm.set_query("task", "items", () => ({
				filters: { project: frm.doc.project, is_group: 0 },
			}));
			frm.set_query("task", "measurements", () => {
				const tasks = (frm.doc.items || []).map((row) => row.task).filter(Boolean);
				return { filters: [["name", "in", tasks.length ? tasks : ["__none__"]]] };
			});
		},
		refresh(frm) {
			if (frm.doc.docstatus === 0) {
				frm.add_custom_button(__("Get Quantities from Daily Monitoring"), () => get_items(frm));
			}
			if (frm.doc.docstatus === 0 && frm.doc.__unsaved && (frm.doc.items || []).length) {
				frm.dashboard.set_headline(__("Save to update the Summary of Bills and the Payment Summary."));
			}
		},
		project(frm) {
			if (frm.doc.project && !(frm.doc.items || []).length && frm.doc.from_date && frm.doc.to_date) {
				get_items(frm);
			}
		},
	});

	frappe.ui.form.on("IPC Item", {
		this_qty: recalc_item,
		rate: recalc_item,
	});

	frappe.ui.form.on("IPC Measurement", {
		number: recalc_measurement,
		length: recalc_measurement,
		width: recalc_measurement,
		depth: recalc_measurement,
		factor: recalc_measurement,
		quantity(frm, cdt, cdn) {
			apply_measurements(frm, locals[cdt][cdn].task);
		},
		task(frm, cdt, cdn) {
			apply_measurements(frm, locals[cdt][cdn].task);
		},
		measurements_remove(frm) {
			(frm.doc.items || []).forEach((row) => {
				if (row.measured) apply_measurements(frm, row.task);
			});
		},
	});

	function get_items(frm) {
		if (!frm.doc.project || !frm.doc.from_date || !frm.doc.to_date) {
			frappe.msgprint(__("Select the project and the period first."));
			return;
		}
		const run = () =>
			frm.call({ doc: frm.doc, method: "get_items", freeze: true }).then((r) => {
				frm.dirty();
				frm.refresh_fields();
				frappe.show_alert({
					message: __("{0} pay items loaded. Edit This Period Qty where the measured qty differs.", [r.message || 0]),
					indicator: "green",
				});
			});
		if ((frm.doc.items || []).some((row) => flt(row.this_qty) !== flt(row.dm_qty) && !row.measured)) {
			frappe.confirm(
				__("This resets This Period Qty to the Daily Monitoring qty, also where you edited it. Continue?"),
				run
			);
		} else {
			run();
		}
	}

	function recalc_item(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		const rate = flt(row.rate);
		row.to_date_qty = flt(flt(row.previous_qty) + flt(row.this_qty), 4);
		row.contract_amount = flt(flt(row.contract_qty) * rate, 2);
		row.previous_amount = flt(flt(row.previous_qty) * rate, 2);
		row.this_amount = flt(flt(row.this_qty) * rate, 2);
		row.to_date_amount = flt(row.previous_amount + row.this_amount, 2);
		row.remaining_amount = flt(row.contract_amount - row.to_date_amount, 2);
		row.progress_pct = flt(row.contract_qty) ? flt((row.to_date_qty / flt(row.contract_qty)) * 100, 2) : 0;
		frm.refresh_field("items");
	}

	function recalc_measurement(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		const dims = [row.length, row.width, row.depth].map(flt).filter((value) => value);
		if (dims.length) {
			let qty = (flt(row.number) || 1) * (flt(row.factor) || 1);
			dims.forEach((value) => (qty *= value));
			row.quantity = flt(qty, 4);
			frm.refresh_field("measurements");
		}
		apply_measurements(frm, row.task);
	}

	function apply_measurements(frm, task) {
		if (!task) return;
		const rows = (frm.doc.measurements || []).filter((row) => row.task === task);
		const item = (frm.doc.items || []).find((row) => row.task === task);
		if (!item) return;
		if (rows.length) {
			item.this_qty = flt(rows.reduce((sum, row) => sum + flt(row.quantity), 0), 4);
			item.measured = 1;
		} else {
			item.measured = 0;
		}
		recalc_item(frm, item.doctype, item.name);
	}
})();
