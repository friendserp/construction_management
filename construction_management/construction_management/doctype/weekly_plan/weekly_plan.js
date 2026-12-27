// Copyright (c) 2026, Friends ERP and contributors
// For license information, please see license.txt

(function () {
const NS =
	"construction_management.construction_management.doctype.weekly_plan.weekly_plan";

const WEEKDAY_LABELS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const DAY_TYPE_RANK = { Sunday: 4, Holiday: 3, "Rainy Day": 2, "Holiday Leave": 1 };

const MPC_BORDER = "var(--border-color,#d1d8dd)";
const MPC_HEAD_BG = "var(--subtle-fg,#f4f5f6)";
const MPC_TH = `padding:6px 8px;border:1px solid ${MPC_BORDER};background:${MPC_HEAD_BG};font-weight:600;color:var(--text-color,#1f272e);`;
const MPC_LABEL = `padding:6px 10px;border:1px solid ${MPC_BORDER};background:${MPC_HEAD_BG};font-weight:600;color:var(--text-color,#1f272e);white-space:nowrap;text-align:left;`;
const MPC_TD = `padding:5px 8px;border:1px solid ${MPC_BORDER};color:var(--text-color,#1f272e);`;
const MPC_TOTAL = `padding:5px 10px;border:1px solid ${MPC_BORDER};background:${MPC_HEAD_BG};font-weight:700;text-align:right;`;
const DIS_TH = `padding:6px 8px;border:1px solid #e2e8f0;background:#f1f5f9;font-weight:600;text-align:center;`;
const DIS_TD = "padding:4px 6px;border:1px solid #eef2f7;white-space:nowrap;";
const DIS_TF = "padding:5px 6px;border:1px solid #e2e8f0;background:#f8fafc;font-weight:600;";

const WEEK_DETAIL_FIELDS = [
	"activity",
	"activity_name",
	"uom",
	"rate",
	"amount",
	"planned_amount",
	"quantity",
	"up_to_end_of_previous_month_executed",
	"remaining_planned_qty",
	"planned",
	"this_month_executed",
	"duration",
	"planned_day",
	"productivity",
	"start_date",
	"end_date",
	"to_date_executed",
];

const DAILY_WORKLOAD_FIELDS = [
	"task_id",
	"uom",
	"task_name",
	"planned",
	"start_date",
	"end_date",
	"rate",
].concat(Array.from({ length: 7 }, (_, i) => `day_${i + 1}`));

const DAILY_CASHFLOW_FIELDS = [
	"task_id",
	"task_name",
	"planned_amount",
	"uom",
	"start_date",
	"end_date",
].concat(Array.from({ length: 7 }, (_, i) => `day_${i + 1}`));

const MACH_WL_FIELDS = ["task_id","task_name","id_mac","plate_no","qty","rental_rate","start_date","end_date","standard","utilization","equipment_hour"].concat(Array.from({length:7},(_,i)=>`day_${i+1}`));

const DAYS7 = Array.from({ length: 7 }, (_, i) => `day_${i + 1}`);
const MP_SCHED_FIELDS = [
	"task_id", "task_name", "id_map", "job_title", "qty", "uf", "hourly_output", "qty_task",
	"task_duration_in_hour", "working_hour", "rental_rate", "total_hourly_cost", "total_cost",
];
const MAT_SCHED_FIELDS = [
	"task_id", "task_name", "id_mat", "item1", "uom", "consumption_per_unit", "qty_task", "qty",
	"unit_rate", "total_cost",
];
const MP_WL_FIELDS = ["task_id", "task_name", "id_map", "job_title", "qty", "rate", "total_cost"].concat(DAYS7);
const MP_CF_FIELDS = ["task_id", "task_name", "id_map", "job_title", "total_cost"].concat(DAYS7);
const MAT_WL_FIELDS = ["task_id", "task_name", "id_mat", "item1", "uom", "qty", "total_cost"].concat(DAYS7);
const MAT_CF_FIELDS = ["task_id", "task_name", "id_mat", "item1", "uom", "total_cost"].concat(DAYS7);
const WEEK_TASK_TABLES = [
	"daily_task_machinery_scheduling", "daily_task_manpower_scheduling", "daily_task_material_scheduling",
	"daily_task_workload", "daily_task_cashflow", "daily_machinery_workload",
	"daily_manpower_workload", "daily_manpower_cashflow", "daily_material_workload", "daily_material_cashflow",
];

function wp_hours_per_day(frm) {
	return flt(frm.doc.working_hour_per_day) || 8;
}

function wp_planned_by_task(frm) {
	const planned = {};
	(frm.doc.weekly_plan_detail || []).forEach((d) => {
		if (d.activity) planned[d.activity] = flt(planned[d.activity]) + flt(d.planned);
	});
	return planned;
}

// WPR-2: mirrors calc_manpower_row / calc_material_row in weekly_plan.py.
function calc_manpower_sched(row, planned_qty) {
	row.qty_task = flt(planned_qty);
	const output = flt(row.hourly_output);
	if (output > 0) row.task_duration_in_hour = flt(flt(planned_qty) / output, 4);
	const hours = flt(row.task_duration_in_hour);
	const workers = flt(row.qty) * (flt(row.uf) || 1);
	row.total_hourly_cost = flt(workers * flt(row.rental_rate), 4);
	row.working_hour = flt(workers * hours, 4);
	row.total_cost = flt(row.total_hourly_cost * hours, 2);
}

function calc_material_sched(row, planned_qty) {
	row.qty_task = flt(planned_qty);
	if (row.consumption_per_unit !== undefined && row.consumption_per_unit !== null && row.consumption_per_unit !== "") {
		row.qty = flt(flt(planned_qty) * flt(row.consumption_per_unit), 4);
	}
	row.total_cost = flt(flt(row.qty) * flt(row.unit_rate), 2);
}

function recalc_resource_rows(frm, task_id) {
	const planned = wp_planned_by_task(frm);
	(frm.doc.daily_task_manpower_scheduling || []).forEach((r) => {
		if (!task_id || r.task_id === task_id) calc_manpower_sched(r, planned[r.task_id]);
	});
	(frm.doc.daily_task_material_scheduling || []).forEach((r) => {
		if (!task_id || r.task_id === task_id) calc_material_sched(r, planned[r.task_id]);
	});
	frm.refresh_field("daily_task_manpower_scheduling");
	frm.refresh_field("daily_task_material_scheduling");
}

// One debounced redistribution for any burst of edits (many rows, typing).
function schedule_plan_reload(frm) {
	clearTimeout(frm.__wp_reload_timer);
	frm.__wp_reload_timer = setTimeout(() => {
		if (frm.doc.docstatus === 0 && !frm.is_new() && frm.doc.start_date && frm.doc.end_date) {
			load_weekly_plan(frm, true, true);
		}
	}, 600);
}

function schedule_resource_reload(frm) {
	render_wp_resources(frm);
	if (frm.doc.name && !frm.is_new() && frm.doc.start_date && frm.doc.end_date) {
		schedule_plan_reload(frm);
	}
}

function get_weekly_resources(frm) {
	if (!(frm.doc.weekly_plan_detail || []).length) {
		frappe.msgprint(__("Add tasks in the Tasks tab first."));
		return;
	}
	const run = () =>
		frappe
			.call({
				method: `${NS}.get_weekly_resources`,
				args: {
					detail: JSON.stringify(wp_rows(frm.doc.weekly_plan_detail, ["activity", "planned"])),
					working_hour_per_day: wp_hours_per_day(frm),
				},
				freeze: true,
				freeze_message: __("Loading manpower and material from the tasks..."),
			})
			.then((r) => {
				const data = r.message || {};
				fill_table(frm, "daily_task_manpower_scheduling", data.manpower, MP_SCHED_FIELDS);
				fill_table(frm, "daily_task_material_scheduling", data.material, MAT_SCHED_FIELDS);
				frm.dirty();
				render_wp_resources(frm);
				if ((data.missing || []).length) {
					frappe.msgprint({
						title: __("Some tasks need attention"),
						indicator: "orange",
						message: __("No resource data (Task resource tables or Cost Break Down) for:") +
							"<br>" + data.missing.map((m) => frappe.utils.escape_html(m)).join("<br>"),
					});
				}
				if (frm.doc.name && !frm.is_new() && frm.doc.start_date && frm.doc.end_date) {
					load_weekly_plan(frm, false, true);
				}
			});
	const has_rows = (frm.doc.daily_task_manpower_scheduling || []).length ||
		(frm.doc.daily_task_material_scheduling || []).length;
	if (has_rows) {
		frappe.confirm(__("Replace the current manpower and material rows with values from the tasks?"), run);
	} else {
		run();
	}
}

// Add many pay items at once: pick from the project's BOQ, typing the planned qty per row.
function open_task_picker(frm) {
	if (!frm.doc.project) {
		frappe.msgprint(__("Select the Project first."));
		return;
	}
	frappe.call({
		method: `${NS}.get_task_picker`,
		args: { project: frm.doc.project, start_date: frm.doc.start_date || null },
		freeze: true,
		freeze_message: __("Loading pay items..."),
	}).then((r) => {
		const data = r.message || {};
		const in_plan = new Set(wp_detail_task_names(frm));
		const tasks = (data.tasks || []).filter((t) => !in_plan.has(t.task));
		if (!tasks.length) {
			frappe.msgprint(__("Every pay item of {0} is already in this plan.", [frm.doc.project]));
			return;
		}
		const bill_label = {};
		(data.bills || []).forEach((b) => (bill_label[b.name] = b.label));
		const picked = {}; // task -> planned qty ("" when ticked without a qty)

		const d = new frappe.ui.Dialog({
			title: __("Add Tasks to the Weekly Plan"),
			size: "extra-large",
			fields: [
				{ fieldname: "search", fieldtype: "Data", label: __("Search"), placeholder: __("Pay item no. or description") },
				{ fieldtype: "Column Break" },
				{
					fieldname: "bill", fieldtype: "Select", label: __("Bill"),
					options: [""].concat((data.bills || []).map((b) => b.label)).join("\n"),
				},
				{ fieldtype: "Column Break" },
				{ fieldname: "only_remaining", fieldtype: "Check", label: __("Hide completed pay items"), default: 1 },
				{ fieldtype: "Section Break" },
				{ fieldname: "table", fieldtype: "HTML" },
			],
			primary_action_label: __("Add Selected"),
			primary_action() {
				const chosen = tasks.filter((t) => t.task in picked);
				if (!chosen.length) {
					frappe.msgprint(__("Tick at least one pay item, or type its planned qty."));
					return;
				}
				chosen.forEach((t) => {
					const planned = flt(picked[t.task]);
					frm.add_child("weekly_plan_detail", {
						activity: t.task,
						activity_name: t.subject,
						uom: t.unit,
						quantity: t.contract_qty,
						rate: t.rate,
						to_date_executed: t.executed,
						remaining_planned_qty: t.remaining,
						planned: planned,
						planned_amount: flt(planned * t.rate, 2),
					});
				});
				frm.refresh_field("weekly_plan_detail");
				recalc_resource_rows(frm);
				frm.dirty();
				schedule_plan_reload(frm);
				d.hide();
				const no_qty = chosen.filter((t) => !flt(picked[t.task])).length;
				frappe.show_alert({
					message: __("{0} pay items added.", [chosen.length]) +
						(no_qty ? " " + __("{0} have no planned qty yet.", [no_qty]) : ""),
					indicator: no_qty ? "orange" : "green",
				}, 7);
				if (!(frm.doc.daily_task_manpower_scheduling || []).length && !(frm.doc.daily_task_material_scheduling || []).length) {
					frappe.confirm(__("Load manpower and material for these pay items from their Cost Break Down?"),
						() => get_weekly_resources(frm));
				} else {
					frappe.show_alert({ message: __("Use Resources → Get Manpower & Material to add their crews and materials."), indicator: "blue" }, 9);
				}
			},
		});

		const fmt = (v, p) => (flt(v) ? format_number(flt(v), null, p === undefined ? 2 : p) : "");
		const visible = () => {
			const q = (d.get_value("search") || "").toLowerCase().trim();
			const bill = d.get_value("bill") || "";
			const only_remaining = d.get_value("only_remaining");
			return tasks.filter((t) =>
				(!bill || bill_label[t.bill] === bill) &&
				(!only_remaining || t.remaining > 0 || !t.contract_qty) &&
				(!q || (t.pay_item_no + " " + t.subject).toLowerCase().includes(q)));
		};
		const render = () => {
			const rows = visible();
			let last_bill = null;
			const body = rows.map((t) => {
				let head = "";
				if (t.bill !== last_bill) {
					last_bill = t.bill;
					head = `<tr><td colspan="8" style="background:var(--subtle-fg);font-weight:600;padding:4px 8px">${frappe.utils.escape_html(bill_label[t.bill] || __("No bill"))}</td></tr>`;
				}
				const on = t.task in picked;
				const tags = (t.has_operations ? `<span class="indicator-pill blue" style="margin-left:4px">${__("operations")}</span>` : "") +
					(!t.has_cbd ? `<span class="indicator-pill gray" style="margin-left:4px">${__("no CBD")}</span>` : "");
				return head + `<tr data-task="${t.task}">
					<td style="text-align:center"><input type="checkbox" class="wp-pick" ${on ? "checked" : ""}></td>
					<td style="white-space:nowrap">${frappe.utils.escape_html(t.pay_item_no)}</td>
					<td>${frappe.utils.escape_html(t.subject)}${tags}</td>
					<td>${frappe.utils.escape_html(t.unit)}</td>
					<td style="text-align:right">${fmt(t.contract_qty)}</td>
					<td style="text-align:right">${fmt(t.executed)}</td>
					<td style="text-align:right">${fmt(t.remaining)}</td>
					<td><input type="number" min="0" step="any" class="form-control input-xs wp-qty" style="width:110px" value="${on && picked[t.task] !== "" ? picked[t.task] : ""}"></td>
				</tr>`;
			}).join("");
			const count = Object.keys(picked).length;
			d.fields_dict.table.$wrapper.html(`
				<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
					<label style="margin:0"><input type="checkbox" class="wp-pick-all"> ${__("Select all shown")} (${rows.length})</label>
					<span class="text-muted">${__("{0} selected", [count])}</span>
				</div>
				<div style="max-height:55vh;overflow:auto;border:1px solid var(--border-color);border-radius:6px">
				<table class="table table-sm table-hover" style="margin:0;font-size:12px">
					<thead style="position:sticky;top:0;background:var(--card-bg);z-index:1"><tr>
						<th></th><th>${__("Pay Item")}</th><th>${__("Description")}</th><th>${__("Unit")}</th>
						<th style="text-align:right">${__("Contract Qty")}</th><th style="text-align:right">${__("Done to Date")}</th>
						<th style="text-align:right">${__("Remaining")}</th><th>${__("Planned this Week")}</th>
					</tr></thead>
					<tbody>${body || `<tr><td colspan="8" class="text-muted text-center">${__("No pay items match.")}</td></tr>`}</tbody>
				</table></div>`);
			const $w = d.fields_dict.table.$wrapper;
			$w.find(".wp-pick").on("change", function () {
				const task = $(this).closest("tr").attr("data-task");
				if (this.checked) picked[task] = $(this).closest("tr").find(".wp-qty").val() || "";
				else delete picked[task];
				$w.find(".text-muted").first().text(__("{0} selected", [Object.keys(picked).length]));
			});
			$w.find(".wp-qty").on("input", function () {
				const $tr = $(this).closest("tr");
				const task = $tr.attr("data-task");
				const val = $(this).val();
				if (val !== "" && flt(val) > 0) {
					picked[task] = val;
					$tr.find(".wp-pick").prop("checked", true);
				} else if (task in picked) {
					picked[task] = "";
				}
				$w.find(".text-muted").first().text(__("{0} selected", [Object.keys(picked).length]));
			});
			$w.find(".wp-pick-all").on("change", function () {
				const on = this.checked;
				rows.forEach((t) => {
					if (on && !(t.task in picked)) picked[t.task] = "";
					if (!on) delete picked[t.task];
				});
				render();
			});
		};
		["search", "bill", "only_remaining"].forEach((f) => {
			d.fields_dict[f].$input.on(f === "search" ? "input" : "change", frappe.utils.debounce(render, 200));
		});
		d.show();
		render();
	});
}

function wp_detail_task_names(frm) {
	return (frm.doc.weekly_plan_detail || []).map(d => d.activity).filter(Boolean);
}

frappe.ui.form.on("Weekly Plan", {

	working_hour_per_day(frm) {
		render_wp_calendar_matrix(frm);
		schedule_resource_reload(frm);
	},

	project(frm) {
		if (!frm.doc.project) {
			frm.set_value({ client: "", consultant: "" });
			return;
		}
		frappe.db.get_value("Project", frm.doc.project, ["customer"]).then((r) => {
			if (r && r.message) {
				frm.set_value("client", r.message.customer || frm.doc.client || "");
			}
		});
		frappe.db.get_list("Master Plan", {
			filters: { project: frm.doc.project },
			fields: ["name", "consultant"],
			limit: 1,
			order_by: "modified desc",
		}).then((rows) => {
			if (rows && rows.length && rows[0].consultant) {
				frm.set_value("consultant", rows[0].consultant);
			}
		});
	},
	weekly_plan_detail_add(frm) {},
	weekly_plan_detail_remove(frm) {},

	start_date(frm) {
		// WP-1: a Weekly Plan holds day_1..day_7 only; default/clamp the End Date.
		if (frm.doc.start_date) {
			const max_end = frappe.datetime.add_days(frm.doc.start_date, 6);
			if (!frm.doc.end_date || frm.doc.end_date > max_end || frm.doc.end_date < frm.doc.start_date) {
				frm.set_value("end_date", max_end);
				return; // end_date handler re-renders and reloads
			}
		}
		render_wp_calendar_matrix(frm);
		if (frm.doc.name && !frm.is_new() && frm.doc.end_date) schedule_plan_reload(frm);
	},
	end_date(frm) {
		if (frm.doc.start_date && frm.doc.end_date) {
			const max_end = frappe.datetime.add_days(frm.doc.start_date, 6);
			if (frm.doc.end_date > max_end) {
				frappe.msgprint(__("A Weekly Plan can cover at most 7 days. End Date set to {0}.", [max_end]));
				frm.set_value("end_date", max_end);
				return;
			}
		}
		render_wp_calendar_matrix(frm);
		if (frm.doc.name && !frm.is_new() && frm.doc.start_date) schedule_plan_reload(frm);
		if (frm.is_new() && frm.doc.start_date && frm.doc.end_date && !(frm.doc.holiday || []).length) {
			load_holiday_rows(frm, false);
		}
	},
	holiday_list(frm) {
		if (frm.doc.start_date && frm.doc.end_date) load_holiday_rows(frm, true);
	},
	after_save(frm) {
		// The server rebuilt the day tables while saving; refresh renders them.
	},

	refresh(frm) {
		if (frm.doc.docstatus === 0 && frm.fields_dict.holiday) {
			frm.fields_dict.holiday.grid.add_custom_button(__("Load Holidays & Sundays"), () =>
				load_holiday_rows(frm, true)
			);
		}
		const allowed = () => wp_detail_task_names(frm);
		frm.set_query("activity", "weekly_plan_detail", function () {
			return {};
		});
		// WPR-5: every resource table may only use the tasks planned this week.
		WEEK_TASK_TABLES.forEach((tbl) => {
			frm.set_query("task_id", tbl, function () {
				const names = allowed();
				return names.length ? {"filters": [["name", "in", names]]} : {"filters": [["name", "=", "__none__"]]};
			});
		});
		// XL-1: a machine works on one operation of its pay item.
		frm.set_query("operation", "daily_task_machinery_scheduling", (doc, cdt, cdn) => {
			const row = locals[cdt][cdn] || {};
			return {
				query: "construction_management.construction_management.doctype.work_operation.work_operation.operation_query",
				filters: row.task_id ? { task: row.task_id } : { project: doc.project },
			};
		});
		if (frm.doc.docstatus === 0) {
			frm.add_custom_button(__("Add Tasks"), () => open_task_picker(frm));
			frm.add_custom_button(__("Get Manpower & Material"), () => get_weekly_resources(frm), __("Resources"));
		}
		// The grid keeps one button per label, so this is safe on every refresh.
		const detail_grid = frm.fields_dict.weekly_plan_detail && frm.fields_dict.weekly_plan_detail.grid;
		if (detail_grid) {
			detail_grid
				.add_custom_button(__("Add Multiple Tasks"), () => open_task_picker(frm))
				.toggleClass("hidden", frm.doc.docstatus !== 0);
		}
		render_wp_resources(frm);
		load_wp_progress(frm);
		if (!frm.is_new()) {
			frm.add_custom_button(__("Plan vs Actual Report"), () =>
				frappe.set_route("query-report", "Weekly Plan vs Actual", { weekly_plan: frm.doc.name }), __("Progress"));
			frm.add_custom_button(__("Refresh Progress"), () => load_wp_progress(frm), __("Progress"));
		}
		if (!frm.doc.start_date || !frm.doc.end_date) {
			frm.dashboard.set_headline(__("Set Start/End dates, add Tasks in Tasks tab."));
			render_placeholder(frm, "wp_calendar_html", __("Set Start Date and End Date."));
			render_placeholder(frm, "wp_distribution_html", __("Set dates and add Tasks."));
		} else {
			frm.dashboard.set_headline(__("Weekly Plan: {0} → {1}", [frm.doc.start_date, frm.doc.end_date]));
			render_wp_calendar_matrix(frm);
			build_equipment_workload_from_sched(frm);
			render_wp_equipment(frm);
			render_wp_distribution(frm);
			if (frm.doc.name && !frm.is_new()) {
				load_weekly_plan(frm, true, false);
			}
		}
		if (frm.fields_dict.weekly_plan_detail && frm.fields_dict.weekly_plan_detail.grid) {
			frm.fields_dict.weekly_plan_detail.grid.wrapper.off('change.wpdetail').on('change.wpdetail', 'input, select', () => {
				if (frm.doc.name && !frm.is_new() && frm.doc.start_date && frm.doc.end_date) {
					schedule_plan_reload(frm);
				}
			});
		}
	},
});

function fetch_weekly_plan(frm, silent) {
	if (!frm.doc.start_date || !frm.doc.end_date) {
		frappe.msgprint(__("Please set the Start Date and End Date."));
		return Promise.resolve(null);
	}
	return frappe
		.call({
			method: `${NS}.get_weekly_plan_data`,
			args: {
				monthly_plan: null,
				start_date: frm.doc.start_date,
				end_date: frm.doc.end_date,
				weekly_plan: frm.is_new() ? null : frm.doc.name,
				// WP-2: send the live (possibly unsaved) rows so the server does not
				// recompute from the stale saved copy and overwrite the user's edits.
				detail: JSON.stringify(wp_rows(frm.doc.weekly_plan_detail, [
					"activity", "activity_name", "uom", "planned", "rate", "planned_amount",
				])),
				holidays: JSON.stringify(wp_rows(frm.doc.holiday, [
					"day_type", "holiday_name", "from_date", "to_date", "total", "month",
				])),
				holidays_from_table: cint(frm.doc.holidays_from_table),
				machinery: JSON.stringify(wp_rows(frm.doc.daily_task_machinery_scheduling, [
					"task_id", "task_name", "id_mac", "plate_no", "standard", "utilization",
					"qty_task", "equipment_hour", "rental_rate",
				])),
				manpower: JSON.stringify(wp_rows(frm.doc.daily_task_manpower_scheduling, MP_SCHED_FIELDS)),
				material: JSON.stringify(wp_rows(frm.doc.daily_task_material_scheduling, MAT_SCHED_FIELDS)),
				working_hour_per_day: wp_hours_per_day(frm),
				// keep the planner's typed day split for rows whose total did not change
				day_tables: JSON.stringify(Object.fromEntries(DAY_TABLES.map((t) => [
					t.table, wp_rows(frm.doc[t.table], t.keys.concat([t.total], DAYS7)),
				]))),
			},
			freeze: !silent,
			freeze_message: __("Distributing tasks across the selected days..."),
		})
		.then((r) => r.message || null);
}

function render_weekly_plan(frm) {
	render_wp_calendar_matrix(frm);
	render_wp_distribution(frm);
	render_wp_resources(frm);
}

// force: redistribute from the server and rewrite the day tables (only after the user edits).
// Otherwise just render what the document holds: the server rebuilds the day tables on save, so
// opening or saving a plan never rewrites them (that marked it "Not Saved" again).
function load_weekly_plan(frm, silent, force) {
	if (!force) {
		render_weekly_plan(frm);
		return;
	}
	const seq = (frm.__wp_load_seq = (frm.__wp_load_seq || 0) + 1);
	fetch_weekly_plan(frm, silent).then((data) => {
		if (!data || seq !== frm.__wp_load_seq || frm.doc.docstatus !== 0) return;
		if (force) apply_weekly_calendar(frm, data.calendar || {});
		fill_table(frm, "daily_task_workload", data.workload, DAILY_WORKLOAD_FIELDS);
		fill_table(frm, "daily_task_cashflow", data.cashflow, DAILY_CASHFLOW_FIELDS);
		if (data.machinery_workload) fill_table(frm, "daily_machinery_workload", data.machinery_workload, MACH_WL_FIELDS);
		// WPR-6: manpower / material distributions are always derived from the scheduling rows.
		if (data.manpower_workload) {
			fill_table(frm, "daily_manpower_workload", data.manpower_workload, MP_WL_FIELDS);
			frm.clear_table("daily_manpower_cashflow"); // manpower cost is shown in the HTML summary
			fill_table(frm, "daily_material_workload", data.material_workload, MAT_WL_FIELDS);
			fill_table(frm, "daily_material_cashflow", data.material_cashflow, MAT_CF_FIELDS);
			// daily_machinery_cashflow removed (html view)
		}
		render_wp_calendar_matrix(frm);
		render_wp_distribution(frm);
		render_wp_resources(frm);
		if (!silent && force) {
			frm.dirty();
			frappe.show_alert({
				message: __("{0} task(s) planned for this week", [(data.workload || []).length]),
				indicator: "green",
			});
		}
	});
}

function wp_rows(rows, fields) {
	return (rows || []).map((row) => {
		const out = {};
		fields.forEach((f) => {
			if (row[f] !== undefined && row[f] !== null && row[f] !== "") out[f] = row[f];
		});
		return out;
	});
}

function apply_weekly_calendar(frm, calendar) {
	if (!calendar) return;
	// WP-2: the holiday table is user input. The server only echoes it back, so never
	// clear and rebuild it here (that used to drop unsaved holiday edits). Only fill it
	// when it is empty and the server supplied rows.
	if ((frm.doc.holiday || []).length) return;
	if (calendar.holiday_rows && calendar.holiday_rows.length) {
		frm.clear_table("holiday");
		(calendar.holiday_rows || []).forEach((h) => {
			const row = frm.add_child("holiday");
			row.day_type = h.day_type;
			row.holiday_name = h.holiday_name;
			row.from_date = h.from_date;
			row.to_date = h.to_date;
			row.total = h.total;
			row.month = h.month;
		});
		frm.refresh_field("holiday");
	}
}

function fill_table(frm, table, rows, fields) {
	frm.clear_table(table);
	(rows || []).forEach((r) => {
		const child = frm.add_child(table);
		fields.forEach((f) => {
			if (r[f] !== undefined && r[f] !== null) child[f] = r[f];
		});
	});
	frm.refresh_field(table);
}

// ---------------------------------------------------------------------------
// Working calendar matrix (same look as the Master Plan)
// ---------------------------------------------------------------------------
function render_placeholder(frm, fieldname, text) {
	const field = frm.get_field(fieldname);
	if (field && field.$wrapper) field.$wrapper.html(placeholder_html(text));
}

function render_wp_calendar_matrix(frm) {
	const field = frm.get_field("wp_calendar_html");
	if (!field || !field.$wrapper) return;

	if (!frm.doc.start_date || !frm.doc.end_date) {
		render_placeholder(frm, "wp_calendar_html", __("Choose dates."));
		frm.set_value("available_hours", 0);
		return;
	}

	const days = period_days(frm.doc.start_date, frm.doc.end_date);
	if (!days.length) {
		render_placeholder(frm, "wp_calendar_html", __("No days in the selected window."));
		frm.set_value("available_hours", 0);
		return;
	}

	const types = day_type_map(frm.doc.holiday);
	const esc = frappe.utils.escape_html;

	const head =
		`<th style="${MPC_TH}text-align:left">${__("Day")}</th>` +
		days
			.map(
				(d) =>
					`<th style="${MPC_TH}text-align:center;min-width:60px">${d.day} ${esc(
						d.date
					)}<div style="font-size:10px;color:var(--text-muted,#8d99a6);font-weight:400">${
						WEEKDAY_LABELS[d.weekday]
					}</div></th>`
			)
			.join("") +
		`<th style="${MPC_TH}text-align:right">${__("TOTAL")}</th>`;

	const rowHtml = (label, fn, opts = {}) => {
		let total = 0;
		const cells = days
			.map((d) => {
				const v = fn(d);
				if (v) total += v;
				return `<td style="${MPC_TD}text-align:center;${
					opts.cellStyle || ""
				}">${v || ""}</td>`;
			})
			.join("");
		return (
			`<tr><td style="${MPC_LABEL}">${esc(label)}</td>${cells}` +
			`<td style="${MPC_TOTAL}${opts.totalStyle || ""}">${total || ""}</td></tr>`
		);
	};

	const calendarDays = days.length;
	let sundays = 0;
	let holidays = 0;
	days.forEach((d) => {
		const t = types[d.date];
		const off = wp_day_off(frm, d, types);
		if (off === "sunday") sundays += 1;
		else if (off === "holiday") holidays += 1;
	});
	const workingDays = calendarDays - sundays - holidays;
	const wh = flt(frm.doc.working_hour_per_day) || 8;
	const avail = workingDays * wh;

	const rowsHtml =
		rowHtml(__("Calendar Days"), () => 1) +
		rowHtml(__("Sundays"), (d) => (wp_day_off(frm, d, types) === "sunday" ? 1 : 0)) +
		rowHtml(__("Holidays"), (d) => (wp_day_off(frm, d, types) === "holiday" ? 1 : 0)) +
		rowHtml(
			__("Working Days"),
			(d) => (wp_day_off(frm, d, types) ? 0 : 1),
			{ cellStyle: "color:#0a7d33;font-weight:600", totalStyle: "color:#0a7d33" }
		);

	frm.set_value("available_hours", avail);

	field.$wrapper.html(
		`<div style="border:1px solid ${MPC_BORDER};border-radius:8px;overflow:hidden;margin:4px 0;` +
			`background:var(--fg-color,#fff)">` +
			`<div style="padding:8px 12px;background:${MPC_HEAD_BG};border-bottom:1px solid ${MPC_BORDER};` +
			`font-size:12px;color:var(--text-muted,#8d99a6)">` +
			`<b>${__("Working Calendar")}</b> &middot; ${esc(frm.doc.start_date)} &rarr; ${esc(
				frm.doc.end_date
			)} &middot; ${__("Working hrs/day")}: ${wh} &middot; ${__("Available hrs")}: <b>${avail}</b></div>` +
			`<div style="overflow:auto">` +
			`<table style="border-collapse:collapse;font-size:12px;width:100%">` +
			`<thead><tr>${head}</tr></thead><tbody>${rowsHtml}</tbody>` +
			`</table></div></div>`
	);
}

// ---------------------------------------------------------------------------
// Daily distribution (tasks as rows, days as columns) - quantity + cashflow
// ---------------------------------------------------------------------------
function render_wp_distribution(frm) {
	const field = frm.get_field("wp_distribution_html");
	if (!field || !field.$wrapper) return;

	const workload = frm.doc.daily_task_workload || [];
	const cashflow = frm.doc.daily_task_cashflow || [];
	if (!frm.doc.start_date || !frm.doc.end_date) {
		render_placeholder(frm, "wp_distribution_html", __("Set dates and add Tasks."));
		return;
	}
	const days = period_days(frm.doc.start_date, frm.doc.end_date);

	const qty_by_task = {};
	const amount_by_task = {};
	(frm.doc.weekly_plan_detail || []).forEach((d) => {
		qty_by_task[d.activity] = flt(d.quantity);
		amount_by_task[d.activity] = flt(d.planned_amount);
	});

	const parts = [];
	if (workload.length || (frm.doc.weekly_plan_detail || []).length) {
		parts.push(build_workload_table_with_remaining(frm, days, qty_by_task));
	}
	if (cashflow.length) {
		parts.push(build_day_dist_table(cashflow, days, {
			title: __("Daily Cashflow Distribution (computed)"),
			project_label: __("Planned Amount"),
			project_val: (r) => flt(amount_by_task[r.task_id]),
			total_val: (r) => flt(r.planned_amount),
		}));
	}
	field.$wrapper.html(parts.join(""));
}

function build_equipment_workload_from_sched(frm, force) {
	if (!frm.doc.start_date || !frm.doc.end_date) return;
	const days = period_days(frm.doc.start_date, frm.doc.end_date);
	const types = day_type_map(frm.doc.holiday);
	const working = days.filter((d) => !wp_day_off(frm, d, types));
	const existing = frm.doc.daily_machinery_workload || [];
	if (!force && existing.length) {
		// update planned totals/costs from sched without overwriting day edits
		(frm.doc.daily_task_machinery_scheduling || []).forEach((er) => {
			if (!er.task_id) return;
			const eqHours = flt(er.equipment_hour);
			const rate = flt(er.rental_rate);
			const totalCost = Math.round(eqHours * rate * 100) / 100;
			const found = existing.find(r => r.task_id === er.task_id && r.id_mac === (er.id_mac||"") && (r.plate_no||"") === (er.plate_no||""));
			if (found) {
				found.qty = eqHours;
				found.total_cost = totalCost;
				found.equipment_hour = eqHours;
				found.rental_rate = rate;
				found.task_name = er.task_name || found.task_name;
			}
		});
		frm.refresh_field("daily_machinery_workload");
		return;
	}
	frm.clear_table("daily_machinery_workload");
	(frm.doc.daily_task_machinery_scheduling || []).forEach((er) => {
		if (!er.task_id) return;
		const eqHours = flt(er.equipment_hour);
		const rate = flt(er.rental_rate);
		const totalCost = Math.round(eqHours * rate * 100) / 100;
		const n = working.length || 1;
		const cells = {};
		days.forEach(d => cells[`day_${d.index}`] = 0);
		// Day cells are planned hours (4 dp, drift on the last working day), like the server.
		let remaining = eqHours;
		for (let i = 0; i < working.length; i++) {
			const d = working[i];
			const isLast = i === working.length - 1;
			const val = isLast ? Math.round(remaining * 10000) / 10000 : Math.round((eqHours / n) * 10000) / 10000;
			cells[`day_${d.index}`] = val;
			remaining -= val;
		}
		const row = frm.add_child("daily_machinery_workload");
		row.task_id = er.task_id;
		row.task_name = er.task_name || "";
		row.id_mac = er.id_mac || "";
		row.plate_no = er.plate_no || "";
		row.qty = eqHours;
		row.total_cost = totalCost;
		row.rental_rate = rate;
		row.start_date = frm.doc.start_date;
		row.end_date = frm.doc.end_date;
		row.standard = flt(er.standard);
		row.utilization = er.utilization == null || er.utilization === "" ? 1 : flt(er.utilization);
		row.equipment_hour = eqHours;
		days.forEach(d => { row[`day_${d.index}`] = cells[`day_${d.index}`] || 0; });
	});
	frm.refresh_field("daily_machinery_workload");
}

// HTML tables show a task by its subject (from the week's task lines), never the Task id.
function wp_task_subject(frm, task_id, fallback) {
	const line = (frm.doc.weekly_plan_detail || []).find((d) => d.activity === task_id);
	return (line && line.activity_name) || fallback || task_id || "";
}

// Equipment is stored as the Equipment Master record but shown by its plate number (the
// doctype's title field). Titles missing from Frappe's link-title cache are fetched once.
const wpPlateRequested = new Set();
function wp_plate_label(frm, plate_no) {
	if (!plate_no) return "";
	const title = frappe.utils.get_link_title("Equipment Master", plate_no);
	if (title) return title;
	if (!wpPlateRequested.has(plate_no)) {
		wpPlateRequested.add(plate_no);
		frappe.db.get_value("Equipment Master", plate_no, "plate_number").then((r) => {
			frappe.utils.add_link_title("Equipment Master", plate_no, (r.message || {}).plate_number || plate_no);
			if (frm.doc) render_wp_equipment(frm);
		});
	}
	return plate_no;
}

function render_wp_equipment(frm) {
	const field = frm.get_field("wp_equipment_html");
	if (!field || !field.$wrapper) return;
	const rows = frm.doc.daily_machinery_workload || [];
	if (!frm.doc.start_date || !frm.doc.end_date || !rows.length) {
		render_placeholder(frm, "wp_equipment_html", __("Equipment distribution appears after filling Daily Task Machinery Scheduling and saving / reload."));
		return;
	}
	const days = period_days(frm.doc.start_date, frm.doc.end_date);
	const esc = frappe.utils.escape_html;
	const head = `<tr><th style="${DIS_TH}text-align:left">${__("Task")}</th><th style="${DIS_TH}text-align:left">${__("Machine")}</th><th style="${DIS_TH}text-align:left">${__("Plate No")}</th><th style="${DIS_TH}text-align:right">${__("Planned Hours")}</th>` +
		days.map(d=>`<th style="${DIS_TH}min-width:56px">${d.day}</th>`).join('') + `<th style="${DIS_TH}text-align:right">${__("Total Hours")}</th><th style="${DIS_TH}text-align:right">${__("Rate / Hr")}</th><th style="${DIS_TH}text-align:right">${__("Total Cost")}</th></tr>`;
	const day_hours = {};
	const day_cost = {};
	let all_hours = 0, all_cost = 0;
	const body = rows.map(r => {
		let sum = 0;
		const rate = flt(r.rental_rate);
		const cells = days.map(d => {
			const v = flt(r[`day_${d.index}`]);
			sum += v;
			day_hours[d.index] = flt(day_hours[d.index]) + v;
			day_cost[d.index] = flt(day_cost[d.index]) + v * rate;
			return `<td style="${DIS_TD}text-align:right">${fmt_num(v,2)}</td>`;
		}).join('');
		const cost = sum * rate;
		all_hours += sum;
		all_cost += cost;
		return `<tr><td style="${DIS_TD}">${esc(wp_task_subject(frm, r.task_id, r.task_name))}</td><td style="${DIS_TD}">${esc(r.id_mac||'')}</td><td style="${DIS_TD}">${esc(wp_plate_label(frm, r.plate_no))}</td><td style="${DIS_TD}text-align:right">${fmt_num(flt(r.qty),2)}</td>${cells}<td style="${DIS_TF}text-align:right">${fmt_num(sum,2)}</td><td style="${DIS_TD}text-align:right">${fmt_num(rate)}</td><td style="${DIS_TF}text-align:right">${fmt_num(cost)}</td></tr>`;
	}).join('');
	const foot = `<tr><td colspan="4" style="${DIS_TF}">${__("Total hours per day")}</td>` +
		days.map(d => `<td style="${DIS_TF}text-align:right">${fmt_num(flt(day_hours[d.index]),2)}</td>`).join('') +
		`<td style="${DIS_TF}text-align:right">${fmt_num(all_hours,2)}</td><td style="${DIS_TF}"></td><td style="${DIS_TF}"></td></tr>` +
		`<tr><td colspan="4" style="${DIS_TF}">${__("Cost per day")}</td>` +
		days.map(d => `<td style="${DIS_TF}text-align:right">${fmt_num(flt(day_cost[d.index]))}</td>`).join('') +
		`<td style="${DIS_TF}"></td><td style="${DIS_TF}"></td><td style="${DIS_TF}text-align:right">${fmt_num(all_cost)}</td></tr>`;
	field.$wrapper.html(`<div style="border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;margin:4px 0"><div style="padding:8px 12px;background:#f8fafc;border-bottom:1px solid #e2e8f0;font-size:12px"><b>${__("Equipment Daily Distribution (Hours)")}</b></div><div style="overflow:auto"><table style="border-collapse:collapse;font-size:12px;width:100%"><thead>${head}</thead><tbody>${body}</tbody><tfoot>${foot}</tfoot></table></div></div>`);
}

function build_workload_table_with_remaining(frm, days, qty_by_task) {
	const esc = frappe.utils.escape_html;
	const rows = frm.doc.daily_task_workload || [];
	const head =
		`<tr><th rowspan="2" style="${DIS_TH}text-align:left">${__("No.")}</th>` +
		`<th rowspan="2" style="${DIS_TH}text-align:left">${__("Description")}</th>` +
		`<th rowspan="2" style="${DIS_TH}">${__("Unit")}</th>` +
		`<th rowspan="2" style="${DIS_TH}text-align:right">${__("Contract Qty")}</th>` +
		`<th rowspan="2" style="${DIS_TH}text-align:right">${__("Planned")}</th>` +
		`<th rowspan="2" style="${DIS_TH}text-align:right">${__("Remaining")}</th>` +
		days
			.map((d) => `<th style="${DIS_TH}min-width:60px">${d.day}</th>`)
			.join("") +
		`<th rowspan="2" style="${DIS_TH}text-align:right">${__("TOTAL")}</th></tr>` +
		`<tr>${days
			.map(
				(d) =>
					`<th style="${DIS_TH}color:#64748b;font-weight:400;font-size:10px">${
						WEEKDAY_LABELS[d.weekday]
					}</th>`
			)
			.join("")}</tr>`;

	let plannedTotal = 0;
	const col_total = days.map(() => 0);

	const body = rows
		.map((r, i) => {
			const cells = days
				.map((d, ci) => {
					const v = flt(r[`day_${d.index}`]);
					col_total[ci] += v;
					return `<td style="${DIS_TD}text-align:right">${v ? fmt_num(v, 2) : ""}</td>`;
				})
				.join("");
			const planned = flt(r.planned);
			plannedTotal += planned;
			let daySum = 0;
			days.forEach((d) => { daySum += flt(r[`day_${d.index}`]); });
			const remaining = planned - daySum;
			const contract = flt(qty_by_task[r.task_id]);
			return (
				`<tr>` +
				`<td style="${DIS_TD}color:#94a3b8">${i + 1}</td>` +
				`<td style="${DIS_TD}max-width:280px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="${esc(
					r.task_name || ""
				)}">${esc(r.task_name || "")}</td>` +
				`<td style="${DIS_TD}white-space:nowrap">${esc(r.uom || "")}</td>` +
				`<td style="${DIS_TD}text-align:right;font-weight:600">${fmt_num(contract)}</td>` +
				`<td style="${DIS_TD}text-align:right">${fmt_num(planned)}</td>` +
				`<td style="${DIS_TD}text-align:right;color:${Math.abs(remaining) > 0.0001 ? '#dc2626' : 'inherit'}">${fmt_num(remaining)}</td>` +
				cells +
				`<td style="${DIS_TF}text-align:right">${fmt_num(daySum)}</td>` +
				`</tr>`
			);
		})
		.join("");

	const foot =
		`<tr><td colspan="6" style="${DIS_TF}text-align:left">${__("Total Planned")}</td>` +
		col_total
			.map((v) => `<td style="${DIS_TF}text-align:right">${v ? fmt_num(v, 2) : ""}</td>`)
			.join("") +
		`<td style="${DIS_TF}text-align:right">${fmt_num(col_total.reduce((a,b)=>a+b,0))}</td></tr>`;

	return (
		'<div style="border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;margin:4px 0">' +
		'<div style="padding:8px 12px;background:#f8fafc;border-bottom:1px solid #e2e8f0;font-size:12px">' +
		`<b>${__("Daily Workload Distribution")}</b> &middot; ${rows.length} ${__("items")} &middot; ${days.length} ${__(
			"days"
		)}</div>` +
		'<div style="overflow:auto">' +
		`<table style="border-collapse:collapse;font-size:12px;width:100%"><thead>${head}</thead>` +
		`<tbody>${body}</tbody><tfoot>${foot}</tfoot></table>` +
		"</div></div>"
	);
}

function build_day_dist_table(rows, days, opts) {
	const esc = frappe.utils.escape_html;

	const head =
		`<tr><th rowspan="2" style="${DIS_TH}text-align:left">${__("No.")}</th>` +
		`<th rowspan="2" style="${DIS_TH}text-align:left">${__("Description")}</th>` +
		`<th rowspan="2" style="${DIS_TH}">${__("Unit")}</th>` +
		`<th rowspan="2" style="${DIS_TH}text-align:right">${opts.project_label}</th>` +
		days
			.map((d) => `<th style="${DIS_TH}min-width:60px">${d.day}</th>`)
			.join("") +
		`<th rowspan="2" style="${DIS_TH}text-align:right">${__("TOTAL")}</th></tr>` +
		`<tr>${days
			.map(
				(d) =>
					`<th style="${DIS_TH}color:#64748b;font-weight:400;font-size:10px">${
						WEEKDAY_LABELS[d.weekday]
					}</th>`
			)
			.join("")}</tr>`;

	let total = 0;
	const col_total = days.map(() => 0);

	const body = rows
		.map((r, i) => {
			const cells = days
				.map((d, ci) => {
					const v = flt(r[`day_${d.index}`]);
					col_total[ci] += v;
					return `<td style="${DIS_TD}text-align:right">${v ? fmt_num(v, 2) : ""}</td>`;
				})
				.join("");
			total += opts.total_val(r);
			return (
				`<tr>` +
				`<td style="${DIS_TD}color:#94a3b8">${i + 1}</td>` +
				`<td style="${DIS_TD}max-width:280px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="${esc(
					r.task_name || ""
				)}">${esc(r.task_name || "")}</td>` +
				`<td style="${DIS_TD}white-space:nowrap">${esc(r.uom || "")}</td>` +
				`<td style="${DIS_TD}text-align:right;font-weight:600">${fmt_num(opts.project_val(r))}</td>` +
				cells +
				`<td style="${DIS_TF}text-align:right">${fmt_num(opts.total_val(r))}</td>` +
				`</tr>`
			);
		})
		.join("");

	const foot =
		`<tr><td colspan="4" style="${DIS_TF}text-align:left">${__("Total")}</td>` +
		col_total
			.map((v) => `<td style="${DIS_TF}text-align:right">${v ? fmt_num(v, 2) : ""}</td>`)
			.join("") +
		`<td style="${DIS_TF}text-align:right">${fmt_num(total)}</td></tr>`;

	return (
		'<div style="border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;margin:4px 0">' +
		'<div style="padding:8px 12px;background:#f8fafc;border-bottom:1px solid #e2e8f0;font-size:12px">' +
		`<b>${opts.title}</b> &middot; ${rows.length} ${__("items")} &middot; ${days.length} ${__(
			"days"
		)}</div>` +
		'<div style="overflow:auto">' +
		`<table style="border-collapse:collapse;font-size:12px;width:100%"><thead>${head}</thead>` +
		`<tbody>${body}</tbody><tfoot>${foot}</tfoot></table>` +
		"</div></div>"
	);
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------
function period_days(start, end) {
	const out = [];
	if (!start || !end) return out;
	let cur = frappe.datetime.str_to_obj(start);
	const last = frappe.datetime.str_to_obj(end);
	let guard = 0;
	while (cur <= last && guard < 400) {
		out.push({
			date: frappe.datetime.obj_to_str(cur).slice(0, 10),
			day: cur.getDate(),
			weekday: cur.getDay(),
			index: out.length + 1,
		});
		cur = new Date(cur.getFullYear(), cur.getMonth(), cur.getDate() + 1);
		guard++;
	}
	return out;
}

// "sunday", "holiday" or null (working). Once the table was loaded from the Holiday List
// (holidays_from_table) only its rows count, so a removed Sunday row is a working day.
function wp_day_off(frm, d, types) {
	const t = types[d.date];
	if (t === "Sunday" || (!cint(frm.doc.holidays_from_table) && d.weekday === 0)) return "sunday";
	return t ? "holiday" : null;
}

function load_holiday_rows(frm, ask) {
	if (!frm.doc.start_date || !frm.doc.end_date) {
		frappe.msgprint(__("Please set the Start Date and End Date first."));
		return;
	}
	const run = () =>
		frappe.call({
			method: `${NS}.get_holiday_rows`,
			args: {
				start_date: frm.doc.start_date,
				end_date: frm.doc.end_date,
				holiday_list: frm.doc.holiday_list || null,
				project: frm.doc.project || null,
			},
			callback(r) {
				frm.clear_table("holiday");
				(r.message || []).forEach((h) => Object.assign(frm.add_child("holiday"), h));
				frm.refresh_field("holiday");
				frm.set_value("holidays_from_table", 1);
				render_wp_calendar_matrix(frm);
				if (frm.doc.name && !frm.is_new()) schedule_plan_reload(frm);
			},
		});
	if (ask && (frm.doc.holiday || []).length) {
		frappe.confirm(__("Replace the holiday table with the Holiday List's holidays and Sundays?"), run);
	} else {
		run();
	}
}

function day_type_map(holiday_rows) {
	const map = {};
	(holiday_rows || []).forEach((h) => {
		if (!h.from_date) return;
		const type = DAY_TYPE_RANK[h.day_type] ? h.day_type : "Holiday";
		let from = h.from_date;
		let to = h.to_date || h.from_date;
		if (to < from) {
			const t = from;
			from = to;
			to = t;
		}
		let cur = from;
		let guard = 0;
		while (cur <= to && guard < 400) {
			if (!map[cur] || (DAY_TYPE_RANK[type] || 0) > (DAY_TYPE_RANK[map[cur]] || 0)) {
				map[cur] = type;
			}
			cur = frappe.datetime.add_days(cur, 1);
			guard++;
		}
	});
	return map;
}

function placeholder_html(text) {
	return `<div style="border:1px dashed #cbd5e1;border-radius:10px;padding:12px 14px;color:#64748b;margin:4px 0">${frappe.utils.escape_html(
		text
	)}</div>`;
}

function fmt_num(value, dp) {
	dp = dp == null ? 2 : dp;
	const n = flt(value);
	if (!n) return "";
	return n.toLocaleString("en-US", { maximumFractionDigits: dp });
}

frappe.ui.form.on("Daily Task Manpower Scheduling", {
	task_id(frm, cdt, cdn) { on_manpower_change(frm, cdt, cdn); },
	id_map(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (row.id_map && !row.job_title) frappe.model.set_value(cdt, cdn, "job_title", row.id_map);
	},
	qty(frm, cdt, cdn) { on_manpower_change(frm, cdt, cdn); },
	uf(frm, cdt, cdn) { on_manpower_change(frm, cdt, cdn); },
	hourly_output(frm, cdt, cdn) { on_manpower_change(frm, cdt, cdn); },
	task_duration_in_hour(frm, cdt, cdn) { on_manpower_change(frm, cdt, cdn); },
	rental_rate(frm, cdt, cdn) { on_manpower_change(frm, cdt, cdn); },
	daily_task_manpower_scheduling_remove(frm) { schedule_resource_reload(frm); },
});

frappe.ui.form.on("Daily Task Material Scheduling", {
	task_id(frm, cdt, cdn) { on_material_change(frm, cdt, cdn); },
	id_mat(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.id_mat) return;
		frappe.db.get_value("Material", row.id_mat, ["item", "uom"]).then((r) => {
			const m = (r && r.message) || {};
			if (!row.item1) frappe.model.set_value(cdt, cdn, "item1", m.item || row.id_mat);
			if (!row.uom && m.uom) frappe.model.set_value(cdt, cdn, "uom", m.uom);
		});
	},
	consumption_per_unit(frm, cdt, cdn) { on_material_change(frm, cdt, cdn); },
	unit_rate(frm, cdt, cdn) { on_material_change(frm, cdt, cdn); },
	daily_task_material_scheduling_remove(frm) { schedule_resource_reload(frm); },
});

function on_manpower_change(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	if (!row) return;
	calc_manpower_sched(row, wp_planned_by_task(frm)[row.task_id]);
	frm.refresh_field("daily_task_manpower_scheduling");
	schedule_resource_reload(frm);
}

function on_material_change(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	if (!row) return;
	calc_material_sched(row, wp_planned_by_task(frm)[row.task_id]);
	frm.refresh_field("daily_task_material_scheduling");
	schedule_resource_reload(frm);
}

// WPR-9: per-resource daily summaries (headcount / qty and cost).
function render_wp_resources(frm) {
	const days = frm.doc.start_date && frm.doc.end_date ? period_days(frm.doc.start_date, frm.doc.end_date) : [];
	render_resource_summary(frm, "wp_manpower_html", {
		title: __("Manpower per Day (planned No. of Workers split over working days, and cost)"),
		rows: frm.doc.daily_manpower_workload || [],
		// the row's total cost is spread over the days that have workers
		day_cost: (r, n) => {
			const on = DAYS7.reduce((t, f) => t + (flt(r[f]) > 0 ? 1 : 0), 0);
			return on && flt(r[`day_${n}`]) > 0 ? flt(r.total_cost) / on : 0;
		},
		key: (r) => r.id_map || r.job_title || "",
		unit: () => __("Workers"),
		total_label: __("Total"),
		total_head: __("No. of Workers"),
		empty: __("Click Resources → Get Manpower & Material, then save."),
		days,
	});
	render_resource_summary(frm, "wp_material_html", {
		title: __("Material per Day"),
		rows: frm.doc.daily_material_workload || [],
		cost_rows: frm.doc.daily_material_cashflow || [],
		total_label: __("Total"),
		key: (r) => r.item1 || r.id_mat || "",
		unit: (r) => r.uom || "",
		empty: __("Click Resources → Get Manpower & Material, then save."),
		days,
	});
}

function render_resource_summary(frm, fieldname, opts) {
	const field = frm.get_field(fieldname);
	if (!field || !field.$wrapper) return;
	if (!opts.rows.length || !opts.days.length) {
		field.$wrapper.html(placeholder_html(opts.empty));
		return;
	}
	const esc = frappe.utils.escape_html;
	const groups = {};
	const day_cost = opts.days.map(() => 0);
	opts.rows.forEach((r) => {
		const k = opts.key(r);
		const g = groups[k] || (groups[k] = { unit: opts.unit(r), cells: opts.days.map(() => 0), total: 0, cost: 0 });
		opts.days.forEach((d, i) => {
			g.cells[i] += flt(r[`day_${d.index}`]);
			if (opts.day_cost) day_cost[i] += opts.day_cost(r, d.index);
		});
		g.total += flt(r.qty);
		if (opts.day_cost) g.cost += flt(r.total_cost);
	});
	(opts.cost_rows || []).forEach((r) => {
		const g = groups[opts.key(r)];
		if (g) g.cost += flt(r.total_cost);
		opts.days.forEach((d, i) => { day_cost[i] += flt(r[`day_${d.index}`]); });
	});
	const col_total = opts.days.map(() => 0);
	let cost_total = 0;
	const body = Object.keys(groups).sort().map((k) => {
		const g = groups[k];
		cost_total += g.cost;
		const cells = g.cells.map((v, i) => {
			col_total[i] += v;
			return `<td style="${DIS_TD}text-align:right">${v ? fmt_num(v, 2) : ""}</td>`;
		}).join("");
		return `<tr><td style="${DIS_TD}">${esc(k)}</td><td style="${DIS_TD}">${esc(g.unit || "")}</td>` +
			`<td style="${DIS_TD}text-align:right">${fmt_num(g.total, 2)}</td>${cells}` +
			`<td style="${DIS_TF}text-align:right">${fmt_num(g.cost, 2)}</td></tr>`;
	}).join("");
	const head = `<tr><th style="${DIS_TH}text-align:left">${__("Resource")}</th><th style="${DIS_TH}">${__("Unit")}</th>` +
		`<th style="${DIS_TH}text-align:right">${esc(opts.total_head || __("Week Total"))}</th>` +
		opts.days.map((d) => `<th style="${DIS_TH}min-width:56px">${d.day}<br><span style="font-weight:400;font-size:10px;color:#64748b">${WEEKDAY_LABELS[d.weekday]}</span></th>`).join("") +
		`<th style="${DIS_TH}text-align:right">${__("Cost")}</th></tr>`;
	const foot = `<tr><td colspan="3" style="${DIS_TF}">${esc(opts.total_label || __("Total"))}</td>` +
		col_total.map((v) => `<td style="${DIS_TF}text-align:right">${v ? fmt_num(v, 2) : ""}</td>`).join("") +
		`<td style="${DIS_TF}"></td></tr>` +
		`<tr><td colspan="3" style="${DIS_TF}">${__("Cost per day")}</td>` +
		day_cost.map((v) => `<td style="${DIS_TF}text-align:right">${v ? fmt_num(v, 2) : ""}</td>`).join("") +
		`<td style="${DIS_TF}text-align:right">${fmt_num(cost_total, 2)}</td></tr>`;
	field.$wrapper.html(
		`<div style="border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;margin:4px 0">` +
		`<div style="padding:8px 12px;background:#f8fafc;border-bottom:1px solid #e2e8f0;font-size:12px"><b>${esc(opts.title)}</b></div>` +
		`<div style="overflow:auto"><table style="border-collapse:collapse;font-size:12px;width:100%">` +
		`<thead>${head}</thead><tbody>${body}</tbody><tfoot>${foot}</tfoot></table></div></div>`
	);
}


// Progress tab: plan (this Weekly Plan) vs actual (linked Daily Monitoring reports).
const PROG_SECTIONS = [
	["tasks", __("Tasks (physical progress)"), __("Amount")],
	["equipment", __("Equipment (operating hours)"), __("Cost")],
	["manpower", __("Manpower (workers)"), __("Cost")],
	["material", __("Material (consumption)"), __("Cost")],
];

function load_wp_progress(frm) {
	const field = frm.get_field("wp_progress_html");
	if (!field || !field.$wrapper) return;
	if (frm.is_new() || !frm.doc.start_date || !frm.doc.end_date) {
		field.$wrapper.html(placeholder_html(__("Save the Weekly Plan to see its progress.")));
		return;
	}
	frappe.call({
		method: "construction_management.construction_management.weekly_progress.get_weekly_progress",
		args: { weekly_plan: frm.doc.name },
		callback(r) { render_wp_progress(frm, r.message || {}); },
	});
}

function pct_color(pct) {
	if (pct >= 100) return "#0a7d33";
	if (pct >= 80) return "#b45309";
	return "#b91c1c";
}

function pct_bar(pct) {
	const w = Math.max(0, Math.min(100, flt(pct)));
	return `<div style="display:flex;align-items:center;gap:6px">` +
		`<div style="flex:1;min-width:60px;height:8px;background:#e2e8f0;border-radius:4px;overflow:hidden">` +
		`<div style="width:${w}%;height:100%;background:${pct_color(pct)}"></div></div>` +
		`<span style="font-weight:600;color:${pct_color(pct)}">${fmt_num(pct, 1) || "0"}%</span></div>`;
}

function render_wp_progress(frm, data) {
	const field = frm.get_field("wp_progress_html");
	if (!field || !field.$wrapper) return;
	const esc = frappe.utils.escape_html;
	const s = data.summary || {};
	const days = data.days || [];
	const card = (label, value, sub) =>
		`<div style="flex:1;min-width:150px;border:1px solid #e2e8f0;border-radius:10px;padding:10px 12px;background:#fff">` +
		`<div style="font-size:11px;color:#64748b">${label}</div>` +
		`<div style="font-size:18px;font-weight:700;margin-top:2px">${value}</div>` +
		`<div style="font-size:11px;color:#64748b;margin-top:2px">${sub || ""}</div></div>`;
	const cards = `<div style="display:flex;flex-wrap:wrap;gap:10px;margin:4px 0 12px">` +
		card(__("Week done (physical)"), `<span style="color:${pct_color(s.physical_pct)}">${fmt_num(s.physical_pct, 1)}%</span>`,
			__("{0} of {1} planned amount", [fmt_num(s.earned_amount, 2), fmt_num(s.planned_amount, 2)])) +
		card(__("Against plan to date"), `<span style="color:${pct_color(s.schedule_pct)}">${fmt_num(s.schedule_pct, 1)}%</span>`,
			s.last_report_date ? __("planned up to {0}: {1}", [s.last_report_date, fmt_num(s.planned_to_date_amount, 2)]) : __("no reports yet")) +
		card(__("Tasks completed"), `${s.tasks_done || 0} / ${s.tasks || 0}`, __("tasks at 100% of week plan")) +
		card(__("Resource cost"), `${fmt_num(s.resource_actual_cost, 2)}`,
			__("{0}% of planned {1}", [fmt_num(s.resource_cost_pct, 1), fmt_num(s.resource_planned_cost, 2)])) +
		card(__("Daily reports"), `${s.reported_days || 0} / ${s.working_days || 0}`, __("working days reported")) +
		`</div>`;

	const day_head = days.map((d) => {
		const links = (d.reports || []).map((r) =>
			`<a href="/app/daily-monitoring/${encodeURIComponent(r.name)}" style="font-weight:400;font-size:10px">${esc(r.name)}</a>`).join("<br>");
		const create = !links && d.working && frm.doc.docstatus < 2
			? `<a class="wp-new-dm" data-date="${d.date}" style="font-weight:400;font-size:10px;cursor:pointer">+ ${__("report")}</a>` : "";
		const bg = d.working ? "" : "background:#fef2f2;";
		return `<th style="${DIS_TH}${bg}min-width:92px">${__("Day {0}", [d.day_no])}<br>` +
			`<span style="font-weight:400;font-size:10px;color:#64748b">${d.weekday} ${d.date.slice(5)}</span><br>${links || create}</th>`;
	}).join("");

	const tables = PROG_SECTIONS.map(([key, title, cost_label]) => {
		const lines = (data.sections || {})[key] || [];
		if (!lines.length) return "";
		const body = lines.map((l) => {
			const cells = days.map((d) => {
				const p = flt(l.planned[d.date]);
				const a = flt(l.actual[d.date]);
				if (!p && !a) return `<td style="${DIS_TD}${d.working ? "" : "background:#fef2f2;"}"></td>`;
				const color = !p ? "#7c3aed" : a >= p ? "#0a7d33" : a ? "#b45309" : "#94a3b8";
				return `<td style="${DIS_TD}text-align:right;${d.working ? "" : "background:#fef2f2;"}">` +
					`<div style="color:#64748b;font-size:10px">${p ? fmt_num(p, 2) : "–"}</div>` +
					`<div style="color:${color};font-weight:600">${a ? fmt_num(a, 2) : (d.reports || []).length ? "0" : ""}</div></td>`;
			}).join("");
			const name = l.unplanned ? `${esc(l.label)} <span style="color:#7c3aed;font-size:10px">(${__("not planned")})</span>` : esc(l.label);
			return `<tr><td style="${DIS_TD}max-width:260px;overflow:hidden;text-overflow:ellipsis" title="${esc(l.label)}">${name}</td>` +
				`<td style="${DIS_TD}">${esc(l.unit || "")}</td>${cells}` +
				`<td style="${DIS_TD}text-align:right">${fmt_num(l.planned_total, 2)}</td>` +
				`<td style="${DIS_TD}text-align:right;font-weight:600">${fmt_num(l.actual_total, 2)}</td>` +
				`<td style="${DIS_TD}min-width:120px">${pct_bar(l.pct)}</td>` +
				`<td style="${DIS_TD}text-align:right">${fmt_num(l.planned_cost, 2)}</td>` +
				`<td style="${DIS_TD}text-align:right">${fmt_num(l.actual_cost, 2)}</td>` +
				`<td style="${DIS_TD}text-align:right;color:${l.cost_variance > 0 && key !== "tasks" ? "#b91c1c" : "#0f172a"}">${fmt_num(l.cost_variance, 2)}</td></tr>`;
		}).join("");
		const t = (data.totals || {})[key] || {};
		const foot = `<tr><td colspan="${days.length + 5}" style="${DIS_TF}">${__("Total")}</td>` +
			`<td style="${DIS_TF}text-align:right">${fmt_num(t.planned_cost, 2)}</td>` +
			`<td style="${DIS_TF}text-align:right">${fmt_num(t.actual_cost, 2)}</td>` +
			`<td style="${DIS_TF}text-align:right">${fmt_num(flt(t.actual_cost) - flt(t.planned_cost), 2)}</td></tr>`;
		const head = `<tr><th style="${DIS_TH}text-align:left">${__("Item")}</th><th style="${DIS_TH}">${__("Unit")}</th>${day_head}` +
			`<th style="${DIS_TH}">${__("Planned")}</th><th style="${DIS_TH}">${__("Actual")}</th><th style="${DIS_TH}">${__("% Done")}</th>` +
			`<th style="${DIS_TH}">${__("Planned")} ${cost_label}</th><th style="${DIS_TH}">${__("Actual")} ${cost_label}</th>` +
			`<th style="${DIS_TH}">${__("Variance")}</th></tr>`;
		return `<div style="border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;margin:0 0 12px">` +
			`<div style="padding:8px 12px;background:#f8fafc;border-bottom:1px solid #e2e8f0;font-size:12px"><b>${esc(title)}</b>` +
			`<span style="color:#64748b;margin-left:8px">${__("each day: planned (small) / actual (bold)")}</span></div>` +
			`<div style="overflow:auto"><table style="border-collapse:collapse;font-size:12px;width:100%">` +
			`<thead>${head}</thead><tbody>${body}</tbody><tfoot>${foot}</tfoot></table></div></div>`;
	}).join("");

	field.$wrapper.html(cards + (tables || placeholder_html(__("Add tasks and resources to the plan."))));
	field.$wrapper.find(".wp-new-dm").on("click", function () {
		const date = $(this).attr("data-date");
		frappe.new_doc("Daily Monitoring", {
			project: frm.doc.project,
			weekly_plan: frm.doc.name,
			report_date: date,
			reporting_from: frm.doc.start_date,
			reporting_to: frm.doc.end_date,
		});
	});
}



// The holiday table is the shared "Holidayss" doctype: react only on Weekly Plan forms.
frappe.ui.form.on("Holidayss", {
	holiday_add(frm) {
		if (frm.doctype !== "Weekly Plan") return;
		render_wp_calendar_matrix(frm);
	},
	holiday_remove(frm) {
		if (frm.doctype !== "Weekly Plan") return;
		render_wp_calendar_matrix(frm);
	},
	day_type(frm) {
		if (frm.doctype !== "Weekly Plan") return;
		render_wp_calendar_matrix(frm);
	},
	from_date(frm, cdt, cdn) {
		if (frm.doctype !== "Weekly Plan") return;
		set_holiday_total(cdt, cdn);
		render_wp_calendar_matrix(frm);
	},
	to_date(frm, cdt, cdn) {
		if (frm.doctype !== "Weekly Plan") return;
		set_holiday_total(cdt, cdn);
		render_wp_calendar_matrix(frm);
	},
});

function set_holiday_total(cdt, cdn) {
	const row = locals[cdt][cdn];
	if (!row || !row.from_date) {
		frappe.model.set_value(cdt, cdn, "total", 0);
		return;
	}
	const from = frappe.datetime.str_to_obj(row.from_date);
	const to = row.to_date ? frappe.datetime.str_to_obj(row.to_date) : frappe.datetime.str_to_obj(row.from_date);
	if (to < from) {
		frappe.model.set_value(cdt, cdn, "total", 0);
		return;
	}
	const diff = frappe.datetime.get_day_diff(frappe.datetime.obj_to_str(to), frappe.datetime.obj_to_str(from));
	frappe.model.set_value(cdt, cdn, "total", diff + 1);
	if (row.from_date) {
		const d = frappe.datetime.str_to_obj(row.from_date);
		frappe.model.set_value(cdt, cdn, "month", d.getMonth() + 1);
	}
}


frappe.ui.form.on("Weekly Plan Detail", {
	activity(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.activity) return;
		frappe.db.get_value("Task", row.activity, ["subject", "custom_unit", "custom_contract_qty", "custom_unit_rate"]).then((r) => {
			if (r && r.message) {
				frappe.model.set_value(cdt, cdn, "activity_name", r.message.subject || "");
				frappe.model.set_value(cdt, cdn, "uom", r.message.custom_unit || "");
				frappe.model.set_value(cdt, cdn, "quantity", flt(r.message.custom_contract_qty));
				frappe.model.set_value(cdt, cdn, "rate", flt(r.message.custom_unit_rate));
			}
		});
	},
	planned(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		frappe.model.set_value(cdt, cdn, "planned_amount", flt(row.planned) * flt(row.rate));
		if (row.activity) recalc_resource_rows(frm, row.activity);
		if (row.activity) {
			(frm.doc.daily_task_machinery_scheduling || []).forEach((er) => {
				if (er.task_id === row.activity) {
					frappe.model.set_value(er.doctype, er.name, "qty_task", flt(row.planned));
				}
			});
		}
		if (frm.doc.name && !frm.is_new() && frm.doc.start_date && frm.doc.end_date) {
			schedule_plan_reload(frm);
		}
	},
	rate(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		frappe.model.set_value(cdt, cdn, "planned_amount", flt(row.planned) * flt(row.rate));
	},
});

frappe.ui.form.on("Daily Task Machinery Scheduling", {
	task_id(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row || !row.task_id) return;
		const det = (frm.doc.weekly_plan_detail || []).find((d) => d.activity === row.task_id);
		if (det) frappe.model.set_value(cdt, cdn, "qty_task", flt(det.planned));
		if (!row.utilization && row.utilization !== 0) frappe.model.set_value(cdt, cdn, "utilization", 1);
		recalc_eq_row(frm, cdt, cdn);
	},
	operation(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row || !row.operation) return;
		frappe.call({
			method: "construction_management.construction_management.doctype.work_operation.work_operation.get_operation",
			args: { name: row.operation },
		}).then((r) => {
			const op = r.message || {};
			if (op.task && row.task_id !== op.task) frappe.model.set_value(cdt, cdn, "task_id", op.task);
			if (op.machinery && !row.id_mac) frappe.model.set_value(cdt, cdn, "id_mac", op.machinery);
			if (flt(op.standard_output) && !flt(row.standard)) frappe.model.set_value(cdt, cdn, "standard", flt(op.standard_output));
		});
	},
	standard(frm, cdt, cdn) { recalc_eq_row(frm, cdt, cdn); },
	utilization(frm, cdt, cdn) { recalc_eq_row(frm, cdt, cdn); },
	qty_task(frm, cdt, cdn) { recalc_eq_row(frm, cdt, cdn); },
	rental_rate(frm, cdt, cdn) { recalc_eq_row(frm, cdt, cdn); },
	equipment_hour(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		frappe.model.set_value(cdt, cdn, "total_cost", flt(row.equipment_hour) * flt(row.rental_rate));
		setTimeout(() => { build_equipment_workload_from_sched(frm, true); render_wp_equipment(frm); }, 150);
	},
	daily_task_machinery_scheduling_add(frm) {
		setTimeout(() => { build_equipment_workload_from_sched(frm, true); render_wp_equipment(frm); }, 300);
	},
	daily_task_machinery_scheduling_remove(frm) {
		setTimeout(() => { build_equipment_workload_from_sched(frm, true); render_wp_equipment(frm); }, 300);
	},
});

function recalc_eq_row(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	if (!row) return;
	const std = flt(row.standard);
	let util = row.utilization == null || row.utilization === "" ? 1 : flt(row.utilization);
	if (util <= 0) util = 1;
	const qty = flt(row.qty_task);
	let eh = 0;
	if (std > 0) eh = (qty / std) * util;
	frappe.model.set_value(cdt, cdn, "equipment_hour", eh);
	frappe.model.set_value(cdt, cdn, "total_cost", eh * flt(row.rental_rate));
	setTimeout(() => { build_equipment_workload_from_sched(frm, true); render_wp_equipment(frm); }, 200);
}

frappe.ui.form.on("Daily Machinery Workload", {
	form_render(frm, cdt, cdn) {},
});

// Day tables the planner may edit. The days of a row may not add up to more than its total.
const DAY_TABLES = [
	{ table: "daily_task_workload", doctype: "Daily Task Workload", keys: ["task_id"], total: "planned",
		cashflow: { table: "daily_task_cashflow", total: "planned_amount" } },
	{ table: "daily_machinery_workload", doctype: "Daily Machinery Workload", keys: ["task_id", "id_mac", "plate_no"], total: "qty" },
	{ table: "daily_manpower_workload", doctype: "Daily Manpower Workload", keys: ["task_id", "id_map", "job_title"], total: "qty" },
	{ table: "daily_material_workload", doctype: "Daily Material Workload", keys: ["task_id", "id_mat", "item1"], total: "qty",
		cashflow: { table: "daily_material_cashflow", total: "total_cost" } },
];

function on_day_edit(frm, cdt, cdn, spec, fieldname) {
	const row = locals[cdt][cdn];
	if (!row || frm.doc.docstatus !== 0) return;
	const total = flt(row[spec.total]);
	let sum = 0;
	DAYS7.forEach((f) => { sum += flt(row[f]); });
	if (flt(row[fieldname]) < 0) {
		frappe.model.set_value(cdt, cdn, fieldname, 0);
		return;
	}
	if (sum > total + Math.max(0.001, Math.abs(total) * 1e-6)) {
		const allowed = Math.max(0, flt(total - (sum - flt(row[fieldname])), 4));
		frappe.show_alert({
			message: __("{0}: the days would add up to {1}, more than the planned {2}. {3} set to {4}.", [
				row.task_name || row.task_id || "", fmt_num(sum, 3), fmt_num(total, 3),
				fieldname.replace("day_", __("Day") + " "), fmt_num(allowed, 3),
			]),
			indicator: "orange",
		}, 8);
		frappe.model.set_value(cdt, cdn, fieldname, allowed); // re-enters this handler, now within the plan
		return;
	}
	if (spec.cashflow && total) {
		const key = spec.keys.map((k) => row[k] || "").join("\u0001");
		const cf = (frm.doc[spec.cashflow.table] || []).find((r) => spec.keys.map((k) => r[k] || "").join("\u0001") === key);
		if (cf) {
			cf[fieldname] = flt(flt(cf[spec.cashflow.total]) * flt(row[fieldname]) / total, 2);
			frm.refresh_field(spec.cashflow.table);
		}
	}
	clearTimeout(frm.__wp_render_timer);
	frm.__wp_render_timer = setTimeout(() => {
		render_wp_distribution(frm);
		render_wp_equipment(frm);
		render_wp_resources(frm);
	}, 200);
}

DAY_TABLES.forEach((spec) => {
	const handlers = {};
	DAYS7.forEach((f) => {
		handlers[f] = (frm, cdt, cdn) => {
			if (frm.doctype !== "Weekly Plan") return;
			on_day_edit(frm, cdt, cdn, spec, f);
		};
	});
	frappe.ui.form.on(spec.doctype, handlers);
});

})();
