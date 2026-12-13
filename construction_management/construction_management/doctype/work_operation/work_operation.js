// Copyright (c) 2026, Friends ERP and contributors
// For license information, please see license.txt

(() => {
	const NS = "construction_management.construction_management.doctype.work_operation.work_operation";

	frappe.ui.form.on("Work Operation", {
		setup(frm) {
			frm.set_query("task", () => ({ filters: { is_group: 0 } }));
		},
		refresh(frm) {
			if (frm.doc.docstatus === 0) {
				frm.add_custom_button(__("Get Operations from CBD"), () => get_from_cbd(frm));
			}
			update_totals(frm);
		},
		task(frm) {
			update_totals(frm);
		},
		task_unit_rate(frm) {
			update_totals(frm);
		},
	});

	frappe.ui.form.on("Work Operation Item", {
		price_share: update_totals,
		is_support(frm, cdt, cdn) {
			const row = locals[cdt][cdn];
			if (row && row.is_support) frappe.model.set_value(cdt, cdn, "price_share", 0);
			update_totals(frm);
		},
		operations_remove: update_totals,
	});

	function update_totals(frm) {
		const total = (frm.doc.operations || []).reduce((sum, row) => sum + flt(row.price_share), 0);
		const rate = flt(frm.doc.task_unit_rate);
		frm.doc.total_price_share = flt(total, 2);
		frm.doc.remaining_price_share = rate ? flt(rate - total, 2) : 0;
		frm.refresh_field("total_price_share");
		frm.refresh_field("remaining_price_share");
		const field = frm.get_field("remaining_price_share");
		if (field && field.$wrapper) {
			const remaining = frm.doc.remaining_price_share;
			const color = Math.abs(remaining) < 0.01 ? "#15803d" : remaining < 0 ? "#b91c1c" : "#b45309";
			field.$wrapper.find(".control-value, .like-disabled-input").css({ color, "font-weight": 600 });
		}
	}

	function get_from_cbd(frm) {
		if (!frm.doc.task) {
			frappe.msgprint(__("Select the pay item first."));
			return;
		}
		const add = () =>
			frappe.call({ method: `${NS}.get_operations_from_cbd`, args: { task: frm.doc.task } }).then((r) => {
				frm.clear_table("operations");
				(r.message || []).forEach((row) => frm.add_child("operations", row));
				frm.refresh_field("operations");
				update_totals(frm);
				frappe.show_alert({
					message: __("Operations added from the CBD: rename them and adjust the price shares."),
					indicator: "green",
				});
			});
		if ((frm.doc.operations || []).length) {
			frappe.confirm(__("Replace the operations in the table with the CBD machinery lines?"), add);
		} else {
			add();
		}
	}
})();
