// Copyright (c) 2026, Friends ERP and contributors
// For license information, please see license.txt

(function () {
const NS =
	"construction_management.construction_management.doctype.daily_monitoring.daily_monitoring";

const taskOptionCache = {};
const taskGroupCache = {};
const billCache = {};
const SUB_INCOME_SOURCE = "sub_work_evaluation";

// Equipment is stored as the Equipment Master record (e.g. HMBD-0001) but always shown by
// its plate number (the doctype's title field). Frappe sends the titles with the form;
// titles of rows added later are fetched once by ensure_plate_titles.
const PLATE_TABLES = ["daily_machinery_evaluation", "daily_sub_work_evaluation", "daily_oid", "daily_equipment", "daily_fuel"];
const plateTitleRequested = new Set();

function plate_label(plate_no) {
	if (!plate_no) return "";
	return frappe.utils.get_link_title("Equipment Master", plate_no) || plate_no;
}

const PLATE_FIELD = { text: true, compute: (row) => plate_label(row.plate_no || row.plate_number) };

// A percent column of an HTML table: "85.50%".
const PCT_FIELD = (fieldname) => ({
	text: true,
	compute: (row) => {
		const text = format_num(row[fieldname], 2);
		return text ? `${text}%` : "";
	},
});

// Dump truck hauling columns: added to a Work Evaluation table before the remark, only when the
// table has a dump truck. Other machines leave them blank.
const HAULING_COLUMNS = [
	["Loading Station", "loading_station"],
	["Offset (Km)", "offset_km"],
	["Hauling Distance (Km)", "hauling_distance_km"],
	["Speed (km/hr)", "truck_speed_kmh"],
	["L+UL Time (hr)", "load_unload_hr"],
	["Capacity (m3)", "truck_capacity_m3"],
];

function with_hauling_columns(layout, rows) {
	const has_truck = (rows || []).some(
		(row) => !is_evaluation_total_row(row) && (cint(row.is_dump_truck) || is_dump_truck(row.machinery))
	);
	if (!has_truck) return layout;
	const at = layout.fields.length - 1;
	const insert = (list, items) => [...list.slice(0, at), ...items, ...list.slice(at)];
	const truck_cell = (fieldname) => ({
		text: true,
		compute: (row) => {
			if (is_evaluation_total_row(row) || !(cint(row.is_dump_truck) || is_dump_truck(row.machinery))) return "";
			const value = row[fieldname];
			return typeof value === "number" ? format_num(value, fieldname === "hauling_distance_km" ? 3 : 2) : value || "";
		},
	});
	// The hauling columns go in before the last (remarks) column, so merged tail columns in
	// front of it (availability, utilization) move back by as many columns.
	const merge = layout.merge && {
		...layout.merge,
		tail_columns: (layout.merge.tail_columns || []).map((offset) =>
			offset > 1 ? offset + HAULING_COLUMNS.length : offset
		),
	};
	return Object.assign({}, layout, {
		merge,
		groups: insert(layout.groups, HAULING_COLUMNS.map(() => "Dump Truck Hauling")),
		columns: insert(layout.columns, HAULING_COLUMNS.map(([label]) => label)),
		fields: insert(layout.fields, HAULING_COLUMNS.map(([, fieldname]) => truck_cell(fieldname))),
	});
}

// HTML tables show a task by its subject (description) and BOQ pay item no., never the Task
// record id. Both come from the project's task options, loaded once per project.
function task_option(frm, task) {
	if (!task || !frm || !frm.doc) return null;
	const options = taskOptionCache[frm.doc.project] || [];
	return options.find((option) => option.value === task) || null;
}

function task_subject(frm, task) {
	const option = task_option(frm, task);
	return (option && option.subject) || task || "";
}

function task_item_no(frm, task) {
	const option = task_option(frm, task);
	return (option && option.pay_item_no) || "";
}

// Bill of a pay item = the top-level group of the task tree, as on the IPC (mirrors _task_bills):
// its pay item no., else its subject. Null until the task options are loaded.
function task_bill(frm, task) {
	const option = task_option(frm, task);
	const root = option && (option.path || [])[0];
	if (!root) return null;
	const title = String(root.subject || root.name || "").trim();
	return { bill_no: String(root.pay_item_no || "").trim() || title, title };
}

const SUB_BILL_TITLES = { "Bill 7": "Sub Structure Income", "Bill 8": "Sub Income" };

function bill_title(frm, bill_no) {
	if (SUB_BILL_TITLES[bill_no]) return __(SUB_BILL_TITLES[bill_no]);
	const row = (frm.doc.detail_revenue || []).find((r) => r.bill_no === bill_no && r.pay_item);
	const bill = row && task_bill(frm, row.pay_item);
	const tree_bill = project_bill(frm, bill_no);
	return (tree_bill && tree_bill.title) || (bill && bill.title) || bill_no;
}

// Item column of the per-bill tables: 1, 2, 3 … as in the Excel, blank on the Total row.
const BILL_SEQ_FIELD = {
	text: true,
	compute: (row) => (row.section === "Total" || row.bill_no === "Total" ? "" : String(row.idx || "")),
};

const TASK_ITEM_NO_FIELD = { text: true, compute: (row, frm) => task_item_no(frm, row.task || row.pay_item) };

// Pay item tables show the BOQ tree: rows in BOQ (lft) order, with a heading row for every
// bill / section group above them (indented by level). S.No. counts only the pay items.
// With List All Pay Items every group of the table's part of the tree (scope "other" or
// "structure"; none = all) gets its heading, also one with no pay item under it.
function with_task_tree(rows, frm, task_of, scope) {
	const options = {};
	(taskOptionCache[frm && frm.doc && frm.doc.project] || []).forEach((option) => {
		options[option.name] = option;
	});
	const report = (rows || []).map((row) => Object.assign({}, row));
	if (!Object.keys(options).length) return report;
	// Rows without a task (typed lines) stay right after the row they follow.
	let last_lft = -1;
	const keyed = report.map((row, position) => {
		const option = options[task_of(row)];
		if (option) last_lft = option.lft;
		return { row, option, lft: option ? option.lft : last_lft, position };
	});
	if (cint(frm.doc.list_all_pay_items)) {
		(taskGroupCache[frm.doc.project] || []).forEach((group) => {
			if (scope === "structure" && !group.structure) return;
			if (scope === "other" && group.structure) return;
			const path = [...(group.path || []), group];
			keyed.push({ heading: true, option: { path }, lft: group.lft, position: -1 });
		});
	}
	keyed.sort((a, b) => a.lft - b.lft || a.position - b.position);
	const group_structure = {};
	(taskGroupCache[frm.doc.project] || []).forEach((group) => {
		group_structure[group.name] = cint(group.structure);
	});
	const result = [];
	let current = [];
	let seq = 0;
	keyed.forEach(({ row, option, heading }) => {
		if (option) {
			const path = option.path || [];
			let same = 0;
			while (same < current.length && same < path.length && current[same].name === path[same].name) same += 1;
			for (let level = same; level < path.length; level += 1) {
				const group = path[level];
				result.push({
					row_type: "Section",
					description: [group.pay_item_no, group.subject].filter(Boolean).join(" "),
					level,
					report_type: group.report_type || "",
					structure: group_structure[group.name] || 0,
				});
			}
			current = path;
		}
		if (heading) return;
		seq += 1;
		row.__seq = seq;
		result.push(row);
	});
	return result;
}

const TREE_PREPARE = (task_of, scope) => (rows, frm) => with_task_tree(rows, frm, task_of, scope);

function ensure_plate_titles(frm) {
	const missing = new Set();
	PLATE_TABLES.forEach((table) => {
		(frm.doc[table] || []).forEach((row) => {
			const name = row.plate_no;
			if (name && !frappe.utils.get_link_title("Equipment Master", name) && !plateTitleRequested.has(name)) {
				missing.add(name);
			}
		});
	});
	if (!missing.size) return;
	const names = Array.from(missing);
	names.forEach((name) => plateTitleRequested.add(name));
	frappe.db
		.get_list("Equipment Master", {
			filters: { name: ["in", names] },
			fields: ["name", "plate_number"],
			limit: names.length,
		})
		.then((rows) => {
			(rows || []).forEach((row) =>
				frappe.utils.add_link_title("Equipment Master", row.name, row.plate_number || row.name)
			);
			if (!frm.doc) return;
			render_table_html(frm);
			render_dr_summary(frm);
		});
}

const PROGRESS_FIELDS = [
	"task",
	"bill_no",
	"pay_item",
	"activity",
	"uom",
	"contract_qty",
	"revised_qty",
	"planned_qty",
	"executed_qty",
	"previous_executed_qty",
	"rate",
];

const EQUIPMENT_FIELDS = [
	"equipment",
	"plate_no",
	"ownership",
	"use_type",
	"equipment_group",
	"subgroup",
	"planned_oh",
	"actual_oh",
	"mobilization_hr",
	"payable_idle_hr",
	"rental_rate_op",
	"rental_rate_idle",
];

const FUEL_FIELDS = [
	"equipment",
	"plate_no",
	"previous_engine_hr",
	"current_engine_hr",
	"traveling_hr",
	"standard_rate",
	"actual_fuel",
	"unit",
	"unit_price",
	"quantity",
];

const MANPOWER_FIELDS = [
	"description",
	"labor",
	"employee_type",
	"source_document",
	"unit",
	"planned_qty",
	"quantity",
	"daily_salary",
	"normal_overtime",
	"sunday_overtime",
	"holiday_overtime",
	"pension",
	"previous_expense",
];

const MATERIAL_FIELDS = [
	"material",
	"item_code",
	"source_document",
	"description",
	"unit",
	"unit_price",
	"previous_balance",
	"delivery_qty",
	"consumed_qty",
	"transfer_out_qty",
	"work_description",
	"planned_qty",
	"executed_qty",
	"standard_consumption",
	"consumption_qty",
	"previous_consumption_amount",
];

const REPORT_TABLES = [
	"detail_revenue",
	"detail_expense",
	"income_expense_summary",
	"payment_vs_accomplishment",
	"plan_vs_accomplishment",
];

const EQUIPMENT_GROUP_KEYWORDS = [
	["excavator", "Heavy Duty Machinery"],
	["dozer", "Heavy Duty Machinery"],
	["grader", "Heavy Duty Machinery"],
	["loader", "Heavy Duty Machinery"],
	["roller", "Heavy Duty Machinery"],
	["crane", "Heavy Duty Machinery"],
	["dump truck", "Trucks"],
	["water truck", "Trucks"],
	["truck", "Trucks"],
	["air compressor", "Plants"],
	["asphalt", "Plants"],
	["bar cutting", "Plants"],
	["bitumen", "Plants"],
	["welding", "Plants"],
	["hand tools", "Plants"],
	["level", "Plants"],
	["mixer", "Auxiliary"],
	["vibrator", "Auxiliary"],
];

function equipment_group_from_master(equipment) {
	const value = String(equipment || "").toLowerCase();
	const match = EQUIPMENT_GROUP_KEYWORDS.find(([keyword]) => value.includes(keyword));
	return match ? match[1] : "Auxiliary";
}

function machinery_for_master(text, machinery_names) {
	const value = String(text || "").toLowerCase();
	if (!value) return "";
	const names = machinery_names || [];
	if (names.some((name) => String(name || "").toLowerCase() === value)) {
		return names.find((name) => String(name || "").toLowerCase() === value);
	}
	return (
		names
			.filter((name) => name && value.includes(String(name).toLowerCase()))
			.sort((left, right) => String(right).length - String(left).length)[0] || ""
	);
}

const EQUIPMENT_CATEGORY_ORDER = [
	{
		ownership: "Own",
		use_type: "Direct",
		sections: [
			["1. Heavy Duty Machinery", "Heavy Duty Machinery"],
			["2. Plants", "Plants"],
			["3. Trucks", "Trucks"],
			["4. Auxiliary", "Auxiliary"],
			["5. Uncategorized", "Uncategorized"],
		],
	},
	{
		ownership: "Own",
		use_type: "Indirect",
		sections: [
			["1. Heavy Duty Machinery", "Heavy Duty Machinery"],
			["2. Trucks", "Trucks"],
			["3. Light Vehicle", "Light Vehicle"],
			["4. Auxiliary", "Auxiliary"],
			["5. Uncategorized", "Uncategorized"],
		],
	},
	{
		ownership: "Rental",
		use_type: "Direct",
		sections: [
			["1. Heavy Duty Machinery", "Heavy Duty Machinery"],
			["2. Plants", "Plants"],
			["3. Trucks", "Trucks"],
			["4. Auxiliary", "Auxiliary"],
			["5. Uncategorized", "Uncategorized"],
		],
	},
	{
		ownership: "Rental",
		use_type: "Indirect",
		sections: [
			["1. Heavy Duty Machinery", "Heavy Duty Machinery"],
			["2. Trucks", "Trucks"],
			["3. Light Vehicle", "Light Vehicle"],
			["4. Auxiliary", "Auxiliary"],
			["5. Uncategorized", "Uncategorized"],
		],
	},
];

function equipment_summary_row(label, sources, layout) {
	const row = { description: label, plate_no: label, row_type: "Total", __computed: {} };
	(layout.fields || []).forEach((field, index) => {
		if (!field || field === "@index") return;
		if (typeof field === "string") {
			if (["equipment", "plate_no", "unit", "remarks"].includes(field)) return;
			row[field] = flt(
				sources.reduce((total, source) => total + flt(source[field]), 0),
				2
			);
			return;
		}
		if (field.text) return;
		if (typeof field.compute === "function") {
			row.__computed[index] = flt(
				sources.reduce(
					(total, source) => total + flt(field.compute(source, null, index)),
					0
				),
				2
			);
		}
	});
	return row;
}

function grouped_equipment_rows(rows, layout = TABLE_HTML_LAYOUTS.equipment_html) {
	layout = layout || TABLE_HTML_LAYOUTS.equipment_html;
	const source_rows = rows || [];
	const result = [];
	let last_owner = null;

	EQUIPMENT_CATEGORY_ORDER.forEach((bucket) => {
		const bucket_rows = source_rows.filter(
			(row) =>
				(row.ownership || "Own") === bucket.ownership &&
				(row.use_type || "Direct") === bucket.use_type
		);
		if (!bucket_rows.length) return;
		if (bucket.ownership !== last_owner) {
			result.push({ description: bucket.ownership, row_type: "Section" });
			last_owner = bucket.ownership;
		}
		result.push({
			description: bucket.use_type === "Direct" ? "Direct Equipment" : "Indirect Equipment",
			row_type: "Section",
		});

		const use_rows = [];
		bucket.sections.forEach(([section_label, group]) => {
			const group_rows = bucket_rows.filter(
				(row) => (row.equipment_group || "Uncategorized") === group
			);
			if (!group_rows.length) return;
			result.push({ description: section_label, row_type: "Section" });

			const subgroups = [];
			group_rows.forEach((row) => {
				const subgroup = row.subgroup || row.equipment || "Other";
				if (!subgroups.includes(subgroup)) subgroups.push(subgroup);
			});
			subgroups.forEach((subgroup) => {
				const subgroup_rows = group_rows.filter(
					(row) => (row.subgroup || row.equipment || "Other") === subgroup
				);
				subgroup_rows.forEach((row, index) => {
					result.push({
						...row,
						row_type: "Detail",
						s_no: `${section_label.split(".")[0]}.${subgroups.indexOf(subgroup) + 1}.${index + 1}`,
					});
				});
				result.push(equipment_summary_row(`Total ${bucket.ownership} ${subgroup}`, subgroup_rows, layout));
			});
			result.push(equipment_summary_row(`${group} Total`, group_rows, layout));
			use_rows.push(...group_rows);
		});
		result.push(
			equipment_summary_row(`${bucket.ownership} ${bucket.use_type} Total`, use_rows, layout)
		);
	});

	["Own", "Rental"].forEach((ownership) => {
		const owner_rows = source_rows.filter((row) => (row.ownership || "Own") === ownership);
		if (owner_rows.length) result.push(equipment_summary_row(`${ownership} Total`, owner_rows, layout));
	});
	["Direct", "Indirect"].forEach((use_type) => {
		const use_rows = source_rows.filter((row) => (row.use_type || "Direct") === use_type);
		if (use_rows.length) result.push(equipment_summary_row(`${use_type} Total`, use_rows, layout));
	});
	result.push(equipment_summary_row("Grand Total", source_rows, layout));
	return result;
}

const TABLE_HTML_LAYOUTS = {
	progress_html: {
		title: "Physical P.Report",
		table: "daily_progress",
		groups: ["", "", "", "", "", "", "", "Executed Works Qty", "Executed Works Qty", "Previous Executed", "To Date Executed", "To Date Executed", "%age", "%age", "Remark"],
		columns: ["S.No.", "Pay Item", "Activity Description", "Unit", "Contract Qty (A)", "Revised Qty (B)", "Planned (C)", "Executed (D)", "% of Accomplishment (E=D/C)", "Previous Executed Qty (F)", "To Date Executed Qty (G=D+F)", "%age (H=G/A)", "% of Planned", "% of Contract", "Remark"],
		fields: ["@index", TASK_ITEM_NO_FIELD, "activity", "uom", "contract_qty", "revised_qty", "planned_qty", "executed_qty", "accomplishment_pct", "previous_executed_qty", "to_date_executed_qty", "to_date_pct", "planned_variance_pct", "contract_variance_pct", "remarks"],
		prepare: TREE_PREPARE((row) => row.task, "other"),
	},
	structure_income_html: {
		title: "Structure Income",
		table: "daily_structure_income",
		groups: ["", "", "", "", "", "", "", "Revenue", "Manpower Used (Control)", "Manpower Used (Control)", "Material Used (Control)", "Material Used (Control)", ""],
		columns: ["S.No.", "Pay Item", "Activity Description", "Unit", "Contract Qty", "Rate", "Executed Qty", "Revenue Amount", "Manpower (Control)", "Qty", "Material (Control)", "Qty", "Remark"],
		fields: ["@index", TASK_ITEM_NO_FIELD, "activity", "uom", "contract_qty", "rate", "executed_qty", "amount", "manpower", "manpower_qty", "material", "material_qty", "remarks"],
		prepare: TREE_PREPARE((row) => row.task, "structure"),
	},
	machinery_evaluation_html: {
		title: "Work Evaluation",
		table: "daily_machinery_evaluation",
		groups: ["", "", "", "", "", "Station", "Station", "Time", "Time", "", "Idle Hr.", "Down Hr.", "", "", "", "", "", "", "", "", "", "", "", "", "", "", ""],
		columns: ["No.", "Type", "Owner", "PN", "Activity Description If Operational or Machinary Status If Idle or Down", "Starting", "Ending", "Starting", "Ending", "OH", "Total", "Total", "Mobl", "Total Hour", "Planned Hour", "Unit", "Actual Qty.", "Price Share", "Actual Amount", "Expected Qty.", "Expected Amount", "Sta. out put (per hr)", "Actual out put (per hr)", "Efficiency with respect to sta.", "Availability", "Util.", "Remark and any reason for idle & down"],
		fields: [{ text: true, compute: (row) => (row.s_no ? String(row.s_no) : "") }, "machinery", "ownership", PLATE_FIELD, { compute: machinery_activity_description }, "station_start", "station_end", "start_time", "end_time", { compute: machinery_operating_hours }, { compute: machinery_idle_hours }, { compute: machinery_down_hours }, { compute: machinery_mobilization_hours }, { compute: machinery_total_hours }, "planned_hour", "unit", "actual_qty", "price_share", "amount", "expected_qty", "expected_amount", "standard_output", "output_per_hr", PCT_FIELD("efficiency_pct"), PCT_FIELD("availability_master_pct"), PCT_FIELD("utilization_pct"), "remarks"],
		merge: {
			// No., type, owner, plate and planned hour; availability and utilization (tail) are the
			// machine's, not each task's: one cell per machine.
			columns: [0, 1, 2, 3, 14],
			tail_columns: [3, 2],
			key: (row) => String(row.plate_no || row.plate_number || "").trim(),
		},
		adapt: with_hauling_columns,
		prepare: (rows) => machinery_evaluation_report_rows(rows),
	},
	sub_work_evaluation_html: {
		title: "Work Evaluation - Subcontractor",
		table: "daily_sub_work_evaluation",
		groups: ["", "", "", "", "", "", "Station", "Station", "Time", "Time", "", "Idle Hr.", "Down Hr.", "", "", "", "", "", "Subcontract", "Subcontract", "Revenue", "Revenue", "", "", "", "", "", "", "", ""],
		columns: ["No.", "Subcontractor", "Type", "Owner", "PN", "Activity Description If Operational or Machinary Status If Idle or Down", "Starting", "Ending", "Starting", "Ending", "OH", "Total", "Total", "Mobl", "Total Hour", "Planned Hour", "Unit", "Actual Qty.", "Rate", "Amount", "Rate (Pay Item)", "Amount", "Expected Qty.", "Expected Amount", "Sta. out put (per hr)", "Actual out put (per hr)", "Efficiency with respect to sta.", "Availability", "Util.", "Remark and any reason for idle & down"],
		fields: [{ text: true, compute: (row) => (row.s_no ? String(row.s_no) : "") }, "subcontractor", "machinery", "ownership", PLATE_FIELD, { compute: machinery_activity_description }, "station_start", "station_end", "start_time", "end_time", { compute: machinery_operating_hours }, { compute: machinery_idle_hours }, { compute: machinery_down_hours }, { compute: machinery_mobilization_hours }, { compute: machinery_total_hours }, "planned_hour", "unit", "actual_qty", "price_share", "amount", "revenue_rate", "revenue_amount", "expected_qty", "expected_amount", "standard_output", "output_per_hr", PCT_FIELD("efficiency_pct"), PCT_FIELD("availability_pct"), PCT_FIELD("utilization_pct"), "remarks"],
		merge: {
			columns: [0, 1, 2, 3, 4, 15],
			tail_columns: [3, 2],
			key: (row) =>
				`${String(row.subcontractor || "").trim()}|${String(
					row.plate_no || row.plate_number || ""
				).trim()}`,
		},
		prepare: (rows) => sub_work_evaluation_report_rows(rows),
	},
	structure_income_sub_html: {
		title: "Structure Income - Subcontractor",
		table: "daily_structure_income_sub",
		columns: ["S.No.", "Subcontractor", "Pay Item", "Activity Description", "Unit", "Contract Qty", "Rate", "Executed Qty", "Revenue Amount", "Manpower (Control)", "Qty", "Material (Control)", "Qty", "Remark"],
		fields: ["@index", "subcontractor", TASK_ITEM_NO_FIELD, "activity", "uom", "contract_qty", "rate", "executed_qty", "amount", "manpower", "manpower_qty", "material", "material_qty", "remarks"],
		prepare: TREE_PREPARE((row) => row.task, "structure"),
	},
	oid_html: {
		title: "OID",
		table: "daily_oid",
		groups: ["", "", "", "", "", "", "", "Idle Hr.", "Idle Hr.", "Idle Hr.", "Idle Hr.", "Idle Hr.", "Idle Hr.", "Idle Hr.", "Idle Hr.", "Idle Hr.", "Idle Hr.", "Down Hr.", "Down Hr.", "Down Hr.", "Down Hr.", "Down Hr.", "", ""],
		columns: ["S.No.", "Machinery", "Equipment Type", "Plate No.", "Planned OH", "Actual OH", "Mobilization", "FL", "AD", "OP", "ED", "WC", "LC", "SU", "Payable Idle", "Non Payable Idle", "Idle Total", "WP", "RP", "DS", "UR", "Down Total", "Total OH", "Remark"],
		fields: ["@index", "machinery", "equipment_type", PLATE_FIELD, "planned_oh", "actual_oh", "mobilization_hr", "idle_fl", "idle_ad", "idle_op", "idle_ed", "idle_wc", "idle_lc", "idle_su", "payable_idle_hr", "non_payable_idle_hr", "total_idle_hr", "down_wp", "down_rp", "down_ds", "down_ur", "total_down_hr", "total_oh", "remarks"],
	},
	sub_income_html: {
		title: "Sub Income",
		table: "daily_sub_income",
		columns: ["S.No.", "Subcontractor", "Activity", "Unit", "Rate", "Previous Qty", "This Period Qty", "To Date Qty", "Previous Amount", "Current Amount", "To Date Amount", "Location", "Remark"],
		fields: ["@index", "subcontractor", "activity", "uom", "rate", "previous_qty", "this_period_qty", "to_date_qty", "previous_amount", "current_amount", "to_date_amount", "location", "remarks"],
	},
	st_sub_expense_html: {
		title: "St. Sub Expense",
		table: "daily_st_sub_expense",
		columns: ["S.No.", "Subcontractor", "Activity", "Unit", "Rate", "Previous Qty", "This Period Qty", "To Date Qty", "Previous Amount", "Current Amount", "To Date Amount", "Location", "Remark"],
		fields: ["@index", "subcontractor", "activity", "uom", "rate", "previous_qty", "this_period_qty", "to_date_qty", "previous_amount", "current_amount", "to_date_amount", "location", "remarks"],
	},
	sub_expense_html: {
		title: "Sub Expense",
		table: "daily_sub_expense",
		columns: ["S.No.", "Subcontractor", "Activity", "Unit", "Rate", "Prev Qty", "This Qty", "To Date Qty", "Prev Amount", "Current Amount", "To Date Amount", "Fuel Deduction Prev", "Fuel Deduction Current", "Fuel Deduction To Date", "Net Prev", "Net Current", "Net To Date", "Remark"],
		fields: ["@index", "subcontractor", "activity", "uom", "rate", "previous_qty", "this_period_qty", "to_date_qty", "previous_amount", "current_amount", "to_date_amount", "fuel_deduction_previous", "fuel_deduction_current", "fuel_deduction_to_date", "net_previous_amount", "net_current_amount", "net_to_date_amount", "remarks"],
	},
	detail_revenue_html: {
		title: "Detail Revenue",
		table: "detail_revenue",
		groups: ["", "", "", "", "", "", "", "", "Previous", "This Period", "This Period", "This Period", "To Date", "Previous Amount", "This Period", "This Period", "To Date"],
		columns: ["Bill No", "Item No", "Item Description", "Weight (%)", "Unit", "Contract Quantity", "Rate Per Unit", "Contract Amount", "Previous Executed Qty", "This Period Planned Qty", "This Period Executed Qty", "% of Accomplishment", "To Date Executed Qty", "Previous Executed Amount", "This Period Planned Amount", "This Period Executed Amount", "To Date Executed Amount"],
		fields: ["bill_no", { text: true, compute: (row, frm, index) => task_item_no(frm, row.pay_item) || String(row.__seq || index + 1) }, "activity", "revenue_share_pct", "uom", "contract_qty", "rate", "contract_amount", "previous_qty", "current_planned_qty", "current_executed_qty", { compute: (row) => pct(row.current_executed_qty, row.current_planned_qty) }, "to_date_qty", "previous_amount", { compute: (row) => flt(row.current_planned_qty) * flt(row.rate) }, "current_amount", "to_date_amount"],
		prepare: TREE_PREPARE((row) => row.pay_item),
	},
	equipment_html: {
		title: "Daily Machinery Expense",
		table: "daily_equipment",
		groups: ["", "", "", "Previous", "Previous", "Previous", "Previous", "This Period", "This Period", "This Period", "This Period", "To date", "To date", "To date", "To date", "Rental Rate", "Rental Rate", "Previous Expense", "Previous Expense", "Previous Expense", "This Period Expense", "This Period Expense", "This Period Expense", "To Date Expense", "To Date Expense", "To Date Expense", ""],
		columns: ["No.", "Equipment", "Plate Number", "Op. Hr.", "ID. Hr.", "D. Hr.", "Mob. Hr.", "Op. Hr.", "ID. Hr.", "D. Hr.", "Mob. Hr.", "Op. Hr.", "ID. Hr.", "D. Hr.", "Mob. Hr.", "Operational", "Idle", "Operational", "Idle", "Total", "Operational", "Idle", "Total", "Operational", "Idle", "Total", "Remark"],
		fields: ["@index", "equipment", PLATE_FIELD, "previous_operational_hr", "previous_idle_hr", "previous_down_hr", "previous_mobilization_hr", "actual_oh", "total_idle_hr", "total_down_hr", "mobilization_hr", "to_date_operational_hr", "to_date_idle_hr", "to_date_down_hr", "to_date_mobilization_hr", "rental_rate_op", "rental_rate_idle", { compute: equipment_previous_operational_expense }, { compute: equipment_previous_idle_expense }, { compute: equipment_previous_total_expense }, { compute: equipment_current_operational_expense }, { compute: equipment_current_idle_expense }, "total_rental_expense", { compute: equipment_to_date_operational_expense }, { compute: equipment_to_date_idle_expense }, { compute: equipment_to_date_total_expense }, "remarks"],
		prepare: (rows) => grouped_equipment_rows(rows),
	},
	rcp_production_html: {
		title: "RCP Production Income Amount",
		table: "daily_rcp_production",
		groups: ["", "", "", "Quantity", "Quantity", "Quantity", "", "", "Cement", "Cement", "Cement", ""],
		columns: ["Pipe Type", "Unit", "Total Quantity", "Previous", "This Day", "To-date", "Unit Rate", "Amount", "Sta. Cement Req.", "Actual Consumption", "Discrepancy", "Remark"],
		fields: ["pipe_type", "unit", "total_qty", "previous_qty", "this_day_qty", "to_date_qty", "unit_rate", "amount", "std_cement", "actual_cement", PCT_FIELD("cement_discrepancy_pct"), "remarks"],
	},
	steel_cage_html: {
		title: "Steel Cage Preparation",
		table: "daily_steel_cage",
		groups: ["", "", "", "Quantity", "Quantity", "Quantity", "", "", "Sta. Rebar Req.", "Sta. Rebar Req.", "Actual Rebar Consumption", "Actual Rebar Consumption", "Discrepancy", "Discrepancy", ""],
		columns: ["Pipe Type", "Outer / Inner", "Total Quantity", "Previous", "This Day", "To-date", "Unit Rate", "Amount", "Rebar Ø8 (Berga)", "Rebar Ø6 (m)", "Rebar Ø8 (Berga)", "Rebar Ø6 (m)", "Rebar Ø8 (%)", "Rebar Ø6 (%)", "Remark"],
		fields: ["pipe_type", "cage", "total_qty", "previous_qty", "this_day_qty", "to_date_qty", "unit_rate", "amount", "std_rebar8", "std_rebar6", "actual_rebar8", "actual_rebar6", PCT_FIELD("rebar8_discrepancy_pct"), PCT_FIELD("rebar6_discrepancy_pct"), "remarks"],
	},
	pipe_summary_html: {
		title: "Pipe Production Summary",
		table: "pipe_summary",
		columns: ["Item No.", "Item Description", "Unit", "Total expected number of pipe", "Previous Pipe produced", "This period Pipe produced", "Todate Pipe produced", "Remaining number of pipe"],
		fields: ["@index", "pipe_type", "unit", "total_qty", "previous_qty", "this_period_qty", "to_date_qty", "remaining_qty"],
	},
	fuel_evaluation_html: {
		title: "Fuel Evaluation",
		table: "daily_fuel",
		groups: ["", "", "", "", "A", "B", "C", "D", "E", "F", "G", "H", ""],
		columns: ["S. No", "Machine / Vehicle Type", "Plate No", "Reading", "Previous Engine hr. / Km Reading", "Current Engine hr. / Km Reading", "Traveling Km or Operational Hour", "Standard Fuel Rate Lit/Hr. or Km/Lit", "Actual Consumed Fuel (Litre)", "Expected Fuel (Litre)", "Actual Lit/Hr. or Km/Lit", "Fuel Discrepancy %", "Remark"],
		fields: ["@index", "equipment", PLATE_FIELD, "reading_type", "previous_engine_hr", "current_engine_hr", "traveling_hr", "standard_rate", "actual_fuel", "expected_fuel", "actual_hourly_consumption", PCT_FIELD("fuel_discrepancy_pct"), "remarks"],
		prepare: (rows) => grouped_equipment_rows(rows, TABLE_HTML_LAYOUTS.fuel_evaluation_html),
	},
	fuel_html: {
		title: "Fuel Cost Summary",
		table: "daily_fuel",
		groups: ["", "", "", "", "", "Quantity", "Quantity", "Quantity", "Amount", "Amount", "Amount", "", ""],
		columns: ["S. No.", "Description", "Plate Number", "Unit", "Unit Price", "Previous", "This Day", "To date", "Previous", "This Day", "To date", "Discrepancy %", "Remark"],
		fields: ["@index", "equipment", PLATE_FIELD, "unit", "unit_price", "previous_qty", "quantity", "to_date_qty", "previous_amount", "amount", "to_date_amount", PCT_FIELD("fuel_discrepancy_pct"), "remarks"],
		prepare: (rows) => grouped_equipment_rows(rows, TABLE_HTML_LAYOUTS.fuel_html),
	},
	material_html: {
		title: "Direct and Indirect Material Cost Report",
		table: "daily_material",
		groups: ["", "", "", "", "Quantity", "Quantity", "Quantity", "Quantity", "Quantity", "Amount", "Amount", "Amount", "", ""],
		columns: ["No", "Description", "Unit", "Unit Price", "Previous Balance (Qty)", "Delivery To Project (Qty)", "This Period Consumed Qty", "Rental & Transfer Out", "Current Balance (Qty)", "This Period Consumed Amount", "Previous Period Consumed Amount", "To Date Consumed Amount", "Remark", "Qty to be Distributed"],
		fields: ["@index", "description", "unit", "unit_price", "previous_balance", "delivery_qty", "consumed_qty", "transfer_out_qty", "current_balance", "consumption_amount", "previous_consumption_amount", "to_date_consumption_amount", "remarks", "qty_to_distribute"],
	},
	service_html: {
		title: "Services And Other Expenses",
		table: "daily_service",
		groups: ["", "", "Quantity", "Quantity", "Quantity", "", "Expenditure Amount (Birr)", "Expenditure Amount (Birr)", "Expenditure Amount (Birr)"],
		columns: ["No.", "Expenditure Description", "Previous", "This Period", "To Date", "Rate", "Previous", "This Period", "To Date"],
		fields: ["@index", "description", "qty_previous", "qty_this_period", "qty_to_date", "rate", "amount_previous", "amount_this_period", "amount_to_date"],
	},
	subcontract_html: {
		title: "Subcontract Expense",
		table: "daily_subcontract",
		groups: ["", "", "", "Quantity", "Quantity", "Quantity", "Amount", "Amount", "Amount", ""],
		columns: ["No.", "Contractor", "Description", "Previous", "This Period", "To Date", "Previous", "This Period", "To Date", "Remark"],
		fields: ["@index", "contractor", "description", "qty_previous", "qty_this_period", "qty_to_date", "previous_amount", "current_amount", "to_date_amount", "remarks"],
	},
	detail_expense_html: {
		title: "Detail Expense",
		table: "detail_expense",
		groups: ["", "", "Previous Period", "Previous Period", "This Period", "This Period", "To Date", "To Date"],
		columns: ["S.No.", "Description", "Previous Period", "Percentile", "This Period", "Pecrcentile", "To Date", "Percentile"],
		fields: ["s_no", "description", "previous_amount", "previous_pct", "current_amount", "current_pct", "to_date_amount", "to_date_pct"],
	},
	income_summary_html: {
		title: "Income Expense Summary",
		table: "income_expense_summary",
		groups: ["", "", "Contract", "Plan", "Plan", "Plan", "Income", "Income", "Income", "Expense", "Expense", "Expense", "Profit", "Profit", "Share"],
		columns: ["S.No.", "Description", "Contract Amount", "Previous Plan", "Current Plan", "To Date Plan", "Previous Income", "Current Income", "To Date Income", "Previous Expense", "Current Expense", "To Date Expense", "Current Profit", "Margin %", "Share %"],
		fields: [BILL_SEQ_FIELD, "item", { compute: income_contract_amount }, "previous_plan_amount", "current_plan_amount", "to_date_plan_amount", "previous_income_amount", "current_income_amount", "to_date_income_amount", "previous_expense_amount", "current_expense_amount", "to_date_expense_amount", "current_profit", "margin_pct", "execution_share_pct"],
	},
	payment_html: {
		title: "Payment vs Accomplishment",
		table: "payment_vs_accomplishment",
		groups: ["", "", "Executed", "Executed", "Executed", "Executed", "Executed", "Certified", "Variance", ""],
		columns: ["Item", "Description", "Contract Amount", "Previous Executed", "This Period Executed", "To Date Executed", "To Date Executed %", "To Date Certified", "Variance", "Remark"],
		fields: [BILL_SEQ_FIELD, "description", "contract_amount", "previous_executed", "current_executed", "to_date_executed", "executed_pct", "certified_to_date", "variance_amount", "remarks"],
	},
	plan_html: {
		title: "Plan vs Accomplishment",
		table: "plan_vs_accomplishment",
		groups: ["", "", "Plan", "Plan", "Plan", "Actual", "Actual", "Actual", "Expense", "Expense", "Expense", "Variance", "Variance", "Variance", "Variance", "Adjustment", "Adjustment"],
		columns: ["Item", "Description", "Previous Plan", "Current Plan", "To Date Plan", "Previous Actual", "Current Actual", "To Date Actual", "Previous Expense", "Current Expense", "To Date Expense", "Plan Variance", "Plan Variance %", "Expense Variance", "Expense Variance %", "Price Adjustment %", "Adjusted Amount"],
		fields: [BILL_SEQ_FIELD, "description", "previous_plan_amount", "current_plan_amount", "to_date_plan_amount", "previous_actual_amount", "current_actual_amount", "to_date_actual_amount", "previous_expense_amount", "current_expense_amount", "to_date_expense_amount", "plan_variance_amount", "plan_variance_pct", "expense_variance_amount", "expense_variance_pct", "price_adjustment_pct", "adjusted_amount"],
	},
	issue_html: {
		title: "Mobilization, Problems and Accidents",
		table: "daily_issue",
		columns: ["No.", "Type", "Description", "Effect", "Equipment Type", "Plate No.", "Status", "Responsible", "Action Taken", "Remark"],
		fields: ["@index", "issue_type", "description", "effect", "equipment_type", "plate_no", "status", "responsible", "action_taken", "remarks"],
	},
};

function equipment_idle_rate(row) {
	return flt(row.rental_rate_idle) || flt(row.rental_rate_op);
}

function equipment_previous_operational_expense(row) {
	return flt(
		flt(row.previous_operational_hr) * flt(row.rental_rate_op) +
			flt(row.previous_mobilization_hr) * flt(row.rental_rate_op),
		2
	);
}

function equipment_previous_idle_expense(row) {
	return flt(flt(row.previous_idle_hr) * equipment_idle_rate(row), 2);
}

function equipment_previous_total_expense(row) {
	return flt(
		equipment_previous_operational_expense(row) + equipment_previous_idle_expense(row),
		2
	);
}

function equipment_current_operational_expense(row) {
	return flt(
		(flt(row.actual_oh) + flt(row.mobilization_hr)) * flt(row.rental_rate_op),
		2
	);
}

function equipment_current_idle_expense(row) {
	return flt(flt(row.total_idle_hr) * equipment_idle_rate(row), 2);
}

function equipment_to_date_operational_expense(row) {
	return flt(
		equipment_previous_operational_expense(row) + equipment_current_operational_expense(row),
		2
	);
}

function equipment_to_date_idle_expense(row) {
	return flt(
		equipment_previous_idle_expense(row) + equipment_current_idle_expense(row),
		2
	);
}

function equipment_to_date_total_expense(row) {
	return flt(
		equipment_previous_total_expense(row) +
			flt(row.total_rental_expense, 2),
		2
	);
}

function income_contract_amount(row, frm) {
	if (!frm) return 0;
	const rows = frm.doc.detail_revenue || [];
	if ((billCache[frm.doc.project] || []).length) {
		if (row.section !== "Total") return bill_contract_amount(frm, row.bill_no, rows.filter((r) => r.bill_no === row.bill_no));
		const groups = bill_groups(frm);
		return flt(Object.keys(groups).reduce((total, bill_no) => total + bill_contract_amount(frm, bill_no, groups[bill_no]), 0), 2);
	}
	const matching =
		row.section === "Total" ? rows : rows.filter((revenue) => revenue.bill_no === row.bill_no);
	return flt(
		matching.reduce((total, revenue) => total + flt(revenue.contract_amount), 0),
		2
	);
}

function frm_task_options(frm, group) {
	return (taskOptionCache[frm.doc.project] || [])
		.filter((option) => option.group === group)
		.map((option) => option.name);
}

function task_filter(names) {
	return {
		filters: {
			name: ["in", names.length ? names : ["__no_task__"]],
		},
	};
}

function load_task_options(frm, force = false) {
	if (!frm.doc.project) {
		set_task_link_queries(frm);
		return;
	}
	if (!force && taskOptionCache[frm.doc.project]) {
		set_task_link_queries(frm);
		return;
	}
	frappe.call({
		method: `${NS}.get_task_options`,
		args: { project: frm.doc.project, group: "all" },
		callback: (r) => {
			taskOptionCache[frm.doc.project] = r.message || [];
			set_task_link_queries(frm);
			if (frm.doc) render_table_html(frm);
		},
	});
	const project = frm.doc.project;
	frappe.call({
		method: `${NS}.get_task_groups`,
		args: { project },
		callback: (r) => {
			taskGroupCache[project] = r.message || [];
			if (frm.doc && frm.doc.project === project) render_table_html(frm);
		},
	});
	frappe.call({
		method: `${NS}.get_project_bills`,
		args: { project },
		callback: (r) => {
			billCache[project] = r.message || [];
			if (frm.doc && frm.doc.project === project) render_table_html(frm);
		},
	});
}

function set_task_link_queries(frm) {
	const field_defs =
		(frm.meta && frm.meta.fields) ||
		Object.values(frm.fields_dict || {}).map((field) => field.df);
	const table_fields = field_defs.filter((df) => df && df.fieldtype === "Table");
	table_fields.forEach((table_df) => {
		const child_fields = frappe.meta.get_docfields(table_df.options) || [];
		child_fields
			.filter((df) => df.fieldtype === "Link" && df.options === "Task")
			.forEach((df) => {
				frm.set_query(df.fieldname, table_df.fieldname, () => {
					if (!frm.doc.project) return {};
					if (table_df.fieldname === "daily_machinery_evaluation") {
						// Machines may work on any open pay item of the project, planned or not,
						// structures included.
						return {
							filters: { project: frm.doc.project, is_group: 0, status: ["!=", "Cancelled"] },
						};
					}
					const group = table_df.fieldname === "daily_structure_income" ? "structure" : "other";
					return task_filter(frm_task_options(frm, group));
				});
			});
	});
}

frappe.ui.form.on("Daily Monitoring", {
	setup(frm) {
		["weekly_plan", "monthly_plan", "operational_plan", "master_plan"].forEach((field) => {
			frm.set_query(field, () =>
				frm.doc.project ? { filters: { project: frm.doc.project } } : {}
			);
		});
		// Work Evaluation: only the machines located at the project (Equipment Master location).
		frm.set_query("machinery", "daily_machinery_evaluation", (doc) => ({
			query: `${NS}.machinery_query`,
			filters: { project: doc.project || "" },
		}));
		frm.set_query("plate_no", "daily_machinery_evaluation", (doc, cdt, cdn) => {
			const row = locals[cdt][cdn] || {};
			return {
				query: `${NS}.equipment_query`,
				filters: { project: doc.project || "", machinery: row.machinery || "" },
			};
		});
		load_task_options(frm);
	},

	onload_post_render(frm) {
		load_task_options(frm);
		calculate_source_rows(frm);
		render_table_html(frm);
		render_summary(frm);
		render_dr_summary(frm);
	},

	refresh(frm) {
		ensure_table_styles();
		frm.add_custom_button(
			__("Load Planned Day"),
			() => load_planned_day(frm),
			__("Plan")
		);
		if (frm.doc.docstatus === 0) {
			frm.add_custom_button(
				__("Get Machines from Weekly Plan"),
				() => load_planned_machines(frm),
				__("Plan")
			);
			const evaluation_grid = frm.fields_dict.daily_machinery_evaluation?.grid;
			if (evaluation_grid) {
				evaluation_grid.add_custom_button(__("Get Machines from Weekly Plan"), () => load_planned_machines(frm));
			}
		}
		frm.add_custom_button(
			__("Fetch Daily Costs"),
			() => load_daily_costs(frm),
			__("Plan")
		);
		frm.add_custom_button(
			__("Build Report Tabs"),
			() => calculate_all(frm),
			__("Plan")
		);
		frm.add_custom_button(
			__("Copy Equipment to Fuel"),
			() => copy_equipment_to_fuel(frm),
			__("Plan")
		);
		frm.add_custom_button(
			__("Rebuild Sub Income"),
			() => {
				frm.set_value("sub_income_deleted_rows", "").then(() => {
					calculate_all(frm);
					frm.dirty();
				});
			},
			__("Sub Income")
		);
		set_day_of_week(frm);
		show_weekly_plan_banner(frm);
		render_table_html(frm);
		render_summary(frm);
		render_dr_summary(frm);
		render_manpower_payroll(frm);
	},

	project(frm) {
		render_manpower_payroll(frm);
		prefill_from_project(frm);
		try_resolve_weekly_plan(frm);
		load_daily_costs(frm, { silent: true });
	},

	weekly_plan(frm) {
		prefill_from_weekly(frm);
		show_weekly_plan_banner(frm);
	},

	report_date(frm) {
		render_manpower_payroll(frm);
		set_day_of_week(frm);
		try_resolve_weekly_plan(frm);
		load_daily_costs(frm, { silent: true });
		calculate_all(frm);
		show_weekly_plan_banner(frm);
	},

	contract_amount: recalculate_all,
	supplementary_agreement: recalculate_all,
	variation_amount: recalculate_all,
	apply_overhead: recalculate_all,

	validate(frm) {
		try {
			prepare_form_for_save(frm);
		} catch (error) {
			console.error("Daily Monitoring save preparation failed", error);
		}
	},

	after_save(frm) {
		render_table_html(frm);
		render_summary(frm);
		render_dr_summary(frm);
		render_manpower_payroll(frm, true);
	},
});

frappe.ui.form.on("Daily Monitoring Progress", {
	task: fetch_task_values,
	planned_qty: recalc_progress_row,
	executed_qty: recalc_progress_row,
	previous_executed_qty: recalc_progress_row,
	rate: recalc_progress_row,
	contract_qty: recalc_progress_row,
	revised_qty: recalc_progress_row,
	daily_progress_remove: recalculate_all,
});

frappe.ui.form.on("Daily Monitoring Structure Income", {
	task: fetch_structure_income_task_values,
	executed_qty: recalc_structure_income_row,
	rate: recalc_structure_income_row,
	daily_structure_income_remove: recalculate_all,
});

frappe.ui.form.on("Daily Monitoring Machinery Evaluation", {
	task: fetch_machinery_evaluation_task_values,
	plate_no: fetch_machinery_evaluation_plate_values,
	machinery: recalc_machinery_evaluation_row,
	station_start: recalc_machinery_evaluation_row,
	station_end: recalc_machinery_evaluation_row,
	loading_station: recalc_machinery_evaluation_row,
	offset_km: recalc_machinery_evaluation_row,
	load_unload_hr: recalc_machinery_evaluation_row,
	truck_capacity_m3: recalc_machinery_evaluation_row,
	oid: recalc_machinery_evaluation_row,
	start_time: recalc_machinery_evaluation_row,
	end_time: recalc_machinery_evaluation_row,
	idle_reason: recalc_machinery_evaluation_row,
	down_reason: recalc_machinery_evaluation_row,
	unit: recalc_machinery_evaluation_row,
	planned_hour: sync_planned_hour,
	actual_qty: recalc_machinery_evaluation_row,
	price_share: recalc_machinery_evaluation_row,
	standard_output: recalc_machinery_evaluation_row,
	daily_machinery_evaluation_remove: recalculate_all,
});

frappe.ui.form.on("Daily Monitoring Sub Work Evaluation", {
	task: fetch_machinery_evaluation_task_values,
	// the subcontractor's machine and plate are typed, not linked to our masters
	plate_number(frm, cdt, cdn) {
		const row = current_row(frm, cdt, cdn);
		const hours = row && flt(machine_planned_hours(frm, row));
		if (hours && flt(row.planned_hour) !== hours) frappe.model.set_value(cdt, cdn, "planned_hour", hours);
		recalculate_all(frm);
	},
	oid: recalc_sub_work_evaluation_row,
	start_time: recalc_sub_work_evaluation_row,
	end_time: recalc_sub_work_evaluation_row,
	idle_reason: recalc_sub_work_evaluation_row,
	down_reason: recalc_sub_work_evaluation_row,
	unit: recalc_sub_work_evaluation_row,
	planned_hour: sync_planned_hour,
	actual_qty: recalc_sub_work_evaluation_row,
	price_share: recalc_sub_work_evaluation_row,
	standard_output: recalc_sub_work_evaluation_row,
	daily_sub_work_evaluation_remove: recalculate_all,
});

frappe.ui.form.on("Daily Monitoring Structure Income Sub", {
	task: fetch_structure_income_task_values,
	executed_qty: recalc_structure_income_sub_row,
	rate: recalc_structure_income_sub_row,
	daily_structure_income_sub_remove: recalculate_all,
});

frappe.ui.form.on("Daily Monitoring OID", {
	total_oh: recalculate_all,
	daily_oid_remove: recalculate_all,
});

frappe.ui.form.on("Daily Monitoring Equipment", {
	plate_no: fetch_equipment_values,
	actual_oh: recalc_equipment_row,
	mobilization_hr: recalc_equipment_row,
	idle_fl: recalc_equipment_row,
	idle_ad: recalc_equipment_row,
	idle_op: recalc_equipment_row,
	idle_ed: recalc_equipment_row,
	idle_wc: recalc_equipment_row,
	idle_lc: recalc_equipment_row,
	idle_su: recalc_equipment_row,
	payable_idle_hr: recalc_equipment_row,
	down_wp: recalc_equipment_row,
	down_rp: recalc_equipment_row,
	down_ds: recalc_equipment_row,
	down_ur: recalc_equipment_row,
	rental_rate_op: recalc_equipment_row,
	rental_rate_idle: recalc_equipment_row,
	daily_equipment_remove: recalculate_all,
});

// RCP production and steel cages (mirrors _calculate_rcp_row / _calculate_steel_cage_row).
function calc_rcp_row(row) {
	const this_day = flt(row.this_day_qty);
	row.to_date_qty = flt(flt(row.previous_qty) + this_day, 4);
	row.amount = flt(this_day * flt(row.unit_rate), 2);
	row.std_cement = flt(this_day * flt(row.cement_factor), 4);
	row.cement_discrepancy_pct = row.std_cement ? pct(flt(row.actual_cement), row.std_cement) : 0;
}

function calc_steel_cage_row(row) {
	const this_day = flt(row.this_day_qty);
	row.to_date_qty = flt(flt(row.previous_qty) + this_day, 4);
	row.amount = flt(this_day * flt(row.unit_rate), 2);
	row.std_rebar8 = flt(this_day * flt(row.rebar8_factor), 4);
	row.std_rebar6 = flt(this_day * flt(row.rebar6_factor), 4);
	row.rebar8_discrepancy_pct = row.std_rebar8 ? pct(flt(row.actual_rebar8), row.std_rebar8) : 0;
	row.rebar6_discrepancy_pct = row.std_rebar6 ? pct(flt(row.actual_rebar6), row.std_rebar6) : 0;
}

function recalc_production_row(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row) return;
	if (cdt === "Daily Monitoring RCP Production") calc_rcp_row(row);
	else calc_steel_cage_row(row);
	refresh_child_row(frm, cdt, cdn);
	render_table_html(frm);
}

const RCP_EVENTS = {};
["this_day_qty", "unit_rate", "cement_factor", "actual_cement", "total_qty"].forEach((f) => (RCP_EVENTS[f] = recalc_production_row));
frappe.ui.form.on("Daily Monitoring RCP Production", RCP_EVENTS);
const CAGE_EVENTS = {};
["this_day_qty", "unit_rate", "rebar8_factor", "rebar6_factor", "actual_rebar8", "actual_rebar6", "total_qty"].forEach(
	(f) => (CAGE_EVENTS[f] = recalc_production_row)
);
frappe.ui.form.on("Daily Monitoring Steel Cage", CAGE_EVENTS);

frappe.ui.form.on("Daily Monitoring Fuel", {
	plate_no: fetch_fuel_values,
	reading_type: recalc_fuel_row,
	previous_engine_hr: recalc_fuel_row,
	current_engine_hr: recalc_fuel_row,
	traveling_hr: recalc_fuel_row,
	standard_rate: recalc_fuel_row,
	actual_fuel: recalc_fuel_row,
	unit_price: recalc_fuel_row,
	quantity: recalc_fuel_row,
	daily_fuel_remove: recalculate_all,
});

frappe.ui.form.on("Daily Monitoring Manpower", {
	labor: fetch_manpower_values,
	quantity: recalc_manpower_row,
	daily_salary: recalc_manpower_row,
	normal_overtime: recalc_manpower_row,
	sunday_overtime: recalc_manpower_row,
	holiday_overtime: recalc_manpower_row,
	pension: recalc_manpower_row,
	previous_expense: recalc_manpower_row,
	this_period_expense: recalc_manpower_row,
	daily_manpower_remove: recalculate_all,
});

frappe.ui.form.on("Daily Monitoring Material", {
	item_code: fetch_material_values,
	material: fetch_material_values,
	previous_balance: recalc_material_row,
	delivery_qty: recalc_material_row,
	consumed_qty: recalc_material_row,
	transfer_out_qty: recalc_material_row,
	unit_price: recalc_material_row,
	executed_qty: recalc_material_row,
	standard_consumption: recalc_material_row,
	consumption_qty: recalc_material_row,
	previous_consumption_amount: recalc_material_row,
	daily_material_remove: recalculate_all,
});

frappe.ui.form.on("Daily Monitoring Service", {
	qty_previous: recalc_service_row,
	qty_this_period: recalc_service_row,
	rate: recalc_service_row,
	daily_service_remove: recalculate_all,
});

frappe.ui.form.on("Daily Monitoring Subcontract Expense", {
	qty_previous: recalc_subcontract_row,
	qty_this_period: recalc_subcontract_row,
	rate: recalc_subcontract_row,
	previous_amount: recalc_subcontract_row,
	daily_subcontract_remove: recalculate_all,
});

frappe.ui.form.on("Daily Monitoring Sub Income", {
	previous_qty: recalc_sub_amount_row,
	this_period_qty: recalc_sub_amount_row,
	rate: recalc_sub_amount_row,
	before_daily_sub_income_remove(frm, cdt, cdn) {
		const row = current_row(frm, cdt, cdn);
		if (!row || row.source_row !== SUB_INCOME_SOURCE) return;
		const deleted = sub_income_deleted_keys(frm);
		deleted.add(sub_income_match_key(row.subcontractor, row.activity));
		set_sub_income_deleted_keys(frm, deleted);
	},
	daily_sub_income_remove: recalculate_all,
});

frappe.ui.form.on("Daily Monitoring St Sub Expense", {
	previous_qty: recalc_sub_amount_row,
	this_period_qty: recalc_sub_amount_row,
	rate: recalc_sub_amount_row,
	daily_st_sub_expense_remove: recalculate_all,
});

frappe.ui.form.on("Daily Monitoring Sub Expense", {
	previous_qty: recalc_sub_amount_row,
	this_period_qty: recalc_sub_amount_row,
	rate: recalc_sub_amount_row,
	fuel_deduction_previous: recalc_sub_amount_row,
	fuel_deduction_current: recalc_sub_amount_row,
	fuel_deduction_to_date: recalc_sub_amount_row,
	daily_sub_expense_remove: recalculate_all,
});

frappe.ui.form.on("Daily Monitoring Payment vs Accomplishment", {
	certified_previous: refresh_payment_totals,
	certified_current: refresh_payment_totals,
	certified_to_date: refresh_payment_totals,
});

frappe.ui.form.on("Daily Monitoring Plan vs Accomplishment", {
	price_adjustment_pct: refresh_plan_totals,
});

function pct(numerator, denominator) {
	return flt(denominator) ? flt((flt(numerator) / flt(denominator)) * 100, 2) : 0;
}

function value_or(value, fallback) {
	return value === undefined || value === null || value === "" ? fallback : value;
}

function bill_no_from_pay_item(value) {
	if (!value) return "Bill 1";
	const text = String(value).trim();
	const separators = ["-", ".", "/"];
	for (const separator of separators) {
		if (text.includes(separator)) return text.split(separator)[0].trim() || "Bill 1";
	}
	return text;
}


function current_row(frm, cdt, cdn) {
	return (locals[cdt] && locals[cdt][cdn]) || null;
}

function refresh_child_row(frm, cdt, cdn) {
	// fields_dict is keyed by the table's fieldname (the row's parentfield), not the child doctype.
	const row = (locals[cdt] && locals[cdt][cdn]) || {};
	const parentfield = row.parentfield;
	if (!parentfield) return;
	const field = frm.fields_dict && frm.fields_dict[parentfield];
	const grid = field && field.grid;
	if (grid && cdn && typeof grid.refresh_row === "function") {
		grid.refresh_row(cdn);
		return;
	}
	frm.refresh_field(parentfield);
}

function set_day_of_week(frm) {
	if (!frm.doc.report_date) return;
	const labels = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
	const date = frappe.datetime.str_to_obj(frm.doc.report_date);
	const day = labels[date.getDay()];
	if (frm.doc.day_of_week !== day) frm.set_value("day_of_week", day);
}

function show_weekly_plan_banner(frm) {
	if (frm.doc.weekly_plan) {
		frappe.show_alert({ message: __("Linked Weekly Plan: {0}", [frm.doc.weekly_plan]), indicator: "blue" }, 4);
	}
}

function try_resolve_weekly_plan(frm) {
	if (!frm.doc.report_date) return;
	frappe.call({
		method: `${NS}.find_weekly_plan_for_date`,
		args: { project: frm.doc.project || null, report_date: frm.doc.report_date },
		callback(r) {
			const wp = r.message;
			if (wp && wp.name) {
				if (frm.doc.weekly_plan !== wp.name) {
					frm.set_value("weekly_plan", wp.name).then(() => {
						show_weekly_plan_banner(frm);
						if ((frm.doc.daily_progress || []).length === 0) {
							load_planned_day(frm);
						}
					});
				} else {
					show_weekly_plan_banner(frm);
				}
			} else if (frm.doc.weekly_plan) {
				// No Weekly Plan covers the new date: unlink the old one (its window no longer
				// fits) and take the reporting period back from the project's plans.
				const old_plan = frm.doc.weekly_plan;
				frm.set_value("weekly_plan", null).then(() => {
					show_weekly_plan_banner(frm);
					reset_reporting_period(frm);
				});
				frappe.show_alert(
					{
						message: __("No Weekly Plan covers {0}: {1} was unlinked.", [
							frappe.datetime.str_to_user(frm.doc.report_date),
							old_plan,
						]),
						indicator: "orange",
					},
					7
				);
			}
		}
	});
}

function reset_reporting_period(frm) {
	if (!frm.doc.project) return;
	frappe.call({
		method: `${NS}.get_project_defaults`,
		args: { project: frm.doc.project, report_date: frm.doc.report_date || null },
		callback(r) {
			const values = r.message || {};
			const updates = {};
			["reporting_from", "reporting_to"].forEach((field) => {
				updates[field] = values[field] || null;
			});
			frm.set_value(updates);
		},
	});
}

function prefill_from_project(frm) {
	if (!frm.doc.project) return;
	frappe.call({
		method: `${NS}.get_project_defaults`,
		args: { project: frm.doc.project, report_date: frm.doc.report_date || null },
		freeze: true,
		freeze_message: __("Fetching project details..."),
		callback(r) {
			const values = r.message || {};
			if (!Object.keys(values).length) return;
			frm.set_value(values);
			load_task_options(frm, true);
			calculate_all(frm);
		},
	});
}

function prefill_from_weekly(frm) {
	if (!frm.doc.weekly_plan) return;
	frappe.db.get_doc("Weekly Plan", frm.doc.weekly_plan).then((wp) => {
		const updates = {
			project: wp.project,
			reporting_from: wp.start_date,
			reporting_to: wp.end_date,
			consultant: wp.consultant,
			client: wp.client,
			monthly_plan: wp.monthly_plan,
		};
		if (!frm.doc.report_date) updates.report_date = wp.start_date;
		frm.set_value(updates);

		if (!wp.monthly_plan) return;
		frappe.db.get_doc("Monthly Plan", wp.monthly_plan).then((mp) => {
			frm.set_value({
				operational_plan: mp.operational_plan,
				master_plan: mp.master_plan,
			});
			if (!mp.master_plan) return;
			frappe.db.get_doc("Master Plan", mp.master_plan).then((master) => {
				frm.set_value({
					contractor: master.contractor,
					consultant: master.consultant || wp.consultant,
					client: master.client || wp.client,
				});
			});
		});
	});
}

function load_planned_day(frm) {
	if (!frm.doc.weekly_plan) {
		frappe.msgprint(__("Select a Weekly Plan first."));
		return;
	}
	if (!frm.doc.report_date) {
		frappe.msgprint(__("Select a Report Date first."));
		return;
	}

	frappe.call({
		method: `${NS}.get_daily_seed`,
		args: {
			weekly_plan: frm.doc.weekly_plan,
			report_date: frm.doc.report_date,
			project: frm.doc.project,
		},
		freeze: true,
		freeze_message: __("Loading the planned day..."),
		callback(r) {
			const data = r.message || {};
			// Plan of the day: planned qty per task, one Work Evaluation row per machine and
			// task (the site adds times, OID status and actual qty), the machines' rental
			// rates, and planned manpower / material merged into the rows already there.
			fill_table(frm, "daily_progress", data.progress, PROGRESS_FIELDS);
			merge_planned_machines(frm, data.machinery_evaluation);
			merge_planned_rows(frm, "daily_equipment", data.equipment, ["plate_no"], EQUIPMENT_FIELDS);
			merge_planned_rows(frm, "daily_manpower", data.manpower, ["labor"], MANPOWER_FIELDS);
			merge_planned_rows(frm, "daily_material", data.material, ["material", "item_code"], MATERIAL_FIELDS);
			load_daily_costs(frm, { silent: true });
			calculate_all(frm);
			frm.dirty();
			frappe.show_alert({
				message: __("Loaded Day {0}: {1} task(s), {2} machine row(s). Enter times, status and actual qty in Work Evaluation.", [
					data.day_no || 0,
					(data.progress || []).length,
					(data.machinery_evaluation || []).length,
				]),
				indicator: "green",
			});
		},
	});
}

// Fields of a Work Evaluation row that come from the Weekly Plan (machine, task and the day's
// planned hours). Times, OID status, stations, actual qty and remarks are the site's.
const EVALUATION_PLAN_FIELDS = ["machinery", "plate_no", "task", "unit", "planned_hour", "standard_output", "price_share"];

function evaluation_key(row) {
	return [row.task || "", row.machinery || "", row.plate_no || ""].join("\u0000");
}

function merge_planned_machines(frm, rows) {
	// The planned machine rows of the day go into Work Evaluation: a row already there for the
	// same task + machine + plate keeps what the site typed and only gets the plan fields; new
	// rows are added as Operational with no actuals; rows the site added itself stay.
	const existing = {};
	(frm.doc.daily_machinery_evaluation || []).forEach((row) => {
		const key = evaluation_key(row);
		if (!existing[key]) existing[key] = row;
	});
	let added = 0;
	let updated = 0;
	(rows || []).forEach((source) => {
		let row = existing[evaluation_key(source)];
		if (row) {
			updated += 1;
		} else {
			row = frm.add_child("daily_machinery_evaluation", { oid: "Operational", actual_qty: 0 });
			existing[evaluation_key(source)] = row;
			added += 1;
		}
		EVALUATION_PLAN_FIELDS.forEach((field) => {
			if (source[field] !== undefined && source[field] !== null) row[field] = source[field];
		});
	});
	frm.refresh_field("daily_machinery_evaluation");
	return { added, updated };
}

function load_planned_machines(frm) {
	if (!frm.doc.weekly_plan) {
		frappe.msgprint(__("Select a Weekly Plan first."));
		return;
	}
	if (!frm.doc.report_date) {
		frappe.msgprint(__("Select a Report Date first."));
		return;
	}
	frappe.call({
		method: `${NS}.get_daily_seed`,
		args: {
			weekly_plan: frm.doc.weekly_plan,
			report_date: frm.doc.report_date,
			project: frm.doc.project,
		},
		freeze: true,
		freeze_message: __("Getting the planned machines..."),
		callback(r) {
			const rows = (r.message || {}).machinery_evaluation || [];
			if (!rows.length) {
				frappe.msgprint(__("The Weekly Plan has no machine hours on {0}.", [frappe.datetime.str_to_user(frm.doc.report_date)]));
				return;
			}
			const result = merge_planned_machines(frm, rows);
			calculate_all(frm);
			frm.dirty();
			frappe.show_alert({
				message: __("Work Evaluation: {0} machine row(s) added, {1} updated. Enter times, status and actual qty.", [
					result.added,
					result.updated,
				]),
				indicator: "green",
			});
		},
	});
}

function child_row_values(row) {
	const ignore = new Set([
		"name",
		"idx",
		"owner",
		"creation",
		"modified",
		"modified_by",
		"docstatus",
		"parent",
		"parenttype",
		"parentfield",
	]);
	const values = {};
	Object.keys(row || {}).forEach((key) => {
		if (key.startsWith("__") || ignore.has(key)) return;
		if (row[key] === undefined || row[key] === null || row[key] === "") return;
		values[key] = row[key];
	});
	return values;
}

function row_keys(row, key_fields) {
	return key_fields.filter((field) => row[field]).map((field) => `${field}\u0000${row[field]}`);
}

function merge_source_rows(existing_rows, source_rows, key_fields) {
	// Mirrors _merge_cost_rows: a source row takes over the existing rows with the same key
	// and keeps what it does not bring itself (planned qty, overtime, remarks...).
	const existing = (existing_rows || []).map(child_row_values);
	const used = new Set();
	const merged = (source_rows || []).map((source) => {
		const keys = new Set(row_keys(source, key_fields));
		let carried = {};
		existing.forEach((row, index) => {
			if (used.has(index)) return;
			if (row_keys(row, key_fields).some((key) => keys.has(key))) {
				used.add(index);
				carried = Object.assign(carried, row);
			}
		});
		return Object.assign(carried, source);
	});
	const kept = existing.filter((row, index) => !used.has(index) && !row.source_document);
	return kept.concat(merged);
}

function merge_planned_rows(frm, table, rows, key_fields, fields) {
	// Planned values go into the matching row (actuals untouched); new rows are added.
	// Rows that are not in today's plan lose their planned qty.
	const planned = (rows || []).map((source) => {
		const values = {};
		fields.forEach((field) => {
			if (source[field] !== undefined && source[field] !== null) values[field] = source[field];
		});
		return values;
	});
	const existing = (frm.doc[table] || []).map(child_row_values);
	const used = new Set();
	planned.forEach((values) => {
		const keys = new Set(row_keys(values, key_fields));
		const index = existing.findIndex(
			(row, i) => !used.has(i) && row_keys(row, key_fields).some((key) => keys.has(key))
		);
		if (index < 0) {
			existing.push(values);
			used.add(existing.length - 1);
			return;
		}
		used.add(index);
		const row = existing[index];
		Object.keys(values).forEach((field) => {
			// Plan figures overwrite; anything else only fills an empty cell.
			if (["planned_qty", "planned_oh", "standard_consumption"].includes(field) || row[field] === undefined) {
				row[field] = values[field];
			}
		});
	});
	existing.forEach((row, index) => {
		if (!used.has(index) && row.planned_qty !== undefined) row.planned_qty = 0;
	});
	set_table(frm, table, existing);
}

function merge_daily_cost_rows(frm, data) {
	set_table(frm, "daily_manpower", merge_source_rows(frm.doc.daily_manpower, data.manpower, ["labor"]));
	set_table(
		frm,
		"daily_material",
		merge_source_rows(frm.doc.daily_material, data.material, ["item_code", "material"])
	);
	calculate_all(frm);
	frm.dirty();
}

function load_daily_costs(frm, options = {}) {
	if (!frm.doc.project || !frm.doc.report_date) return;
	frappe.call({
		method: `${NS}.get_daily_costs`,
		args: { project: frm.doc.project, report_date: frm.doc.report_date },
		freeze: !options.silent,
		freeze_message: __("Fetching daily costs..."),
		callback(r) {
			const data = r.message || { manpower: [], material: [] };
			merge_daily_cost_rows(frm, data);
			if (options.silent) return;
			frappe.show_alert({
				message: __("Loaded {0} manpower and {1} material row(s)", [
					(data.manpower || []).length,
					(data.material || []).length,
				]),
				indicator: "green",
			});
		},
	});
}

function copy_equipment_to_fuel(frm) {
	const equipment = (frm.doc.daily_equipment || []).filter((row) => row.plate_no);
	if (!equipment.length) {
		frappe.msgprint(__("There are no equipment rows to copy."));
		return;
	}
	const existing = new Set((frm.doc.daily_fuel || []).map((row) => row.plate_no));
	equipment.forEach((source) => {
		if (!existing.has(source.plate_no)) {
			const row = frm.add_child("daily_fuel");
			row.equipment = source.equipment;
			row.plate_no = source.plate_no;
			row.ownership = source.ownership;
			row.use_type = source.use_type;
			row.equipment_group = source.equipment_group;
			row.subgroup = source.subgroup;
			set_fuel_defaults(row);
		}
	});
	frm.refresh_field("daily_fuel");
	frm.dirty();
}

function fill_table(frm, table, rows, fields) {
	frm.clear_table(table);
	(rows || []).forEach((source) => {
		const row = frm.add_child(table);
		fields.forEach((field) => {
			if (source[field] !== undefined && source[field] !== null) row[field] = source[field];
		});
	});
	frm.refresh_field(table);
}

function table_value_equal(left, right) {
	const left_empty = left === undefined || left === null || left === "";
	const right_empty = right === undefined || right === null || right === "";
	if (left_empty || right_empty) return left_empty && right_empty;
	if (typeof left === "number" || typeof right === "number") return flt(left) === flt(right);
	return String(left) === String(right);
}

function table_rows_equal(current_rows, next_rows) {
	if ((current_rows || []).length !== (next_rows || []).length) return false;
	return (next_rows || []).every((values, index) => {
		const current = current_rows[index] || {};
		return Object.keys(values || {}).every((field) =>
			table_value_equal(current[field], values[field])
		);
	});
}

function set_table(frm, table, rows) {
	if (table_rows_equal(frm.doc[table] || [], rows || [])) return;
	frm.clear_table(table);
	(rows || []).forEach((values) => {
		const row = frm.add_child(table);
		Object.keys(values || {}).forEach((field) => {
			row[field] = values[field];
		});
	});
	frm.refresh_field(table);
}

function fetch_task_values(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row || !row.task) return;
	const task_id = row.task;
	frappe.db.get_value("Task", task_id, [
		"project",
		"subject",
		"custom_pay_item_no",
		"custom_unit",
		"custom_unit_rate",
		"custom_contract_qty",
		"custom_todate_exexuted_qty",
	]).then((r) => {
		const task = r.message || {};
		if (frm.doc.project && task.project !== frm.doc.project) {
			row.task = null;
			[
				"bill_no",
				"pay_item",
				"activity",
				"uom",
				"rate",
				"contract_qty",
				"revised_qty",
				"previous_executed_qty",
			].forEach((field) => {
				row[field] = null;
			});
			calc_progress_row(row);
			refresh_child_row(frm, cdt, cdn);
			recalculate_all(frm);
			frappe.show_alert({
				message: __("Task {0} is not linked to project {1}.", [task_id, frm.doc.project]),
				indicator: "red",
			});
			return;
		}
		row.bill_no =
			(task_bill(frm, row.task) || {}).bill_no ||
			value_or(row.bill_no, bill_no_from_pay_item(task.custom_pay_item_no));
		row.pay_item = value_or(row.pay_item, row.task);
		row.activity = value_or(row.activity, task.subject || row.task);
		row.uom = value_or(row.uom, task.custom_unit);
		row.rate = value_or(row.rate, task.custom_unit_rate);
		row.contract_qty = value_or(row.contract_qty, task.custom_contract_qty);
		row.revised_qty = value_or(row.revised_qty, row.contract_qty);
		row.previous_executed_qty = value_or(
			row.previous_executed_qty,
			task.custom_todate_exexuted_qty
		);
		calc_progress_row(row);
		refresh_child_row(frm, cdt, cdn);
		recalculate_all(frm);
	});
}

function calc_structure_income_row(row) {
	row.amount = flt(flt(row.rate) * flt(row.executed_qty), 2);
}

function recalc_structure_income_row(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row) return;
	calc_structure_income_row(row);
	refresh_child_row(frm, cdt, cdn);
	recalculate_all(frm);
}

function fetch_structure_income_task_values(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row || !row.task) return;
	const task_id = row.task;
	const options = taskOptionCache[frm.doc.project] || [];
	if (options.length && !options.some((option) => option.name === task_id)) {
		row.task = null;
		["activity", "uom", "rate", "contract_qty"].forEach((field) => {
			row[field] = null;
		});
		calc_structure_income_row(row);
		refresh_child_row(frm, cdt, cdn);
		recalculate_all(frm);
		frappe.show_alert({
			message: __("Task {0} is not a structure item: set its Work Type to Structure in the task tree.", [task_id]),
			indicator: "red",
		});
		return;
	}
	frappe.db
		.get_value("Task", task_id, [
			"project",
			"subject",
			"custom_unit",
			"custom_unit_rate",
			"custom_contract_qty",
		])
		.then((r) => {
			const task = r.message || {};
			if (frm.doc.project && task.project !== frm.doc.project) {
				row.task = null;
				refresh_child_row(frm, cdt, cdn);
				recalculate_all(frm);
				frappe.show_alert({
					message: __("Task {0} is not linked to project {1}.", [
						task_id,
						frm.doc.project,
					]),
					indicator: "red",
				});
				return;
			}
			row.activity = value_or(row.activity, task.subject || row.task);
			row.uom = value_or(row.uom, task.custom_unit);
			row.rate = value_or(row.rate, task.custom_unit_rate);
			row.contract_qty = value_or(row.contract_qty, task.custom_contract_qty);
			calc_structure_income_row(row);
			refresh_child_row(frm, cdt, cdn);
			recalculate_all(frm);
		});
}

function fetch_machinery_evaluation_task_values(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row || !row.task) return;
	if (row.oid && row.oid !== "Operational") {
		row.task = null;
		refresh_child_row(frm, cdt, cdn);
		recalculate_all(frm);
		return;
	}
	const task_id = row.task;
	frappe.db
		.get_value("Task", task_id, ["project", "subject", "custom_unit", "custom_unit_rate"])
		.then((r) => {
			const task = r.message || {};
			if (frm.doc.project && task.project !== frm.doc.project) {
				row.task = null;
				row.unit = null;
				row.price_share = null;
				refresh_child_row(frm, cdt, cdn);
				recalculate_all(frm);
				frappe.show_alert({
					message: __("Task {0} is not linked to project {1}.", [task_id, frm.doc.project]),
					indicator: "red",
				});
				return;
			}
			row.activity = task.subject || task_id;
			if (cdt === "Daily Monitoring Machinery Evaluation") {
				// Unit, price share and standard output belong to the pay item: do not carry them
				// over when a (planned) row is switched to another task. The price share of the
				// machine type's operation on the new task is set on save. A dump truck's capacity
				// and load time default from the new activity.
				if (row.unit || flt(row.price_share)) row.standard_output = 0;
				row.truck_capacity_m3 = 0;
				row.load_unload_hr = 0;
				row.unit = null;
				row.price_share = null;
			}
			row.unit = value_or(row.unit, task.custom_unit);
			if (cdt === "Daily Monitoring Sub Work Evaluation") {
				// What the client pays for the qty; the operation share of the machine type
				// (when the pay item has operations) replaces it on save.
				row.revenue_rate = flt(task.custom_unit_rate);
			} else {
				row.price_share = value_or(row.price_share, task.custom_unit_rate);
			}
			refresh_child_row(frm, cdt, cdn);
			recalculate_all(frm);
		});
}

function fetch_machinery_evaluation_plate_values(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row || !row.plate_no) return;
	// The machine already has planned hours on another row: this row takes them.
	const hours = flt(machine_planned_hours(frm, row));
	if (hours && flt(row.planned_hour) !== hours) {
		frappe.model.set_value(cdt, cdn, "planned_hour", hours);
	}
	frappe.db
		.get_value("Equipment Master", row.plate_no, ["ownership_type", "plate_number"])
		.then((r) => {
			const equipment = r.message || {};
			row.ownership = equipment.ownership_type || row.ownership;
			row.plate_number = equipment.plate_number || "";
			refresh_child_row(frm, cdt, cdn);
		});
	if (cdt !== "Daily Monitoring Machinery Evaluation") return;
	// The plate decides the machine type (Dozer, Dump Truck ...).
	frappe
		.call({ method: `${NS}.plate_machinery`, args: { plate_no: row.plate_no } })
		.then((r) => {
			if (!r.message || r.message === row.machinery) return;
			frappe.model.set_value(cdt, cdn, "machinery", r.message);
		});
}

function fetch_equipment_values(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row || !row.plate_no) return;
	frappe.db.get_value(
		"Equipment Master",
		row.plate_no,
		[
			"equipment_name",
			"plate_number",
			"equipment_category",
			"equipment_sub_category",
			"ownership_type",
			"make",
			"model",
		]
	).then((r) => {
		const equipment = r.message || {};
		const text = [
			equipment.equipment_name,
			equipment.equipment_category,
			equipment.equipment_sub_category,
			equipment.plate_number,
			equipment.make,
			equipment.model,
		]
			.filter(Boolean)
			.join(" ");
		frappe.db.get_list("Machinery", { fields: ["name"], limit_page_length: 0 }).then((list) => {
			row.equipment =
				machinery_for_master(text, (list.message || []).map((item) => item.name)) ||
				row.equipment;
			row.ownership = equipment.ownership_type || row.ownership;
			row.use_type = value_or(row.use_type, "Direct");
			row.equipment_group = equipment_group_from_master(text) || row.equipment_group;
			row.subgroup =
				equipment.equipment_sub_category ||
				equipment.equipment_name ||
				equipment.plate_number ||
				row.subgroup;
			set_fuel_defaults(row);
			calc_fuel_row(row);
			refresh_child_row(frm, cdt, cdn);
		});
	});
}

// Litre, and km readings for vehicles and trucks (mirrors _fill_fuel_defaults; the previous
// reading and standard rate from the last report are filled in on save).
const FUEL_UOM = "Litre";
const KM_GROUPS = ["Light Vehicle", "Trucks"];

function set_fuel_defaults(row) {
	row.unit = row.unit || FUEL_UOM;
	if (!row.reading_type || (!flt(row.current_engine_hr) && !flt(row.previous_engine_hr))) {
		row.reading_type = KM_GROUPS.includes(row.equipment_group) ? "Km" : row.reading_type || "Hour";
	}
}

function fetch_fuel_values(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row || !row.plate_no) return;
	frappe.db.get_value(
		"Equipment Master",
		row.plate_no,
		[
			"equipment_name",
			"plate_number",
			"equipment_category",
			"equipment_sub_category",
			"ownership_type",
			"make",
			"model",
		]
	).then((r) => {
		const equipment = r.message || {};
		const text = [
			equipment.equipment_name,
			equipment.equipment_category,
			equipment.equipment_sub_category,
			equipment.plate_number,
			equipment.make,
			equipment.model,
		]
			.filter(Boolean)
			.join(" ");
		frappe.db.get_list("Machinery", { fields: ["name"], limit_page_length: 0 }).then((list) => {
			row.equipment =
				machinery_for_master(text, (list.message || []).map((item) => item.name)) ||
				row.equipment;
			row.ownership = equipment.ownership_type || row.ownership;
			row.use_type = value_or(row.use_type, "Direct");
			row.equipment_group = equipment_group_from_master(text) || row.equipment_group;
			row.subgroup =
				equipment.equipment_sub_category ||
				equipment.equipment_name ||
				equipment.plate_number ||
				row.subgroup;
			refresh_child_row(frm, cdt, cdn);
		});
	});
}

function fetch_manpower_values(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row || !row.labor) return;
	row.description = row.labor;
	refresh_child_row(frm, cdt, cdn);
}

function fetch_material_values(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row) return;
	if (row.item_code && !row.material) {
		frappe.db.get_value("Item", row.item_code, ["item_name", "stock_uom"]).then((r) => {
			const item = r.message || {};
			row.description = value_or(row.description, item.item_name);
			row.unit = value_or(row.unit, item.stock_uom);
			refresh_child_row(frm, cdt, cdn);
		});
		return;
	}
	if (!row.material) return;
	frappe.db.get_value("Material", row.material, ["item", "uom"]).then((r) => {
		const material = r.message || {};
		row.description = value_or(row.description, material.item);
		row.unit = value_or(row.unit, material.uom);
		refresh_child_row(frm, cdt, cdn);
	});
}

const IDLE_REASON_CODES = ["FL", "AD", "OP", "ED", "WC", "LC", "SU"];
const DOWN_REASON_CODES = ["WP", "RP", "DS", "UR"];

function time_to_hours(value) {
	if (value === undefined || value === null || value === "") return 0;
	if (value instanceof Date) {
		return flt(value.getHours() + value.getMinutes() / 60 + value.getSeconds() / 3600, 4);
	}
	const parts = String(value)
		.split(":")
		.map((part) => Number(part) || 0);
	return flt((parts[0] || 0) + (parts[1] || 0) / 60 + (parts[2] || 0) / 3600, 4);
}

function machinery_duration(row) {
	return flt(Math.abs(time_to_hours(row.end_time) - time_to_hours(row.start_time)), 4);
}

function machinery_availability_values(row) {
	const master_hours = flt(row.planned_hour) || flt(row.duration_hr);
	const resource_hours = flt(row.duration_hr) || master_hours;
	const available_hours = flt(row.operating_hr) + flt(row.idle_hr) + flt(row.mobilization_hr);
	return {
		available_hr: flt(available_hours, 4),
		availability_master_pct: master_hours ? flt((available_hours / master_hours) * 100, 2) : 0,
		availability_resource_pct: resource_hours
			? flt((available_hours / resource_hours) * 100, 2)
			: 0,
		utilization_pct: available_hours
			? flt((flt(row.operating_hr) / available_hours) * 100, 2)
			: 0,
		performance_pct: resource_hours
			? flt((flt(row.operating_hr) / resource_hours) * 100, 2)
			: 0,
	};
}

// Dump trucks: standard output per trip from the hauling distance (mirrors _apply_hauling in
// daily_monitoring.py, Excel "Basic Eva." D/Truck rows).
const TRUCK_CAPACITY_KEYWORDS = [
	["backfill", 10],
	["masonry", 8],
	["cut to fill", 8.4],
	["borrow", 8.4],
	["pipe", 6],
	["rcp", 8],
];

function is_dump_truck(machinery) {
	const value = String(machinery || "").toLowerCase();
	return value.includes("dump") || value.includes("d/truck");
}

function station_metres(value) {
	const text = String(value || "").replace(/[^0-9+.]/g, "");
	if (!text || !/\d/.test(text)) return null;
	if (text.includes("+")) {
		const at = text.indexOf("+");
		return flt(text.slice(0, at)) * 1000 + flt(text.slice(at + 1).replace(/\+/g, ""));
	}
	return flt(text);
}

function truck_speed(distance_km) {
	if (distance_km < 3) return 5;
	if (distance_km < 10) return 10;
	return 15;
}

function apply_hauling(row, activity) {
	row.is_dump_truck = is_dump_truck(row.machinery) ? 1 : 0;
	if (!row.is_dump_truck) {
		["loading_station", "offset_km", "hauling_distance_km", "truck_speed_kmh", "load_unload_hr", "truck_capacity_m3"].forEach(
			(fieldname) => {
				row[fieldname] = null;
			}
		);
		return;
	}
	const text = String(activity || "").toLowerCase();
	if (!flt(row.truck_capacity_m3)) {
		const match = TRUCK_CAPACITY_KEYWORDS.find(([keyword]) => text.includes(keyword));
		row.truck_capacity_m3 = match ? match[1] : 12;
	}
	if (!flt(row.load_unload_hr)) row.load_unload_hr = text.includes("pipe") ? 1.5 : 0.15;
	const loading = station_metres(row.loading_station);
	const dumping = [station_metres(row.station_start), station_metres(row.station_end)].filter((m) => m !== null);
	if (loading === null || !dumping.length) {
		row.hauling_distance_km = 0;
		row.truck_speed_kmh = 0;
		return;
	}
	const middle = dumping.reduce((sum, m) => sum + m, 0) / dumping.length;
	row.hauling_distance_km = flt((Math.abs(middle - loading) * 2) / 1000 + 2 * flt(row.offset_km), 3);
	row.truck_speed_kmh = truck_speed(row.hauling_distance_km);
	const trip_hr = row.hauling_distance_km / row.truck_speed_kmh + flt(row.load_unload_hr);
	if (trip_hr) row.standard_output = flt(flt(row.truck_capacity_m3) / trip_hr, 4);
}

// Availability and utilization belong to the machine, not to each task it worked on: every row
// of one plate gets the machine's figures (mirrors _set_machine_availability).
function machine_key(row, extra_key) {
	const plate = String(row.plate_no || row.plate_number || "").trim();
	if (!plate) return `row:${row.name || row.idx || Math.random()}`;
	return `${extra_key ? extra_key(row) : ""}|${plate}`;
}

// Planned hours are the machine's for the day, not each task's: all rows of one plate carry
// the same value (mirrors _sync_machine_planned_hours). An edit on one row goes to all of them.
const PLANNED_TABLES = {
	"Daily Monitoring Machinery Evaluation": { table: "daily_machinery_evaluation", extra_key: null },
	"Daily Monitoring Sub Work Evaluation": {
		table: "daily_sub_work_evaluation",
		extra_key: (row) => row.subcontractor || "",
	},
};

function same_machine_rows(frm, row) {
	const config = PLANNED_TABLES[row.doctype];
	if (!config || !String(row.plate_no || row.plate_number || "").trim()) return [];
	const key = machine_key(row, config.extra_key);
	return (frm.doc[config.table] || []).filter((other) => other.name !== row.name && machine_key(other, config.extra_key) === key);
}

function machine_planned_hours(frm, row) {
	return same_machine_rows(frm, row).reduce((hours, other) => Math.max(hours, flt(other.planned_hour)), 0);
}

function sync_planned_hour(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row) return;
	const others = same_machine_rows(frm, row);
	others.forEach((other) => {
		other.planned_hour = row.planned_hour;
	});
	if (others.length) frm.refresh_field(PLANNED_TABLES[cdt].table);
	if (cdt === "Daily Monitoring Sub Work Evaluation") recalc_sub_work_evaluation_row(frm, cdt, cdn);
	else recalc_machinery_evaluation_row(frm, cdt, cdn);
}

function sync_machine_planned_hours(rows, extra_key) {
	const groups = {};
	(rows || []).forEach((row) => {
		const key = machine_key(row, extra_key);
		(groups[key] = groups[key] || []).push(row);
	});
	Object.values(groups).forEach((group) => {
		const hours = Math.max(...group.map((row) => flt(row.planned_hour)));
		if (hours) group.forEach((row) => (row.planned_hour = hours));
	});
}

// The report tables show all rows of one machine together (in the order the machines first
// appear), so its availability, utilization and planned hour merge into one cell.
function group_by_machine(rows, extra_key) {
	const order = [];
	const groups = {};
	(rows || []).forEach((row) => {
		const key = machine_key(row, extra_key);
		if (!groups[key]) {
			groups[key] = [];
			order.push(key);
		}
		groups[key].push(row);
	});
	return order.flatMap((key) => groups[key]);
}

function set_machine_availability(rows, availability_field, extra_key) {
	const groups = {};
	(rows || []).forEach((row) => {
		const key = machine_key(row, extra_key);
		(groups[key] = groups[key] || []).push(row);
	});
	Object.values(groups).forEach((group) => {
		const sum = (field) => group.reduce((total, row) => total + flt(row[field]), 0);
		const values = machinery_availability_values({
			planned_hour: Math.max(...group.map((row) => flt(row.planned_hour))),
			duration_hr: sum("duration_hr"),
			operating_hr: sum("operating_hr"),
			idle_hr: sum("idle_hr"),
			mobilization_hr: sum("mobilization_hr"),
		});
		group.forEach((row) => {
			row[availability_field] = values.availability_master_pct;
			row.utilization_pct = values.utilization_pct;
			row.performance_pct = values.performance_pct;
			if (availability_field === "availability_master_pct") {
				row.availability_resource_pct = values.availability_resource_pct;
			}
		});
	});
}

function calc_machinery_evaluation_row(row, frm) {
	apply_hauling(row, row.activity || (row.task && frm && frm.doc ? task_subject(frm, row.task) : ""));
	const duration = machinery_duration(row);
	const oid = String(row.oid || "");
	row.duration_hr = duration;
	row.operating_hr = oid === "Operational" ? duration : 0;
	row.idle_hr = oid === "Idle" ? duration : 0;
	row.down_hr = oid === "Down" ? duration : 0;
	row.mobilization_hr = oid === "Mobilization" ? duration : 0;
	Object.assign(row, machinery_availability_values(row));
	if (oid !== "Idle") row.idle_reason = null;
	if (oid !== "Down") row.down_reason = null;
	if (oid !== "Operational") row.task = null;
	row.amount = flt(flt(row.actual_qty) * flt(row.price_share), 2);
	row.output_per_hr = flt(row.operating_hr)
		? flt(flt(row.actual_qty) / flt(row.operating_hr), 4)
		: 0;
	row.expected_qty = flt(flt(row.standard_output) * flt(row.operating_hr), 4);
	row.expected_amount = flt(flt(row.expected_qty) * flt(row.price_share), 2);
	row.efficiency_pct = flt(row.expected_qty)
		? flt((flt(row.actual_qty) / flt(row.expected_qty)) * 100, 2)
		: 0;
}

function recalc_machinery_evaluation_row(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row) return;
	calc_machinery_evaluation_row(row, frm);
	refresh_child_row(frm, cdt, cdn);
	recalculate_all(frm);
}

function calc_structure_income_sub_row(row) {
	row.amount = flt(flt(row.rate) * flt(row.executed_qty), 2);
}

function recalc_structure_income_sub_row(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row) return;
	calc_structure_income_sub_row(row);
	refresh_child_row(frm, cdt, cdn);
	recalculate_all(frm);
}

function calc_sub_work_evaluation_row(row) {
	const duration = machinery_duration(row);
	const oid = String(row.oid || "");
	row.duration_hr = duration;
	row.operating_hr = oid === "Operational" ? duration : 0;
	row.idle_hr = oid === "Idle" ? duration : 0;
	row.down_hr = oid === "Down" ? duration : 0;
	row.mobilization_hr = oid === "Mobilization" ? duration : 0;
	const availability = machinery_availability_values(row);
	row.available_hr = availability.available_hr;
	row.availability_pct = availability.availability_master_pct;
	row.utilization_pct = availability.utilization_pct;
	row.performance_pct = availability.performance_pct;
	if (oid !== "Idle") row.idle_reason = null;
	if (oid !== "Down") row.down_reason = null;
	if (oid !== "Operational") row.task = null;
	if (oid !== "Operational" || !row.task) row.revenue_rate = 0;
	// price_share = subcontract rate (Sub Expense); revenue_rate = pay item rate (Physical Progress).
	row.amount = flt(flt(row.actual_qty) * flt(row.price_share), 2);
	row.revenue_amount = flt(flt(row.actual_qty) * flt(row.revenue_rate), 2);
	row.output_per_hr = flt(row.operating_hr)
		? flt(flt(row.actual_qty) / flt(row.operating_hr), 4)
		: 0;
	row.expected_qty = flt(flt(row.standard_output) * flt(row.operating_hr), 4);
	row.expected_amount = flt(flt(row.expected_qty) * flt(row.price_share), 2);
	row.efficiency_pct = flt(row.expected_qty)
		? flt((flt(row.actual_qty) / flt(row.expected_qty)) * 100, 2)
		: 0;
}

function recalc_sub_work_evaluation_row(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row) return;
	calc_sub_work_evaluation_row(row);
	refresh_child_row(frm, cdt, cdn);
	recalculate_all(frm);
}

function sub_work_evaluation_report_rows(rows) {
	const sub_key = (row) => row.subcontractor || "";
	const report = group_by_machine((rows || []).map((row) => Object.assign({}, row)), sub_key);
	set_machine_availability(report, "availability_pct", sub_key);
	if (!report.length) return report;
	const machine_numbers = {};
	let machine_index = 0;
	report.forEach((row) => {
		const machine_key = row.plate_no || row.plate_number || row.machinery || row.name || "";
		if (!machine_key || !(machine_key in machine_numbers)) {
			machine_index += 1;
			if (machine_key) machine_numbers[machine_key] = machine_index;
		}
		row.s_no = machine_key ? machine_numbers[machine_key] : machine_index;
	});
	const result = [];
	let group = [];
	let group_key = "";
	let total_planned = 0;
	const flush_group = () => {
		if (!group.length) return;
		result.push(...group);
		const planned_hour = evaluation_machine_planned_hours(group);
		total_planned += planned_hour;
		if (group_key !== "|") {
			result.push(
				build_evaluation_total(
					group,
					{
						row_type: "Subtotal",
						subcontractor: group[0].subcontractor || "",
						plate_number: group[0].plate_number || group[0].plate_no || "",
					},
					{
						availability_field: "availability_pct",
						skip_fields: ["planned_hour", "standard_output"],
						planned_hour,
					}
				)
			);
		}
		group = [];
	};
	report.forEach((row) => {
		const key = `${String(row.subcontractor || "").trim()}|${String(
			row.plate_no || row.plate_number || ""
		).trim()}`;
		if (group.length && key !== group_key) flush_group();
		group_key = key;
		group.push(row);
	});
	flush_group();
	result.push(
		build_evaluation_total(
			report,
			{
				row_type: "Total",
				machinery: "Total",
			},
			{ availability_field: "availability_pct", skip_fields: ["planned_hour"], planned_hour: total_planned }
		)
	);
	return result;
}

const OID_IDLE_FIELDS = ["idle_fl", "idle_ad", "idle_op", "idle_ed", "idle_wc", "idle_lc", "idle_su"];
const OID_DOWN_FIELDS = ["down_wp", "down_rp", "down_ds", "down_ur"];
const OID_EQUIPMENT_FIELDS = [
	"planned_oh",
	"actual_oh",
	"mobilization_hr",
	...OID_IDLE_FIELDS,
	...OID_DOWN_FIELDS,
	"payable_idle_hr",
	"non_payable_idle_hr",
	"total_idle_hr",
	"total_down_hr",
];

function calc_oid_row(row) {
	const total_idle = flt(
		OID_IDLE_FIELDS.reduce((total, field) => total + flt(row[field]), 0),
		2
	);
	const total_down = flt(
		OID_DOWN_FIELDS.reduce((total, field) => total + flt(row[field]), 0),
		2
	);
	const payable = flt(value_or(row.payable_idle_hr, total_idle), 2);
	row.total_idle_hr = total_idle;
	row.payable_idle_hr = payable;
	row.non_payable_idle_hr = flt(Math.max(total_idle - payable, 0), 2);
	row.total_down_hr = total_down;
	row.total_oh = flt(flt(row.actual_oh) + payable + flt(row.mobilization_hr), 2);
}

function build_oid_rows(frm) {
	const existing = (frm.doc.daily_oid || []).reduce((map, row) => {
		const key = row.plate_no || row.machinery;
		if (key) map[key] = row;
		return map;
	}, {});
	const grouped = {};
	const planned = {};
	const durations = {};
	(frm.doc.daily_machinery_evaluation || []).forEach((row) => {
		const key = row.plate_no || row.machinery || row.plate_number;
		if (!key) return;
		if (!grouped[key]) {
			const saved = existing[key] || {};
			grouped[key] = {
				machinery: row.machinery || key,
				equipment_type: saved.equipment_type || row.machinery || "",
				plate_no: row.plate_no || row.plate_number || "",
				planned_oh: 0,
				actual_oh: 0,
				mobilization_hr: 0,
				payable_idle_hr: saved.payable_idle_hr,
				remarks: saved.remarks || "",
			};
			OID_IDLE_FIELDS.forEach((field) => {
				grouped[key][field] = 0;
			});
			OID_DOWN_FIELDS.forEach((field) => {
				grouped[key][field] = 0;
			});
		}
		const target = grouped[key];
		// Planned hours belong to the machine (every row of it carries them): count them once.
		planned[key] = Math.max(planned[key] || 0, flt(row.planned_hour));
		durations[key] = (durations[key] || 0) + flt(row.duration_hr);
		target.planned_oh = flt(planned[key] || durations[key], 4);
		target.actual_oh = flt(target.actual_oh) + flt(row.operating_hr);
		target.mobilization_hr = flt(target.mobilization_hr) + flt(row.mobilization_hr);
		OID_IDLE_FIELDS.forEach((field) => {
			if (field === "idle_fl") target[field] = flt(target[field]) + flt(machinery_idle_bucket(row, "FL"));
			if (field === "idle_ad") target[field] = flt(target[field]) + flt(machinery_idle_bucket(row, "AD"));
			if (field === "idle_op") target[field] = flt(target[field]) + flt(machinery_idle_bucket(row, "OP"));
			if (field === "idle_ed") target[field] = flt(target[field]) + flt(machinery_idle_bucket(row, "ED"));
			if (field === "idle_wc") target[field] = flt(target[field]) + flt(machinery_idle_bucket(row, "WC"));
			if (field === "idle_lc") target[field] = flt(target[field]) + flt(machinery_idle_bucket(row, "LC"));
			if (field === "idle_su") target[field] = flt(target[field]) + flt(machinery_idle_bucket(row, "SU"));
		});
		OID_DOWN_FIELDS.forEach((field) => {
			if (field === "down_wp") target[field] = flt(target[field]) + flt(machinery_down_bucket(row, "WP"));
			if (field === "down_rp") target[field] = flt(target[field]) + flt(machinery_down_bucket(row, "RP"));
			if (field === "down_ds") target[field] = flt(target[field]) + flt(machinery_down_bucket(row, "DS"));
			if (field === "down_ur") target[field] = flt(target[field]) + flt(machinery_down_bucket(row, "UR"));
		});
	});
	const rows = Object.values(grouped);
	rows.forEach(calc_oid_row);
	set_table(frm, "daily_oid", rows);
}

function merge_oid_hours_into_equipment(frm) {
	const oid_rows = frm.doc.daily_oid || [];
	if (!oid_rows.length) return;
	const by_plate = {};
	(frm.doc.daily_equipment || []).forEach((row) => {
		if (row.plate_no && !by_plate[row.plate_no]) {
			by_plate[row.plate_no] = row;
		}
	});
	let changed = false;
	oid_rows.forEach((oid_row) => {
		const plate_no = oid_row.plate_no;
		if (!plate_no) return;
		let target = by_plate[plate_no];
		if (!target) {
			target = frm.add_child("daily_equipment");
			target.plate_no = plate_no;
			target.equipment = oid_row.machinery;
			target.remarks = oid_row.remarks || "";
			by_plate[plate_no] = target;
			changed = true;
		}
		if (!target.equipment && oid_row.machinery) {
			target.equipment = oid_row.machinery;
			changed = true;
		}
		OID_EQUIPMENT_FIELDS.forEach((field) => {
			if (!table_value_equal(target[field], oid_row[field])) {
				target[field] = oid_row[field];
				changed = true;
			}
		});
	});
	if (changed) frm.refresh_field("daily_equipment");
}

function calc_sub_amount_row(row, is_sub_expense = false) {
	const previous_qty = flt(row.previous_qty);
	const current_qty = flt(row.this_period_qty);
	const rate = flt(row.rate);
	const previous_amount = flt(previous_qty * rate, 2);
	const current_amount = flt(current_qty * rate, 2);
	row.to_date_qty = flt(previous_qty + current_qty, 4);
	row.previous_amount = previous_amount;
	row.current_amount = current_amount;
	row.to_date_amount = flt(previous_amount + current_amount, 2);
	if (is_sub_expense) {
		const previous_deduction = flt(row.fuel_deduction_previous);
		const current_deduction = flt(row.fuel_deduction_current);
		const to_date_deduction = flt(row.fuel_deduction_to_date) || flt(previous_deduction + current_deduction);
		row.fuel_deduction_to_date = to_date_deduction;
		row.net_previous_amount = flt(previous_amount - previous_deduction, 2);
		row.net_current_amount = flt(current_amount - current_deduction, 2);
		row.net_to_date_amount = flt(previous_amount + current_amount - to_date_deduction, 2);
	}
}

function recalc_sub_amount_row(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row) return;
	calc_sub_amount_row(row, cdt === "Daily Monitoring Sub Expense");
	refresh_child_row(frm, cdt, cdn);
	recalculate_all(frm);
}

function build_dr_summary(frm) {
	const evaluation_rows = [
		...(frm.doc.daily_machinery_evaluation || []),
		...(frm.doc.daily_sub_work_evaluation || []),
	];
	const structure_rows = [
		...(frm.doc.daily_structure_income || []),
		...(frm.doc.daily_structure_income_sub || []),
	];
	const actual_qty = sum_rows(evaluation_rows, "actual_qty");
	const expected_qty = sum_rows(evaluation_rows, "expected_qty");
	const planned_material = sum_rows(structure_rows, "material_qty");
	const planned_manpower = sum_rows(structure_rows, "manpower_qty");
	const consumed_material = sum_rows(frm.doc.daily_material, "consumed_qty");
	const actual_manpower = sum_rows(frm.doc.daily_manpower, "quantity");
	const summary_total = (frm.doc.income_expense_summary || []).find(
		(row) => row.section === "Total"
	) || {};
	const income = flt(summary_total.current_income_amount, 2);
	const expense = flt((expense_total_row(frm) || {}).current_amount, 2);
	const profit = flt(income - expense, 2);
	const summary_fields = [
		"dr_total_operating_hr",
		"dr_average_efficiency_pct",
		"dr_material_utilization_pct",
		"dr_manpower_utilization_pct",
		"dr_total_income",
		"dr_total_expense",
		"dr_total_profit",
		"dr_profit_pct",
	];
	const previous_values = {};
	summary_fields.forEach((field) => {
		previous_values[field] = frm.doc[field];
	});

	frm.doc.dr_total_operating_hr = sum_rows(evaluation_rows, "operating_hr");
	frm.doc.dr_average_efficiency_pct = flt(expected_qty) ? pct(actual_qty, expected_qty) : 0;
	frm.doc.dr_material_utilization_pct = flt(planned_material)
		? pct(consumed_material, planned_material)
		: 0;
	frm.doc.dr_manpower_utilization_pct = flt(planned_manpower)
		? pct(actual_manpower, planned_manpower)
		: 0;
	frm.doc.dr_total_income = income;
	frm.doc.dr_total_expense = expense;
	frm.doc.dr_total_profit = profit;
	frm.doc.dr_profit_pct = pct(profit, income);
	summary_fields.forEach((field) => {
		if (!table_value_equal(previous_values[field], frm.doc[field])) {
			frm.refresh_field(field);
		}
	});
}

// Manpower Cost tab = Excel "ManPower Cost Report" (manpower_cost_report on the server, from the
// form's current rows; previous from earlier submitted reports). Debounced like the DR Summary.
function render_manpower_cost(frm) {
	if (!frm.get_field("manpower_html")) return;
	// Only when the manpower rows, the project or the date changed (render_table_html runs often).
	const key = JSON.stringify([
		frm.doc.name, frm.doc.project, frm.doc.report_date,
		(frm.doc.daily_manpower || []).map((r) => [r.employee_type, r.labor, r.description, r.quantity, r.this_period_expense]),
	]);
	if (frm.__dm_mp_cost_key === key) return;
	frm.__dm_mp_cost_key = key;
	clearTimeout(frm.__dm_mp_cost_timer);
	frm.__dm_mp_cost_timer = setTimeout(() => {
		const field = frm.get_field("manpower_html");
		if (!field || !frm.doc || frm.doc.doctype !== "Daily Monitoring") return;
		ensure_table_styles();
		const seq = (frm.__dm_mp_cost_seq = (frm.__dm_mp_cost_seq || 0) + 1);
		frappe
			.call({ method: `${NS}.get_manpower_cost_html`, type: "POST", args: { doc: frm.doc } })
			.then((r) => {
				if (seq === frm.__dm_mp_cost_seq && frm.doc) set_html_content(field, r.message || "");
			});
	}, 600);
}

// Indirect / Direct Manpower tabs = Excel staff payroll sheets, one row per person from the
// submitted Daily Cost Reports of the day (manpower_payroll + templates/manpower_payroll.html).
function render_manpower_payroll(frm, force) {
	const indirect = frm.get_field("indirect_manpower_html");
	const direct = frm.get_field("direct_manpower_html");
	if (!indirect || !direct) return;
	const key = `${frm.doc.project || ""}|${frm.doc.report_date || ""}`;
	if (!force && frm.__dm_payroll_key === key) return;
	frm.__dm_payroll_key = key;
	ensure_table_styles();
	if (!frm.doc.project || !frm.doc.report_date) {
		const msg = `<div class="text-muted" style="padding:12px">${frappe.utils.escape_html(
			__("Set the project and the report date to see the Daily Cost Report payroll.")
		)}</div>`;
		set_html_content(indirect, msg);
		set_html_content(direct, msg);
		return;
	}
	frappe
		.call({
			method: `${NS}.get_manpower_payroll_html`,
			args: { project: frm.doc.project, report_date: frm.doc.report_date },
		})
		.then((r) => {
			if (frm.__dm_payroll_key !== key || !frm.doc) return;
			const html = r.message || {};
			set_html_content(indirect, html.indirect || "");
			set_html_content(direct, html.direct || "");
		});
}

// DR Summary tab = Excel "DR Summery" sheet, rendered on the server from the form's current values
// (dr_summary_report + templates/dr_summary.html), the same template as the print format.
function render_dr_summary(frm) {
	render_project_detail(frm);
	if (!frm.get_field("dr_summary_html")) return;
	clearTimeout(frm.__dm_dr_timer);
	frm.__dm_dr_timer = setTimeout(() => load_dr_summary(frm), 600);
}

// Project Detail tab = Excel "Pro.Info" sheet (project_detail_report + templates/project_detail.html),
// the same template as the "Project Detail" print format. Rendered with the DR Summary.
function render_project_detail(frm) {
	if (!frm.get_field("project_detail_html")) return;
	clearTimeout(frm.__dm_pd_timer);
	frm.__dm_pd_timer = setTimeout(() => load_project_detail(frm), 600);
}

function load_project_detail(frm) {
	const field = frm.get_field("project_detail_html");
	if (!field || !frm.doc || frm.doc.doctype !== "Daily Monitoring" || !frm.doc.project) return;
	const seq = (frm.__dm_pd_seq = (frm.__dm_pd_seq || 0) + 1);
	frappe
		.call({ method: `${NS}.get_project_detail_html`, type: "POST", args: { doc: frm.doc } })
		.then((r) => {
			if (seq !== frm.__dm_pd_seq || !frm.doc) return;
			const html = r.message || "";
			frm.__dm_pd_html = html;
			const esc = frappe.utils.escape_html;
			set_html_content(
				field,
				`<div class="dm-dr-toolbar" style="display:flex;justify-content:flex-end;gap:6px;margin-bottom:6px">
					<button class="btn btn-default btn-xs" data-dm-pd="print">${frappe.utils.icon("printer", "xs")} ${esc(__("Print"))}</button>
				</div>
				<div class="dm-dr-paper" style="background:#fff;padding:10px;border:1px solid var(--border-color);border-radius:6px;max-width:900px">${html}</div>`
			);
			field.$wrapper
				.find('[data-dm-pd="print"]')
				.off("click")
				.on("click", () =>
					print_dm_sheet(frm, "Project Detail", __("Project Detail"), frm.__dm_pd_html, "A4 portrait")
				);
		});
}

function load_dr_summary(frm) {
	const field = frm.get_field("dr_summary_html");
	if (!field || !frm.doc || frm.doc.doctype !== "Daily Monitoring") return;
	const seq = (frm.__dm_dr_seq = (frm.__dm_dr_seq || 0) + 1);
	frappe
		.call({ method: `${NS}.get_dr_summary_html`, type: "POST", args: { doc: frm.doc } })
		.then((r) => {
			if (seq !== frm.__dm_dr_seq || !frm.doc) return;
			const html = r.message || "";
			frm.__dm_dr_html = html;
			const esc = frappe.utils.escape_html;
			set_html_content(
				field,
				`<div class="dm-dr-toolbar" style="display:flex;justify-content:flex-end;gap:6px;margin-bottom:6px">
					<button class="btn btn-default btn-xs" data-dm-dr="print">${frappe.utils.icon("printer", "xs")} ${esc(__("Print"))}</button>
				</div>
				<div class="dm-dr-paper" style="background:#fff;padding:10px;border:1px solid var(--border-color);border-radius:6px;min-width:1100px">${html}</div>`
			);
			field.$wrapper
				.find('[data-dm-dr="print"]')
				.off("click")
				.on("click", () =>
					print_dm_sheet(frm, "Daily Report Summary", __("DR Summary"), frm.__dm_dr_html, "A4 landscape")
				);
		});
}

function print_dm_sheet(frm, print_format, title, html, page) {
	// A submitted report prints through its print format (letter head, signatures); a draft is
	// printed straight from the tab, as the site does not allow printing drafts.
	if (frm.doc.docstatus === 1) {
		const params = new URLSearchParams({
			doctype: frm.doctype,
			name: frm.doc.name,
			format: print_format,
			no_letterhead: 0,
		});
		window.open(`/printview?${params.toString()}`, "_blank");
		return;
	}
	const win = window.open("", "_blank");
	if (!win) {
		frappe.msgprint(__("Allow pop-ups for this site to print."));
		return;
	}
	win.document.write(`<!DOCTYPE html><html><head><meta charset="utf-8">
		<title>${frappe.utils.escape_html(title + " " + (frm.doc.name || ""))}</title>
		<style>@page { size: ${page}; margin: 8mm; } body { margin: 0; }
		.drs tr, .drs td { page-break-inside: avoid; } .drs thead { display: table-header-group; }</style>
		</head><body>${html || ""}</body></html>`);
	win.document.close();
	win.focus();
	setTimeout(() => win.print(), 300);
}

function machinery_operating_hours(row) {
	return is_evaluation_total_row(row)
		? flt(row.operating_hr)
		: String(row.oid || "") === "Operational"
			? flt(row.duration_hr)
			: 0;
}

function machinery_idle_bucket(row, code) {
	if (is_evaluation_total_row(row)) return flt(row[`idle_${code.toLowerCase()}_total`]);
	if (String(row.oid || "") !== "Idle") return 0;
	if (row.idle_reason === "Total") return 0;
	return row.idle_reason === code ? flt(row.duration_hr) : 0;
}

function machinery_idle_hours(row) {
	return is_evaluation_total_row(row)
		? flt(row.idle_hr)
		: String(row.oid || "") === "Idle"
			? flt(row.duration_hr)
			: 0;
}

function machinery_down_bucket(row, code) {
	if (is_evaluation_total_row(row)) return flt(row[`down_${code.toLowerCase()}_total`]);
	if (String(row.oid || "") !== "Down") return 0;
	return row.down_reason === code ? flt(row.duration_hr) : 0;
}

function machinery_down_hours(row) {
	return is_evaluation_total_row(row)
		? flt(row.down_hr)
		: String(row.oid || "") === "Down"
			? flt(row.duration_hr)
			: 0;
}

function machinery_mobilization_hours(row) {
	return is_evaluation_total_row(row)
		? flt(row.mobilization_hr)
		: String(row.oid || "") === "Mobilization"
			? flt(row.duration_hr)
			: 0;
}

function machinery_total_hours(row) {
	return flt(machinery_operating_hours(row)) +
		flt(machinery_idle_hours(row)) +
		flt(machinery_down_hours(row)) +
		flt(machinery_mobilization_hours(row));
}

const EVALUATION_TOTAL_FIELDS = [
	"duration_hr",
	"operating_hr",
	"idle_hr",
	"down_hr",
	"mobilization_hr",
	"available_hr",
	"planned_hour",
	"actual_qty",
	"amount",
	"standard_output",
	"expected_qty",
	"expected_amount",
];

function evaluation_machine_planned_hours(rows) {
	return (rows || []).reduce((max_hours, row) => Math.max(max_hours, flt(row.planned_hour)), 0);
}

function build_evaluation_total(rows, overrides, options) {
	options = options || {};
	const total = Object.assign(
		{
			row_type: "Subtotal",
			s_no: "",
			duration_hr: 0,
			operating_hr: 0,
			idle_hr: 0,
			down_hr: 0,
			mobilization_hr: 0,
			available_hr: 0,
			availability_master_pct: 0,
			availability_resource_pct: 0,
			availability_pct: 0,
			utilization_pct: 0,
			performance_pct: 0,
			planned_hour: 0,
			actual_qty: 0,
			amount: 0,
			standard_output: 0,
			expected_qty: 0,
			expected_amount: 0,
			output_per_hr: 0,
			efficiency_pct: 0,
		},
		overrides || {}
	);
	const skip_fields = options.skip_fields || [];
	IDLE_REASON_CODES.forEach((code) => {
		total[`idle_${code.toLowerCase()}_total`] = 0;
	});
	DOWN_REASON_CODES.forEach((code) => {
		total[`down_${code.toLowerCase()}_total`] = 0;
	});
	(rows || []).forEach((row) => {
		EVALUATION_TOTAL_FIELDS.forEach((field) => {
			if (skip_fields.includes(field)) return;
			total[field] = flt(total[field]) + flt(row[field]);
		});
		IDLE_REASON_CODES.forEach((code) => {
			total[`idle_${code.toLowerCase()}_total`] =
				flt(total[`idle_${code.toLowerCase()}_total`]) +
				flt(machinery_idle_bucket(row, code));
		});
		DOWN_REASON_CODES.forEach((code) => {
			total[`down_${code.toLowerCase()}_total`] =
				flt(total[`down_${code.toLowerCase()}_total`]) +
				flt(machinery_down_bucket(row, code));
		});
	});
	if (options.planned_hour != null) total.planned_hour = flt(options.planned_hour);
	if (options.standard_output != null) total.standard_output = flt(options.standard_output);
	total.output_per_hr = flt(total.operating_hr)
		? flt(flt(total.actual_qty) / flt(total.operating_hr), 4)
		: 0;
	total.efficiency_pct = flt(total.expected_qty)
		? flt((flt(total.actual_qty) / flt(total.expected_qty)) * 100, 2)
		: 0;
	if (options.availability_field) {
		total.available_hr = flt(
			flt(total.operating_hr) + flt(total.idle_hr) + flt(total.mobilization_hr),
			4
		);
		total[options.availability_field] = flt(total.planned_hour)
			? flt((flt(total.available_hr) / flt(total.planned_hour)) * 100, 2)
			: 0;
		total.utilization_pct = flt(total.available_hr)
			? flt((flt(total.operating_hr) / flt(total.available_hr)) * 100, 2)
			: 0;
		total.performance_pct = flt(total.planned_hour)
			? flt((flt(total.operating_hr) / flt(total.planned_hour)) * 100, 2)
			: 0;
	} else {
		Object.assign(total, machinery_availability_values(total));
	}
	return total;
}

function is_evaluation_total_row(row) {
	return row.row_type === "Total" || row.row_type === "Subtotal";
}

function machinery_activity_description(row, frm) {
	const oid = String(row.oid || "");
	// Idle / Down rows show the status with the reason code ("Down / RP"), so a code is
	// never read without knowing whether it is an idle or a down reason.
	if (oid && oid !== "Operational") return machinery_oid_label(row);
	return row.activity || (row.task ? task_subject(frm, row.task) : "");
}

function machinery_oid_label(row) {
	const oid = String(row.oid || "");
	if (oid === "Idle" && row.idle_reason) return `${oid} / ${row.idle_reason}`;
	if (oid === "Down" && row.down_reason) return `${oid} / ${row.down_reason}`;
	return oid;
}

function machinery_evaluation_report_rows(rows) {
	const report = group_by_machine((rows || []).map((row) => Object.assign({}, row)));
	set_machine_availability(report, "availability_master_pct");
	if (!report.length) return report;
	const machine_numbers = {};
	let machine_index = 0;
	report.forEach((row) => {
		const machine_key = row.plate_no || row.plate_number || row.machinery || row.name || "";
		if (!machine_key || !(machine_key in machine_numbers)) {
			machine_index += 1;
			if (machine_key) machine_numbers[machine_key] = machine_index;
		}
		row.s_no = machine_key ? machine_numbers[machine_key] : machine_index;
	});
	const result = [];
	let group = [];
	let group_key = "";
	let total_planned = 0;
	const flush_group = () => {
		if (!group.length) return;
		result.push(...group);
		const planned_hour = evaluation_machine_planned_hours(group);
		total_planned += planned_hour;
		if (group_key) {
			result.push(
				build_evaluation_total(
					group,
					{
						row_type: "Subtotal",
						plate_number: group[0].plate_number || group[0].plate_no || "",
					},
					{
						skip_fields: ["planned_hour", "standard_output"],
						planned_hour,
					}
				)
			);
		}
		group = [];
	};
	report.forEach((row) => {
		const key = row.plate_no || row.plate_number || row.machinery || row.name || "";
		if (group.length && key !== group_key) flush_group();
		group_key = key;
		group.push(row);
	});
	flush_group();
	result.push(
		build_evaluation_total(
			report,
			{ row_type: "Total", machinery: "Total" },
			{ skip_fields: ["planned_hour"], planned_hour: total_planned }
		)
	);
	return result;
}

function build_progress_from_machinery_evaluation(frm) {
	// DM-1 / XL-1: merge Work Evaluation executed qty into Physical Progress. Each machine
	// records its own output on its operation: executed qty = Σ (actual qty × price share)
	// ÷ pay item unit rate (plain sum when the pay item has no operations). Other tasks'
	// rows, planned qty and the Task unit rate are kept. Mirrors the Python version.
	// Subcontractor machines count like our own at the pay item's rate (revenue_rate); what we
	// pay them goes to Sub Expense.
	const sub_rows = (frm.doc.daily_sub_work_evaluation || [])
		.filter((row) => row.task && String(row.oid || "Operational") === "Operational")
		.map((row) => ({ task: row.task, unit: row.unit, actual_qty: row.actual_qty, price_share: row.revenue_rate }));
	const evaluation_rows = (frm.doc.daily_machinery_evaluation || []).filter((row) => row.task).concat(sub_rows);
	if (!evaluation_rows.length) return;
	const grouped = {};
	evaluation_rows.forEach((row) => {
		const group = grouped[row.task] || (grouped[row.task] = { executed_qty: 0, uom: null });
		group.executed_qty += executed_equivalent_qty(row, task_unit_rate(frm, row.task));
		group.uom = group.uom || row.unit;
	});
	const existing = {};
	(frm.doc.daily_progress || []).forEach((row) => {
		if (row.task && !existing[row.task]) existing[row.task] = row;
	});
	let changed = false;
	Object.keys(grouped).forEach((task) => {
		const group = grouped[task];
		let row = existing[task];
		if (!row) {
			row = frm.add_child("daily_progress", { task });
			existing[task] = row;
			enrich_progress_row_from_task(frm, row);
		}
		const qty = flt(group.executed_qty, 4);
		if (flt(row.executed_qty) !== qty) {
			row.executed_qty = qty;
			changed = true;
		}
		if (!row.uom && group.uom) row.uom = group.uom;
	});
	if (changed) frm.refresh_field("daily_progress");
}

function executed_equivalent_qty(row, rate) {
	// Pay item qty one Work Evaluation row stands for (same as the Python helper).
	const qty = flt(row.actual_qty);
	if (!flt(rate) || row.price_share === null || row.price_share === undefined || row.price_share === "") return qty;
	return (qty * flt(row.price_share)) / flt(rate);
}

function task_unit_rate(frm, task) {
	const option = task_option(frm, task);
	if (option && option.unit_rate !== undefined) return flt(option.unit_rate);
	const progress = (frm.doc.daily_progress || []).find((row) => row.task === task);
	return progress ? flt(progress.rate) : 0;
}

function enrich_progress_row_from_task(frm, row) {
	// New progress rows created from Work Evaluation take bill, unit, rate and contract
	// qty from the Task (the server does the same on save).
	frappe.db
		.get_value("Task", row.task, [
			"subject", "custom_pay_item_no", "custom_unit", "custom_unit_rate", "custom_contract_qty",
		])
		.then((r) => {
			const task = (r && r.message) || {};
			row.bill_no =
				(task_bill(frm, row.task) || {}).bill_no ||
				value_or(row.bill_no, bill_no_from_pay_item(task.custom_pay_item_no));
			row.pay_item = value_or(row.pay_item, row.task);
			row.activity = value_or(row.activity, task.subject || row.task);
			row.uom = value_or(row.uom, task.custom_unit);
			row.rate = value_or(row.rate, task.custom_unit_rate);
			row.contract_qty = value_or(row.contract_qty, task.custom_contract_qty);
			row.revised_qty = value_or(row.revised_qty, row.contract_qty);
			schedule_recalculate_all(frm);
		});
}

function normalize_sub_income_key(value) {
	return String(value || "")
		.toLowerCase()
		.trim()
		.replace(/\s+/g, " ");
}

function sub_income_match_key(subcontractor, activity) {
	return `${normalize_sub_income_key(subcontractor)}|${normalize_sub_income_key(activity)}`;
}

function sub_income_deleted_keys(frm) {
	const raw = frm.doc.sub_income_deleted_rows;
	if (!raw) return new Set();
	try {
		const keys = typeof raw === "string" ? JSON.parse(raw) : raw;
		return new Set(
			(Array.isArray(keys) ? keys : []).filter(Boolean).map((key) => String(key))
		);
	} catch (error) {
		return new Set();
	}
}

function set_sub_income_deleted_keys(frm, keys) {
	frm.doc.sub_income_deleted_rows = keys.size ? JSON.stringify(Array.from(keys).sort()) : "";
}

function build_sub_income_from_sub_work_evaluation(frm) {
	const groups = {};
	// Work on a pay item counts in Physical Progress; only other subcontractor work is Sub
	// Income, at the rate typed there (the Subcontract Rate is what we pay). Mirrors the Python.
	(frm.doc.daily_sub_work_evaluation || []).forEach((source) => {
		if (String(source.oid || "Operational") !== "Operational" || source.task) return;
		const subcontractor = source.subcontractor;
		const activity = source.activity;
		if (!subcontractor || !activity) return;
		const key = sub_income_match_key(subcontractor, activity);
		if (!groups[key]) {
			groups[key] = { subcontractor, activity, uom: source.unit, this_period_qty: 0 };
		}
		const group = groups[key];
		group.this_period_qty = flt(group.this_period_qty + flt(source.actual_qty), 4);
		group.uom = group.uom || source.unit;
	});

	const existing = frm.doc.daily_sub_income || [];
	const has_generated = existing.some((row) => row.source_row === SUB_INCOME_SOURCE);
	if (!Object.keys(groups).length && !has_generated) return;

	const by_key = {};
	existing.forEach((row) => {
		const key = sub_income_match_key(row.subcontractor, row.activity);
		if (!(key in by_key)) by_key[key] = row;
	});

	const deleted = sub_income_deleted_keys(frm);
	const active = new Set();
	const result = [];
	const synced = new Set();
	Object.entries(groups).forEach(([key, group]) => {
		active.add(key);
		if (deleted.has(key)) return;
		const values = Object.assign({}, by_key[key] || {});
		values.subcontractor = group.subcontractor;
		values.activity = group.activity;
		values.this_period_qty = group.this_period_qty;
		values.source_row = SUB_INCOME_SOURCE;
		if (!values.uom) values.uom = group.uom;
		result.push(values);
		synced.add(key);
	});
	if (active.size && Array.from(deleted).some((key) => !active.has(key))) {
		set_sub_income_deleted_keys(
			frm,
			new Set(Array.from(deleted).filter((key) => active.has(key)))
		);
	}

	existing.forEach((row) => {
		const key = sub_income_match_key(row.subcontractor, row.activity);
		if (synced.has(key) || row.source_row === SUB_INCOME_SOURCE) return;
		result.push(Object.assign({}, row));
	});

	set_table(frm, "daily_sub_income", result);
}

function build_sub_expense_from_sub_work_evaluation(frm) {
	// XL-8: what we pay the subcontractor, per subcontractor and activity: qty = Σ actual qty,
	// rate = the Subcontract Rate (qty-weighted). Typed rows, fuel deductions and remarks are kept;
	// previous qty is set on save. Mirrors _build_sub_expense_from_sub_work_evaluation.
	const groups = {};
	(frm.doc.daily_sub_work_evaluation || []).forEach((source) => {
		if (String(source.oid || "Operational") !== "Operational") return;
		const subcontractor = source.subcontractor;
		const activity = source.activity || source.task;
		if (!subcontractor || !activity) return;
		const key = sub_income_match_key(subcontractor, activity);
		const group =
			groups[key] ||
			(groups[key] = { subcontractor, activity, uom: source.unit, qty: 0, amount: 0, rate: 0 });
		const qty = flt(source.actual_qty);
		group.qty += qty;
		group.amount += qty * flt(source.price_share);
		group.rate = group.rate || flt(source.price_share);
		group.uom = group.uom || source.unit;
	});
	const existing = frm.doc.daily_sub_expense || [];
	if (!Object.keys(groups).length && !existing.some((row) => row.source_row === SUB_INCOME_SOURCE)) return;
	const by_key = {};
	existing.forEach((row) => {
		const key = sub_income_match_key(row.subcontractor, row.activity);
		if (!(key in by_key)) by_key[key] = row;
	});
	const result = [];
	Object.entries(groups).forEach(([key, group]) => {
		const values = Object.assign({}, by_key[key] || {});
		const rate = flt(group.qty) ? flt(group.amount / group.qty, 4) : flt(group.rate);
		values.subcontractor = group.subcontractor;
		values.activity = group.activity;
		values.this_period_qty = flt(group.qty, 4);
		values.source_row = SUB_INCOME_SOURCE;
		if (rate || values.rate === undefined || values.rate === null || values.rate === "") values.rate = rate;
		if (!values.uom) values.uom = group.uom;
		if (values.previous_qty === undefined || values.previous_qty === null || values.previous_qty === "") {
			values.previous_qty = 0;
		}
		result.push(values);
	});
	existing.forEach((row) => {
		const key = sub_income_match_key(row.subcontractor, row.activity);
		if (key in groups || row.source_row === SUB_INCOME_SOURCE) return;
		result.push(Object.assign({}, row));
	});
	set_table(frm, "daily_sub_expense", result);
}

function calculate_source_rows(frm) {
	frm.doc.revised_contract_amount = flt(
		flt(frm.doc.contract_amount) +
			flt(frm.doc.supplementary_agreement) +
			flt(frm.doc.variation_amount),
		2
	);
	build_progress_from_machinery_evaluation(frm);
	(frm.doc.daily_structure_income || []).forEach(calc_structure_income_row);
	(frm.doc.daily_structure_income_sub || []).forEach(calc_structure_income_sub_row);
	(frm.doc.daily_progress || []).forEach(calc_progress_row);
	sync_machine_planned_hours(frm.doc.daily_machinery_evaluation);
	sync_machine_planned_hours(frm.doc.daily_sub_work_evaluation, (row) => row.subcontractor || "");
	(frm.doc.daily_machinery_evaluation || []).forEach((row) => calc_machinery_evaluation_row(row, frm));
	(frm.doc.daily_sub_work_evaluation || []).forEach(calc_sub_work_evaluation_row);
	set_machine_availability(frm.doc.daily_machinery_evaluation, "availability_master_pct");
	set_machine_availability(frm.doc.daily_sub_work_evaluation, "availability_pct", (row) => row.subcontractor || "");
	build_sub_income_from_sub_work_evaluation(frm);
	build_sub_expense_from_sub_work_evaluation(frm);
	build_oid_rows(frm);
	merge_oid_hours_into_equipment(frm);
	(frm.doc.daily_equipment || []).forEach(calc_equipment_row);
	(frm.doc.daily_fuel || []).forEach(calc_fuel_row);
	(frm.doc.daily_manpower || []).forEach(calc_manpower_row);
	(frm.doc.daily_material || []).forEach(calc_material_row);
	(frm.doc.daily_service || []).forEach(calc_service_row);
	(frm.doc.daily_subcontract || []).forEach(calc_subcontract_row);
	(frm.doc.daily_sub_income || []).forEach((row) => calc_sub_amount_row(row));
	(frm.doc.daily_st_sub_expense || []).forEach((row) => calc_sub_amount_row(row));
	(frm.doc.daily_sub_expense || []).forEach((row) => calc_sub_amount_row(row, true));
}

function cancel_scheduled_recalculation(frm) {
	if (frm.__dm_recalc_timer) {
		clearTimeout(frm.__dm_recalc_timer);
		frm.__dm_recalc_timer = null;
	}
}

function schedule_recalculate_all(frm) {
	cancel_scheduled_recalculation(frm);
	frm.__dm_recalc_timer = setTimeout(() => {
		frm.__dm_recalc_timer = null;
		if (!frm.doc) return;
		calculate_all(frm);
		frm.dirty();
	}, 250);
}

function calculate_all(frm) {
	cancel_scheduled_recalculation(frm);
	calculate_source_rows(frm);
	build_detail_revenue(frm);
	build_detail_expense(frm);
	build_income_expense_summary(frm);
	build_payment_vs_accomplishment(frm);
	build_plan_vs_accomplishment(frm);
	recalculate_totals(frm);
	build_dr_summary(frm);
	render_table_html(frm);
	render_summary(frm);
	render_dr_summary(frm);
}

function prepare_form_for_save(frm) {
	cancel_scheduled_recalculation(frm);
	calculate_source_rows(frm);
	build_detail_revenue(frm);
	build_detail_expense(frm);
	build_income_expense_summary(frm);
	recalculate_totals(frm);
	build_dr_summary(frm);
}

function recalculate_all(frm) {
	schedule_recalculate_all(frm);
}

function recalc_progress_row(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row) return;
	calc_progress_row(row);
	refresh_child_row(frm, cdt, cdn);
	recalculate_all(frm);
}

function calc_progress_row(row) {
	const planned = flt(row.planned_qty);
	const executed = flt(row.executed_qty);
	const rate = flt(row.rate);
	const contract = flt(row.contract_qty) || flt(row.revised_qty);
	const previous = flt(row.previous_executed_qty);
	const to_date = flt(previous + executed, 4);

	row.to_date_executed_qty = to_date;
	row.planned_amount = flt(planned * rate, 2);
	row.executed_amount = flt(executed * rate, 2);
	row.previous_amount = flt(previous * rate, 2);
	row.to_date_amount = flt(to_date * rate, 2);
	row.accomplishment_pct = pct(executed, planned);
	row.to_date_pct = pct(to_date, contract);
	row.planned_variance_pct = pct(executed - planned, planned);
	row.contract_variance_pct = pct(to_date - contract, contract);
}

function recalc_equipment_row(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row) return;
	calc_equipment_row(row);
	refresh_child_row(frm, cdt, cdn);
	recalculate_all(frm);
}

function calc_equipment_row(row) {
	const idle_fields = ["idle_fl", "idle_ad", "idle_op", "idle_ed", "idle_wc", "idle_lc", "idle_su"];
	const down_fields = ["down_wp", "down_rp", "down_ds", "down_ur"];
	const total_idle = flt(
		idle_fields.reduce((total, field) => total + flt(row[field]), 0),
		2
	);
	const total_down = flt(
		down_fields.reduce((total, field) => total + flt(row[field]), 0),
		2
	);
	const payable = flt(value_or(row.payable_idle_hr, total_idle), 2);
	const previous_operational = flt(row.previous_operational_hr);
	const previous_idle = flt(row.previous_idle_hr);
	const previous_down = flt(row.previous_down_hr);
	const previous_mobilization = flt(row.previous_mobilization_hr);
	const op_rate = flt(row.rental_rate_op);
	const idle_rate = flt(row.rental_rate_idle) || op_rate;

	row.total_idle_hr = total_idle;
	row.total_down_hr = total_down;
	row.payable_idle_hr = payable;
	row.non_payable_idle_hr = flt(Math.max(total_idle - payable, 0), 2);
	row.to_date_operational_hr = flt(previous_operational + flt(row.actual_oh), 2);
	row.to_date_idle_hr = flt(previous_idle + total_idle, 2);
	row.to_date_down_hr = flt(previous_down + total_down, 2);
	row.to_date_mobilization_hr = flt(previous_mobilization + flt(row.mobilization_hr), 2);
	row.rental_expense_op = flt(flt(row.actual_oh) * op_rate, 2);
	row.rental_expense_idle = flt(payable * idle_rate, 2);
	row.total_rental_expense = flt(
		flt(row.rental_expense_op) +
			flt(row.rental_expense_idle) +
			flt(flt(row.mobilization_hr) * op_rate),
		2
	);
}

function recalc_fuel_row(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row) return;
	calc_fuel_row(row);
	refresh_child_row(frm, cdt, cdn);
	recalculate_all(frm);
}

// Excel "Fuel Eva" (mirrors _calculate_fuel_row): Hour rows use Lit/Hr and expected = rate x hours;
// Km rows use Km/Lit and expected = km / rate.
function calc_fuel_row(row) {
	const previous = flt(row.previous_engine_hr);
	const current = flt(row.current_engine_hr);
	if (current >= previous && current) {
		row.traveling_hr = flt(current - previous, 4);
	}
	const traveling = flt(row.traveling_hr);
	const standard = flt(row.standard_rate);
	const actual_fuel = flt(row.actual_fuel);
	const by_km = row.reading_type === "Km";
	const expected = by_km ? (standard ? flt(traveling / standard, 4) : 0) : flt(standard * traveling, 4);
	const quantity = flt(value_or(row.quantity, actual_fuel), 4);
	const current_amount = flt(quantity * flt(row.unit_price), 2);

	row.expected_fuel = expected;
	if (by_km) {
		row.actual_hourly_consumption = actual_fuel ? flt(traveling / actual_fuel, 4) : 0;
	} else {
		row.actual_hourly_consumption = traveling ? flt(actual_fuel / traveling, 4) : 0;
	}
	row.fuel_discrepancy_pct = pct(actual_fuel - expected, expected);
	row.quantity = quantity;
	row.amount = current_amount;
	row.to_date_qty = flt(flt(row.previous_qty) + quantity, 4);
	row.to_date_amount = flt(flt(row.previous_amount) + current_amount, 2);
}

function recalc_manpower_row(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row) return;
	calc_manpower_row(row);
	refresh_child_row(frm, cdt, cdn);
	recalculate_all(frm);
}

function calc_manpower_row(row) {
	const quantity = flt(row.quantity);
	const salary = flt(row.daily_salary);
	const overtime_amount = flt(
		((flt(row.normal_overtime) * 1.5 +
			flt(row.sunday_overtime) * 2 +
			flt(row.holiday_overtime) * 2.5) *
			salary) /
			8,
		2
	);
	const gross = flt(salary * quantity + overtime_amount + flt(row.pension) * quantity, 2);
	const current_expense = flt(value_or(row.this_period_expense, gross), 2);

	row.gross_salary = gross;
	row.this_period_expense = current_expense;
	row.qty_to_date = flt(flt(row.qty_previous) + quantity, 4);
	row.to_date_expense = flt(flt(row.previous_expense) + current_expense, 2);
}

function recalc_material_row(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row) return;
	calc_material_row(row);
	refresh_child_row(frm, cdt, cdn);
	recalculate_all(frm);
}

function calc_material_row(row) {
	const price = flt(row.unit_price);
	const expected = flt(flt(row.standard_consumption) * flt(row.executed_qty), 4);
	const difference = flt(flt(row.consumption_qty) - expected, 4);
	const consumption_amount = flt(flt(row.consumed_qty) * price, 2);

	row.current_balance = flt(
		flt(row.previous_balance) +
			flt(row.delivery_qty) -
			flt(row.consumed_qty) -
			flt(row.transfer_out_qty),
		4
	);
	row.consumption_amount = consumption_amount;
	row.to_date_consumption_amount = flt(
		flt(row.previous_consumption_amount) + consumption_amount,
		2
	);
	row.expected_qty = expected;
	row.difference_qty = difference;
	row.difference_pct = pct(difference, expected);
	row.difference_amount = flt(difference * price, 2);
}

function recalc_service_row(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row) return;
	calc_service_row(row);
	refresh_child_row(frm, cdt, cdn);
	recalculate_all(frm);
}

function calc_service_row(row) {
	const previous = flt(row.qty_previous);
	const current = flt(row.qty_this_period);
	const rate = flt(row.rate);

	row.qty_to_date = flt(previous + current, 4);
	row.amount_previous = flt(previous * rate, 2);
	row.amount_this_period = flt(current * rate, 2);
	row.amount_to_date = flt(flt(row.amount_previous) + flt(row.amount_this_period), 2);
}

function recalc_subcontract_row(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row) return;
	calc_subcontract_row(row);
	refresh_child_row(frm, cdt, cdn);
	recalculate_all(frm);
}

function calc_subcontract_row(row) {
	const current_amount = flt(flt(row.qty_this_period) * flt(row.rate), 2);
	row.qty_to_date = flt(flt(row.qty_previous) + flt(row.qty_this_period), 4);
	row.current_amount = current_amount;
	row.to_date_amount = flt(flt(row.previous_amount) + current_amount, 2);
}

function sum_rows(rows, field) {
	return flt((rows || []).reduce((total, row) => total + flt(row[field]), 0), 2);
}

function build_detail_revenue(frm) {
	const rows = (frm.doc.daily_progress || []).map((source) => {
		const rate = flt(source.rate);
		const contract_qty = flt(source.contract_qty);
		return {
			source_row: source.name,
			bill_no: (task_bill(frm, source.task) || {}).bill_no || source.bill_no || "Bill 1",
			pay_item: source.pay_item,
			activity: source.activity,
			uom: source.uom,
			contract_qty: contract_qty,
			rate: rate,
			contract_amount: flt(contract_qty * rate, 2),
			previous_qty: flt(source.previous_executed_qty),
			current_planned_qty: flt(source.planned_qty),
			current_executed_qty: flt(source.executed_qty),
			to_date_qty: flt(source.to_date_executed_qty),
			previous_amount: flt(source.previous_amount),
			current_amount: flt(source.executed_amount),
			to_date_amount: flt(source.to_date_amount),
			execution_pct: flt(source.to_date_pct),
		};
	});
	(frm.doc.daily_structure_income || []).forEach((source) => {
		const rate = flt(source.rate);
		const contract_qty = flt(source.contract_qty);
		const executed_qty = flt(source.executed_qty);
		const current_amount = flt(executed_qty * rate, 2);
		rows.push({
			source_row: source.name,
			bill_no: (task_bill(frm, source.task) || {}).bill_no || "Bill 6",
			pay_item: source.task,
			activity: source.activity || source.task,
			uom: source.uom,
			contract_qty: contract_qty,
			rate: rate,
			contract_amount: flt(contract_qty * rate, 2),
			previous_qty: 0,
			current_planned_qty: 0,
			current_executed_qty: executed_qty,
			to_date_qty: executed_qty,
			previous_amount: 0,
			current_amount: current_amount,
			to_date_amount: current_amount,
			execution_pct: pct(executed_qty, contract_qty),
		});
	});
	(frm.doc.daily_structure_income_sub || []).forEach((source) => {
		const rate = flt(source.rate);
		const contract_qty = flt(source.contract_qty);
		const executed_qty = flt(source.executed_qty);
		const current_amount = flt(executed_qty * rate, 2);
		rows.push({
			source_row: source.name,
			bill_no: "Bill 7",
			pay_item: source.task,
			activity: source.activity || source.task,
			uom: source.uom,
			contract_qty: contract_qty,
			rate: rate,
			contract_amount: flt(contract_qty * rate, 2),
			previous_qty: 0,
			current_planned_qty: 0,
			current_executed_qty: executed_qty,
			to_date_qty: executed_qty,
			previous_amount: 0,
			current_amount: current_amount,
			to_date_amount: current_amount,
			execution_pct: pct(executed_qty, contract_qty),
		});
	});
	(frm.doc.daily_sub_income || []).forEach((source) => {
		const rate = flt(source.rate);
		const previous_qty = flt(source.previous_qty);
		const current_qty = flt(source.this_period_qty);
		const to_date_qty = flt(previous_qty + current_qty, 4);
		rows.push({
			source_row: source.name,
			bill_no: "Bill 8",
			pay_item: source.subcontractor,
			activity: source.activity || source.subcontractor,
			uom: source.uom,
			contract_qty: 0,
			rate: rate,
			contract_amount: 0,
			previous_qty: previous_qty,
			current_planned_qty: 0,
			current_executed_qty: current_qty,
			to_date_qty: to_date_qty,
			previous_amount: flt(source.previous_amount),
			current_amount: flt(source.current_amount),
			to_date_amount: flt(source.to_date_amount),
			execution_pct: 0,
		});
	});
	const total = sum_rows(rows, "current_amount");
	rows.forEach((row) => {
		row.revenue_share_pct = pct(row.current_amount, total);
	});
	set_table(frm, "detail_revenue", rows);
}

const DETAIL_EXPENSE_SPEC = [
		["1", "Labor Expense", "Labor", "Manpower Cost Report", "Section"],
		["1.1", "Direct Cost", "Labor", "Manpower Cost Report", "Section"],
		["1.1.1", "Salary with Pension", "Labor", "Manpower Cost Report", "Detail"],
		["1.1.2", "Overtime", "Labor", "Manpower Cost Report", "Detail"],
		["1.1.3", "Incentive", "Labor", "Manpower Cost Report", "Detail"],
		["1.2", "Indirect Cost", "Labor", "Manpower Cost Report", "Section"],
		["1.2.1", "Salary with Pension", "Labor", "Manpower Cost Report", "Detail"],
		["1.2.2", "Overtime", "Labor", "Manpower Cost Report", "Detail"],
		["1.2.3", "Incentive", "Labor", "Manpower Cost Report", "Detail"],
		["2", "Equipment Cost", "Equipment", "Equipment Exp.", "Section"],
		["2.1", "Direct Cost", "Equipment", "Equipment Exp.", "Section"],
		["2.1.1", "Own", "Equipment", "Equipment Exp.", "Detail"],
		["2.1.2", "Rental", "Equipment", "Equipment Exp.", "Detail"],
		["2.2", " Indirect Cost", "Equipment", "Equipment Exp.", "Section"],
		["2.2.1", "Own ", "Equipment", "Equipment Exp.", "Detail"],
		["2.2.2", "Rental", "Equipment", "Equipment Exp.", "Detail"],
		["3", "Fuel Cost", "Fuel", "Fuel. Exp.", "Section"],
		["3.1", "Direct  Fuel Cost", "Fuel", "Fuel. Exp.", "Section"],
		["3.1.1", "Own", "Fuel", "Fuel. Exp.", "Detail"],
		["3.1.2", "Rental", "Fuel", "Fuel. Exp.", "Detail"],
		["3.2", "Indirect Fuel Cost", "Fuel", "Fuel. Exp.", "Section"],
		["3.2.1", "Own", "Fuel", "Fuel. Exp.", "Detail"],
		["3.2.2", "Rental", "Fuel", "Fuel. Exp.", "Detail"],
		["4", "Lubricant  Cost (Own)", "Material", "Material cost report", "Section"],
		["4.1", "Direct  Lubricant Cost", "Material", "Material cost report", "Detail"],
		["4.2", " Indirect Lubricant Cost", "Material", "Material cost report", "Detail"],
		["5", "Construction Material Cost", "Material", "Material cost report", "Section"],
		["5.1", "Direct Cost", "Material", "Material cost report", "Detail"],
		["5.2", "Indirect Cost", "Material", "Material cost report", "Detail"],
		["6", "Spare Part (Direct)", "Material", "Material cost report", "Section"],
		["6.1", "Direct Cost", "Material", "Material cost report", "Detail"],
		["6.2", "Indirect Cost", "Material", "Material cost report", "Detail"],
		["7", "Consultancy Service (Indirect)", "Service", "Service & Other Costs", "Section"],
		["7.1", "Accommodation", "Service", "Service & Other Costs", "Detail"],
		["7.2", "Over time", "Service", "Service & Other Costs", "Detail"],
		["7.3", "House and/or Office Rent", "Service", "Service & Other Costs", "Detail"],
		["7.4", "Mobile Card", "Service", "Service & Other Costs", "Detail"],
		["7.5", "Car Purchasing Expense", "Service", "Service & Other Costs", "Detail"],
		["8", "Senior Staff's Service (Indirect)", "Service", "Service & Other Costs", "Section"],
		["8.1", "Accommodation", "Service", "Service & Other Costs", "Detail"],
		["8.2", "House and/or Office Rent", "Service", "Service & Other Costs", "Detail"],
		["8.3", "Mobile Card", "Service", "Service & Other Costs", "Detail"],
		["9", "Miscellaneous  Expense ", "Service", "Service & Other Costs", "Detail"],
		["10", "Sub contractors expense", "Subcontract", "Subcontract Expense", "Section"],
		["10.1", "Direct Cost", "Subcontract", "Subcontract Expense", "Detail"],
		["10.2", "Indirect Cost", "Subcontract", "Subcontract Expense", "Detail"],
		["11", "Overhead expense (Indirect)", "Overhead", "Detail Expense", "Detail"],
];

function build_detail_expense(frm) {
	const spec = DETAIL_EXPENSE_SPEC;
	const leaves = {};
	spec.forEach(([s_no, , , , row_type]) => {
		if (row_type === "Detail") leaves[s_no] = [0, 0, 0];
	});
	const add_amount = (key, values) => {
		const target = leaves[key] || (leaves[key] = [0, 0, 0]);
		values.forEach((value, index) => {
			target[index] = flt(flt(target[index]) + flt(value), 2);
		});
	};
	const row_text = (row) =>
		[
			"description",
			"equipment",
			"plate_no",
			"ownership",
			"use_type",
			"equipment_group",
			"subgroup",
			"material",
			"item_code",
			"labor",
			"employee_type",
			"contractor",
			"work_description",
			"utilization_section",
			"remarks",
		]
			.map((field) => row[field] || "")
			.join(" ")
			.toLowerCase();

	(frm.doc.daily_manpower || []).forEach((row) => {
		const group =
			row.employee_type === "Employee" || row_text(row).includes("indirect") ? "1.2" : "1.1";
		const salary = flt(row.daily_salary);
		const overtime = flt(
			((flt(row.normal_overtime) * 1.5 +
				flt(row.sunday_overtime) * 2 +
				flt(row.holiday_overtime) * 2.5) *
				salary) /
				8,
			2
		);
		const current = flt(row.this_period_expense);
		const salary_amount = flt(Math.max(current - overtime, 0), 2);
		const previous = flt(row.previous_expense);
		add_amount(`${group}.1`, [previous, salary_amount, flt(previous + salary_amount, 2)]);
		add_amount(`${group}.2`, [0, overtime, overtime]);
	});

	(frm.doc.daily_equipment || []).forEach((row) => {
		const group = row_text(row).includes("indirect") ? "2.2" : "2.1";
		const kind = row_text(row).includes("rental") ? "2" : "1";
		const op_rate = flt(row.rental_rate_op);
		const idle_rate = flt(row.rental_rate_idle) || op_rate;
		const previous = flt(
			flt(row.previous_operational_hr) * op_rate +
				flt(row.previous_idle_hr) * idle_rate +
				flt(row.previous_mobilization_hr) * op_rate,
			2
		);
		const current = flt(row.total_rental_expense);
		add_amount(`${group}.${kind}`, [previous, current, flt(previous + current, 2)]);
	});

	(frm.doc.daily_fuel || []).forEach((row) => {
		const indirect = row.use_type === "Indirect" || row_text(row).includes("indirect");
		const rental = row.ownership === "Rental" || row_text(row).includes("rental");
		const group = indirect ? "3.2" : "3.1";
		const kind = rental ? "2" : "1";
		const previous = flt(row.previous_amount);
		const current = flt(row.amount);
		const to_date = flt(row.to_date_amount, 2) || flt(previous + current, 2);
		add_amount(`${group}.${kind}`, [previous, current, to_date]);
	});

	(frm.doc.daily_material || []).forEach((row) => {
		const text = row_text(row);
		const indirect = text.includes("indirect");
		let key = "9";
		if (text.includes("lubricant")) key = indirect ? "4.2" : "4.1";
		else if (text.includes("spare")) key = indirect ? "6.2" : "6.1";
		else if (text.includes("misc") || text.includes("other")) key = "9";
		else if (text.includes("construction") || text.includes("material")) key = indirect ? "5.2" : "5.1";
		const previous = flt(row.previous_consumption_amount);
		const current = flt(row.consumption_amount);
		const to_date = flt(row.to_date_consumption_amount, 2) || flt(previous + current, 2);
		add_amount(key, [previous, current, to_date]);
	});

	(frm.doc.daily_service || []).forEach((row) => {
		const text = row_text(row);
		let key = "9";
		if (text.includes("senior")) {
			if (text.includes("accommod")) key = "8.1";
			else if (text.includes("rent")) key = "8.2";
			else if (text.includes("mobile")) key = "8.3";
			else key = "8.1";
		} else if (text.includes("consult")) {
			if (text.includes("accommod")) key = "7.1";
			else if (text.includes("over time") || text.includes("overtime")) key = "7.2";
			else if (text.includes("rent")) key = "7.3";
			else if (text.includes("mobile")) key = "7.4";
			else if (text.includes("car")) key = "7.5";
			else key = "7.1";
		}
		const previous = flt(row.amount_previous);
		const current = flt(row.amount_this_period);
		const to_date = flt(row.amount_to_date, 2) || flt(previous + current, 2);
		add_amount(key, [previous, current, to_date]);
	});

	(frm.doc.daily_subcontract || []).forEach((row) => {
		const key = row_text(row).includes("indirect") ? "10.2" : "10.1";
		const previous = flt(row.previous_amount);
		const current = flt(row.current_amount);
		const to_date = flt(row.to_date_amount, 2) || flt(previous + current, 2);
		add_amount(key, [previous, current, to_date]);
	});

	(frm.doc.daily_st_sub_expense || []).forEach((row) => {
		const key = row_text(row).includes("indirect") ? "10.2" : "10.1";
		add_amount(key, [
			flt(row.previous_amount),
			flt(row.current_amount),
			flt(row.to_date_amount),
		]);
	});

	(frm.doc.daily_sub_expense || []).forEach((row) => {
		const key = row_text(row).includes("indirect") ? "10.2" : "10.1";
		add_amount(key, [
			flt(row.net_previous_amount),
			flt(row.net_current_amount),
			flt(row.net_to_date_amount),
		]);
	});

	const base = [0, 0, 0];
	Object.entries(leaves).forEach(([key, values]) => {
		if (key === "11") return;
		values.forEach((value, index) => {
			base[index] = flt(flt(base[index]) + flt(value), 2);
		});
	});
	leaves["11"] = frm.doc.apply_overhead
		? base.map((value) => flt(flt(value) * 0.11, 2))
		: [0, 0, 0];

	const section_amount = (prefix) => {
		const values = [...(leaves[prefix] || [0, 0, 0])];
		Object.entries(leaves).forEach(([key, amount]) => {
			if (key.startsWith(`${prefix}.`)) {
				amount.forEach((value, index) => {
					values[index] = flt(flt(values[index]) + flt(value), 2);
				});
			}
		});
		return values;
	};

	const indirect_prefixes = ["1.2", "2.2", "3.2", "4.2", "5.2", "6.2", "7", "8", "9", "10.2", "11"];
	const direct_prefixes = ["1.1", "2.1", "3.1", "4.1", "5.1", "6.1", "10.1"];
	const collect = (prefixes) => {
		const total = [0, 0, 0];
		prefixes.forEach((prefix) => {
			section_amount(prefix).forEach((value, index) => {
				total[index] = flt(flt(total[index]) + flt(value), 2);
			});
		});
		return total;
	};
	const indirect = collect(indirect_prefixes);
	const direct = collect(direct_prefixes);
	const grand = indirect.map((value, index) => flt(flt(value) + flt(direct[index]), 2));

	const rows = spec.map(([s_no, description, category, source_tab, row_type]) => {
		const values = row_type === "Section" ? section_amount(s_no) : leaves[s_no] || [0, 0, 0];
		return {
			s_no,
			description,
			category,
			row_type,
			source_tab,
			previous_amount: flt(values[0], 2),
			current_amount: flt(values[1], 2),
			to_date_amount: flt(values[2], 2),
		};
	});
	[
		["TI", "Total Indirect Cost", "Subtotal", indirect],
		["TD", "Total Direct Cost", "Subtotal", direct],
		["T", "Total Expense", "Total", grand],
	].forEach(([s_no, description, category, values]) => {
		rows.push({
			s_no,
			description,
			category,
			row_type: "Total",
			source_tab: "Detail Expense",
			previous_amount: flt(values[0], 2),
			current_amount: flt(values[1], 2),
			to_date_amount: flt(values[2], 2),
		});
	});
	rows.forEach((row) => {
		row.previous_pct = pct(row.previous_amount, grand[0]);
		row.current_pct = pct(row.current_amount, grand[1]);
		row.to_date_pct = pct(row.to_date_amount, grand[2]);
		row.share_pct = row.current_pct;
	});
	frm.__dm_detail_expense_rows = rows;
	set_table(frm, "detail_expense", rows.filter((row) => row.row_type === "Detail"));
}

function detail_expense_report_rows(frm) {
	const cached = frm.__dm_detail_expense_rows;
	if (cached && cached.length === DETAIL_EXPENSE_SPEC.length + 3) return cached;
	const leaves = {};
	DETAIL_EXPENSE_SPEC.forEach(([s_no, , , , row_type]) => {
		if (row_type === "Detail") leaves[s_no] = [0, 0, 0];
	});
	(frm.doc.detail_expense || []).forEach((row) => {
		const target = leaves[row.s_no];
		if (!target || row.row_type !== "Detail") return;
		target[0] = flt(flt(target[0]) + flt(row.previous_amount), 2);
		target[1] = flt(flt(target[1]) + flt(row.current_amount), 2);
		target[2] = flt(flt(target[2]) + flt(row.to_date_amount), 2);
	});
	const section_amount = (prefix) => {
		const values = [...(leaves[prefix] || [0, 0, 0])];
		Object.keys(leaves).forEach((key) => {
			if (!key.startsWith(`${prefix}.`)) return;
			for (let index = 0; index < 3; index += 1) {
				values[index] = flt(flt(values[index]) + flt(leaves[key][index]), 2);
			}
		});
		return values;
	};
	const indirect_prefixes = ["1.2", "2.2", "3.2", "4.2", "5.2", "6.2", "7", "8", "9", "10.2", "11"];
	const direct_prefixes = ["1.1", "2.1", "3.1", "4.1", "5.1", "6.1", "10.1"];
	const collect = (prefixes) => {
		const total = [0, 0, 0];
		prefixes.forEach((prefix) => {
			section_amount(prefix).forEach((value, index) => {
				total[index] = flt(flt(total[index]) + flt(value), 2);
			});
		});
		return total;
	};
	const indirect = collect(indirect_prefixes);
	const direct = collect(direct_prefixes);
	const grand = indirect.map((value, index) => flt(flt(value) + flt(direct[index]), 2));
	const rows = DETAIL_EXPENSE_SPEC.map(([s_no, description, category, source_tab, row_type]) => {
		const values = row_type === "Section" ? section_amount(s_no) : leaves[s_no] || [0, 0, 0];
		return {
			s_no,
			description,
			category,
			row_type,
			source_tab,
			previous_amount: flt(values[0], 2),
			current_amount: flt(values[1], 2),
			to_date_amount: flt(values[2], 2),
		};
	});
	[
		["TI", "Total Indirect Cost", "Subtotal", indirect],
		["TD", "Total Direct Cost", "Subtotal", direct],
		["T", "Total Expense", "Total", grand],
	].forEach(([s_no, description, category, values]) => {
		rows.push({
			s_no,
			description,
			category,
			row_type: "Total",
			source_tab: "Detail Expense",
			previous_amount: flt(values[0], 2),
			current_amount: flt(values[1], 2),
			to_date_amount: flt(values[2], 2),
		});
	});
	rows.forEach((row) => {
		row.previous_pct = pct(row.previous_amount, grand[0]);
		row.current_pct = pct(row.current_amount, grand[1]);
		row.to_date_pct = pct(row.to_date_amount, grand[2]);
		row.share_pct = row.current_pct;
	});
	frm.__dm_detail_expense_rows = rows;
	return rows;
}

// Every top-level group of the task tree in BOQ order, as the Excel lists the bills (mirrors
// _bill_groups): bill no → revenue rows, then other bills of Detail Revenue (subcontract).
function bill_groups(frm) {
	const groups = {};
	(billCache[frm.doc.project] || []).forEach((bill) => {
		groups[bill.bill_no] = [];
	});
	(frm.doc.detail_revenue || []).forEach((row) => {
		const bill_no = row.bill_no || "Bill 1";
		if (!groups[bill_no]) groups[bill_no] = [];
		groups[bill_no].push(row);
	});
	return groups;
}

function project_bill(frm, bill_no) {
	return (billCache[frm.doc.project] || []).find((bill) => bill.bill_no === bill_no) || null;
}

function bill_contract_amount(frm, bill_no, revenue_rows) {
	const bill = project_bill(frm, bill_no);
	return bill ? flt(bill.contract_amount) : sum_rows(revenue_rows, "contract_amount");
}

function expense_total_row(frm) {
	return detail_expense_report_rows(frm).find((row) => row.category === "Total") || {};
}

function build_income_expense_summary(frm) {
	const expense_total = expense_total_row(frm);
	const groups = bill_groups(frm);
	const income_current_total = sum_rows(frm.doc.detail_revenue, "current_amount");
	const rows = Object.keys(groups).map((bill_no) => {
		const revenue_rows = groups[bill_no];
		const previous_plan = flt(
			revenue_rows.reduce((total, row) => total + flt(row.previous_qty) * flt(row.rate), 0),
			2
		);
		const current_plan = flt(
			revenue_rows.reduce(
				(total, row) => total + flt(row.current_planned_qty) * flt(row.rate),
				0
			),
			2
		);
		const previous_income = sum_rows(revenue_rows, "previous_amount");
		const current_income = sum_rows(revenue_rows, "current_amount");
		const to_date_income = sum_rows(revenue_rows, "to_date_amount");
		const share = pct(current_income, income_current_total) / 100;
		const previous_expense = flt(flt(expense_total.previous_amount) * share, 2);
		const current_expense = flt(flt(expense_total.current_amount) * share, 2);
		const to_date_expense = flt(flt(expense_total.to_date_amount) * share, 2);
		const current_profit = flt(current_income - current_expense, 2);
		return {
			section: "Bill",
			bill_no: bill_no,
			item: bill_title(frm, bill_no),
			previous_plan_amount: previous_plan,
			current_plan_amount: current_plan,
			to_date_plan_amount: flt(previous_plan + current_plan, 2),
			previous_income_amount: previous_income,
			current_income_amount: current_income,
			to_date_income_amount: to_date_income,
			previous_expense_amount: previous_expense,
			current_expense_amount: current_expense,
			to_date_expense_amount: to_date_expense,
			current_profit: current_profit,
			to_date_profit: flt(to_date_income - to_date_expense, 2),
			margin_pct: pct(current_profit, current_income),
			execution_share_pct: flt(share * 100, 2),
		};
	});

	const bill_rows = rows.slice();
	rows.push({
		section: "Total",
		item: __("Total"),
		previous_plan_amount: sum_rows(bill_rows, "previous_plan_amount"),
		current_plan_amount: sum_rows(bill_rows, "current_plan_amount"),
		to_date_plan_amount: sum_rows(bill_rows, "to_date_plan_amount"),
		previous_income_amount: sum_rows(bill_rows, "previous_income_amount"),
		current_income_amount: sum_rows(bill_rows, "current_income_amount"),
		to_date_income_amount: sum_rows(bill_rows, "to_date_income_amount"),
		previous_expense_amount: sum_rows(bill_rows, "previous_expense_amount"),
		current_expense_amount: sum_rows(bill_rows, "current_expense_amount"),
		to_date_expense_amount: sum_rows(bill_rows, "to_date_expense_amount"),
		current_profit: sum_rows(bill_rows, "current_profit"),
		to_date_profit: sum_rows(bill_rows, "to_date_profit"),
		margin_pct: pct(sum_rows(bill_rows, "current_profit"), sum_rows(bill_rows, "current_income_amount")),
		execution_share_pct: bill_rows.length ? 100 : 0,
	});
	set_table(frm, "income_expense_summary", rows);
}

function build_payment_vs_accomplishment(frm) {
	const manual = (frm.doc.payment_vs_accomplishment || []).reduce((map, row) => {
		if (!row.bill_no || row.bill_no === "Total") return map;
		map[row.bill_no] = row;
		return map;
	}, {});
	const groups = bill_groups(frm);
	const rows = Object.keys(groups).map((bill_no) => {
		const revenue_rows = groups[bill_no];
		const contract = bill_contract_amount(frm, bill_no, revenue_rows);
		const previous = sum_rows(revenue_rows, "previous_amount");
		const current = sum_rows(revenue_rows, "current_amount");
		const to_date = sum_rows(revenue_rows, "to_date_amount");
		const saved = manual[bill_no] || {};
		const certified_previous = flt(saved.certified_previous);
		const certified_current = flt(saved.certified_current);
		const certified_to_date = flt(
			value_or(saved.certified_to_date, certified_previous + certified_current),
			2
		);
		return {
			bill_no: bill_no,
			description: bill_title(frm, bill_no),
			contract_amount: contract,
			previous_executed: previous,
			current_executed: current,
			to_date_executed: to_date,
			executed_pct: pct(to_date, contract),
			certified_previous: certified_previous,
			certified_current: certified_current,
			certified_to_date: certified_to_date,
			variance_amount: flt(to_date - certified_to_date, 2),
			remarks: saved.remarks,
		};
	});
	if (rows.length) {
		const total = { bill_no: "Total", description: __("Total") };
		[
			"contract_amount", "previous_executed", "current_executed", "to_date_executed",
			"certified_previous", "certified_current", "certified_to_date", "variance_amount",
		].forEach((field) => {
			total[field] = sum_rows(rows, field);
		});
		total.executed_pct = pct(total.to_date_executed, total.contract_amount);
		rows.push(total);
	}
	set_table(frm, "payment_vs_accomplishment", rows);
}

function build_plan_vs_accomplishment(frm) {
	const manual = (frm.doc.plan_vs_accomplishment || []).reduce((map, row) => {
		if (row.bill_no) map[row.bill_no] = flt(row.price_adjustment_pct);
		return map;
	}, {});
	const rows = (frm.doc.income_expense_summary || [])
		.filter((row) => row.section === "Bill" || row.section === "Total")
		.map((row) => {
			const bill_no = row.section === "Total" ? "Total" : row.bill_no;
			const actual = flt(row.current_income_amount);
			const plan = flt(row.current_plan_amount);
			const expense = flt(row.current_expense_amount);
			const plan_variance = flt(actual - plan, 2);
			const expense_variance = flt(actual - expense, 2);
			const adjustment = flt(manual[bill_no]);
			return {
				bill_no: bill_no,
				description: row.item || row.bill_no,
				previous_plan_amount: flt(row.previous_plan_amount),
				current_plan_amount: plan,
				to_date_plan_amount: flt(row.to_date_plan_amount),
				previous_actual_amount: flt(row.previous_income_amount),
				current_actual_amount: actual,
				to_date_actual_amount: flt(row.to_date_income_amount),
				previous_expense_amount: flt(row.previous_expense_amount),
				current_expense_amount: expense,
				to_date_expense_amount: flt(row.to_date_expense_amount),
				plan_variance_amount: plan_variance,
				plan_variance_pct: pct(plan_variance, plan),
				expense_variance_amount: expense_variance,
				expense_variance_pct: pct(expense_variance, actual),
				price_adjustment_pct: adjustment,
				adjusted_amount: flt(actual * (1 + adjustment / 100), 2),
			};
		});
	set_table(frm, "plan_vs_accomplishment", rows);
}

function refresh_report_tables(frm) {
	REPORT_TABLES.forEach((table) => frm.refresh_field(table));
}

function refresh_payment_totals(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row) return;
	const certified_to_date = flt(
		value_or(row.certified_to_date, flt(row.certified_previous) + flt(row.certified_current)),
		2
	);
	row.certified_to_date = certified_to_date;
	row.variance_amount = flt(flt(row.to_date_executed) - certified_to_date, 2);
	refresh_child_row(frm, cdt, cdn);
}

function refresh_plan_totals(frm, cdt, cdn) {
	const row = current_row(frm, cdt, cdn);
	if (!row) return;
	row.adjusted_amount = flt(flt(row.current_actual_amount) * (1 + flt(row.price_adjustment_pct) / 100), 2);
	refresh_child_row(frm, cdt, cdn);
}

function recalculate_totals(frm) {
	const summary_total = (frm.doc.income_expense_summary || []).find(
		(row) => row.section === "Total"
	) || {};
	const expense_total = expense_total_row(frm);
	const planned = flt(summary_total.current_plan_amount, 2);
	const executed = flt(summary_total.current_income_amount, 2);
	const expense = flt(expense_total.current_amount, 2);
	const profit = flt(executed - expense, 2);
	const total_fields = [
		"total_planned_amount",
		"total_actual_amount",
		"total_structure_income",
		"total_sub_work_revenue",
		"total_structure_income_sub",
		"total_sub_income",
		"total_expense_amount",
		"total_st_sub_expense",
		"total_sub_expense",
		"total_profit_amount",
		"total_profit_pct",
		"total_equipment_count",
		"total_actual_oh",
		"total_idle_hr",
		"total_down_hr",
		"total_manpower_count",
		"total_fuel_qty",
		"total_material_consumed",
		"total_equipment_cost",
		"total_fuel_cost",
		"total_manpower_cost",
		"total_material_cost",
		"total_service_cost",
		"total_subcontract_cost",
		"total_cost",
	];
	const previous_values = {};
	total_fields.forEach((field) => {
		previous_values[field] = frm.doc[field];
	});

	frm.doc.total_planned_amount = planned;
	frm.doc.total_actual_amount = executed;
	frm.doc.total_structure_income = sum_rows(frm.doc.daily_structure_income, "amount");
	frm.doc.total_sub_work_revenue = sum_rows(frm.doc.daily_sub_work_evaluation, "revenue_amount");
	frm.doc.total_structure_income_sub = sum_rows(frm.doc.daily_structure_income_sub, "amount");
	frm.doc.total_sub_income = sum_rows(frm.doc.daily_sub_income, "current_amount");
	frm.doc.total_expense_amount = expense;
	frm.doc.total_st_sub_expense = sum_rows(frm.doc.daily_st_sub_expense, "current_amount");
	frm.doc.total_sub_expense = sum_rows(frm.doc.daily_sub_expense, "net_current_amount");
	frm.doc.total_profit_amount = profit;
	frm.doc.total_profit_pct = pct(profit, executed);
	frm.doc.total_equipment_count = (frm.doc.daily_equipment || []).length;
	frm.doc.total_actual_oh = sum_rows(frm.doc.daily_equipment, "actual_oh");
	frm.doc.total_idle_hr = sum_rows(frm.doc.daily_equipment, "total_idle_hr");
	frm.doc.total_down_hr = sum_rows(frm.doc.daily_equipment, "total_down_hr");
	frm.doc.total_manpower_count = sum_rows(frm.doc.daily_manpower, "quantity");
	frm.doc.total_fuel_qty = sum_rows(frm.doc.daily_fuel, "quantity");
	frm.doc.total_material_consumed = sum_rows(frm.doc.daily_material, "consumed_qty");
	const cost_totals = {
		Equipment: 0,
		Fuel: 0,
		Labor: 0,
		Material: 0,
		Service: 0,
		Subcontract: 0,
	};
	(frm.doc.detail_expense || []).forEach((row) => {
		if (row.row_type !== "Detail" || !cost_totals[row.category]) return;
		cost_totals[row.category] = flt(flt(cost_totals[row.category]) + flt(row.current_amount), 2);
	});
	frm.doc.total_equipment_cost = cost_totals.Equipment;
	frm.doc.total_fuel_cost = cost_totals.Fuel;
	frm.doc.total_manpower_cost = cost_totals.Labor;
	frm.doc.total_material_cost = cost_totals.Material;
	frm.doc.total_service_cost = cost_totals.Service;
	frm.doc.total_subcontract_cost = cost_totals.Subcontract;
	frm.doc.total_cost = expense;
	total_fields.forEach((field) => {
		if (!table_value_equal(previous_values[field], frm.doc[field])) {
			frm.refresh_field(field);
		}
	});
}

function render_table_html(frm) {
	ensure_plate_titles(frm);
	Object.entries(TABLE_HTML_LAYOUTS).forEach(([fieldname, layout]) => {
		const field = frm.get_field(fieldname);
		if (!field) return;
		const rows = layout.table === "detail_expense" ? detail_expense_report_rows(frm) : frm.doc[layout.table] || [];
		const prepared_rows = typeof layout.prepare === "function" ? layout.prepare(rows, frm) : rows;
		const shown = typeof layout.adapt === "function" ? layout.adapt(layout, prepared_rows) : layout;
		set_html_content(field, table_html(shown, prepared_rows, frm));
	});
	render_manpower_cost(frm);
}

function set_html_content(field, html) {
	if (field.__dm_last_html === html) return;
	field.__dm_last_html = html;
	const scrollable = `<div style="max-width:100%;overflow-x:auto;-webkit-overflow-scrolling:touch">${html}</div>`;
	if (field.df) field.df.options = scrollable;
	// ControlHTML.refresh_input runs df.options through frappe.render (the microtemplate engine), which
	// cannot compile finished HTML with several single quotes (e.g. the DR Summary's 'Times New Roman')
	// and logs "Error in Template" on every refresh / save. This content is final HTML: show it as is.
	if (!field.__dm_raw_content && typeof field.get_content === "function") {
		field.get_content = function () {
			return (this.df && this.df.options) || "";
		};
		field.__dm_raw_content = true;
	}
	if (typeof field.html === "function") field.html(scrollable);
	else if (field.$wrapper) field.$wrapper.html(scrollable);
}

function row_has_value(row, layout, frm) {
	return (layout.fields || []).some((field, field_index) => {
		const value = layout_cell_value(field, row, 0, frm, field_index);
		return typeof value === "number" && flt(value) !== 0;
	});
}

function table_merge_key(layout, row) {
	if (!layout.merge || row.row_type === "Section" || is_evaluation_total_row(row)) return "";
	if (typeof layout.merge.key === "function") return layout.merge.key(row) || "";
	return "";
}

function table_merge_plan(layout, rows) {
	const plan = (rows || []).map(() => ({ spans: {} }));
	if (!layout.merge) return plan;
	// tail_columns count from the end of the row (3 = third last), so they stay on the same
	// field when columns are added in front of them.
	const width = (layout.fields || []).length;
	const columns = [
		...(layout.merge.columns || []),
		...(layout.merge.tail_columns || []).map((offset) => width - offset),
	];
	const keys = (rows || []).map((row) => table_merge_key(layout, row));
	let index = 0;
	while (index < keys.length) {
		const key = keys[index];
		if (!key) {
			index += 1;
			continue;
		}
		let end = index + 1;
		while (end < keys.length && keys[end] === key) end += 1;
		const span = end - index;
		if (span > 1) {
			columns.forEach((column) => {
				plan[index].spans[column] = span;
			});
			for (let offset = index + 1; offset < end; offset += 1) {
				columns.forEach((column) => {
					plan[offset].spans[column] = 0;
				});
			}
		}
		index = end;
	}
	return plan;
}

// ── report tables: one stylesheet for every HTML table of the form ──────────────────────
// Card with a title bar, sticky two-row header, zebra rows, numbers right-aligned in tabular
// figures, long descriptions wrapped, task tree headings as tinted bands and totals in bold.
// Colours come from the desk's CSS variables, so the tables follow light and dark mode.
const DM_TABLE_CSS = `
.dm-card { border: 1px solid var(--border-color, #e2e6e9); border-radius: 10px; margin: 4px 0 14px;
	background: var(--card-bg, #fff); box-shadow: 0 1px 2px rgba(25, 39, 52, .05); overflow: hidden; }
.dm-card-head { display: flex; align-items: center; gap: 8px; padding: 9px 14px;
	border-bottom: 1px solid var(--border-color, #e2e6e9); background: var(--subtle-fg, #f8f9fa); }
.dm-card-title { font-weight: 600; font-size: 13px; color: var(--heading-color, #1f272e); }
.dm-card-count { margin-left: auto; font-size: 11px; color: var(--text-muted, #6c7680);
	background: var(--control-bg, #f3f3f3); border-radius: 10px; padding: 1px 8px; }
.dm-scroll { max-height: 70vh; overflow: auto; -webkit-overflow-scrolling: touch; }
.dm-table { border-collapse: separate; border-spacing: 0; width: max-content; min-width: 100%;
	font-size: 11.5px; color: var(--text-color, #1f272e); }
.dm-table thead { position: sticky; top: 0; z-index: 2; }
.dm-table th { background: var(--subtle-fg, #f8f9fa);
	color: var(--text-muted, #6c7680); font-weight: 600; font-size: 10.5px; text-align: center;
	padding: 6px 8px; white-space: nowrap; border-bottom: 1px solid var(--border-color, #e2e6e9);
	border-right: 1px solid var(--border-color, #e2e6e9); }
.dm-table th.dm-group { background: var(--control-bg, #f0f2f4); color: var(--text-color, #1f272e); }
.dm-table td { padding: 4px 8px; white-space: nowrap; vertical-align: middle;
	border-bottom: 1px solid var(--border-color, #eef0f2); border-right: 1px solid var(--border-color, #eef0f2); }
.dm-table th:last-child, .dm-table td:last-child { border-right: 0; }
.dm-table tbody tr.dm-row:nth-child(even) td { background: var(--subtle-accent, #fafbfc); }
.dm-table tbody tr.dm-row:hover td { background: var(--highlight-color, #f0f6ff); }
.dm-table td.dm-num { text-align: right; font-variant-numeric: tabular-nums; }
.dm-table td.dm-index { text-align: center; color: var(--text-muted, #6c7680); }
.dm-table td.dm-text-long { white-space: normal; min-width: 260px; max-width: 460px; line-height: 1.35; }
.dm-table td.dm-merged { background: var(--card-bg, #fff); }
.dm-table tr.dm-section td { font-weight: 600; border-right: 0; padding-top: 5px; padding-bottom: 5px; }
.dm-table tr.dm-level-0 td { background: #e7eef7; color: #1e3a5f; box-shadow: inset 3px 0 0 #4a7fc1; }
.dm-table tr.dm-level-1 td { background: #f0f4fa; color: #2b4a70; }
.dm-table tr.dm-level-2 td { background: #f6f8fc; color: #3c5678; font-weight: 500; }
.dm-table tr.dm-section.dm-structure.dm-level-0 td { background: #fbeee2; color: #6b3a10; box-shadow: inset 3px 0 0 #e0883a; }
.dm-table tr.dm-section.dm-structure.dm-level-1 td { background: #fcf3ea; color: #7a4518; }
.dm-table tr.dm-section.dm-structure.dm-level-2 td { background: #fdf8f2; color: #85511f; }
.dm-table tr.dm-subtotal td { background: var(--subtle-fg, #f6f8f9); font-weight: 600; }
.dm-table tr.dm-total td { background: #eaf6ee; color: #1d5a32; font-weight: 700;
	border-top: 2px solid #9fd3b0; }
.dm-table td.dm-empty { text-align: center; color: var(--text-muted, #8d99a6); padding: 14px; font-style: italic; }
[data-theme="dark"] .dm-table tr.dm-level-0 td { background: #1f2d3d; color: #cfe0f5; }
[data-theme="dark"] .dm-table tr.dm-level-1 td { background: #1b2734; color: #c2d4ea; }
[data-theme="dark"] .dm-table tr.dm-level-2 td { background: #18222d; color: #b5c7dd; }
[data-theme="dark"] .dm-table tr.dm-section.dm-structure.dm-level-0 td { background: #3a2a1c; color: #f5d9bd; }
[data-theme="dark"] .dm-table tr.dm-section.dm-structure.dm-level-1 td { background: #33251a; color: #ecceb0; }
[data-theme="dark"] .dm-table tr.dm-section.dm-structure.dm-level-2 td { background: #2c2117; color: #e1c3a4; }
[data-theme="dark"] .dm-table tr.dm-total td { background: #1d3326; color: #bfe6cc; }
`;

// Tab colours of the field Excel (DR-Oblo Dermi workbook): the tabs are in the same order as its
// sheets (daily_monitoring.json field_order) and carry the sheet's tab colour.
const DM_TAB_COLORS = {
	project_detail_tab: "#CC99FF", // Pro.Info
	plan_tab: "#AD8503", // Plan vs Accom.
	payment_tab: "#CC99FF", // Paym. vs Accom.
	income_summary_tab: "#00FFFF", // Inco. Exp. Summ.
	detail_expense_tab: "#CC99FF",
	detail_revenue_tab: "#CC99FF",
	machinery_evaluation_tab: "#FFC000", // WE-CL
	sub_work_evaluation_tab: "#FFC000", // WE-<subcontractor>
	dr_summary_tab: "#8DB4E2", // DR Summery
	oid_tab: "#FFFF00",
	equipment_tab: "#CC99FF",
	fuel_tab: "#CC99FF",
	subcontract_tab: "#CC99FF", // Sub Contractor
	manpower_tab: "#66FF33", // ManPower Cost Report
	service_tab: "#CC99FF",
	material_tab: "#FFFF00",
	direct_manpower_tab: "#A3F50F", // Tem-<site>
	indirect_manpower_tab: "#A3F50F", // Perm-<site>
	progress_tab: "#C0504D", // Physical P.Report
	structure_income_tab: "#66FF33", // Str. Income Amt.
	sub_expense_tab: "#00B050",
	sub_income_tab: "#00B0F0",
	st_sub_expense_tab: "#FFFF00",
	rcp_tab: "#FF0000", // Pipe Pro. Sum / RCP Prodn.
	issue_tab: "#CC99FF", // Accident / Mobli. Report / Problems
};

function dm_tab_css() {
	return Object.entries(DM_TAB_COLORS)
		.map(([fieldname, color]) => {
			const sel = `.form-tabs .nav-link#daily-monitoring-${fieldname}-tab`;
			return `${sel} { background: color-mix(in srgb, ${color} 28%, transparent); box-shadow: inset 0 -3px 0 ${color}; border-radius: 6px 6px 0 0; margin-right: 2px; }
${sel}.active { background: color-mix(in srgb, ${color} 55%, transparent); box-shadow: inset 0 -3px 0 ${color}, inset 0 0 0 1px ${color}; }`;
		})
		.join("\n");
}

function ensure_table_styles() {
	if (document.getElementById("dm-table-styles")) return;
	const style = document.createElement("style");
	style.id = "dm-table-styles";
	style.textContent = DM_TABLE_CSS + dm_tab_css();
	document.head.appendChild(style);
}

function table_html(layout, rows, frm) {
	ensure_table_styles();
	const esc = frappe.utils.escape_html;
	const visible_rows = (rows || []).filter(
		(row) => row.row_type !== "Total" || row_has_value(row, layout, frm)
	);
	const merge_plan = table_merge_plan(layout, visible_rows);
	const body = visible_rows
		.map((row, index) => table_row_html(layout, row, index, frm, merge_plan[index]))
		.join("");
	const items = visible_rows.filter(
		(row) => row.row_type !== "Section" && !is_evaluation_total_row(row) && row.section !== "Total"
	).length;
	const empty = `<tr><td class="dm-empty" colspan="${(layout.fields || []).length || 1}">${esc(
		__("Nothing here yet")
	)}</td></tr>`;
	return `<div class="dm-card"><div class="dm-card-head"><span class="dm-card-title">${esc(
		__(layout.title)
	)}</span>${
		items ? `<span class="dm-card-count">${esc(__("{0} rows", [items]))}</span>` : ""
	}</div><div class="dm-scroll"><table class="dm-table"><thead>${table_header_html(
		layout
	)}</thead><tbody>${body || empty}</tbody></table></div></div>`;
}

function table_header_html(layout) {
	const esc = frappe.utils.escape_html;
	const columns = layout.columns || [];
	const groups = layout.groups || [];
	const th = (label, attributes = "", css = "") =>
		`<th${attributes}${css ? ` class="${css}"` : ""}>${esc(__(label))}</th>`;
	const has_group_row =
		groups.length === columns.length && groups.some((label) => Boolean(label));
	if (!has_group_row) {
		return `<tr>${columns.map((column) => th(column)).join("")}</tr>`;
	}
	const group_cells = [];
	const column_cells = [];
	let index = 0;
	while (index < columns.length) {
		const label = groups[index];
		if (!label) {
			group_cells.push(th(columns[index], ' rowspan="2"'));
			index += 1;
			continue;
		}
		let span = 1;
		while (index + span < columns.length && groups[index + span] === label) {
			span += 1;
		}
		group_cells.push(th(label, ` colspan="${span}"`, "dm-group"));
		for (let offset = index; offset < index + span; offset += 1) {
			column_cells.push(th(columns[offset]));
		}
		index += span;
	}
	return `<tr>${group_cells.join("")}</tr><tr>${column_cells.join("")}</tr>`;
}

const NUMERIC_TEXT = /^-?[\d,]+(\.\d+)?%?$/;

function table_row_html(layout, row, index, frm, merge_info) {
	const esc = frappe.utils.escape_html;
	const fields = layout.fields || [];
	const values = fields.map((field, field_index) =>
		layout_cell_value(field, row, index, frm, field_index)
	);
	const spans = (merge_info && merge_info.spans) || {};
	const is_section = row.row_type === "Section";
	const is_subtotal = row.row_type === "Subtotal";
	const is_total =
		!is_subtotal &&
		(is_evaluation_total_row(row) || row.section === "Total" || /^Total/.test(String(row.description || "")));
	if (is_section) {
		const label = row.s_no ? `${row.s_no} ${row.description || ""}` : row.description || "";
		// Task tree headings: one tinted band per level, deeper ones indented and lighter;
		// Structure groups (Work Type on the task) are warm, Normal ones cool.
		const level = Math.min(cint(row.level), 2);
		const structure = row.report_type === "Structure" || row.structure;
		return `<tr class="dm-section dm-level-${level}${structure ? " dm-structure" : ""}"><td colspan="${
			values.length
		}" style="padding-left:${10 + cint(row.level) * 18}px">${esc(label)}</td></tr>`;
	}
	const row_class = is_total ? "dm-total" : is_subtotal ? "dm-subtotal" : "dm-row";
	return `<tr class="${row_class}">${values
		.map((value, field_index) => {
			const span = spans[field_index];
			if (span === 0) return "";
			const text = table_cell_value(value);
			const classes = [];
			const field = fields[field_index];
			// Text columns (pay item no., plate) stay left even when they look like a number;
			// a computed text column is a number only when it is a percent.
			const text_field = field && typeof field === "object" && field.text;
			if (field === "@index" || (field_index === 0 && /^\d+$/.test(text))) classes.push("dm-index");
			else if (typeof value === "number" || (text_field ? /%$/.test(text) : NUMERIC_TEXT.test(text)))
				classes.push("dm-num");
			else if (text.length > 48) classes.push("dm-text-long");
			if (span > 1) classes.push("dm-merged");
			const rowspan = span > 1 ? ` rowspan="${span}"` : "";
			const css = classes.length ? ` class="${classes.join(" ")}"` : "";
			return `<td${rowspan}${css}>${esc(text)}</td>`;
		})
		.join("")}</tr>`;
}

function layout_cell_value(field, row, index, frm, field_index) {
	if (field === "@index") return is_evaluation_total_row(row) ? "" : String(row.__seq || index + 1);
	if (typeof field === "string") return row[field];
	if (field && typeof field === "object") {
		if (row.__computed && Object.prototype.hasOwnProperty.call(row.__computed, field_index)) {
			return row.__computed[field_index];
		}
		if (typeof field.compute === "function") return field.compute(row, frm, index);
		if (field.field) return row[field.field];
	}
	return "";
}

function format_num(value, dp) {
	dp = dp == null ? 2 : dp;
	const n = flt(value);
	if (!n) return "";
	return n.toLocaleString("en-US", { minimumFractionDigits: dp, maximumFractionDigits: dp });
}

function table_cell_value(value) {
	if (value === undefined || value === null || value === "") return "";
	if (typeof value === "number") {
		return format_num(value, 2);
	}
	return String(value);
}

function render_summary(frm) {
	const field = frm.get_field("summary_html");
	if (!field) return;
	const esc = frappe.utils.escape_html;
	const money = (value) => format_num(flt(value), 2);
	const percent = (value) => {
		const text = format_num(flt(value), 2);
		return text ? `${text}%` : "";
	};
	const rows = [
		[__("Planned Amount"), money(frm.doc.total_planned_amount)],
		[__("Income Executed"), money(frm.doc.total_actual_amount)],
		[__("Structure Income"), money(frm.doc.total_structure_income)],
		[__("Subcontractor Work Revenue"), money(frm.doc.total_sub_work_revenue)],
		[__("Subcontractor Structure Income"), money(frm.doc.total_structure_income_sub)],
		[__("Sub Income"), money(frm.doc.total_sub_income)],
		[__("Expense Executed"), money(frm.doc.total_expense_amount)],
		[__("St. Sub Expense"), money(frm.doc.total_st_sub_expense)],
		[__("Sub Expense"), money(frm.doc.total_sub_expense)],
		[__("Profit"), money(frm.doc.total_profit_amount)],
		[__("Profit %"), percent(frm.doc.total_profit_pct)],
		[__("Equipment Rental Cost"), money(frm.doc.total_equipment_cost)],
		[__("Fuel Cost"), money(frm.doc.total_fuel_cost)],
		[__("Manpower Cost"), money(frm.doc.total_manpower_cost)],
		[__("Material Cost"), money(frm.doc.total_material_cost)],
		[__("Service Cost"), money(frm.doc.total_service_cost)],
		[__("Subcontract Cost"), money(frm.doc.total_subcontract_cost)],
		[__("Total Cost"), money(frm.doc.total_cost)],
	];
	set_html_content(
		field,
		`<table class="table table-bordered" style="margin:0"><tbody>${rows
			.map(
				([label, value]) =>
					`<tr><th style="width:45%">${esc(label)}</th><td style="text-align:right">${esc(
						value
					)}</td></tr>`
			)
			.join("")}</tbody></table>`
	);
}
})();
