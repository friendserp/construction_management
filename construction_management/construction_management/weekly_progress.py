# Copyright (c) 2026, Friends ERP and contributors
# For license information, please see license.txt
"""Weekly Plan ↔ Daily Monitoring link.

``weekly_targets`` turns a Weekly Plan into planned values per working day for every
task, equipment, manpower and material line. It is the single source of truth for
both Daily Monitoring ("Load Planned Day") and the Weekly Plan Progress tab / report.

The spreads follow the Weekly Plan distribution tables: each line's weekly quantity is
split over the window's working days with ``spread_over_days`` (rounding drift on the
last working day), so the days always add up to the planned quantity.
"""

import frappe
from frappe import _
from frappe.utils import add_days, date_diff, flt, getdate

from construction_management.construction_management.doctype.master_plan.master_plan import (
	_non_working_date_set,
	_weekly_off_date_set,
)
from construction_management.construction_management.doctype.monthly_plan.monthly_plan import (
	spread_over_days,
)
from construction_management.construction_management.doctype.work_operation.work_operation import (
	resolve_operation,
	task_operations,
)

SECTIONS = ("tasks", "equipment", "manpower", "material")
SECTION_LABELS = {
	"tasks": "Task",
	"equipment": "Equipment",
	"manpower": "Manpower",
	"material": "Material",
}
DEFAULT_HOURS_PER_DAY = 8.0


def week_days(wp):
	"""All days of the window and the working ones (typed holidays and Sundays excluded)."""
	if not wp.get("start_date") or not wp.get("end_date"):
		frappe.throw(_("The Weekly Plan has no Start Date or End Date."))
	start, end = getdate(wp.start_date), getdate(wp.end_date)
	days = [add_days(start, i) for i in range(date_diff(end, start) + 1)]
	holidays = [
		{
			"day_type": h.get("day_type") or "Holiday",
			"from_date": str(h.get("from_date")),
			"to_date": str(h.get("to_date") or h.get("from_date")),
		}
		for h in wp.get("holiday") or []
		if h.get("from_date")
	]
	weekly_off = {w.strip() for w in (wp.get("weekly_off") or "Sunday").split(",") if w.strip()}
	non_working = _non_working_date_set(holidays) | _weekly_off_date_set(weekly_off or {"Sunday"}, start, end)
	return days, [d for d in days if d not in non_working]


def plate_numbers(names):
	"""Equipment Master record → plate number (its title field); the record name if no plate."""
	names = {n for n in names if n}
	if not names or not frappe.db.exists("DocType", "Equipment Master"):
		return {}
	rows = frappe.get_all(
		"Equipment Master", filters={"name": ["in", list(names)]}, fields=["name", "plate_number"]
	)
	return {row.name: row.plate_number or row.name for row in rows}


def equipment_key(plate_no=None, machinery=None):
	"""Equipment lines are matched on plate no. (Equipment Master), else on Machinery type."""
	return plate_no or machinery or ""


def _line(section, key, label, unit=""):
	return {
		"section": section,
		"key": key,
		"label": label or key,
		"unit": unit or "",
		"planned": {},
		"planned_cost": {},
		"actual": {},
		"actual_cost": {},
		"extra": {},
	}


def _typed_days(wp, table, match, total_field, total, days):
	"""The planner's day split for one row of a Weekly Plan day table, as {date: value}.

	Used only when that row still belongs to the current total (else the even split applies)."""
	for row in wp.get(table) or []:
		if all((row.get(k) or "") == (v or "") for k, v in match.items()):
			if abs(flt(row.get(total_field)) - flt(total)) > 1e-6:
				return None
			cells = {d: flt(row.get(f"day_{i}")) for i, d in enumerate(days, 1) if i <= 7}
			return cells if any(cells.values()) else None
	return None


def _add_spread(line, total_qty, total_cost, days, working, typed=None):
	if typed:
		qty_cells = typed
		share = flt(total_cost) / flt(total_qty) if flt(total_qty) else 0
		cost_cells = {d: flt(v * share, 2) for d, v in typed.items()}
		last = max((d for d, v in typed.items() if v), default=None)
		if last is not None and abs(sum(typed.values()) - flt(total_qty)) < 1e-6:
			cost_cells[last] = flt(cost_cells[last] + flt(total_cost) - sum(cost_cells.values()), 2)
	else:
		qty_cells = spread_over_days(flt(total_qty), working)
		cost_cells = spread_over_days(flt(total_cost), working)
	for d in days:
		k = str(d)
		line["planned"][k] = flt(flt(line["planned"].get(k)) + flt(qty_cells.get(d)), 4)
		line["planned_cost"][k] = flt(flt(line["planned_cost"].get(k)) + flt(cost_cells.get(d)), 2)


def _set_price_shares(work_items, tasks):
	"""XL-1: each machine works on one operation of its pay item and records only its own
	output, so its price share is the operation's share (Work Operation), picked from the
	Weekly Plan row or by machine type. A pay item without operations keeps its whole unit
	rate on every machine (plain sum of machine qty)."""
	operations = task_operations([item["task"] for item in work_items])
	for item in work_items:
		task = tasks.get(item["task"]) or {}
		rate = flt(task.get("extra", {}).get("rate"))
		operation = resolve_operation(operations, item["task"], item.get("machinery"), item.get("operation"))
		item["unit"] = task.get("unit") or ""
		if operation:
			item["operation"] = operation.name
			item["price_share"] = flt(operation.price_share)
			item["standard"] = flt(item.get("standard")) or flt(operation.standard_output)
		else:
			item["operation"] = None
			item["price_share"] = rate


def weekly_targets(wp):
	"""Planned values per day: {days, working, tasks, equipment, manpower, material}.

	Each section is a dict key → line, where line["planned"][date] is the planned qty
	(task qty / equipment hours / workers / material qty) and line["planned_cost"][date]
	the planned amount or cost of that day.
	"""
	days, working = week_days(wp)
	out = {"days": days, "working": working}
	for section in SECTIONS:
		out[section] = {}

	task_planned = {}
	for row in wp.get("weekly_plan_detail") or []:
		if not row.get("activity"):
			continue
		qty = flt(row.get("planned"))
		rate = flt(row.get("rate"))
		amount = flt(row.get("planned_amount")) or flt(qty * rate, 2)
		task_planned[row.activity] = flt(task_planned.get(row.activity)) + qty
		line = out["tasks"].setdefault(
			row.activity, _line("tasks", row.activity, row.get("activity_name"), row.get("uom"))
		)
		line["extra"]["rate"] = rate
		typed = _typed_days(wp, "daily_task_workload", {"task_id": row.activity}, "planned", qty, days)
		_add_spread(line, qty, amount, days, working, typed)

	# One work item per machine and task: what a Daily Monitoring Work Evaluation row needs.
	work_items = []
	plates = plate_numbers(row.get("plate_no") for row in wp.get("daily_task_machinery_scheduling") or [])
	for row in wp.get("daily_task_machinery_scheduling") or []:
		if not row.get("task_id") or not (row.get("id_mac") or row.get("plate_no")):
			continue
		standard = flt(row.get("standard"))
		utilization = flt(row.get("utilization")) or 1
		task_qty = flt(row.get("qty_task")) or flt(task_planned.get(row.task_id))
		hours = flt(row.get("equipment_hour"))
		if not hours and standard > 0:
			hours = task_qty / standard * utilization
		rate = flt(row.get("rental_rate"))
		key = equipment_key(row.get("plate_no"), row.get("id_mac"))
		plate = plates.get(row.get("plate_no")) or row.get("plate_no")
		label = row.get("id_mac") or plate or key
		if plate and row.get("id_mac"):
			label = f"{row.id_mac} ({plate})"
		line = out["equipment"].setdefault(key, _line("equipment", key, label, "Hr"))
		line["extra"].update({"machinery": row.get("id_mac"), "plate_no": row.get("plate_no"), "rate": rate})
		typed = _typed_days(
			wp, "daily_machinery_workload",
			{"task_id": row.task_id, "id_mac": row.get("id_mac"), "plate_no": row.get("plate_no")},
			"qty", hours, days,
		)
		_add_spread(line, hours, hours * rate, days, working, typed)
		work_items.append(
			{
				"task": row.task_id,
				"operation": row.get("operation"),
				"machinery": row.get("id_mac"),
				"plate_no": row.get("plate_no"),
				"standard": standard,
				"rate": rate,
				"cost": hours * rate,
				"planned": {
					str(d): flt(v, 4) for d, v in (typed or spread_over_days(flt(hours), working)).items()
				},
			}
		)
	_set_price_shares(work_items, out["tasks"])
	out["work_items"] = work_items

	for row in wp.get("daily_task_manpower_scheduling") or []:
		if not row.get("task_id") or not row.get("id_map"):
			continue
		line = out["manpower"].setdefault(
			row.id_map, _line("manpower", row.id_map, row.get("job_title") or row.id_map, "Workers")
		)
		line["extra"]["hourly_rate"] = flt(row.get("rental_rate"))
		typed = _typed_days(
			wp, "daily_manpower_workload",
			{"task_id": row.task_id, "id_map": row.id_map, "job_title": row.get("job_title")},
			"qty", row.get("qty"), days,
		)
		_add_spread(line, flt(row.get("qty")), flt(row.get("total_cost")), days, working, typed)

	for row in wp.get("daily_task_material_scheduling") or []:
		if not row.get("task_id") or not row.get("id_mat"):
			continue
		line = out["material"].setdefault(
			row.id_mat, _line("material", row.id_mat, row.get("item1") or row.id_mat, row.get("uom"))
		)
		line["extra"]["unit_rate"] = flt(row.get("unit_rate"))
		per_unit = flt(row.get("consumption_per_unit"))
		task_qty = flt(task_planned.get(row.task_id))
		if not per_unit and task_qty:
			per_unit = flt(row.get("qty")) / task_qty
		need = line["extra"].setdefault("consumption", [0.0, 0.0])
		need[0] += per_unit * task_qty
		need[1] += task_qty
		typed = _typed_days(
			wp, "daily_material_workload",
			{"task_id": row.task_id, "id_mat": row.id_mat, "item1": row.get("item1")},
			"qty", row.get("qty"), days,
		)
		_add_spread(line, flt(row.get("qty")), flt(row.get("total_cost")), days, working, typed)
	for line in out["material"].values():
		needed, output = line["extra"].pop("consumption", [0.0, 0.0])
		line["extra"]["standard_consumption"] = flt(needed / output, 6) if output else 0
	return out


def daily_monitoring_reports(wp):
	"""Daily Monitoring reports (draft and submitted, not cancelled) linked to the plan."""
	return frappe.get_all(
		"Daily Monitoring",
		filters={
			"weekly_plan": wp.name,
			"docstatus": ["<", 2],
			"report_date": ["between", [str(wp.start_date), str(wp.end_date)]],
		},
		fields=["name", "report_date", "docstatus", "shift"],
		order_by="report_date asc, name asc",
	)


def _add_actual(section_map, section, key, label, unit, date_key, qty, cost):
	line = section_map.setdefault(key, _line(section, key, label, unit))
	line["actual"][date_key] = flt(flt(line["actual"].get(date_key)) + flt(qty), 4)
	line["actual_cost"][date_key] = flt(flt(line["actual_cost"].get(date_key)) + flt(cost), 2)


def collect_actuals(targets, reports):
	"""Add Daily Monitoring actuals into the target lines (unplanned items get their own line)."""
	# Equipment planned by type only (no plate) also takes actuals reported for that type.
	by_type = {
		line["extra"].get("machinery"): key
		for key, line in targets["equipment"].items()
		if not line["extra"].get("plate_no") and line["extra"].get("machinery")
	}
	for report in reports:
		doc = frappe.get_doc("Daily Monitoring", report.name)
		date_key = str(getdate(doc.report_date))
		for row in doc.get("daily_progress") or []:
			if row.task:
				_add_actual(targets["tasks"], "tasks", row.task, row.activity, row.uom,
					date_key, row.executed_qty, row.executed_amount)
		plates = plate_numbers(row.plate_no for row in doc.get("daily_equipment") or [])
		for row in doc.get("daily_equipment") or []:
			key = equipment_key(row.plate_no, row.equipment)
			if key not in targets["equipment"] and row.equipment in by_type:
				key = by_type[row.equipment]
			if key:
				plate = plates.get(row.plate_no) or row.plate_no
				label = f"{row.equipment} ({plate})" if row.equipment and plate else (row.equipment or plate or key)
				_add_actual(targets["equipment"], "equipment", key, label, "Hr",
					date_key, row.actual_oh, row.total_rental_expense)
		for row in doc.get("daily_manpower") or []:
			if row.labor:
				_add_actual(targets["manpower"], "manpower", row.labor, row.description or row.labor,
					"Workers", date_key, row.quantity, row.this_period_expense)
		for row in doc.get("daily_material") or []:
			if row.material:
				_add_actual(targets["material"], "material", row.material, row.description or row.material,
					row.unit, date_key, row.consumed_qty, row.consumption_amount)
	return targets


def _pct(part, whole):
	return flt(flt(part) / flt(whole) * 100, 2) if flt(whole) else 0.0


def build_progress(wp):
	"""Plan vs actual for the whole week, ready for the Progress tab and the report."""
	targets = weekly_targets(wp)
	reports = daily_monitoring_reports(wp)
	collect_actuals(targets, reports)
	days, working = targets["days"], set(targets["working"])
	report_by_day = {}
	for r in reports:
		report_by_day.setdefault(str(getdate(r.report_date)), []).append(
			{"name": r.name, "docstatus": r.docstatus, "shift": r.shift}
		)

	sections = {}
	totals = {}
	for section in SECTIONS:
		lines = []
		for line in targets[section].values():
			planned_total = flt(sum(line["planned"].values()), 4)
			actual_total = flt(sum(line["actual"].values()), 4)
			planned_cost = flt(sum(line["planned_cost"].values()), 2)
			actual_cost = flt(sum(line["actual_cost"].values()), 2)
			lines.append(
				{
					"key": line["key"],
					"label": line["label"],
					"unit": line["unit"],
					"planned": {str(d): flt(line["planned"].get(str(d))) for d in days},
					"actual": {str(d): flt(line["actual"].get(str(d))) for d in days},
					"planned_total": planned_total,
					"actual_total": actual_total,
					"variance": flt(actual_total - planned_total, 4),
					"pct": _pct(actual_total, planned_total),
					"planned_cost": planned_cost,
					"actual_cost": actual_cost,
					"cost_variance": flt(actual_cost - planned_cost, 2),
					"unplanned": not planned_total and bool(actual_total),
				}
			)
		lines.sort(key=lambda r: (r["unplanned"], r["label"] or ""))
		sections[section] = lines
		totals[section] = {
			"planned_cost": flt(sum(r["planned_cost"] for r in lines), 2),
			"actual_cost": flt(sum(r["actual_cost"] for r in lines), 2),
		}

	reported = sorted(report_by_day)
	last = reported[-1] if reported else None
	task_lines = sections["tasks"]
	planned_amount = totals["tasks"]["planned_cost"]
	earned = totals["tasks"]["actual_cost"]
	planned_to_date = flt(
		sum(
			flt(line["planned_cost"].get(k))
			for line in targets["tasks"].values()
			for k in line["planned_cost"]
			if last and k <= last
		),
		2,
	)
	resource_planned = flt(sum(totals[s]["planned_cost"] for s in ("equipment", "manpower", "material")), 2)
	resource_actual = flt(sum(totals[s]["actual_cost"] for s in ("equipment", "manpower", "material")), 2)
	return {
		"weekly_plan": wp.name,
		"project": wp.get("project"),
		"start_date": str(wp.start_date),
		"end_date": str(wp.end_date),
		"days": [
			{
				"date": str(d),
				"day_no": i + 1,
				"weekday": d.strftime("%a"),
				"working": d in working,
				"reports": report_by_day.get(str(d), []),
			}
			for i, d in enumerate(days)
		],
		"sections": sections,
		"totals": totals,
		"summary": {
			"reports": len(reports),
			"working_days": len(working),
			"reported_days": len(reported),
			"last_report_date": last,
			"planned_amount": planned_amount,
			"earned_amount": earned,
			"physical_pct": _pct(earned, planned_amount),
			"planned_to_date_amount": planned_to_date,
			"schedule_pct": _pct(earned, planned_to_date),
			"tasks_done": sum(1 for r in task_lines if r["planned_total"] and r["pct"] >= 100),
			"tasks": sum(1 for r in task_lines if r["planned_total"]),
			"resource_planned_cost": resource_planned,
			"resource_actual_cost": resource_actual,
			"resource_cost_pct": _pct(resource_actual, resource_planned),
		},
	}


@frappe.whitelist()
def get_weekly_progress(weekly_plan):
	wp = frappe.get_doc("Weekly Plan", weekly_plan)
	wp.check_permission("read")
	return build_progress(wp)
