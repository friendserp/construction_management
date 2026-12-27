# Copyright (c) 2026, Friends ERP and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, cint, date_diff, flt, getdate

from construction_management.construction_management.doctype.master_plan.master_plan import (
	_collect_holiday_dates,
	_non_working_date_set,
	_resolve_country,
	_weekly_off_date_set,
	recompute_working_days,
)
from construction_management.construction_management.doctype.monthly_plan.monthly_plan import (
	spread_over_days,
)

# Daily Task Workload / Cashflow / Machinery Workload only have day_1..day_7.
MAX_DAYS = 7


def resolve_holiday_list(holiday_list=None, project=None):
	"""The plan's Holiday List, else the project's, else the company's default."""
	if holiday_list:
		return holiday_list
	if project:
		meta = frappe.get_meta("Project")
		fields = [f for f in ("holiday_list", "company") if meta.has_field(f)]
		values = frappe.db.get_value("Project", project, fields, as_dict=True) if fields else None
		if values and values.get("holiday_list"):
			return values.holiday_list
		company = values.get("company") if values else None
		if company and frappe.get_meta("Company").has_field("default_holiday_list"):
			return frappe.get_cached_value("Company", company, "default_holiday_list")
	return None


@frappe.whitelist()
def get_holiday_rows(start_date, end_date, holiday_list=None, project=None):
	"""Holidays (from the ERPNext Holiday List, else the country's public holidays) and weekly
	offs (Sundays) of the window as Holidayss rows. With these rows loaded the calendar counts
	only the table, so removing a row (a Sunday too) makes that day a working day."""
	if not start_date or not end_date:
		return []
	start_date, end_date = getdate(start_date), getdate(end_date)
	holiday_list = resolve_holiday_list(holiday_list, project)
	country = _resolve_country(holiday_list)
	_holidays, weekly_off_dates, rows, _offs = _collect_holiday_dates(country, start_date, end_date, holiday_list)
	out = [
		{"day_type": "Sunday", "holiday_name": _(d.strftime("%A")), "from_date": d, "to_date": d}
		for d in weekly_off_dates
		if start_date <= d <= end_date
	]
	out += [
		{"day_type": "Holiday", "holiday_name": r.get("description") or _("Holiday"), "from_date": r["holiday_date"], "to_date": r["holiday_date"]}
		for r in rows
		if start_date <= getdate(r["holiday_date"]) <= end_date and getdate(r["holiday_date"]) not in weekly_off_dates
	]
	out.sort(key=lambda r: r["from_date"])
	for row in out:
		row.update({"total": 1, "month": getdate(row["from_date"]).month, "from_date": str(row["from_date"]), "to_date": str(row["to_date"])})
	return out


def non_working_days(holiday_rows, start_date, end_date, from_table=False, weekly_off=None):
	"""Days off of a window: the holiday rows, plus the weekly offs (Sunday) unless the table was
	loaded from the Holiday List (``from_table``), in which case the rows alone decide."""
	holidays = [
		{
			"day_type": h.get("day_type") or "Holiday",
			"from_date": str(h.get("from_date")),
			"to_date": str(h.get("to_date") or h.get("from_date")),
		}
		for h in holiday_rows or []
		if h.get("from_date")
	]
	off = _non_working_date_set(holidays)
	if not cint(from_table):
		offs = {w.strip() for w in (weekly_off or "Sunday").split(",") if w.strip()} or {"Sunday"}
		off |= _weekly_off_date_set(offs, start_date, end_date)
	return off


def _validate_window(start_date, end_date):
	"""WP-1: a Weekly Plan covers at most MAX_DAYS calendar days."""
	if not start_date or not end_date:
		return
	start_date, end_date = getdate(start_date), getdate(end_date)
	if start_date > end_date:
		frappe.throw(_("Start Date cannot be after End Date."))
	days = date_diff(end_date, start_date) + 1
	if days > MAX_DAYS:
		frappe.throw(
			_("A Weekly Plan can cover at most {0} days, but {1} to {2} is {3} days. Set the End Date to {4} or earlier.").format(
				MAX_DAYS, start_date, end_date, days, add_days(start_date, MAX_DAYS - 1)
			)
		)


DEFAULT_HOURS_PER_DAY = 8.0

# Resource tables whose task_id must be one of the week's tasks (WPR-5).
RESOURCE_TABLES = (
	"daily_task_machinery_scheduling",
	"daily_task_manpower_scheduling",
	"daily_task_material_scheduling",
	"daily_task_workload",
	"daily_task_cashflow",
	"daily_machinery_workload",
	"daily_manpower_workload",
	"daily_manpower_cashflow",
	"daily_material_workload",
	"daily_material_cashflow",
)


def _hours_per_day(value):
	return flt(value) or DEFAULT_HOURS_PER_DAY


def calc_manpower_row(row, planned_qty):
	"""WPR-2: manpower cost for one task's week, same logic as equipment (mirrored in JS).

	hours      = task qty ÷ standard (out/hr)   (kept as entered if there is no standard)
	hourly cost = workers × UF × hourly rate
	man-hours  = workers × UF × hours            (UF blank or 0 is treated as 1)
	total cost = hourly cost × hours             (= task qty × CBD manpower unit cost)
	"""
	row.qty_task = flt(planned_qty)
	output = flt(row.get("hourly_output"))
	if output > 0:
		row.task_duration_in_hour = flt(flt(planned_qty) / output, 4)
	hours = flt(row.get("task_duration_in_hour"))
	workers = flt(row.get("qty")) * (flt(row.get("uf")) or 1)  # UF 0/blank means full use
	row.total_hourly_cost = flt(workers * flt(row.get("rental_rate")), 4)
	row.working_hour = flt(workers * hours, 4)
	row.total_cost = flt(flt(row.total_hourly_cost) * hours, 2)
	return row


def calc_material_row(row, planned_qty):
	"""WPR-2/3: material need = planned task qty × consumption per unit (mirrored in JS)."""
	row.qty_task = flt(planned_qty)
	if row.get("consumption_per_unit") not in (None, ""):
		row.qty = flt(flt(planned_qty) * flt(row.get("consumption_per_unit")), 4)
	row.total_cost = flt(flt(row.get("qty")) * flt(row.get("unit_rate")), 2)
	return row


def _planned_by_task(detail):
	planned = {}
	for row in detail or []:
		if row.get("activity"):
			planned[row.get("activity")] = flt(planned.get(row.get("activity"))) + flt(row.get("planned"))
	return planned


class WeeklyPlan(Document):
	def validate(self):
		_validate_window(self.start_date, self.end_date)
		self._set_client()
		self._load_holidays()
		self._validate_tasks()
		planned = _planned_by_task(self.weekly_plan_detail)
		for row in self.daily_task_manpower_scheduling or []:
			calc_manpower_row(row, planned.get(row.task_id))
		for row in self.daily_task_material_scheduling or []:
			calc_material_row(row, planned.get(row.task_id))
		self._rebuild_resource_distribution(planned)

	def _set_client(self):
		"""Client and consultant come from the project (Client, else the ERPNext Customer)."""
		if not self.project:
			return
		project = frappe.get_cached_doc("Project", self.project)
		client = project.get("custom_client") or project.get("customer")
		if client and self.meta.has_field("client"):
			self.client = client
		if project.get("custom_consultant") and self.meta.has_field("consultant") and not self.consultant:
			self.consultant = project.custom_consultant

	def _load_holidays(self):
		"""A new plan with an empty holiday table gets the Holiday List's holidays and Sundays."""
		if not self.is_new() or self.get("holiday") or not self.start_date or not self.end_date:
			return
		if not self.meta.has_field("holidays_from_table"):
			return
		for row in get_holiday_rows(self.start_date, self.end_date, self.get("holiday_list"), self.project):
			self.append("holiday", row)
		self.holidays_from_table = 1

	def _rebuild_resource_distribution(self, planned):
		"""Rebuild every derived day table (task workload/cashflow, equipment hours, manpower and
		material) on save, so a saved plan is complete and the form never has to rewrite its tables
		after saving (that marked the form "Not Saved" again and raced the save on big plans)."""
		if not self.start_date or not self.end_date:
			return

		def rows(fieldname):
			return [r.as_dict(convert_dates_to_str=True) for r in self.get(fieldname) or []]

		out = get_weekly_plan_data(
			start_date=self.start_date,
			end_date=self.end_date,
			detail=rows("weekly_plan_detail"),
			holidays=rows("holiday"),
			machinery=rows("daily_task_machinery_scheduling"),
			manpower=rows("daily_task_manpower_scheduling"),
			material=rows("daily_task_material_scheduling"),
			working_hour_per_day=self.working_hour_per_day,
			day_tables={t[0]: rows(t[0]) for t in EDITABLE_DAY_TABLES},
			holidays_from_table=self.get("holidays_from_table"),
		)
		for fieldname, key in (
			("daily_task_workload", "workload"),
			("daily_task_cashflow", "cashflow"),
			("daily_machinery_workload", "machinery_workload"),
			("daily_manpower_workload", "manpower_workload"),
			("daily_manpower_cashflow", "manpower_cashflow"),
			("daily_material_workload", "material_workload"),
			("daily_material_cashflow", "material_cashflow"),
		):
			self.set(fieldname, [])
			for values in out.get(key) or []:
				self.append(fieldname, values)
		problems = _over_planned({t[0]: [r.as_dict() for r in self.get(t[0]) or []] for t in EDITABLE_DAY_TABLES}, self.meta)
		if problems:
			frappe.throw("<br>".join(problems), title=_("Daily distribution exceeds the plan"))
		for h in self.holiday or []:
			if not h.from_date:
				h.total = 0
				continue
			fd = getdate(h.from_date)
			td = getdate(h.to_date or h.from_date)
			if td < fd:
				td = fd
			h.total = date_diff(td, fd) + 1
			h.month = fd.month

	def _validate_tasks(self):
		"""WPR-5: tasks belong to the project, and resource rows only use the week's tasks."""
		week_tasks = {row.activity for row in self.weekly_plan_detail or [] if row.activity}
		if self.project and week_tasks:
			other = frappe.get_all(
				"Task",
				filters={"name": ["in", list(week_tasks)], "project": ["!=", self.project]},
				pluck="name",
			)
			if other:
				frappe.throw(
					_("These tasks are not in project {0}: {1}").format(self.project, ", ".join(sorted(other)))
				)
		problems = []
		for fieldname in RESOURCE_TABLES:
			label = _(self.meta.get_label(fieldname))
			for row in self.get(fieldname) or []:
				if row.get("task_id") and row.task_id not in week_tasks:
					problems.append(_("{0} row {1}: task {2} is not in the Tasks tab.").format(label, row.idx, row.task_id))
		if problems:
			frappe.throw("<br>".join(problems), title=_("Task not planned this week"))


def _resolve_link(doctype, value):
	"""Return ``value`` if it names an existing ``doctype`` record (masters are named by title)."""
	if value and frappe.db.exists(doctype, value):
		return value
	return None


@frappe.whitelist()
def get_task_picker(project, start_date=None):
	"""Pay items (BOQ leaf tasks) of ``project`` for the "Add Tasks" dialog, in BOQ order.

	Each row carries its bill (top-level group), unit, contract qty and rate, the qty executed in
	submitted Daily Monitoring reports before ``start_date`` and what remains of the contract qty.
	"""
	if not project:
		return {"tasks": [], "bills": []}
	frappe.has_permission("Task", "read", throw=True)
	tasks = frappe.get_all(
		"Task",
		filters={"project": project, "is_group": 0, "status": ("!=", "Cancelled")},
		fields=["name", "subject", "custom_pay_item_no", "custom_unit", "custom_contract_qty",
			"custom_unit_rate", "cost_break_down", "lft", "rgt"],
		order_by="lft asc",
	)
	bills = frappe.get_all(
		"Task",
		filters={"project": project, "is_group": 1, "parent_task": ("in", ("", None))},
		fields=["name", "subject", "lft", "rgt"],
		order_by="lft asc",
	)
	conditions, values = "", {"project": project}
	if start_date:
		conditions = "and d.report_date < %(start_date)s"
		values["start_date"] = getdate(start_date)
	executed = dict(
		frappe.db.sql(
			f"""select p.task, sum(p.executed_qty) from `tabDaily Monitoring Progress` p
			join `tabDaily Monitoring` d on d.name = p.parent
			where d.project = %(project)s and d.docstatus = 1 {conditions} group by p.task""",
			values,
		)
	)
	with_operations = set(
		frappe.get_all("Work Operation", filters={"task": ("in", [t.name for t in tasks] or [""])}, pluck="task")
	)
	rows = []
	for t in tasks:
		bill = next((b for b in bills if b.lft < t.lft and t.rgt < b.rgt), None)
		done = flt(executed.get(t.name))
		rows.append({
			"task": t.name,
			"pay_item_no": t.custom_pay_item_no or "",
			"subject": t.subject or "",
			"unit": t.custom_unit or "",
			"contract_qty": flt(t.custom_contract_qty),
			"rate": flt(t.custom_unit_rate),
			"executed": done,
			"remaining": max(flt(t.custom_contract_qty) - done, 0),
			"bill": bill.name if bill else "",
			"has_cbd": 1 if t.cost_break_down else 0,
			"has_operations": 1 if t.name in with_operations else 0,
		})
	return {"tasks": rows, "bills": [{"name": b.name, "label": b.subject} for b in bills]}


@frappe.whitelist()
def get_weekly_resources(detail=None, working_hour_per_day=None):
	"""WPR-1: build manpower and material scheduling rows for the week's tasks.

	Source per task: the Task's own resource tables (``manpower`` / ``material``), else the
	task's Cost Break Down. Quantities are scaled to the week's planned qty.
	"""
	detail = _rows_arg(detail) or []
	planned = _planned_by_task(detail)
	hours_per_day = _hours_per_day(working_hour_per_day)
	manpower, material, missing = [], [], []

	for task_id, planned_qty in planned.items():
		if not frappe.db.exists("Task", task_id):
			continue
		frappe.has_permission("Task", "read", doc=task_id, throw=True)
		task = frappe.get_doc("Task", task_id)
		cbd = None
		if task.get("cost_break_down") and frappe.db.exists("Cost Break Down", task.cost_break_down):
			cbd = frappe.get_doc("Cost Break Down", task.cost_break_down)

		output = flt(task.get("hourly_output")) or flt(cbd.hourly_output_mp if cbd else 0)
		if not output and flt(task.get("custom_task_duration_in_hour")) and flt(task.get("custom_contract_qty")):
			# Task duration hours = contract ÷ (standard × no. of crews), so
			# standard = contract ÷ (duration hours × no. of crews).
			crews = flt(task.get("no_of_crew")) or 1
			output = flt(task.custom_contract_qty) / (flt(task.custom_task_duration_in_hour) * crews)

		base = {"task_id": task_id, "task_name": task.subject}

		mp_rows = [
			{"id_map": r.get("id_map") or _resolve_link("Manpower", r.get("job_title")),
			 "job_title": r.get("job_title") or r.get("id_map"),
			 "qty": r.get("qty"), "uf": r.get("uf"), "rental_rate": r.get("rental_rate")}
			for r in task.get("manpower") or []
		] or [
			{"id_map": _resolve_link("Manpower", r.labour), "job_title": r.labour,
			 "qty": r.no, "uf": r.uf, "rental_rate": r.indexed_hourly_cost}
			for r in (cbd.manpowers if cbd else [])
		]
		for r in mp_rows:
			row = frappe._dict(base, **r, hourly_output=flt(output, 6), working_hour_per_day=hours_per_day)
			manpower.append(calc_manpower_row(row, planned_qty))

		mat_rows = [
			{"id_mat": r.get("id_mat") or _resolve_link("Material", r.get("item1")),
			 "item1": r.get("item1") or r.get("id_mat"), "uom": r.get("uom"),
			 "consumption_per_unit": r.get("qty"), "unit_rate": r.get("unit_price")}
			for r in task.get("material") or []
		] or [
			{"id_mat": _resolve_link("Material", r.item), "item1": r.item, "uom": r.unit,
			 "consumption_per_unit": r.qty, "unit_rate": r.rate}
			for r in (cbd.materials if cbd else [])
		]
		for r in mat_rows:
			material.append(calc_material_row(frappe._dict(base, **r), planned_qty))

		if not mp_rows and not mat_rows:
			missing.append(task.subject or task_id)
		elif mp_rows and not output:
			missing.append(_("{0} (no Standard: enter Hours by hand)").format(task.subject or task_id))

	return {"manpower": manpower, "material": material, "missing": missing}


def _distribute_resources(manpower, material, planned, days, day_index, working, hours_per_day):
	"""WPR-6: spread manpower and material over the week's working days."""
	def day_cells(total):
		cells = spread_over_days(total, working)
		return {f"day_{day_index[d]}": cells.get(d, 0) for d in days}

	out = {"manpower_workload": [], "manpower_cashflow": [], "material_workload": [], "material_cashflow": []}
	for row in manpower:
		if not row.get("task_id"):
			continue
		calc_manpower_row(row, planned.get(row.task_id))
		workers = flt(row.qty)
		out["manpower_workload"].append({
			"task_id": row.task_id, "task_name": row.task_name, "id_map": row.id_map,
			"job_title": row.job_title, "qty": workers,
			"rate": flt(flt(row.rental_rate) * hours_per_day, 2),
			"total_cost": flt(row.total_cost),
			# like material and equipment: the planned qty is split over the working days,
			# so the days always add up to the planned No. of Workers
			**day_cells(workers),
		})
		# No manpower cashflow table: the form shows cost per day as HTML.
	for row in material:
		if not row.get("task_id"):
			continue
		calc_material_row(row, planned.get(row.task_id))
		base = {
			"task_id": row.task_id, "task_name": row.task_name, "id_mat": row.id_mat,
			"item1": row.item1, "uom": row.uom,
		}
		out["material_workload"].append(dict(base, qty=flt(row.qty), total_cost=flt(row.total_cost), **day_cells(flt(row.qty))))
		out["material_cashflow"].append(dict(base, total_cost=flt(row.total_cost), **day_cells(flt(row.total_cost))))
	return out


DAY_FIELDS = [f"day_{i}" for i in range(1, 8)]

# Day tables the planner may edit by hand: (table, key fields, total field, linked cashflow, its total).
# A typed split is kept while the row's total is unchanged; the days may not add up to more.
EDITABLE_DAY_TABLES = (
	("daily_task_workload", "workload", ("task_id",), "planned", ("daily_task_cashflow", "cashflow", "planned_amount")),
	("daily_machinery_workload", "machinery_workload", ("task_id", "id_mac", "plate_no"), "qty", None),
	("daily_manpower_workload", "manpower_workload", ("task_id", "id_map", "job_title"), "qty", None),
	("daily_material_workload", "material_workload", ("task_id", "id_mat", "item1"), "qty",
		("daily_material_cashflow", "material_cashflow", "total_cost")),
)


def _day_key(row, keys):
	return tuple((row.get(k) or "") for k in keys)


def _day_sum(row):
	return sum(flt(row.get(f)) for f in DAY_FIELDS)


def _keep_manual_days(out, day_tables):
	"""Carry the planner's day split over to freshly computed rows whose total is unchanged.

	``day_tables`` maps a table fieldname to its current rows. The matching cashflow row is
	re-split in the same proportions, so money follows the quantities."""
	if not day_tables:
		return
	for table, key, keys, total_field, cashflow in EDITABLE_DAY_TABLES:
		old = {}
		for r in day_tables.get(table) or []:
			old.setdefault(_day_key(r, keys), r)
		cf_rows = {}
		if cashflow:
			for r in out.get(cashflow[1]) or []:
				cf_rows.setdefault(_day_key(r, keys), r)
		for row in out.get(key) or []:
			prev = old.get(_day_key(row, keys))
			total = flt(row.get(total_field))
			if not prev or not _day_sum(prev) or abs(flt(prev.get(total_field)) - total) > 1e-6:
				continue
			for f in DAY_FIELDS:
				row[f] = flt(prev.get(f))
			cf = cf_rows.get(_day_key(row, keys)) if cashflow else None
			if cf is not None and total:
				cf_total = flt(cf.get(cashflow[2]))
				for f in DAY_FIELDS:
					cf[f] = flt(cf_total * flt(row[f]) / total, 2)


def _over_planned(rows_by_table, meta=None):
	"""Messages for rows whose days add up to more than their planned total."""
	problems = []
	for table, key, keys, total_field, _cashflow in EDITABLE_DAY_TABLES:
		for i, row in enumerate(rows_by_table.get(table) or [], 1):
			total, days = flt(row.get(total_field)), _day_sum(row)
			if days > total + max(0.001, abs(total) * 1e-6):
				label = _(meta.get_label(table)) if meta else table
				name = row.get("task_name") or row.get("task_id") or ""
				problems.append(
					_("{0} row {1} ({2}): the days add up to {3}, more than the planned {4}.").format(
						label, row.get("idx") or i, name, flt(days, 3), flt(total, 3)
					)
				)
	return problems


def _rows_arg(value):
	"""Parse a JSON list sent by the form into frappe._dict rows (None if not sent)."""
	if value is None or value == "":
		return None
	rows = frappe.parse_json(value) if isinstance(value, str) else value
	return [frappe._dict(r) for r in (rows or [])]


@frappe.whitelist()
def get_weekly_plan_data(
	monthly_plan=None, start_date=None, end_date=None, weekly_plan=None,
	detail=None, holidays=None, machinery=None, manpower=None, material=None,
	working_hour_per_day=None, day_tables=None, holidays_from_table=None,
):
	"""Distribute Weekly Plan tasks (weekly_plan_detail) across the selected date window.

	WP-2: the form sends its current ``detail`` / ``holidays`` / ``machinery`` rows so
	unsaved edits are used. When a list is not sent, the saved Weekly Plan is read.
	"""
	if not start_date or not end_date:
		frappe.throw(_("Please set the Start Date and End Date first."))
	detail = _rows_arg(detail)
	holiday_rows_in = _rows_arg(holidays)
	machinery = _rows_arg(machinery)
	manpower = _rows_arg(manpower)
	material = _rows_arg(material)
	if not weekly_plan and (detail is None or holiday_rows_in is None or machinery is None):
		frappe.throw(_("Please save the Weekly Plan first."))

	_validate_window(start_date, end_date)
	start_date = getdate(start_date)
	end_date = getdate(end_date)

	days = [add_days(start_date, i) for i in range(date_diff(end_date, start_date) + 1)]
	day_index = {d: i + 1 for i, d in enumerate(days)}

	wp = frappe.get_doc("Weekly Plan", weekly_plan) if weekly_plan else frappe._dict()
	if weekly_plan:
		wp.check_permission("read")
	if detail is None:
		detail = wp.weekly_plan_detail or []
	if holiday_rows_in is None:
		holiday_rows_in = wp.holiday or []
	if machinery is None:
		machinery = wp.daily_task_machinery_scheduling or []
	if manpower is None:
		manpower = [frappe._dict(r.as_dict()) for r in (wp.daily_task_manpower_scheduling or [])]
	if material is None:
		material = [frappe._dict(r.as_dict()) for r in (wp.daily_task_material_scheduling or [])]
	hours_per_day = _hours_per_day(working_hour_per_day if working_hour_per_day else wp.get("working_hour_per_day"))
	holidays = [
		{
			"day_type": h.day_type or "Holiday",
			"from_date": str(h.from_date),
			"to_date": str(h.to_date or h.from_date),
		}
		for h in holiday_rows_in
		if h.from_date
	]
	# weekly offs (Sundays) count unless the holiday table was loaded from the Holiday List
	if holidays_from_table is None:
		holidays_from_table = wp.get("holidays_from_table")
	non_working = non_working_days(
		holidays, start_date, end_date, holidays_from_table, getattr(wp, "weekly_off", None)
	)
	workload = []
	cashflow = []
	for row in detail:
		task_id = row.activity
		if not task_id:
			continue
		planned_qty = flt(row.planned)
		rate = flt(row.rate)
		win_start = getdate(start_date)
		win_end = getdate(end_date)
		working = [d for d in days if d not in non_working]
		cells = spread_over_days(planned_qty, working)
		wl = {
			"task_id": task_id,
			"task_name": row.activity_name,
			"uom": row.uom,
			"planned": planned_qty,
			"start_date": str(win_start),
			"end_date": str(win_end),
			"rate": rate,
		}
		for d in days:
			wl[f"day_{day_index[d]}"] = cells.get(d, 0)
		workload.append(wl)
		planned_amt = flt(row.planned_amount) if flt(row.planned_amount) else round(planned_qty * rate, 2)
		amount_cells = spread_over_days(planned_amt, working)
		cf = {
			"task_id": task_id,
			"task_name": row.activity_name,
			"uom": row.uom,
			"planned_amount": planned_amt,
			"start_date": str(win_start),
			"end_date": str(win_end),
		}
		for d in days:
			cf[f"day_{day_index[d]}"] = amount_cells.get(d, 0)
		cashflow.append(cf)
	calendar = recompute_working_days(
		holidays=holidays,
		country="ET",
		weekly_off=getattr(wp, "weekly_off", None) or "Sunday",
		start_date=start_date,
		end_date=end_date,
		season_length_months=4,
	)
	rows = []
	for h in holiday_rows_in:
		if h.from_date and start_date <= getdate(h.from_date) <= end_date:
			tot = flt(h.total)
			if not tot:
				fd = getdate(h.from_date)
				td = getdate(h.to_date or h.from_date)
				if td < fd:
					fd, td = td, fd
				tot = date_diff(td, fd) + 1
			rows.append({
				"day_type": h.day_type or "Holiday",
				"holiday_name": h.holiday_name,
				"from_date": str(h.from_date),
				"to_date": str(h.to_date or h.from_date),
				"total": tot,
				"month": h.month or getdate(h.from_date).month,
			})
	calendar["holiday_rows"] = rows
	# Equipment distribution from daily_task_machinery_scheduling (equipment_hour planned)
	mw_rows = []
	task_planned = {row.activity: flt(row.planned) for row in detail}
	for er in machinery:
		if not er.task_id or er.task_id not in task_planned:
			continue
		std = flt(getattr(er, 'standard', 0))
		util = flt(getattr(er, 'utilization', 1) or 1)
		tq = flt(getattr(er, 'qty_task', None)) or flt(task_planned.get(er.task_id, 0))
		eq_hours = flt(getattr(er, 'equipment_hour', None))
		if not eq_hours and std > 0:
			eq_hours = (tq / std) * util
		rate = flt(er.rental_rate)
		working = [d for d in days if d not in non_working]
		total_cost = round(eq_hours * rate, 2)
		# The day cells are planned equipment hours (they add up to equipment_hour);
		# cost = hours × rental rate is shown per day in the form's HTML summary.
		cells = spread_over_days(eq_hours, working)
		mw = {
			"task_id": er.task_id,
			"task_name": er.task_name,
			"id_mac": er.id_mac,
			"plate_no": getattr(er, "plate_no", None),
			"qty": flt(eq_hours, 4),
			"total_cost": total_cost,
			"start_date": str(start_date),
			"end_date": str(end_date),
			"rental_rate": rate,
			"standard": std,
			"utilization": util,
			"equipment_hour": eq_hours,
		}
		for d in days:
			mw[f"day_{day_index[d]}"] = cells.get(d, 0)
		mw_rows.append(mw)
	working_days = [d for d in days if d not in non_working]
	resources = _distribute_resources(
		manpower, material, _planned_by_task(detail), days, day_index, working_days, hours_per_day
	)
	out = {
		"detail": [],
		"workload": workload,
		"cashflow": cashflow,
		"machinery_workload": mw_rows,
		**resources,
		"calendar": calendar,
		"week_no": 1,
		"keep_existing_detail": True,
	}
	if day_tables:
		day_tables = frappe.parse_json(day_tables) if isinstance(day_tables, str) else day_tables
		_keep_manual_days(out, {t: _rows_arg(rows) or [] for t, rows in day_tables.items()})
	return out
