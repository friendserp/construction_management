# Copyright (c) 2026, Friends ERP and contributors
# For license information, please see license.txt
"""Weekly Plan vs Actual: plan from the Weekly Plan, actual from its Daily Monitoring reports."""

import frappe
from frappe import _
from frappe.utils import flt

from construction_management.construction_management.weekly_progress import (
	SECTION_LABELS,
	SECTIONS,
	build_progress,
)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.weekly_plan:
		return [], [], _("Select a Weekly Plan.")
	wp = frappe.get_doc("Weekly Plan", filters.weekly_plan)
	wp.check_permission("read")
	data = build_progress(wp)
	show_days = filters.get("show_days", 1)
	wanted = [s for s in SECTIONS if not filters.section or SECTION_LABELS[s] == filters.section]

	columns = [
		{"fieldname": "section", "label": _("Section"), "fieldtype": "Data", "width": 100},
		{"fieldname": "item", "label": _("Item"), "fieldtype": "Data", "width": 220},
		{"fieldname": "unit", "label": _("Unit"), "fieldtype": "Data", "width": 70},
	]
	if show_days:
		for d in data["days"]:
			suffix = "" if d["working"] else " ✕"
			columns.append({"fieldname": f"p_{d['day_no']}", "label": _("D{0} Plan{1}").format(d["day_no"], suffix),
				"fieldtype": "Float", "width": 85, "precision": 2})
			columns.append({"fieldname": f"a_{d['day_no']}", "label": _("D{0} Actual").format(d["day_no"]),
				"fieldtype": "Float", "width": 85, "precision": 2})
	columns += [
		{"fieldname": "planned", "label": _("Planned Qty"), "fieldtype": "Float", "width": 100, "precision": 2},
		{"fieldname": "actual", "label": _("Actual Qty"), "fieldtype": "Float", "width": 100, "precision": 2},
		{"fieldname": "variance", "label": _("Qty Variance"), "fieldtype": "Float", "width": 100, "precision": 2},
		{"fieldname": "pct", "label": _("% Done"), "fieldtype": "Percent", "width": 90},
		{"fieldname": "planned_cost", "label": _("Planned Amount / Cost"), "fieldtype": "Currency", "width": 140},
		{"fieldname": "actual_cost", "label": _("Actual Amount / Cost"), "fieldtype": "Currency", "width": 140},
		{"fieldname": "cost_variance", "label": _("Amount / Cost Variance"), "fieldtype": "Currency", "width": 140},
	]

	rows = []
	for section in wanted:
		lines = data["sections"][section]
		if not lines:
			continue
		label = _(SECTION_LABELS[section])
		rows.append({"section": label, "item": _("{0} lines").format(label), "indent": 0, "bold": 1})
		for line in lines:
			row = {
				"section": label,
				"item": line["label"] + (_(" (not planned)") if line["unplanned"] else ""),
				"unit": line["unit"],
				"planned": line["planned_total"],
				"actual": line["actual_total"],
				"variance": line["variance"],
				"pct": line["pct"],
				"planned_cost": line["planned_cost"],
				"actual_cost": line["actual_cost"],
				"cost_variance": line["cost_variance"],
				"indent": 1,
			}
			if show_days:
				for d in data["days"]:
					row[f"p_{d['day_no']}"] = line["planned"].get(d["date"])
					row[f"a_{d['day_no']}"] = line["actual"].get(d["date"])
			rows.append(row)
		t = data["totals"][section]
		rows.append({
			"section": label, "item": _("Total {0}").format(label), "indent": 1, "bold": 1,
			"planned_cost": t["planned_cost"], "actual_cost": t["actual_cost"],
			"cost_variance": flt(t["actual_cost"] - t["planned_cost"], 2),
		})

	s = data["summary"]
	message = _(
		"Week {0} to {1}: physical progress {2}% of the week plan ({3}% against plan to {4}); "
		"{5} of {6} working days reported; resource cost {7}% of plan."
	).format(
		data["start_date"], data["end_date"], s["physical_pct"], s["schedule_pct"],
		s["last_report_date"] or "-", s["reported_days"], s["working_days"], s["resource_cost_pct"],
	)
	chart = None
	task_lines = data["sections"]["tasks"]
	if task_lines:
		chart = {
			"data": {
				"labels": [(l["label"] or "")[:25] for l in task_lines],
				"datasets": [
					{"name": _("Planned"), "values": [l["planned_total"] for l in task_lines]},
					{"name": _("Actual"), "values": [l["actual_total"] for l in task_lines]},
				],
			},
			"type": "bar",
			"title": _("Task quantity: planned vs actual"),
		}
	summary = [
		{"label": _("Physical progress"), "value": f"{s['physical_pct']}%", "indicator": "Green" if s["physical_pct"] >= 100 else "Orange"},
		{"label": _("Against plan to date"), "value": f"{s['schedule_pct']}%", "indicator": "Green" if s["schedule_pct"] >= 100 else "Red"},
		{"label": _("Earned amount"), "value": s["earned_amount"], "datatype": "Currency"},
		{"label": _("Resource cost"), "value": s["resource_actual_cost"], "datatype": "Currency"},
		{"label": _("Days reported"), "value": f"{s['reported_days']} / {s['working_days']}"},
	]
	return columns, rows, message, chart, summary
