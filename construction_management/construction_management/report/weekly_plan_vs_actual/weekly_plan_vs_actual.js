// Copyright (c) 2026, Friends ERP and contributors
// For license information, please see license.txt

frappe.query_reports["Weekly Plan vs Actual"] = {
	filters: [
		{ fieldname: "weekly_plan", label: __("Weekly Plan"), fieldtype: "Link", options: "Weekly Plan", reqd: 1 },
		{
			fieldname: "section", label: __("Section"), fieldtype: "Select",
			options: ["", "Task", "Equipment", "Manpower", "Material"],
		},
		{ fieldname: "show_days", label: __("Show Days"), fieldtype: "Check", default: 1 },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;
		if (data.bold) value = `<b>${value}</b>`;
		if (column.fieldname === "pct" && data.planned) {
			const color = data.pct >= 100 ? "green" : data.pct >= 80 ? "orange" : "red";
			value = `<span style="color:${color};font-weight:600">${value}</span>`;
		}
		if (column.fieldname && column.fieldname.startsWith("a_") && data.unit !== undefined) {
			const p = data[`p_${column.fieldname.slice(2)}`];
			const a = data[column.fieldname];
			if (p && a !== undefined && a !== null) {
				value = `<span style="color:${a >= p ? "green" : "orange"}">${value}</span>`;
			}
		}
		return value;
	},
};
