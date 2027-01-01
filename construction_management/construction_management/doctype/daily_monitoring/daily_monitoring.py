# Copyright (c) 2026, Friends ERP and contributors
# For license information, please see license.txt

import json
import re
from datetime import time as datetime_time

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, date_diff, flt, getdate

from construction_management import report_type
from construction_management.construction_management.doctype.work_operation.work_operation import (
	resolve_operation,
	task_operations,
)
from construction_management.monitoring_and_evaluation.doctype.daily_resource_report.daily_resource_report import (
	get_material_cost_category,
)

PROGRESS_TABLE = "Daily Monitoring Progress"
STRUCTURE_INCOME_TABLE = "Daily Monitoring Structure Income"
MACHINERY_EVALUATION_TABLE = "Daily Monitoring Machinery Evaluation"
SUB_WORK_EVALUATION_TABLE = "Daily Monitoring Sub Work Evaluation"
STRUCTURE_INCOME_SUB_TABLE = "Daily Monitoring Structure Income Sub"
OID_TABLE = "Daily Monitoring OID"
SUB_INCOME_TABLE = "Daily Monitoring Sub Income"
ST_SUB_EXPENSE_TABLE = "Daily Monitoring St Sub Expense"
SUB_EXPENSE_TABLE = "Daily Monitoring Sub Expense"
SUB_INCOME_SOURCE = "sub_work_evaluation"
EQUIPMENT_TABLE = "Daily Monitoring Equipment"
FUEL_TABLE = "Daily Monitoring Fuel"
MANPOWER_TABLE = "Daily Monitoring Manpower"
MATERIAL_TABLE = "Daily Monitoring Material"
SERVICE_TABLE = "Daily Monitoring Service"
SUBCONTRACT_TABLE = "Daily Monitoring Subcontract Expense"
DETAIL_REVENUE_TABLE = "Daily Monitoring Detail Revenue"
DETAIL_EXPENSE_TABLE = "Daily Monitoring Detail Expense"
INCOME_SUMMARY_TABLE = "Daily Monitoring Income Expense Summary"
PAYMENT_TABLE = "Daily Monitoring Payment vs Accomplishment"
PLAN_TABLE = "Daily Monitoring Plan vs Accomplishment"
RCP_TABLE = "Daily Monitoring RCP Production"
STEEL_CAGE_TABLE = "Daily Monitoring Steel Cage"

CHILD_FIELDS = {
	PROGRESS_TABLE: "daily_progress",
	STRUCTURE_INCOME_TABLE: "daily_structure_income",
	STRUCTURE_INCOME_SUB_TABLE: "daily_structure_income_sub",
	MACHINERY_EVALUATION_TABLE: "daily_machinery_evaluation",
	SUB_WORK_EVALUATION_TABLE: "daily_sub_work_evaluation",
	OID_TABLE: "daily_oid",
	SUB_INCOME_TABLE: "daily_sub_income",
	ST_SUB_EXPENSE_TABLE: "daily_st_sub_expense",
	SUB_EXPENSE_TABLE: "daily_sub_expense",
	EQUIPMENT_TABLE: "daily_equipment",
	FUEL_TABLE: "daily_fuel",
	MANPOWER_TABLE: "daily_manpower",
	MATERIAL_TABLE: "daily_material",
	SERVICE_TABLE: "daily_service",
	SUBCONTRACT_TABLE: "daily_subcontract",
	DETAIL_REVENUE_TABLE: "detail_revenue",
	DETAIL_EXPENSE_TABLE: "detail_expense",
	INCOME_SUMMARY_TABLE: "income_expense_summary",
	PAYMENT_TABLE: "payment_vs_accomplishment",
	PLAN_TABLE: "plan_vs_accomplishment",
}


class DailyMonitoring(Document):
	def onload(self):
		# A draft opens with its per-bill tables rebuilt from the current task tree, so a report
		# saved before a BOQ / bill change shows every bill without saving it again.
		if self.docstatus == 0 and not self.is_new():
			try:
				_refresh_bill_tables(self)
			except Exception:
				frappe.log_error(title="Daily Monitoring: refresh bill tables on load")

	def validate(self):
		self._set_day_of_week()
		self._validate_dates()
		self._validate_unique_report()
		_validate_task_links(self)
		_validate_task_groups(self)
		_set_time_status(self)
		_run_calculations(self)
		_warn_double_counted_tasks(self)

	def before_submit(self):
		self._set_day_of_week()
		self._validate_dates()
		_validate_task_links(self)
		_validate_task_groups(self)
		_set_time_status(self)
		_run_calculations(self)
		if not self.daily_progress:
			frappe.throw(_("Add at least one Physical Progress row before submitting."))

	def on_submit(self):
		self.db_set("status", "Submitted")

	def on_cancel(self):
		self.db_set("status", "Cancelled")

	def _set_day_of_week(self):
		if self.report_date:
			self.day_of_week = getdate(self.report_date).strftime("%A")

	def _validate_unique_report(self):
		"""DM-4: one non-cancelled report per project, date and shift.

		A "Both" (or empty) shift covers the whole day, so it clashes with any other report
		that day; "Day" and "Night" can coexist. Duplicates would double-count every
		"previous / to-date" value once both are submitted.
		"""
		if not self.project or not self.report_date:
			return
		filters = {
			"project": self.project,
			"report_date": self.report_date,
			"docstatus": ["<", 2],
		}
		if not self.is_new():
			filters["name"] = ["!=", self.name]
		my_shift = self.shift or "Both"
		for other in frappe.get_all("Daily Monitoring", filters=filters, fields=["name", "shift"]):
			other_shift = other.shift or "Both"
			if my_shift == "Both" or other_shift == "Both" or my_shift == other_shift:
				frappe.throw(
					_("Daily Monitoring {0} already exists for project {1} on {2} ({3} shift). "
					  "Open and update that report, or cancel/delete it first.").format(
						frappe.utils.get_link_to_form("Daily Monitoring", other.name),
						self.project,
						frappe.format(self.report_date, "Date"),
						other_shift,
					),
					title=_("Duplicate Daily Report"),
				)

	def _validate_dates(self):
		if not self.report_date:
			frappe.throw(_("Report Date is mandatory."))
		if self.reporting_from and self.reporting_to:
			if getdate(self.reporting_from) > getdate(self.reporting_to):
				frappe.throw(_("Reporting Period From cannot be after Reporting Period To."))
			if not getdate(self.reporting_from) <= getdate(self.report_date) <= getdate(self.reporting_to):
				frappe.throw(_("Report Date must be inside the reporting period."))
		if not self.weekly_plan:
			return

		wp = frappe.db.get_value(
			"Weekly Plan", self.weekly_plan, ["start_date", "end_date"], as_dict=True
		)
		if not wp or not wp.start_date or not wp.end_date:
			return
		report_date = getdate(self.report_date)
		if report_date < getdate(wp.start_date) or report_date > getdate(wp.end_date):
			frappe.throw(
				_(
					"Report Date {0} is outside the selected Weekly Plan {1} ({2} to {3}). Select the Weekly Plan of this date, or clear the Weekly Plan field if there is none."
				).format(self.report_date, self.weekly_plan, wp.start_date, wp.end_date)
			)


def _validate_task_links(doc):
	if not doc.project:
		return

	task_projects = {}
	invalid = []

	def check_rows(doctype, rows, parentfield=None):
		task_fields = [
			field.fieldname
			for field in frappe.get_meta(doctype).fields
			if field.fieldtype == "Link" and field.options == "Task"
		]
		if not task_fields:
			return
		for index, row in enumerate(rows or [], start=1):
			for fieldname in task_fields:
				task = row.get(fieldname)
				if not task:
					continue
				if task not in task_projects:
					task_projects[task] = frappe.db.get_value("Task", task, "project")
				task_project = task_projects[task]
				if task_project != doc.project:
					location = (
						_("{0} row {1}").format(doctype, index)
						if parentfield
						else _("Main fields")
					)
					invalid.append(
						_("{0}: {1} is not linked to project {2}.").format(
							location, task, doc.project
						)
					)

	check_rows(doc.doctype, [doc])
	for doctype, parentfield in CHILD_FIELDS.items():
		check_rows(doctype, doc.get(parentfield) or [], parentfield)

	if invalid:
		frappe.throw("<br>".join(invalid))


def _task_cache(project):
	rows = frappe.get_all(
		"Task",
		filters={"project": project},
		fields=["name", "subject", "parent_task", "is_group", "custom_pay_item_no", "custom_unit_rate", "lft"]
		+ ([report_type.FIELD] if report_type.has_field() else []),
		order_by="name",
	)
	return {row.name: row for row in rows}


def _task_path(task, cache):
	"""The group tasks above a pay item, top-level bill first, for the tree headings of the HTML
	tables: [{name, subject, pay_item_no}, ...]."""
	path = []
	seen = {task}
	parent = cache[task].parent_task if task in cache else None
	while parent in cache and parent not in seen:
		seen.add(parent)
		row = cache[parent]
		path.append(
			{
				"name": row.name,
				"subject": row.subject or row.name,
				"pay_item_no": row.custom_pay_item_no or "",
				"report_type": row.get(report_type.FIELD) or "",
			}
		)
		parent = row.parent_task
	return path[::-1]


def _task_main_group(task, cache):
	seen = set()
	while task in cache and task not in seen:
		seen.add(task)
		row = cache[task]
		if not row.parent_task:
			return row
		task = row.parent_task
	return None


def _is_structure_task(task, cache):
	# The task's Work Type: Normal or Structure (report_type.py).
	return report_type.is_structure(task, cache)


@frappe.whitelist()
def get_task_options(project=None, group="other"):
	if not project:
		return []

	cache = _task_cache(project)
	options = []
	for name, row in cache.items():
		if row.is_group:
			continue
		structure = _is_structure_task(name, cache)
		if group == "structure" and not structure:
			continue
		if group == "other" and structure:
			continue
		main_group = _task_main_group(name, cache)
		options.append(
			{
				"name": name,
				"value": name,
				"subject": row.subject or name,
				"pay_item_no": row.custom_pay_item_no or "",
				"unit_rate": flt(row.custom_unit_rate),
				"label": row.subject or name,
				"main_group": main_group.subject if main_group else "",
				"group": "structure" if structure else "other",
				"lft": cint(row.lft),
				"path": _task_path(name, cache),
			}
		)
	return options


@frappe.whitelist()
def get_task_groups(project=None):
	"""The project's group tasks (bills / sections) in BOQ order, with their own group path, so the
	HTML tables can show every heading of the tree, also a group that has no pay item under it."""
	if not project:
		return []
	cache = _task_cache(project)
	groups = [row for row in cache.values() if row.is_group]
	groups.sort(key=lambda row: cint(row.lft))
	return [
		{
			"name": row.name,
			"subject": row.subject or row.name,
			"pay_item_no": row.custom_pay_item_no or "",
			"lft": cint(row.lft),
			"path": _task_path(row.name, cache),
			"structure": 1 if _is_structure_task(row.name, cache) else 0,
			"report_type": row.get(report_type.FIELD) or "",
		}
		for row in groups
	]


@frappe.whitelist()
def get_project_bills(project=None):
	"""The bills (top-level groups) of the project for the per-bill tables of the form."""
	if project:
		frappe.get_doc("Project", project).check_permission("read")
	return _project_bills(project)


def _validate_task_groups(doc):
	if not doc.project:
		return

	cache = _task_cache(doc.project)
	invalid = []
	for index, row in enumerate(doc.get("daily_structure_income") or [], start=1):
		if row.task and not _is_structure_task(row.task, cache):
			invalid.append(
				_(
					"Structure Income row {0}: {1} is not a structure item. Set its Work Type to Structure in the task tree."
				).format(index, row.task)
			)
	if invalid:
		frappe.throw("<br>".join(invalid))


def _double_counted_tasks(doc):
	"""Tasks with an executed qty in both Work Evaluation and Structure Income: Detail Revenue
	adds Physical Progress and Structure Income, so their revenue counts twice."""
	evaluated = {
		row.get("task") for row in doc.get("daily_machinery_evaluation") or [] if flt(row.get("actual_qty"))
	}
	return sorted(
		{
			row.get("task")
			for row in doc.get("daily_structure_income") or []
			if row.get("task") in evaluated and flt(row.get("executed_qty"))
		}
	)


def _warn_double_counted_tasks(doc):
	tasks = _double_counted_tasks(doc)
	if tasks:
		frappe.msgprint(
			_(
				"These tasks have quantities in both Work Evaluation and Structure Income, so their "
				"revenue is counted twice. Keep each one in only one table: {0}"
			).format(", ".join(tasks)),
			title=_("Revenue counted twice"),
			indicator="orange",
		)


def _pct(numerator, denominator):
	return flt((flt(numerator) / flt(denominator)) * 100, 2) if flt(denominator) else 0.0


def _child_rows(doc, table):
	return doc.get(CHILD_FIELDS.get(table, table)) or []


def _bill_no_from_pay_item(value):
	if not value:
		return "Bill 1"
	text = str(value).strip()
	for separator in ("-", ".", "/"):
		if separator in text:
			return text.split(separator)[0].strip() or "Bill 1"
	return text


TOTAL_BILL = "Total"
SUB_BILL_TITLES = {"Bill 7": "Sub Structure Income", "Bill 8": "Sub Income"}


def _task_bills(tasks):
	"""Pay item → its bill: the top-level group of the task tree, as on the IPC.
	{task: {bill_no, title}}: bill_no = the group's pay item no. (else its subject), title = subject."""
	tasks = list({task for task in tasks if task})
	if not tasks:
		return {}
	rows = frappe.get_all(
		"Task", filters={"name": ["in", tasks]}, fields=["name", "project", "lft", "rgt", "parent_task"]
	)
	projects = list({row.project for row in rows if row.project})
	roots = {}
	if projects:
		for root in frappe.get_all(
			"Task",
			filters={"project": ["in", projects], "parent_task": ["is", "not set"]},
			fields=["name", "subject", "custom_pay_item_no", "lft", "rgt", "project"],
		):
			roots.setdefault(root.project, []).append(root)
	out = {}
	for row in rows:
		root = next(
			(
				r
				for r in roots.get(row.project, [])
				if cint(r.lft) <= cint(row.lft) and cint(row.rgt) <= cint(r.rgt)
			),
			None,
		)
		if not root:
			continue
		title = (root.subject or root.name).strip()
		out[row.name] = frappe._dict(
			bill_no=str(root.custom_pay_item_no or "").strip() or title, title=title
		)
	return out


def _project_bills(project):
	"""Every top-level group of the project's task tree in BOQ order, as the Excel lists the bills
	(also those with no work yet): [{bill_no, title, contract_amount}], the contract amount being the
	sum of the open pay items under the group."""
	if not project:
		return []
	tasks = frappe.get_all(
		"Task",
		filters={"project": project, "status": ["!=", "Cancelled"]},
		fields=[
			"name", "subject", "custom_pay_item_no", "parent_task", "is_group", "lft", "rgt",
			"custom_contract_amount", "custom_contract_qty", "custom_unit_rate",
		],
		order_by="lft asc",
	)
	bills = []
	for root in (task for task in tasks if not task.parent_task):
		title = (root.subject or root.name).strip()
		amount = sum(
			flt(task.custom_contract_amount) or flt(task.custom_contract_qty) * flt(task.custom_unit_rate)
			for task in tasks
			if not task.is_group and cint(root.lft) <= cint(task.lft) and cint(task.rgt) <= cint(root.rgt)
		)
		bills.append(
			frappe._dict(
				bill_no=str(root.custom_pay_item_no or "").strip() or title,
				title=title,
				contract_amount=flt(amount, 2),
			)
		)
	return bills


def _bill_titles(doc):
	"""Bill no → bill name for the per-bill tables (Income Expense Summary, Payment / Plan vs
	Accomplishment)."""
	titles = {bill: _(title) for bill, title in SUB_BILL_TITLES.items()}
	for bill in _task_bills([row.get("pay_item") for row in doc.get("detail_revenue") or []]).values():
		titles.setdefault(bill.bill_no, bill.title)
	return titles


EQUIPMENT_GROUP_KEYWORDS = (
	("excavator", "Heavy Duty Machinery"),
	("dozer", "Heavy Duty Machinery"),
	("grader", "Heavy Duty Machinery"),
	("loader", "Heavy Duty Machinery"),
	("roller", "Heavy Duty Machinery"),
	("crane", "Heavy Duty Machinery"),
	("dump truck", "Trucks"),
	("water truck", "Trucks"),
	("truck", "Trucks"),
	("air compressor", "Plants"),
	("asphalt", "Plants"),
	("bar cutting", "Plants"),
	("bitumen", "Plants"),
	("welding", "Plants"),
	("hand tools", "Plants"),
	("level", "Plants"),
	("mixer", "Auxiliary"),
	("vibrator", "Auxiliary"),
)


def _equipment_group_from_text(text):
	value = (text or "").lower()
	for keyword, group in EQUIPMENT_GROUP_KEYWORDS:
		if keyword in value:
			return group
	return "Auxiliary"


def _machinery_for_text(text):
	value = (text or "").lower()
	if not value:
		return None
	names = frappe.db.get_all("Machinery", pluck="name")
	for name in names:
		if (name or "").lower() == value:
			return name
	for name in sorted(names, key=lambda item: len(item or ""), reverse=True):
		if name and name.lower() in value:
			return name
	return None


def _equipment_master_id(value):
	if not value:
		return None
	if frappe.db.exists("Equipment Master", value):
		return value
	for field in ("plate_number", "equipment_name", "equipment_sub_category"):
		found = frappe.db.get_value("Equipment Master", {field: value}, "name")
		if found:
			return found
	for field in ("plate_number", "equipment_name", "equipment_sub_category"):
		found = frappe.db.get_value(
			"Equipment Master", {field: ["like", f"%{value}%"]}, "name"
		)
		if found:
			return found
	return None


def _equipment_defaults(plate_no):
	values = frappe.db.get_value(
		"Equipment Master",
		plate_no,
		[
			"equipment_name",
			"plate_number",
			"equipment_category",
			"equipment_sub_category",
			"ownership_type",
			"make",
			"model",
		],
		as_dict=True,
	) or {}
	text = " ".join(
		str(values.get(field) or "")
		for field in (
			"equipment_name",
			"equipment_category",
			"equipment_sub_category",
			"plate_number",
			"make",
			"model",
		)
	)
	return {
		"equipment": _machinery_for_text(text),
		"ownership": values.get("ownership_type"),
		"use_type": "Direct",
		"equipment_group": _equipment_group_from_text(text),
		"subgroup": (
			values.get("equipment_sub_category")
			or values.get("equipment_name")
			or values.get("plate_number")
		),
	}


def _set_child_rows(doc, parentfield, doctype, rows):
	fieldnames = {field.fieldname for field in frappe.get_meta(doctype).fields}
	children = []
	for index, values in enumerate(rows or [], start=1):
		child = frappe.new_doc(doctype)
		child.parent = doc.name
		child.parenttype = doc.doctype
		child.parentfield = parentfield
		child.idx = index
		for fieldname, value in values.items():
			if fieldname in fieldnames:
				child.set(fieldname, value)
		children.append(child)
	doc.set(parentfield, children)


def _run_calculations(doc):
	if doc.project and not doc.get("company") and doc.meta.has_field("company"):
		doc.company = frappe.db.get_value("Project", doc.project, "company")
	doc.revised_contract_amount = flt(
		flt(doc.contract_amount) + flt(doc.supplementary_agreement) + flt(doc.variation_amount),
		2,
	)
	_fill_all_pay_items(doc)
	_prepare_structure_income_rows(doc)
	_prepare_structure_income_sub_rows(doc)
	_refresh_daily_cost_rows(doc)
	_fill_previous_resources(doc)
	_calculate_source_rows(doc)
	_calculate_rcp_production(doc)
	_build_detail_revenue(doc)
	_build_detail_expense(doc)
	_build_income_expense_summary(doc)
	_build_payment_vs_accomplishment(doc)
	_build_plan_vs_accomplishment(doc)
	_calculate_totals(doc)
	_build_dr_summary(doc)


def _previous_values(project, report_date, child_doctype, key_field, value_fields, exclude=None):
	if not project or not report_date:
		return {}

	selects = [f"child.`{key_field}` AS `key_value`"]
	for target, source in value_fields.items():
		selects.append(f"SUM(child.`{source}`) AS `{target}`")
	conditions = [
		"parent.project = %s",
		"parent.report_date < %s",
		"parent.docstatus = 1",
	]
	values = [project, report_date]
	if exclude:
		conditions.append("parent.name != %s")
		values.append(exclude)

	rows = frappe.db.sql(
		f"""
		SELECT {', '.join(selects)}
		FROM `tab{child_doctype}` child
		INNER JOIN `tabDaily Monitoring` parent ON parent.name = child.parent
		WHERE {' AND '.join(conditions)}
		GROUP BY child.`{key_field}`
		""",
		values,
		as_dict=True,
	)
	return {row.key_value: row for row in rows}


def _fill_all_pay_items(doc):
	"""As in the Excel report, list every open pay item of the BOQ (tree order): structure items
	in Structure Income, the others in Physical Progress. Rows that are already there stay as they
	are; a pay item with nothing done today shows zero today and its previous / to-date. Work
	Evaluation is not filled (only machines that worked go there)."""
	if not doc.project or not cint(doc.get("list_all_pay_items")) or cint(doc.docstatus) == 2:
		return
	leaves = frappe.get_all(
		"Task",
		filters={"project": doc.project, "is_group": 0, "status": ["!=", "Cancelled"]},
		pluck="name",
		order_by="lft asc, name asc",
	)
	if not leaves:
		return
	cache = _task_cache(doc.project)
	_move_empty_rows_to_their_tab(doc, cache)
	in_progress = {row.task for row in doc.get("daily_progress") or [] if row.get("task")}
	in_structure = {
		row.task
		for row in list(doc.get("daily_structure_income") or []) + list(doc.get("daily_structure_income_sub") or [])
		if row.get("task")
	}
	for task in leaves:
		if _is_structure_task(task, cache):
			if task not in in_structure and task not in in_progress:
				doc.append("daily_structure_income", {"task": task})
		elif task not in in_progress:
			doc.append("daily_progress", {"task": task})
	_sort_by_boq(doc, "daily_progress", leaves)
	_sort_by_boq(doc, "daily_structure_income", leaves)


def _move_empty_rows_to_their_tab(doc, cache):
	"""After a Work Type change in the task tree, a draft moves the rows of the pay items
	concerned to their tab, as long as they hold nothing (no executed or planned qty, no remark) and
	no machine in Work Evaluation reports on the task. Rows with figures stay where they are."""
	if cint(doc.docstatus) != 0:
		return
	evaluated = {row.get("task") for row in doc.get("daily_machinery_evaluation") or [] if row.get("task")}

	def empty(row):
		return (
			not flt(row.get("executed_qty"))
			and not flt(row.get("planned_qty"))
			and not (row.get("remarks") or "").strip()
		)

	keep = []
	for row in doc.get("daily_progress") or []:
		task = row.get("task")
		if task and task in cache and task not in evaluated and empty(row) and _is_structure_task(task, cache):
			continue
		keep.append(row)
	if len(keep) != len(doc.get("daily_progress") or []):
		doc.set("daily_progress", keep)
	keep = []
	for row in doc.get("daily_structure_income") or []:
		task = row.get("task")
		if task and task in cache and empty(row) and not _is_structure_task(task, cache):
			continue
		keep.append(row)
	if len(keep) != len(doc.get("daily_structure_income") or []):
		doc.set("daily_structure_income", keep)


def _sort_by_boq(doc, fieldname, ordered_tasks):
	position = {task: i for i, task in enumerate(ordered_tasks)}
	rows = list(doc.get(fieldname) or [])
	rows.sort(key=lambda row: (position.get(row.get("task"), len(position)), row.idx or 0))
	for idx, row in enumerate(rows, start=1):
		row.idx = idx
	doc.set(fieldname, rows)


def _last_rows(doc, child_doctype, key_field, fields):
	"""Per key, the row of the latest earlier submitted report of the project (for carry-over)."""
	if not doc.project or not doc.report_date:
		return {}
	columns = ", ".join(f"child.`{field}`" for field in (key_field, *fields))
	rows = frappe.db.sql(
		f"""
		select {columns}
		from `tab{child_doctype}` child
		join `tabDaily Monitoring` parent on parent.name = child.parent
		where child.parenttype = 'Daily Monitoring' and parent.docstatus = 1
			and parent.project = %(project)s and parent.report_date < %(date)s and parent.name != %(name)s
		order by parent.report_date desc, parent.creation desc, child.idx desc
		""",
		{"project": doc.project, "date": doc.report_date, "name": doc.name or ""},
		as_dict=True,
	)
	last = {}
	for row in rows:
		last.setdefault(row.get(key_field), row)
	return last


EQUIPMENT_CARRY = ("equipment", "ownership", "use_type", "equipment_group", "subgroup", "rental_rate_op", "rental_rate_idle")
MATERIAL_CARRY = ("item_code", "description", "unit", "unit_price", "standard_consumption", "current_balance")


def _previous_resource_rows(project, report_date, exclude=None):
	"""Equipment (by plate) and materials that appear in earlier submitted reports of the project,
	as new rows: the machine's details and rental rates, the material's unit, price and closing
	balance (as today's previous balance). Their previous / to-date figures follow on save."""
	doc = frappe._dict(project=project, report_date=report_date, name=exclude or "")
	equipment = []
	for plate_no, last in _last_rows(doc, EQUIPMENT_TABLE, "plate_no", EQUIPMENT_CARRY).items():
		if plate_no:
			equipment.append(dict({field: last.get(field) for field in EQUIPMENT_CARRY}, plate_no=plate_no))
	material = []
	for name, last in _last_rows(doc, MATERIAL_TABLE, "material", MATERIAL_CARRY).items():
		if not name:
			continue
		row = {field: last.get(field) for field in MATERIAL_CARRY if field != "current_balance"}
		row.update(material=name, previous_balance=flt(last.get("current_balance")))
		material.append(row)
	return equipment, material


def _fill_previous_resources(doc):
	"""With List All Pay Items, the Equipment and Material tables also list every machine and
	material with history in earlier submitted reports, so their to-date figures carry on."""
	if not doc.project or not cint(doc.get("list_all_pay_items")) or cint(doc.docstatus) != 0:
		return
	equipment, material = _previous_resource_rows(doc.project, doc.report_date, doc.name)
	plates = {row.plate_no for row in doc.get("daily_equipment") or [] if row.get("plate_no")}
	for row in equipment:
		if row["plate_no"] not in plates:
			doc.append("daily_equipment", row)
	existing = doc.get("daily_material") or []
	materials = {row.material for row in existing if row.get("material")}
	items = {row.item_code for row in existing if row.get("item_code")}
	for row in material:
		if row["material"] in materials or (row.get("item_code") and row["item_code"] in items):
			continue
		doc.append("daily_material", row)


def _carry_over(row, last, fields):
	for field in fields:
		if not flt(row.get(field)) and flt(last.get(field)):
			row.set(field, flt(last.get(field)))


RCP_CARRY = ("total_qty", "unit_rate", "cement_factor")
CAGE_CARRY = ("total_qty", "unit_rate", "rebar8_factor", "rebar6_factor")


def _calculate_rcp_row(row):
	this_day = flt(row.get("this_day_qty"))
	row.to_date_qty = flt(flt(row.get("previous_qty")) + this_day, 4)
	row.amount = flt(this_day * flt(row.get("unit_rate")), 2)
	row.std_cement = flt(this_day * flt(row.get("cement_factor")), 4)
	row.cement_discrepancy_pct = _pct(flt(row.get("actual_cement")), row.std_cement) if row.std_cement else 0.0
	return row


def _calculate_steel_cage_row(row):
	this_day = flt(row.get("this_day_qty"))
	row.to_date_qty = flt(flt(row.get("previous_qty")) + this_day, 4)
	row.amount = flt(this_day * flt(row.get("unit_rate")), 2)
	row.std_rebar8 = flt(this_day * flt(row.get("rebar8_factor")), 4)
	row.std_rebar6 = flt(this_day * flt(row.get("rebar6_factor")), 4)
	row.rebar8_discrepancy_pct = _pct(flt(row.get("actual_rebar8")), row.std_rebar8) if row.std_rebar8 else 0.0
	row.rebar6_discrepancy_pct = _pct(flt(row.get("actual_rebar6")), row.std_rebar6) if row.std_rebar6 else 0.0
	return row


def _calculate_rcp_production(doc):
	"""Excel "RCP Prodn." and "Pipe Pro. Sum". Previous / to date come from earlier submitted
	reports; total qty, unit rate and the standard factors carry over from the last report.
	Discrepancy % = actual ÷ standard consumption. The summary lists every pipe type produced so
	far (also on days without production): expected, previous, this period, to date, remaining."""
	refresh = _refresh_previous(doc)
	rcp_previous = _previous_values(
		doc.project, doc.report_date, RCP_TABLE, "pipe_type", {"previous_qty": "this_day_qty"}, doc.name
	)
	rcp_last = _last_rows(doc, RCP_TABLE, "pipe_type", ("unit", *RCP_CARRY))
	for row in doc.get("daily_rcp_production") or []:
		row.pipe_type = (row.pipe_type or "").strip()
		last = rcp_last.get(row.pipe_type) or {}
		row.unit = row.unit or last.get("unit")
		_carry_over(row, last, RCP_CARRY)
		if refresh or row.get("previous_qty") in (None, ""):
			row.previous_qty = flt((rcp_previous.get(row.pipe_type) or {}).get("previous_qty"))
		_calculate_rcp_row(row)

	cage_previous = _previous_values(
		doc.project, doc.report_date, STEEL_CAGE_TABLE, "row_key", {"previous_qty": "this_day_qty"}, doc.name
	)
	cage_last = _last_rows(doc, STEEL_CAGE_TABLE, "row_key", CAGE_CARRY)
	for row in doc.get("daily_steel_cage") or []:
		row.pipe_type = (row.pipe_type or "").strip()
		row.row_key = f"{row.pipe_type}|{row.cage or 'Inner'}"
		_carry_over(row, cage_last.get(row.row_key) or {}, CAGE_CARRY)
		if refresh or row.get("previous_qty") in (None, ""):
			row.previous_qty = flt((cage_previous.get(row.row_key) or {}).get("previous_qty"))
		_calculate_steel_cage_row(row)

	summary = {}
	for pipe_type, last in rcp_last.items():
		summary[pipe_type] = frappe._dict(
			pipe_type=pipe_type,
			unit=last.get("unit"),
			total_qty=flt(last.get("total_qty")),
			previous_qty=flt((rcp_previous.get(pipe_type) or {}).get("previous_qty")),
			this_period_qty=0.0,
		)
	for row in doc.get("daily_rcp_production") or []:
		item = summary.setdefault(
			row.pipe_type, frappe._dict(pipe_type=row.pipe_type, unit=row.unit, total_qty=0.0, this_period_qty=0.0)
		)
		item.unit = row.unit or item.unit
		item.total_qty = flt(row.total_qty) or flt(item.total_qty)
		item.previous_qty = flt(row.previous_qty)
		item.this_period_qty = flt(item.this_period_qty) + flt(row.this_day_qty)
	doc.set("pipe_summary", [])
	for item in summary.values():
		to_date = flt(flt(item.get("previous_qty")) + flt(item.this_period_qty), 4)
		doc.append(
			"pipe_summary",
			{
				"pipe_type": item.pipe_type,
				"unit": item.unit,
				"total_qty": flt(item.total_qty),
				"previous_qty": flt(item.get("previous_qty")),
				"this_period_qty": flt(item.this_period_qty, 4),
				"to_date_qty": to_date,
				"remaining_qty": flt(flt(item.total_qty) - to_date, 4) if flt(item.total_qty) else 0.0,
			},
		)


def _calculate_structure_income_row(row):
	row.amount = flt(flt(row.get("rate")) * flt(row.get("executed_qty")), 2)


def _task_values(tasks, fields):
	"""Task name → values, in one query (the report lists every pay item of the BOQ)."""
	tasks = list({task for task in tasks if task})
	if not tasks:
		return {}
	return {
		row.name: row
		for row in frappe.get_all("Task", filters={"name": ["in", tasks]}, fields=["name", *fields])
	}


def _prepare_structure_income_rows(doc):
	tasks = _task_values(
		[row.task for row in doc.get("daily_structure_income") or []],
		["subject", "custom_unit", "custom_unit_rate", "custom_contract_qty"],
	)
	for row in doc.get("daily_structure_income") or []:
		if row.task:
			task = tasks.get(row.task)
			if task:
				row.activity = row.activity or task.subject
				row.uom = row.uom or task.custom_unit
				if row.rate in (None, ""):
					row.rate = task.custom_unit_rate
				if row.contract_qty in (None, ""):
					row.contract_qty = task.custom_contract_qty
		_calculate_structure_income_row(row)


def _calculate_structure_income_sub_row(row):
	row.amount = flt(flt(row.get("rate")) * flt(row.get("executed_qty")), 2)


def _prepare_structure_income_sub_rows(doc):
	tasks = _task_values(
		[row.task for row in doc.get("daily_structure_income_sub") or []],
		["subject", "custom_unit", "custom_unit_rate", "custom_contract_qty"],
	)
	for row in doc.get("daily_structure_income_sub") or []:
		if row.task:
			task = tasks.get(row.task)
			if task:
				row.activity = row.activity or task.subject
				row.uom = row.uom or task.custom_unit
				if row.rate in (None, ""):
					row.rate = task.custom_unit_rate
				if row.contract_qty in (None, ""):
					row.contract_qty = task.custom_contract_qty
		_calculate_structure_income_sub_row(row)


def _time_to_hours(value):
	if not value:
		return 0.0
	if isinstance(value, datetime_time):
		return flt(value.hour + value.minute / 60 + value.second / 3600, 4)
	try:
		parts = [flt(part) for part in str(value).split(":")]
	except (TypeError, ValueError):
		return 0.0
	while len(parts) < 3:
		parts.append(0.0)
	return flt(parts[0] + parts[1] / 60 + parts[2] / 3600, 4)


def _machinery_availability_values(row, duration):
	master_hours = flt(row.get("planned_hour")) or flt(duration)
	resource_hours = flt(duration) or flt(master_hours)
	available_hours = (
		flt(row.get("operating_hr"))
		+ flt(row.get("idle_hr"))
		+ flt(row.get("mobilization_hr"))
	)
	return {
		"available_hr": flt(available_hours, 4),
		"availability_master_pct": (
			flt(available_hours / master_hours * 100, 2) if master_hours else 0.0
		),
		"availability_resource_pct": (
			flt(available_hours / resource_hours * 100, 2) if resource_hours else 0.0
		),
		"utilization_pct": (
			flt(flt(row.get("operating_hr")) / available_hours * 100, 2)
			if available_hours
			else 0.0
		),
		"performance_pct": (
			flt(flt(row.get("operating_hr")) / resource_hours * 100, 2)
			if resource_hours
			else 0.0
		),
	}


def _calculate_machinery_evaluation_row(row):
	duration = flt(abs(_time_to_hours(row.get("end_time")) - _time_to_hours(row.get("start_time"))), 4)
	oid = str(row.get("oid") or "")
	row.duration_hr = duration
	row.operating_hr = duration if oid == "Operational" else 0.0
	row.idle_hr = duration if oid == "Idle" else 0.0
	row.down_hr = duration if oid == "Down" else 0.0
	row.mobilization_hr = duration if oid == "Mobilization" else 0.0
	for fieldname, value in _machinery_availability_values(row, duration).items():
		setattr(row, fieldname, value)
	if oid != "Idle":
		row.idle_reason = None
	if oid != "Down":
		row.down_reason = None
	row.amount = flt(flt(row.get("actual_qty")) * flt(row.get("price_share")), 2)
	row.output_per_hr = (
		flt(flt(row.get("actual_qty")) / flt(row.get("operating_hr")), 4)
		if flt(row.get("operating_hr"))
		else 0.0
	)
	row.expected_qty = flt(flt(row.get("standard_output")) * flt(row.get("operating_hr")), 4)
	row.expected_amount = flt(flt(row.get("expected_qty")) * flt(row.get("price_share")), 2)
	row.efficiency_pct = (
		flt((flt(row.get("actual_qty")) / flt(row.get("expected_qty"))) * 100, 2)
		if flt(row.get("expected_qty"))
		else 0.0
	)


def _calculate_sub_work_evaluation_row(row):
	duration = flt(abs(_time_to_hours(row.get("end_time")) - _time_to_hours(row.get("start_time"))), 4)
	oid = str(row.get("oid") or "")
	row.duration_hr = duration
	row.operating_hr = duration if oid == "Operational" else 0.0
	row.idle_hr = duration if oid == "Idle" else 0.0
	row.down_hr = duration if oid == "Down" else 0.0
	row.mobilization_hr = duration if oid == "Mobilization" else 0.0
	availability = _machinery_availability_values(row, duration)
	row.available_hr = availability["available_hr"]
	row.availability_pct = availability["availability_master_pct"]
	row.utilization_pct = availability["utilization_pct"]
	row.performance_pct = availability["performance_pct"]
	if oid != "Idle":
		row.idle_reason = None
	if oid != "Down":
		row.down_reason = None
	if oid != "Operational":
		row.task = None
	if oid != "Operational" or not row.get("task"):
		row.revenue_rate = 0.0
	# price_share = the subcontract rate (what we pay, Sub Expense); revenue_rate = what the
	# client pays us for the same qty (the pay item's rate, Physical Progress / Detail Revenue).
	row.amount = flt(flt(row.get("actual_qty")) * flt(row.get("price_share")), 2)
	row.revenue_amount = flt(flt(row.get("actual_qty")) * flt(row.get("revenue_rate")), 2)
	row.output_per_hr = (
		flt(flt(row.get("actual_qty")) / flt(row.get("operating_hr")), 4)
		if flt(row.get("operating_hr"))
		else 0.0
	)
	row.expected_qty = flt(flt(row.get("standard_output")) * flt(row.get("operating_hr")), 4)
	row.expected_amount = flt(flt(row.get("expected_qty")) * flt(row.get("price_share")), 2)
	row.efficiency_pct = (
		flt((flt(row.get("actual_qty")) / flt(row.get("expected_qty"))) * 100, 2)
		if flt(row.get("expected_qty"))
		else 0.0
	)


def sub_revenue_rate(row, tasks, operations):
	"""Revenue rate of a subcontractor machine row: the share of its machine type's operation
	when the pay item is split into operations (the machine is typed, so matched by name, case
	ignored), else the pay item's unit rate. 0 without a task or when not operational."""
	task = row.get("task")
	if not task or str(row.get("oid") or "Operational") != "Operational":
		return 0.0
	machinery = str(row.get("machinery") or "").strip().lower()
	if machinery:
		for operation in operations.get(task) or []:
			if str(operation.machinery or "").strip().lower() == machinery:
				return flt(operation.price_share)
	return flt((tasks.get(task) or {}).get("custom_unit_rate"))


OID_IDLE_FIELDS = ("idle_fl", "idle_ad", "idle_op", "idle_ed", "idle_wc", "idle_lc", "idle_su")
OID_DOWN_FIELDS = ("down_wp", "down_rp", "down_ds", "down_ur")
OID_EQUIPMENT_FIELDS = (
	"planned_oh",
	"actual_oh",
	"mobilization_hr",
	*OID_IDLE_FIELDS,
	*OID_DOWN_FIELDS,
	"payable_idle_hr",
	"non_payable_idle_hr",
	"total_idle_hr",
	"total_down_hr",
)


def _calculate_oid_row(row):
	total_idle = flt(sum(flt(row.get(field)) for field in OID_IDLE_FIELDS), 2)
	total_down = flt(sum(flt(row.get(field)) for field in OID_DOWN_FIELDS), 2)
	payable_value = row.get("payable_idle_hr")
	payable_idle = flt(payable_value) if payable_value not in (None, "") else total_idle
	row.total_idle_hr = total_idle
	row.payable_idle_hr = flt(payable_idle, 2)
	row.non_payable_idle_hr = flt(max(total_idle - flt(payable_idle), 0), 2)
	row.total_down_hr = total_down
	row.total_oh = flt(flt(row.get("actual_oh")) + flt(payable_idle) + flt(row.get("mobilization_hr")), 2)
	return row


def _build_oid_rows(doc):
	existing = {}
	for row in doc.get("daily_oid") or []:
		key = row.get("plate_no") or row.get("machinery")
		if key:
			existing[key] = row
	grouped = {}
	planned = {}
	durations = {}
	for row in doc.get("daily_machinery_evaluation") or []:
		key = row.get("plate_no") or row.get("machinery") or row.get("plate_number")
		if not key:
			continue
		if key not in grouped:
			saved = existing.get(key) or {}
			grouped[key] = frappe._dict(
				{
					"machinery": row.get("machinery") or key,
					"equipment_type": saved.get("equipment_type") or row.get("machinery") or "",
					"plate_no": row.get("plate_no") or row.get("plate_number") or "",
					"planned_oh": 0.0,
					"actual_oh": 0.0,
					"mobilization_hr": 0.0,
					"payable_idle_hr": saved.get("payable_idle_hr"),
					"remarks": saved.get("remarks") or "",
					**{field: 0.0 for field in OID_IDLE_FIELDS + OID_DOWN_FIELDS},
				}
			)
		target = grouped[key]
		# Planned hours belong to the machine (every row of it carries them): count them once.
		# A machine with no planned hours is planned for the hours it was on site.
		planned[key] = max(planned.get(key, 0.0), flt(row.get("planned_hour")))
		durations[key] = durations.get(key, 0.0) + flt(row.get("duration_hr"))
		target["planned_oh"] = flt(planned[key] or durations[key], 4)
		target["actual_oh"] = flt(target["actual_oh"]) + flt(row.get("operating_hr"))
		target["mobilization_hr"] = flt(target["mobilization_hr"]) + flt(row.get("mobilization_hr"))
		for code in ("FL", "AD", "OP", "ED", "WC", "LC", "SU"):
			if code == "FL":
				target["idle_fl"] = flt(target["idle_fl"]) + (flt(row.get("duration_hr")) if row.get("oid") == "Idle" and row.get("idle_reason") == code else 0.0)
			elif code == "AD":
				target["idle_ad"] = flt(target["idle_ad"]) + (flt(row.get("duration_hr")) if row.get("oid") == "Idle" and row.get("idle_reason") == code else 0.0)
			elif code == "OP":
				target["idle_op"] = flt(target["idle_op"]) + (flt(row.get("duration_hr")) if row.get("oid") == "Idle" and row.get("idle_reason") == code else 0.0)
			elif code == "ED":
				target["idle_ed"] = flt(target["idle_ed"]) + (flt(row.get("duration_hr")) if row.get("oid") == "Idle" and row.get("idle_reason") == code else 0.0)
			elif code == "WC":
				target["idle_wc"] = flt(target["idle_wc"]) + (flt(row.get("duration_hr")) if row.get("oid") == "Idle" and row.get("idle_reason") == code else 0.0)
			elif code == "LC":
				target["idle_lc"] = flt(target["idle_lc"]) + (flt(row.get("duration_hr")) if row.get("oid") == "Idle" and row.get("idle_reason") == code else 0.0)
			else:
				target["idle_su"] = flt(target["idle_su"]) + (flt(row.get("duration_hr")) if row.get("oid") == "Idle" and row.get("idle_reason") == code else 0.0)
		for code in ("WP", "RP", "DS", "UR"):
			fieldname = f"down_{code.lower()}"
			target[fieldname] = flt(target[fieldname]) + (
				flt(row.get("duration_hr"))
				if row.get("oid") == "Down" and row.get("down_reason") == code
				else 0.0
			)
	rows = list(grouped.values())
	for row in rows:
		_calculate_oid_row(row)
	_set_child_rows(doc, "daily_oid", OID_TABLE, rows)


def _calculate_sub_amount_row(row, is_sub_expense=False):
	previous_qty = flt(row.get("previous_qty"))
	current_qty = flt(row.get("this_period_qty"))
	rate = flt(row.get("rate"))
	previous_amount = flt(previous_qty * rate, 2)
	current_amount = flt(current_qty * rate, 2)
	row.to_date_qty = flt(previous_qty + current_qty, 4)
	row.previous_amount = previous_amount
	row.current_amount = current_amount
	row.to_date_amount = flt(previous_amount + current_amount, 2)
	if is_sub_expense:
		previous_deduction = flt(row.get("fuel_deduction_previous"))
		current_deduction = flt(row.get("fuel_deduction_current"))
		to_date_deduction = flt(row.get("fuel_deduction_to_date")) or flt(
			previous_deduction + current_deduction
		)
		row.fuel_deduction_to_date = to_date_deduction
		row.net_previous_amount = flt(previous_amount - previous_deduction, 2)
		row.net_current_amount = flt(current_amount - current_deduction, 2)
		row.net_to_date_amount = flt(previous_amount + current_amount - to_date_deduction, 2)
	return row


def _normalize_sub_income_key(value):
	return " ".join(str(value or "").lower().split())


def _sub_income_key(subcontractor, activity):
	return (_normalize_sub_income_key(subcontractor), _normalize_sub_income_key(activity))


def _sub_income_key_value(subcontractor, activity):
	return "|".join(_sub_income_key(subcontractor, activity))


def _sub_income_deleted_keys(doc):
	raw = doc.get("sub_income_deleted_rows")
	if not raw:
		return set()
	if isinstance(raw, (list, tuple, set)):
		return {str(key) for key in raw if key}
	try:
		keys = json.loads(raw)
	except (TypeError, ValueError):
		return set()
	if not isinstance(keys, list):
		return set()
	return {str(key) for key in keys if key}


def _set_sub_income_deleted_keys(doc, keys):
	doc.sub_income_deleted_rows = json.dumps(sorted(keys)) if keys else ""


def _previous_sub_income_quantities(doc, table=SUB_INCOME_TABLE):
	if not doc.project or not doc.report_date:
		return {}

	conditions = [
		"parent.project = %s",
		"parent.report_date < %s",
		"parent.docstatus = 1",
	]
	values = [doc.project, doc.report_date]
	if doc.name:
		conditions.append("parent.name != %s")
		values.append(doc.name)
	rows = frappe.db.sql(
		f"""
		SELECT child.subcontractor, child.activity, SUM(child.this_period_qty) AS previous_qty
		FROM `tab{table}` child
		INNER JOIN `tabDaily Monitoring` parent ON parent.name = child.parent
		WHERE {' AND '.join(conditions)}
		GROUP BY child.subcontractor, child.activity
		""",
		values,
		as_dict=True,
	)
	return {_sub_income_key(row.subcontractor, row.activity): flt(row.previous_qty) for row in rows}


def _build_sub_income_from_sub_work_evaluation(doc):
	"""Sub Income = subcontractor work that is not a pay item (no task). Work on a pay item
	counts in Physical Progress at the pay item's rate instead (see
	_build_physical_progress_from_machinery_evaluation), so it is not income twice. The income
	rate of such work is typed on the Sub Income row: the Subcontract Rate is what we pay."""
	groups = {}
	for source in doc.get("daily_sub_work_evaluation") or []:
		if str(source.get("oid") or "Operational") != "Operational" or source.get("task"):
			continue
		subcontractor = source.get("subcontractor")
		activity = source.get("activity") or source.get("task")
		if not subcontractor or not activity:
			continue
		key = _sub_income_key(subcontractor, activity)
		group = groups.setdefault(
			key,
			{
				"subcontractor": subcontractor,
				"activity": activity,
				"uom": source.get("unit"),
				"this_period_qty": 0.0,
			},
		)
		group["this_period_qty"] = flt(
			group["this_period_qty"] + flt(source.get("actual_qty")), 4
		)
		group["uom"] = group["uom"] or source.get("unit")

	existing_rows = list(doc.get("daily_sub_income") or [])
	if not groups and not any(
		row.get("source_row") == SUB_INCOME_SOURCE for row in existing_rows
	):
		return

	by_key = {}
	for row in existing_rows:
		key = _sub_income_key(row.get("subcontractor"), row.get("activity"))
		if key not in by_key:
			by_key[key] = row

	deleted_keys = _sub_income_deleted_keys(doc)
	active_keys = {
		_sub_income_key_value(group["subcontractor"], group["activity"]) for group in groups.values()
	}
	if groups and deleted_keys - active_keys:
		deleted_keys &= active_keys
		_set_sub_income_deleted_keys(doc, deleted_keys)

	previous = _previous_sub_income_quantities(doc)
	synced_keys = set()
	result = []
	for key, group in groups.items():
		if _sub_income_key_value(group["subcontractor"], group["activity"]) in deleted_keys:
			continue
		row = by_key.get(key)
		values = _copy_child_values(row) if row else {}
		values.update(
			{
				"subcontractor": group["subcontractor"],
				"activity": group["activity"],
				"this_period_qty": group["this_period_qty"],
				"source_row": SUB_INCOME_SOURCE,
			}
		)
		if not values.get("uom"):
			values["uom"] = group["uom"]
		if key in previous:
			values["previous_qty"] = previous[key]
		elif values.get("previous_qty") in (None, ""):
			values["previous_qty"] = 0.0
		result.append(values)
		synced_keys.add(key)

	for row in existing_rows:
		key = _sub_income_key(row.get("subcontractor"), row.get("activity"))
		if key in synced_keys or row.get("source_row") == SUB_INCOME_SOURCE:
			continue
		result.append(_copy_child_values(row))

	_set_child_rows(doc, "daily_sub_income", SUB_INCOME_TABLE, result)


def _build_sub_expense_from_sub_work_evaluation(doc):
	"""XL-8: Sub Expense = what we pay the subcontractor for its machines' work: per
	subcontractor and activity, qty = Σ actual qty of the operational rows and rate = the
	Subcontract Rate typed on them (qty-weighted when it differs between rows). Typed rows and
	the typed fuel deductions / remarks of generated rows are kept; generated rows whose work is
	gone are dropped. Previous qty comes from earlier submitted reports."""
	groups = {}
	for source in doc.get("daily_sub_work_evaluation") or []:
		if str(source.get("oid") or "Operational") != "Operational":
			continue
		subcontractor = source.get("subcontractor")
		activity = source.get("activity") or source.get("task")
		if not subcontractor or not activity:
			continue
		group = groups.setdefault(
			_sub_income_key(subcontractor, activity),
			{"subcontractor": subcontractor, "activity": activity, "uom": source.get("unit"), "qty": 0.0, "amount": 0.0, "rate": 0.0},
		)
		qty = flt(source.get("actual_qty"))
		group["qty"] += qty
		group["amount"] += qty * flt(source.get("price_share"))
		group["rate"] = group["rate"] or flt(source.get("price_share"))
		group["uom"] = group["uom"] or source.get("unit")

	existing_rows = list(doc.get("daily_sub_expense") or [])
	if not groups and not any(row.get("source_row") == SUB_INCOME_SOURCE for row in existing_rows):
		return

	by_key = {}
	for row in existing_rows:
		by_key.setdefault(_sub_income_key(row.get("subcontractor"), row.get("activity")), row)
	previous = _previous_sub_income_quantities(doc, SUB_EXPENSE_TABLE)
	result = []
	for key, group in groups.items():
		row = by_key.get(key)
		values = _copy_child_values(row) if row else {}
		rate = flt(group["amount"] / group["qty"], 4) if flt(group["qty"]) else flt(group["rate"])
		values.update(
			{
				"subcontractor": group["subcontractor"],
				"activity": group["activity"],
				"this_period_qty": flt(group["qty"], 4),
				"source_row": SUB_INCOME_SOURCE,
			}
		)
		if rate or values.get("rate") in (None, ""):
			values["rate"] = rate
		if not values.get("uom"):
			values["uom"] = group["uom"]
		if key in previous:
			values["previous_qty"] = previous[key]
		elif values.get("previous_qty") in (None, ""):
			values["previous_qty"] = 0.0
		result.append(values)
	for row in existing_rows:
		key = _sub_income_key(row.get("subcontractor"), row.get("activity"))
		if key in groups or row.get("source_row") == SUB_INCOME_SOURCE:
			continue
		result.append(_copy_child_values(row))
	_set_child_rows(doc, "daily_sub_expense", SUB_EXPENSE_TABLE, result)


def _apply_work_operation(row, operations):
	"""XL-1: when the row's pay item is split into operations, this machine type's operation
	gives the price share and the default standard output. There is no operation to pick on the
	row: the task decides. A machine with no operation on the pay item keeps its price share
	(the whole unit rate by default)."""
	if not (row.get("task") and operations.get(row.task)):
		return
	operation = resolve_operation(operations, row.task, row.get("machinery"))
	if operation is None:
		return
	row.price_share = flt(operation.price_share)
	if not flt(row.get("standard_output")):
		row.standard_output = flt(operation.standard_output)


# Dump trucks (Excel "Basic Eva.", D/Truck rows): the standard output is worked out per trip
# from the hauling distance instead of being a fixed number.
#   distance (km)   = |middle of the dumping section - loading station| x 2 / 1000 + 2 x offset
#   speed (km/hr)   = 5 under 3 km, 10 under 10 km, else 15
#   standard output = capacity / (distance / speed + load and unload time)
TRUCK_CAPACITY_KEYWORDS = (
	("backfill", 10),
	("masonry", 8),
	("cut to fill", 8.4),
	("borrow", 8.4),
	("pipe", 6),
	("rcp", 8),
)
TRUCK_DEFAULT_CAPACITY = 12
HAULING_FIELDS = (
	"loading_station",
	"offset_km",
	"hauling_distance_km",
	"truck_speed_kmh",
	"load_unload_hr",
	"truck_capacity_m3",
)
TRUCK_LOAD_UNLOAD_HR = 0.15
TRUCK_PIPE_LOAD_UNLOAD_HR = 1.5


def is_dump_truck(machinery):
	value = (machinery or "").lower()
	return "dump" in value or "d/truck" in value


def station_metres(value):
	"""A station in metres: "128+000" -> 128000, "128+450.5" -> 128450.5, "128000" -> 128000.
	None when the value is empty or not a station."""
	text = re.sub(r"[^0-9+.]", "", str(value or ""))
	if not text or not re.search(r"\d", text):
		return None
	if "+" in text:
		km, _sep, metres = text.partition("+")
		return flt(km) * 1000 + flt(metres.replace("+", ""))
	return flt(text)


def truck_speed(distance_km):
	if distance_km < 3:
		return 5
	if distance_km < 10:
		return 10
	return 15


def truck_capacity_for(activity):
	value = (activity or "").lower()
	for keyword, capacity in TRUCK_CAPACITY_KEYWORDS:
		if keyword in value:
			return capacity
	return TRUCK_DEFAULT_CAPACITY


def truck_load_unload_for(activity):
	return TRUCK_PIPE_LOAD_UNLOAD_HR if "pipe" in (activity or "").lower() else TRUCK_LOAD_UNLOAD_HR


def _apply_hauling(row, activity=None):
	"""Dump truck rows: hauling distance, speed and the standard output per hour. Capacity and
	load + unload time default from the activity and can be typed. Other machines: cleared."""
	row.is_dump_truck = 1 if is_dump_truck(row.get("machinery")) else 0
	if not row.is_dump_truck:
		for fieldname in HAULING_FIELDS:
			setattr(row, fieldname, None)
		return
	if not flt(row.get("truck_capacity_m3")):
		row.truck_capacity_m3 = truck_capacity_for(activity)
	if not flt(row.get("load_unload_hr")):
		row.load_unload_hr = truck_load_unload_for(activity)
	loading = station_metres(row.get("loading_station"))
	dumping = [station_metres(row.get("station_start")), station_metres(row.get("station_end"))]
	dumping = [metres for metres in dumping if metres is not None]
	if loading is None or not dumping:
		row.hauling_distance_km = 0
		row.truck_speed_kmh = 0
		return
	middle = sum(dumping) / len(dumping)
	row.hauling_distance_km = flt(abs(middle - loading) * 2 / 1000 + 2 * flt(row.get("offset_km")), 3)
	row.truck_speed_kmh = truck_speed(row.hauling_distance_km)
	trip_hr = row.hauling_distance_km / row.truck_speed_kmh + flt(row.load_unload_hr)
	if trip_hr:
		row.standard_output = flt(flt(row.truck_capacity_m3) / trip_hr, 4)


def _machine_key(row, extra_key=None):
	plate = str(row.get("plate_no") or row.get("plate_number") or "").strip()
	if not plate:
		return f"row:{row.get('name') or row.get('idx') or id(row)}"
	return f"{extra_key(row) if extra_key else ''}|{plate}"


def _sync_machine_planned_hours(rows, extra_key=None):
	"""Planned hours are the machine's for the day, not each task's: every row of one plate gets
	the same value (the form copies an edit to all of them; here the largest one wins)."""
	groups = {}
	for row in rows or []:
		groups.setdefault(_machine_key(row, extra_key), []).append(row)
	for group in groups.values():
		hours = max(flt(row.get("planned_hour")) for row in group)
		if hours:
			for row in group:
				row.planned_hour = hours


def _set_machine_availability(rows, availability_field="availability_master_pct", extra_key=None):
	"""Availability and utilization belong to the machine, not to each task it worked on: every
	row of one plate gets the machine's figures for the day (hours summed over its rows, planned
	hours = the machine's planned hours, else the hours it was on site)."""
	groups = {}
	for row in rows or []:
		groups.setdefault(_machine_key(row, extra_key), []).append(row)
	for group in groups.values():
		duration = sum(flt(row.get("duration_hr")) for row in group)
		total = frappe._dict(
			planned_hour=max(flt(row.get("planned_hour")) for row in group),
			operating_hr=sum(flt(row.get("operating_hr")) for row in group),
			idle_hr=sum(flt(row.get("idle_hr")) for row in group),
			mobilization_hr=sum(flt(row.get("mobilization_hr")) for row in group),
		)
		values = _machinery_availability_values(total, duration)
		for row in group:
			setattr(row, availability_field, values["availability_master_pct"])
			row.utilization_pct = values["utilization_pct"]
			row.performance_pct = values["performance_pct"]
			if availability_field == "availability_master_pct":
				row.availability_resource_pct = values["availability_resource_pct"]


def _prepare_machinery_evaluation_row(doc, row, operations=None):
	if not row.get("machinery"):
		frappe.throw(_("Machinery is mandatory in Machinery Evaluation row {0}.").format(row.idx))
	if not frappe.db.exists("Machinery", row.machinery):
		frappe.throw(_("Machinery {0} is not available.").format(row.machinery))
	oid = str(row.get("oid") or "Operational")
	if oid not in ("Operational", "Idle", "Mobilization", "Down"):
		frappe.throw(_("Invalid OID {0} in Machinery Evaluation row {1}.").format(oid, row.idx))
	if oid != "Operational" and row.get("task"):
		row.task = None
	_apply_work_operation(row, operations or {})
	if oid == "Operational" and not row.get("task"):
		frappe.throw(_("Task is mandatory for Operational Machinery Evaluation row {0}.").format(row.idx))
	if row.get("task"):
		task_meta = frappe.db.get_value(
			"Task", row.task, ["name", "subject", "custom_unit", "custom_unit_rate"], as_dict=True
		)
		if not task_meta:
			frappe.throw(_("Task {0} is not available.").format(row.task))
		if row.get("unit") in (None, ""):
			row.unit = task_meta.get("custom_unit")
		if row.get("price_share") in (None, ""):
			row.price_share = task_meta.get("custom_unit_rate")
	_apply_hauling(row, task_meta.get("subject") if row.get("task") else None)
	if row.get("plate_no"):
		if not frappe.db.exists("Equipment Master", row.plate_no):
			frappe.throw(_("Plate Number {0} is not available in Equipment Master.").format(row.plate_no))
		equipment = frappe.db.get_value(
			"Equipment Master",
			row.plate_no,
			["ownership_type", "plate_number"],
			as_dict=True,
		) or {}
		row.plate_number = equipment.get("plate_number") or ""
		if not row.get("ownership"):
			row.ownership = equipment.get("ownership_type")
	if not row.get("start_time") or not row.get("end_time"):
		frappe.throw(_("Start Time and End Time are mandatory in Machinery Evaluation row {0}.").format(row.idx))
	if oid == "Idle" and not row.get("idle_reason"):
		frappe.throw(_("Idle Reason is mandatory in Machinery Evaluation row {0}.").format(row.idx))
	if oid == "Down" and not row.get("down_reason"):
		frappe.throw(_("Down Reason is mandatory in Machinery Evaluation row {0}.").format(row.idx))
	if flt(row.get("actual_qty")) < 0 or flt(row.get("planned_hour")) < 0 or flt(row.get("standard_output")) < 0:
		frappe.throw(_("Quantities, planned hours and standard output cannot be negative in Machinery Evaluation row {0}.").format(row.idx))
	_calculate_machinery_evaluation_row(row)


def executed_equivalent_qty(row, rate):
	"""Pay item qty one Work Evaluation row stands for: actual qty × price share ÷ unit rate.
	Without a unit rate (or price share) the actual qty counts in full."""
	qty = flt(row.get("actual_qty"))
	share = row.get("price_share")
	if not flt(rate) or share in (None, ""):
		return qty
	return qty * flt(share) / flt(rate)


def _build_physical_progress_from_machinery_evaluation(doc):
	"""Feed executed qty from Work Evaluation into Physical Progress (DM-1, XL-1).

	Each machine records only its own output on its operation, so the quantities are
	added up and weighted by price share:

		executed qty = Σ (actual qty × price share) ÷ pay item unit rate

	A pay item without operations has price share = unit rate on every row, so this is
	the plain sum. Support machines (price share 0) add nothing. Rows for other tasks
	(seeded plan, manual entries) and planned qty / rate on existing rows are kept.
	"""
	evaluation_rows = [row for row in (doc.get("daily_machinery_evaluation") or []) if row.get("task")]
	# Subcontractor machines count like our own at the pay item's rate (revenue_rate), whatever
	# we pay the subcontractor (that goes to Sub Expense).
	sub_rows = [
		frappe._dict(task=row.task, unit=row.get("unit"), actual_qty=row.get("actual_qty"), price_share=row.get("revenue_rate"))
		for row in (doc.get("daily_sub_work_evaluation") or [])
		if row.get("task") and str(row.get("oid") or "Operational") == "Operational"
	]
	evaluation_rows = evaluation_rows + sub_rows
	if not evaluation_rows:
		return
	rates = {
		row.name: flt(row.custom_unit_rate)
		for row in frappe.get_all(
			"Task",
			filters={"name": ("in", list({row.task for row in evaluation_rows}))},
			fields=["name", "custom_unit_rate"],
		)
	}
	grouped = {}
	for row in evaluation_rows:
		task = row.get("task")
		group = grouped.setdefault(task, {"actual_qty": 0.0, "uom": None})
		group["actual_qty"] += executed_equivalent_qty(row, rates.get(task))
		group["uom"] = group["uom"] or row.get("unit")

	existing = {}
	for row in doc.get("daily_progress") or []:
		if row.get("task") and row.get("task") not in existing:
			existing[row.get("task")] = row

	for task, group in grouped.items():
		row = existing.get(task)
		if row is None:
			row = doc.append("daily_progress", {"task": task})
			existing[task] = row
		row.executed_qty = flt(group["actual_qty"], 4)
		if not row.get("uom"):
			row.uom = group["uom"]


def _refresh_previous(doc):
	"""DM-2: recompute "previous" values from earlier submitted reports on every draft
	save and once more at submit, so they never freeze at a stale first-save value.
	After submit (update after submit, cancel) they are left as they were.
	Direct calls (tests, previews) without a save action keep any preset values.
	"""
	return cint(doc.docstatus) < 2 and getattr(doc, "_action", None) in ("save", "submit")


def _calculate_source_rows(doc):
	refresh = _refresh_previous(doc)
	progress_previous = _previous_values(
		doc.project, doc.report_date, PROGRESS_TABLE, "task", {"previous_qty": "executed_qty"}, doc.name
	)
	equipment_previous = _previous_values(
		doc.project,
		doc.report_date,
		EQUIPMENT_TABLE,
		"plate_no",
		{
			"previous_operational_hr": "actual_oh",
			"previous_idle_hr": "total_idle_hr",
			"previous_down_hr": "total_down_hr",
			"previous_mobilization_hr": "mobilization_hr",
		},
		doc.name,
	)
	fuel_previous = _previous_values(
		doc.project,
		doc.report_date,
		FUEL_TABLE,
		"plate_no",
		{"previous_qty": "quantity", "previous_amount": "amount"},
		doc.name,
	)
	manpower_previous = _previous_values(
		doc.project,
		doc.report_date,
		MANPOWER_TABLE,
		"labor",
		{"qty_previous": "quantity", "previous_expense": "this_period_expense"},
		doc.name,
	)
	material_previous = _previous_values(
		doc.project,
		doc.report_date,
		MATERIAL_TABLE,
		"material",
		{"previous_consumption_amount": "consumption_amount"},
		doc.name,
	)
	service_previous = _previous_values(
		doc.project,
		doc.report_date,
		SERVICE_TABLE,
		"description",
		{"qty_previous": "qty_this_period"},
		doc.name,
	)
	subcontract_previous = _previous_values(
		doc.project,
		doc.report_date,
		SUBCONTRACT_TABLE,
		"contractor",
		{"qty_previous": "qty_this_period", "previous_amount": "current_amount"},
		doc.name,
	)

	_sync_machine_planned_hours(doc.daily_machinery_evaluation)
	_sync_machine_planned_hours(doc.get("daily_sub_work_evaluation"), lambda row: row.get("subcontractor") or "")
	operations = task_operations([row.get("task") for row in doc.daily_machinery_evaluation or []])
	for row in doc.daily_machinery_evaluation or []:
		_prepare_machinery_evaluation_row(doc, row, operations)
	sub_rows = doc.get("daily_sub_work_evaluation") or []
	sub_tasks = _task_values(
		[row.get("task") for row in sub_rows], ["subject", "custom_unit", "custom_unit_rate"]
	)
	sub_operations = task_operations([row.get("task") for row in sub_rows])
	for row in sub_rows:
		task = row.get("task")
		if task:
			task_meta = sub_tasks.get(task) or {}
			row.activity = row.get("activity") or task_meta.get("subject") or task
			row.unit = row.get("unit") or task_meta.get("custom_unit")
		row.revenue_rate = sub_revenue_rate(row, sub_tasks, sub_operations)
		_calculate_sub_work_evaluation_row(row)
	_set_machine_availability(doc.daily_machinery_evaluation, "availability_master_pct")
	_set_machine_availability(
		doc.get("daily_sub_work_evaluation"), "availability_pct", lambda row: row.get("subcontractor") or ""
	)
	_build_oid_rows(doc)
	_merge_oid_hours_into_equipment(doc)
	_build_physical_progress_from_machinery_evaluation(doc)
	_build_sub_income_from_sub_work_evaluation(doc)
	_build_sub_expense_from_sub_work_evaluation(doc)

	progress_meta = _task_values(
		[row.task for row in doc.daily_progress or []],
		[
			"subject",
			"custom_pay_item_no",
			"custom_unit",
			"custom_unit_rate",
			"custom_contract_qty",
			"custom_todate_exexuted_qty",
		],
	)
	bills = _task_bills([row.task for row in doc.daily_progress or []])
	for row in doc.daily_progress or []:
		task_meta = progress_meta.get(row.task) or {}
		bill = bills.get(row.task)
		row.bill_no = (bill and bill.bill_no) or row.bill_no or _bill_no_from_pay_item(
			task_meta.get("custom_pay_item_no")
		)
		row.pay_item = row.pay_item or row.task
		row.activity = row.activity or task_meta.get("subject") or row.task
		row.uom = row.uom or task_meta.get("custom_unit")
		if row.rate in (None, ""):
			row.rate = task_meta.get("custom_unit_rate")
		contract = row.contract_qty if row.contract_qty not in (None, "") else task_meta.get("custom_contract_qty")
		row.contract_qty = flt(contract)
		row.revised_qty = flt(row.revised_qty) or flt(contract)
		if refresh or row.previous_executed_qty in (None, ""):
			row.previous_executed_qty = flt(
				(progress_previous.get(row.task) or {}).get("previous_qty")
			) or flt(task_meta.get("custom_todate_exexuted_qty"))
		if flt(row.planned_qty) < 0 or flt(row.executed_qty) < 0:
			frappe.throw(_("Planned and Executed quantities cannot be negative."))
		_calculate_progress_row(row)

	for row in doc.daily_equipment or []:
		if not row.plate_no:
			frappe.throw(_("Plate Number is mandatory in Daily Equipment row {0}.").format(row.idx))
		if not frappe.db.exists("Equipment Master", row.plate_no):
			frappe.throw(
				_("Plate Number {0} is not available in Equipment Master.").format(row.plate_no)
			)
		meta = _equipment_defaults(row.plate_no)
		row.equipment = meta.get("equipment") or row.equipment
		row.ownership = meta.get("ownership") or row.ownership
		row.use_type = row.use_type or meta.get("use_type")
		row.equipment_group = meta.get("equipment_group") or row.equipment_group
		row.subgroup = meta.get("subgroup") or row.subgroup
		previous = equipment_previous.get(row.plate_no) or {}
		for target, source in {
			"previous_operational_hr": "previous_operational_hr",
			"previous_idle_hr": "previous_idle_hr",
			"previous_down_hr": "previous_down_hr",
			"previous_mobilization_hr": "previous_mobilization_hr",
		}.items():
			if refresh or row.get(target) in (None, ""):
				row.set(target, flt(previous.get(source)))
		_calculate_equipment_row(row)

	fuel_last = _last_fuel_readings(doc)
	oid_hours = {row.plate_no: flt(row.actual_oh) for row in doc.get("daily_oid") or [] if row.get("plate_no")}
	for row in doc.daily_fuel or []:
		if not row.plate_no:
			frappe.throw(_("Plate Number is mandatory in Daily Fuel row {0}.").format(row.idx))
		if not frappe.db.exists("Equipment Master", row.plate_no):
			frappe.throw(
				_("Plate Number {0} is not available in Equipment Master.").format(row.plate_no)
			)
		meta = _equipment_defaults(row.plate_no)
		row.equipment = meta.get("equipment") or row.equipment
		row.ownership = meta.get("ownership") or row.ownership or "Own"
		row.use_type = row.use_type or meta.get("use_type") or "Direct"
		row.equipment_group = meta.get("equipment_group") or row.equipment_group
		row.subgroup = meta.get("subgroup") or row.subgroup
		previous = fuel_previous.get(row.plate_no) or {}
		if refresh or row.get("previous_qty") in (None, ""):
			row.previous_qty = flt(previous.get("previous_qty"))
		if refresh or row.get("previous_amount") in (None, ""):
			row.previous_amount = flt(previous.get("previous_amount"))
		_fill_fuel_defaults(row, fuel_last.get(row.plate_no) or {}, oid_hours.get(row.plate_no))
		_calculate_fuel_row(row)

	for row in doc.daily_manpower or []:
		if not row.labor:
			frappe.throw(_("Manpower is mandatory in Daily Manpower row {0}.").format(row.idx))
		if not frappe.db.exists("Manpower", row.labor):
			frappe.throw(_("Manpower {0} is not available.").format(row.labor))
		row.description = row.labor
		previous = manpower_previous.get(row.labor) or {}
		if refresh or row.get("qty_previous") in (None, ""):
			row.qty_previous = flt(previous.get("qty_previous"))
		if refresh or row.get("previous_expense") in (None, ""):
			row.previous_expense = flt(previous.get("previous_expense"))
		_calculate_manpower_row(row)

	for row in doc.daily_material or []:
		if row.item_code and not frappe.db.exists("Item", row.item_code):
			frappe.throw(_("Item {0} is not available.").format(row.item_code))
		meta = frappe.db.get_value("Material", row.material, ["item", "uom"], as_dict=True) or {}
		item_meta = frappe.db.get_value(
			"Item", row.item_code, ["item_name", "stock_uom"], as_dict=True
		) or {}
		row.description = row.description or meta.get("item") or item_meta.get("item_name")
		row.unit = row.unit or meta.get("uom") or item_meta.get("stock_uom")
		previous = material_previous.get(row.material) or {}
		if refresh or row.get("previous_consumption_amount") in (None, ""):
			row.previous_consumption_amount = flt(previous.get("previous_consumption_amount"))
		_calculate_material_row(row)

	for row in doc.daily_service or []:
		previous = service_previous.get(row.description) or {}
		if refresh or row.get("qty_previous") in (None, ""):
			row.qty_previous = flt(previous.get("qty_previous"))
		_calculate_service_row(row)

	for row in doc.daily_subcontract or []:
		previous = subcontract_previous.get(row.contractor) or {}
		if refresh or row.get("qty_previous") in (None, ""):
			row.qty_previous = flt(previous.get("qty_previous"))
		if refresh or row.get("previous_amount") in (None, ""):
			row.previous_amount = flt(previous.get("previous_amount"))
		_calculate_subcontract_row(row)

	for row in doc.get("daily_sub_income") or []:
		_calculate_sub_amount_row(row)
	for row in doc.get("daily_st_sub_expense") or []:
		_calculate_sub_amount_row(row)
	for row in doc.get("daily_sub_expense") or []:
		_calculate_sub_amount_row(row, True)


def _calculate_progress_row(row):
	planned = flt(row.get("planned_qty"))
	executed = flt(row.get("executed_qty"))
	rate = flt(row.get("rate"))
	contract = flt(row.get("contract_qty")) or flt(row.get("revised_qty"))
	previous = flt(row.get("previous_executed_qty"))
	to_date = flt(previous + executed, 4)
	row.planned_amount = flt(planned * rate, 2)
	row.executed_amount = flt(executed * rate, 2)
	row.previous_amount = flt(previous * rate, 2)
	row.to_date_amount = flt(to_date * rate, 2)
	row.to_date_executed_qty = to_date
	row.accomplishment_pct = _pct(executed, planned)
	row.to_date_pct = _pct(to_date, contract)
	row.planned_variance_pct = _pct(executed - planned, planned)
	row.contract_variance_pct = _pct(to_date - contract, contract)
	return row


def _calculate_equipment_row(row):
	idle_fields = ["idle_fl", "idle_ad", "idle_op", "idle_ed", "idle_wc", "idle_lc", "idle_su"]
	down_fields = ["down_wp", "down_rp", "down_ds", "down_ur"]
	total_idle = flt(sum(flt(row.get(field)) for field in idle_fields), 2)
	total_down = flt(sum(flt(row.get(field)) for field in down_fields), 2)
	payable_value = row.get("payable_idle_hr")
	payable_idle = flt(payable_value) if payable_value not in (None, "") else total_idle
	operational_rate = flt(row.get("rental_rate_op"))
	idle_rate = flt(row.get("rental_rate_idle")) or operational_rate
	actual_oh = flt(row.get("actual_oh"))
	mobilization = flt(row.get("mobilization_hr"))

	row.total_idle_hr = total_idle
	row.total_down_hr = total_down
	row.payable_idle_hr = flt(payable_idle, 2)
	row.non_payable_idle_hr = flt(max(total_idle - flt(payable_idle), 0), 2)
	row.to_date_operational_hr = flt(flt(row.get("previous_operational_hr")) + actual_oh, 2)
	row.to_date_idle_hr = flt(flt(row.get("previous_idle_hr")) + total_idle, 2)
	row.to_date_down_hr = flt(flt(row.get("previous_down_hr")) + total_down, 2)
	row.to_date_mobilization_hr = flt(flt(row.get("previous_mobilization_hr")) + mobilization, 2)
	row.rental_expense_op = flt(actual_oh * operational_rate, 2)
	row.rental_expense_idle = flt(flt(payable_idle) * idle_rate, 2)
	row.total_rental_expense = flt(
		flt(row.rental_expense_op) + flt(row.rental_expense_idle) + flt(mobilization * operational_rate),
		2,
	)
	return row


FUEL_UOM = "Litre"
KM_GROUPS = ("Light Vehicle", "Trucks")


def _last_fuel_readings(doc):
	"""Per plate, the readings of the latest earlier submitted report: the current reading becomes
	today's previous reading, and the standard rate, reading type and unit price carry over."""
	if not doc.project or not doc.report_date:
		return {}
	rows = frappe.db.sql(
		"""
		select f.plate_no, f.current_engine_hr, f.standard_rate, f.reading_type, f.unit_price
		from `tabDaily Monitoring Fuel` f
		join `tabDaily Monitoring` dm on dm.name = f.parent
		where f.parenttype = 'Daily Monitoring' and dm.docstatus = 1 and dm.project = %(project)s
			and dm.report_date < %(date)s and dm.name != %(name)s and ifnull(f.plate_no, '') != ''
		order by dm.report_date desc, dm.creation desc, f.idx desc
		""",
		{"project": doc.project, "date": doc.report_date, "name": doc.name or ""},
		as_dict=True,
	)
	last = {}
	for row in rows:
		last.setdefault(row.plate_no, row)
	return last


def _fill_fuel_defaults(row, last, operating_hours=None):
	"""Litre as the unit, the reading type by equipment group, the previous reading and standard
	rate from the last report, and the plate's operating hours when no hour readings are typed."""
	if not row.get("unit") and frappe.db.exists("UOM", FUEL_UOM):
		row.unit = FUEL_UOM
	if not row.get("reading_type"):
		row.reading_type = last.get("reading_type") or ("Km" if row.get("equipment_group") in KM_GROUPS else "Hour")
	if not flt(row.get("previous_engine_hr")) and flt(last.get("current_engine_hr")):
		row.previous_engine_hr = flt(last.get("current_engine_hr"))
	if not flt(row.get("standard_rate")) and flt(last.get("standard_rate")):
		row.standard_rate = flt(last.get("standard_rate"))
	if not flt(row.get("unit_price")) and flt(last.get("unit_price")):
		row.unit_price = flt(last.get("unit_price"))
	has_readings = flt(row.get("current_engine_hr")) or flt(row.get("previous_engine_hr"))
	if row.reading_type != "Km" and not has_readings and not flt(row.get("traveling_hr")) and operating_hours:
		row.traveling_hr = flt(operating_hours, 4)


def _calculate_fuel_row(row):
	"""Excel "Fuel Eva": C = current - previous reading, F = expected fuel, G = actual rate,
	H = discrepancy. Hour rows: rate in Lit/Hr, F = D x C. Km rows: rate in Km/Lit, F = C / D."""
	previous = flt(row.get("previous_engine_hr"))
	current = flt(row.get("current_engine_hr"))
	if current >= previous and current:
		row.traveling_hr = flt(current - previous, 4)
	traveling = flt(row.get("traveling_hr"))
	standard = flt(row.get("standard_rate"))
	actual_fuel = flt(row.get("actual_fuel"))
	by_km = row.get("reading_type") == "Km"
	if by_km:
		expected = flt(traveling / standard, 4) if standard else 0.0
	else:
		expected = flt(standard * traveling, 4)
	quantity_value = row.get("quantity")
	quantity = flt(quantity_value) if quantity_value not in (None, "") else actual_fuel
	previous_qty = flt(row.get("previous_qty"))
	previous_amount = flt(row.get("previous_amount"))
	current_amount = flt(quantity * flt(row.get("unit_price")), 2)

	row.expected_fuel = expected
	if by_km:
		row.actual_hourly_consumption = flt(traveling / actual_fuel, 4) if actual_fuel else 0.0
	else:
		row.actual_hourly_consumption = flt(actual_fuel / traveling, 4) if traveling else 0.0
	row.fuel_discrepancy_pct = _pct(actual_fuel - expected, expected)
	row.quantity = flt(quantity, 4)
	row.amount = current_amount
	row.to_date_qty = flt(previous_qty + flt(row.quantity), 4)
	row.to_date_amount = flt(previous_amount + current_amount, 2)
	return row


def _calculate_manpower_row(row):
	quantity = flt(row.get("quantity"))
	salary = flt(row.get("daily_salary"))
	overtime_amount = flt(
		(
			flt(row.get("normal_overtime")) * 1.5
			+ flt(row.get("sunday_overtime")) * 2
			+ flt(row.get("holiday_overtime")) * 2.5
		)
		* salary
		/ 8,
		2,
	)
	gross = flt(salary * quantity + overtime_amount + flt(row.get("pension")) * quantity, 2)
	expense_value = row.get("this_period_expense")
	current_expense = flt(expense_value) if expense_value not in (None, "") else gross
	previous_expense = flt(row.get("previous_expense"))

	row.gross_salary = gross
	row.this_period_expense = flt(current_expense, 2)
	row.qty_to_date = flt(flt(row.get("qty_previous")) + quantity, 4)
	row.to_date_expense = flt(previous_expense + flt(current_expense), 2)
	return row


def _calculate_material_row(row):
	previous_balance = flt(row.get("previous_balance"))
	delivery = flt(row.get("delivery_qty"))
	consumed = flt(row.get("consumed_qty"))
	transfer_out = flt(row.get("transfer_out_qty"))
	unit_price = flt(row.get("unit_price"))
	standard = flt(row.get("standard_consumption"))
	executed = flt(row.get("executed_qty"))
	consumption = flt(row.get("consumption_qty"))
	expected = flt(standard * executed, 4)
	difference = flt(consumption - expected, 4)

	row.current_balance = flt(previous_balance + delivery - consumed - transfer_out, 4)
	row.consumption_amount = flt(consumed * unit_price, 2)
	row.to_date_consumption_amount = flt(
		flt(row.get("previous_consumption_amount")) + flt(row.consumption_amount), 2
	)
	row.expected_qty = expected
	row.difference_qty = difference
	row.difference_pct = _pct(difference, expected)
	row.difference_amount = flt(difference * unit_price, 2)
	return row


def _calculate_service_row(row):
	previous_qty = flt(row.get("qty_previous"))
	current_qty = flt(row.get("qty_this_period"))
	rate = flt(row.get("rate"))
	row.qty_to_date = flt(previous_qty + current_qty, 4)
	row.amount_previous = flt(previous_qty * rate, 2)
	row.amount_this_period = flt(current_qty * rate, 2)
	row.amount_to_date = flt(flt(row.amount_previous) + flt(row.amount_this_period), 2)
	return row


def _calculate_subcontract_row(row):
	previous_qty = flt(row.get("qty_previous"))
	current_qty = flt(row.get("qty_this_period"))
	rate = flt(row.get("rate"))
	previous_amount = flt(row.get("previous_amount"))
	current_amount = flt(current_qty * rate, 2)
	row.qty_to_date = flt(previous_qty + current_qty, 4)
	row.current_amount = current_amount
	row.to_date_amount = flt(previous_amount + current_amount, 2)
	return row


def _with_previous(previous, row):
	"""DM-5: structure income history. Previous qty / amount come from earlier submitted reports
	(keyed by task); to date = previous + today; execution % on the to-date qty."""
	previous = previous or {}
	row["previous_qty"] = flt(previous.get("previous_qty"))
	row["previous_amount"] = flt(previous.get("previous_amount"), 2)
	row["to_date_qty"] = flt(row["previous_qty"] + flt(row.get("current_executed_qty")), 4)
	row["to_date_amount"] = flt(row["previous_amount"] + flt(row.get("current_amount")), 2)
	row["execution_pct"] = _pct(row["to_date_qty"], row.get("contract_qty"))
	return row


def _build_detail_revenue(doc):
	rows = []
	structure_bills = _task_bills([source.task for source in doc.get("daily_structure_income") or []])
	for source in doc.daily_progress or []:
		rate = flt(source.get("rate"))
		contract_qty = flt(source.get("contract_qty"))
		rows.append(
			{
				"source_row": source.name,
				"bill_no": source.bill_no or "Bill 1",
				"pay_item": source.pay_item,
				"activity": source.activity,
				"uom": source.uom,
				"contract_qty": contract_qty,
				"rate": rate,
				"contract_amount": flt(contract_qty * rate, 2),
				"previous_qty": flt(source.previous_executed_qty),
				"current_planned_qty": flt(source.planned_qty),
				"current_executed_qty": flt(source.executed_qty),
				"to_date_qty": flt(source.to_date_executed_qty),
				"previous_amount": flt(source.previous_amount),
				"current_amount": flt(source.executed_amount),
				"to_date_amount": flt(source.to_date_amount),
				"execution_pct": flt(source.to_date_pct),
			}
		)
	structure_previous = {
		table: _previous_values(
			doc.project, doc.report_date, table, "task",
			{"previous_qty": "executed_qty", "previous_amount": "amount"}, doc.name,
		)
		for table in (STRUCTURE_INCOME_TABLE, STRUCTURE_INCOME_SUB_TABLE)
	}
	for source in doc.get("daily_structure_income") or []:
		rate = flt(source.get("rate"))
		contract_qty = flt(source.get("contract_qty"))
		executed_qty = flt(source.get("executed_qty"))
		current_amount = flt(executed_qty * rate, 2)
		rows.append(
			_with_previous(
				structure_previous[STRUCTURE_INCOME_TABLE].get(source.task),
				{
				"source_row": source.name,
				"bill_no": (structure_bills.get(source.task) or {}).get("bill_no") or "Bill 6",
				"pay_item": source.task,
				"activity": source.activity or source.task,
				"uom": source.uom,
				"contract_qty": contract_qty,
				"rate": rate,
				"contract_amount": flt(contract_qty * rate, 2),
				"previous_qty": 0.0,
				"current_planned_qty": 0.0,
				"current_executed_qty": executed_qty,
				"to_date_qty": executed_qty,
				"previous_amount": 0.0,
				"current_amount": current_amount,
				"to_date_amount": current_amount,
				"execution_pct": _pct(executed_qty, contract_qty),
				},
			)
		)
	for source in doc.get("daily_structure_income_sub") or []:
		rate = flt(source.get("rate"))
		contract_qty = flt(source.get("contract_qty"))
		executed_qty = flt(source.get("executed_qty"))
		current_amount = flt(executed_qty * rate, 2)
		rows.append(
			_with_previous(
				structure_previous[STRUCTURE_INCOME_SUB_TABLE].get(source.task),
				{
				"source_row": source.name,
				"bill_no": "Bill 7",
				"pay_item": source.task,
				"activity": source.activity or source.task,
				"uom": source.uom,
				"contract_qty": contract_qty,
				"rate": rate,
				"contract_amount": flt(contract_qty * rate, 2),
				"previous_qty": 0.0,
				"current_planned_qty": 0.0,
				"current_executed_qty": executed_qty,
				"to_date_qty": executed_qty,
				"previous_amount": 0.0,
				"current_amount": current_amount,
				"to_date_amount": current_amount,
				"execution_pct": _pct(executed_qty, contract_qty),
				},
			)
		)
	for source in doc.get("daily_sub_income") or []:
		rate = flt(source.get("rate"))
		previous_qty = flt(source.get("previous_qty"))
		current_qty = flt(source.get("this_period_qty"))
		to_date_qty = flt(previous_qty + current_qty, 4)
		rows.append(
			{
				"source_row": source.name,
				"bill_no": "Bill 8",
				"pay_item": source.subcontractor,
				"activity": source.activity or source.subcontractor,
				"uom": source.uom,
				"contract_qty": 0.0,
				"rate": rate,
				"contract_amount": 0.0,
				"previous_qty": previous_qty,
				"current_planned_qty": 0.0,
				"current_executed_qty": current_qty,
				"to_date_qty": to_date_qty,
				"previous_amount": flt(source.get("previous_amount")),
				"current_amount": flt(source.get("current_amount")),
				"to_date_amount": flt(source.get("to_date_amount")),
				"execution_pct": 0.0,
			}
		)
	total = flt(sum(flt(row.get("current_amount")) for row in rows), 2)
	for row in rows:
		row["revenue_share_pct"] = _pct(row.get("current_amount"), total)
	_set_child_rows(doc, "detail_revenue", DETAIL_REVENUE_TABLE, rows)


def _build_detail_expense(doc):
	spec = [
		("1", "Labor Expense", "Labor", "Manpower Cost Report", "Section"),
		("1.1", "Direct Cost", "Labor", "Manpower Cost Report", "Section"),
		("1.1.1", "Salary with Pension", "Labor", "Manpower Cost Report", "Detail"),
		("1.1.2", "Overtime", "Labor", "Manpower Cost Report", "Detail"),
		("1.1.3", "Incentive", "Labor", "Manpower Cost Report", "Detail"),
		("1.2", "Indirect Cost", "Labor", "Manpower Cost Report", "Section"),
		("1.2.1", "Salary with Pension", "Labor", "Manpower Cost Report", "Detail"),
		("1.2.2", "Overtime", "Labor", "Manpower Cost Report", "Detail"),
		("1.2.3", "Incentive", "Labor", "Manpower Cost Report", "Detail"),
		("2", "Equipment Cost", "Equipment", "Equipment Exp.", "Section"),
		("2.1", "Direct Cost", "Equipment", "Equipment Exp.", "Section"),
		("2.1.1", "Own", "Equipment", "Equipment Exp.", "Detail"),
		("2.1.2", "Rental", "Equipment", "Equipment Exp.", "Detail"),
		("2.2", " Indirect Cost", "Equipment", "Equipment Exp.", "Section"),
		("2.2.1", "Own ", "Equipment", "Equipment Exp.", "Detail"),
		("2.2.2", "Rental", "Equipment", "Equipment Exp.", "Detail"),
		("3", "Fuel Cost", "Fuel", "Fuel. Exp.", "Section"),
		("3.1", "Direct  Fuel Cost", "Fuel", "Fuel. Exp.", "Section"),
		("3.1.1", "Own", "Fuel", "Fuel. Exp.", "Detail"),
		("3.1.2", "Rental", "Fuel", "Fuel. Exp.", "Detail"),
		("3.2", "Indirect Fuel Cost", "Fuel", "Fuel. Exp.", "Section"),
		("3.2.1", "Own", "Fuel", "Fuel. Exp.", "Detail"),
		("3.2.2", "Rental", "Fuel", "Fuel. Exp.", "Detail"),
		("4", "Lubricant  Cost (Own)", "Material", "Material cost report", "Section"),
		("4.1", "Direct  Lubricant Cost", "Material", "Material cost report", "Detail"),
		("4.2", " Indirect Lubricant Cost", "Material", "Material cost report", "Detail"),
		("5", "Construction Material Cost", "Material", "Material cost report", "Section"),
		("5.1", "Direct Cost", "Material", "Material cost report", "Detail"),
		("5.2", "Indirect Cost", "Material", "Material cost report", "Detail"),
		("6", "Spare Part (Direct)", "Material", "Material cost report", "Section"),
		("6.1", "Direct Cost", "Material", "Material cost report", "Detail"),
		("6.2", "Indirect Cost", "Material", "Material cost report", "Detail"),
		("7", "Consultancy Service (Indirect)", "Service", "Service & Other Costs", "Section"),
		("7.1", "Accommodation", "Service", "Service & Other Costs", "Detail"),
		("7.2", "Over time", "Service", "Service & Other Costs", "Detail"),
		("7.3", "House and/or Office Rent", "Service", "Service & Other Costs", "Detail"),
		("7.4", "Mobile Card", "Service", "Service & Other Costs", "Detail"),
		("7.5", "Car Purchasing Expense", "Service", "Service & Other Costs", "Detail"),
		("8", "Senior Staff's Service (Indirect)", "Service", "Service & Other Costs", "Section"),
		("8.1", "Accommodation", "Service", "Service & Other Costs", "Detail"),
		("8.2", "House and/or Office Rent", "Service", "Service & Other Costs", "Detail"),
		("8.3", "Mobile Card", "Service", "Service & Other Costs", "Detail"),
		("9", "Miscellaneous  Expense ", "Service", "Service & Other Costs", "Detail"),
		("10", "Sub contractors expense", "Subcontract", "Subcontract Expense", "Section"),
		("10.1", "Direct Cost", "Subcontract", "Subcontract Expense", "Detail"),
		("10.2", "Indirect Cost", "Subcontract", "Subcontract Expense", "Detail"),
		("11", "Overhead expense (Indirect)", "Overhead", "Detail Expense", "Detail"),
	]

	leaves = {
		item[0]: [0.0, 0.0, 0.0]
		for item in spec
		if item[4] == "Detail"
	}

	def add_amount(key, values):
		target = leaves.setdefault(key, [0.0, 0.0, 0.0])
		for index in range(3):
			target[index] = flt(target[index] + flt(values[index]), 2)

	def row_text(row):
		return " ".join(
			str(row.get(field) or "")
			for field in (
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
			)
		).lower()

	for row in _child_rows(doc, MANPOWER_TABLE):
		group = (
			"1.2"
			if row.get("employee_type") == "Employee" or "indirect" in row_text(row)
			else "1.1"
		)
		salary = flt(row.get("daily_salary"))
		quantity = flt(row.get("quantity"))
		overtime = flt(
			(
				flt(row.get("normal_overtime")) * 1.5
				+ flt(row.get("sunday_overtime")) * 2
				+ flt(row.get("holiday_overtime")) * 2.5
			)
			* salary
			/ 8,
			2,
		)
		current = flt(row.get("this_period_expense"))
		salary_amount = flt(max(current - overtime, 0), 2)
		previous = flt(row.get("previous_expense"))
		add_amount(f"{group}.1", [previous, salary_amount, flt(previous + salary_amount, 2)])
		add_amount(f"{group}.2", [0, overtime, overtime])

	for row in _child_rows(doc, EQUIPMENT_TABLE):
		group = "2.2" if "indirect" in row_text(row) else "2.1"
		kind = "2" if "rental" in row_text(row) else "1"
		operational_rate = flt(row.get("rental_rate_op"))
		idle_rate = flt(row.get("rental_rate_idle")) or operational_rate
		previous = flt(
			flt(row.get("previous_operational_hr")) * operational_rate
			+ flt(row.get("previous_idle_hr")) * idle_rate
			+ flt(row.get("previous_mobilization_hr")) * operational_rate,
			2,
		)
		current = flt(row.get("total_rental_expense"))
		add_amount(f"{group}.{kind}", [previous, current, flt(previous + current, 2)])

	for row in _child_rows(doc, FUEL_TABLE):
		indirect = row.get("use_type") == "Indirect" or "indirect" in row_text(row)
		rental = row.get("ownership") == "Rental" or "rental" in row_text(row)
		group = "3.2" if indirect else "3.1"
		kind = "2" if rental else "1"
		previous = flt(row.get("previous_amount"))
		current = flt(row.get("amount"))
		to_date = flt(row.get("to_date_amount"), 2) or flt(previous + current, 2)
		add_amount(f"{group}.{kind}", [previous, current, to_date])

	for row in _child_rows(doc, MATERIAL_TABLE):
		text = row_text(row)
		indirect = "indirect" in text
		if "lubricant" in text:
			key = "4.2" if indirect else "4.1"
		elif "spare" in text:
			key = "6.2" if indirect else "6.1"
		elif "misc" in text or "other" in text:
			key = "9"
		elif "construction" in text or "material" in text:
			key = "5.2" if indirect else "5.1"
		else:
			key = "9"
		previous = flt(row.get("previous_consumption_amount"))
		current = flt(row.get("consumption_amount"))
		to_date = flt(row.get("to_date_consumption_amount"), 2) or flt(previous + current, 2)
		add_amount(key, [previous, current, to_date])

	for row in _child_rows(doc, SERVICE_TABLE):
		text = row_text(row)
		if "senior" in text:
			group = "8"
			if "accommod" in text:
				key = "8.1"
			elif "rent" in text:
				key = "8.2"
			elif "mobile" in text:
				key = "8.3"
			else:
				key = "8.1"
		elif "consult" in text:
			group = "7"
			if "accommod" in text:
				key = "7.1"
			elif "over time" in text or "overtime" in text:
				key = "7.2"
			elif "rent" in text:
				key = "7.3"
			elif "mobile" in text:
				key = "7.4"
			elif "car" in text:
				key = "7.5"
			else:
				key = "7.1"
		else:
			key = "9"
		previous = flt(row.get("amount_previous"))
		current = flt(row.get("amount_this_period"))
		to_date = flt(row.get("amount_to_date"), 2) or flt(previous + current, 2)
		add_amount(key, [previous, current, to_date])

	for row in _child_rows(doc, SUBCONTRACT_TABLE):
		key = "10.2" if "indirect" in row_text(row) else "10.1"
		previous = flt(row.get("previous_amount"))
		current = flt(row.get("current_amount"))
		to_date = flt(row.get("to_date_amount"), 2) or flt(previous + current, 2)
		add_amount(key, [previous, current, to_date])

	for row in _child_rows(doc, ST_SUB_EXPENSE_TABLE):
		key = "10.2" if "indirect" in row_text(row) else "10.1"
		add_amount(
			key,
			[
				flt(row.get("previous_amount")),
				flt(row.get("current_amount")),
				flt(row.get("to_date_amount")),
			],
		)

	for row in _child_rows(doc, SUB_EXPENSE_TABLE):
		key = "10.2" if "indirect" in row_text(row) else "10.1"
		add_amount(
			key,
			[
				flt(row.get("net_previous_amount")),
				flt(row.get("net_current_amount")),
				flt(row.get("net_to_date_amount")),
			],
		)

	base_previous = sum(flt(value[0]) for key, value in leaves.items() if key != "11")
	base_current = sum(flt(value[1]) for key, value in leaves.items() if key != "11")
	base_to_date = sum(flt(value[2]) for key, value in leaves.items() if key != "11")
	leaves["11"] = [
		flt(base_previous * 0.11, 2) if flt(doc.apply_overhead) else 0.0,
		flt(base_current * 0.11, 2) if flt(doc.apply_overhead) else 0.0,
		flt(base_to_date * 0.11, 2) if flt(doc.apply_overhead) else 0.0,
	]

	def section_amount(prefix):
		values = list(leaves.get(prefix, [0.0, 0.0, 0.0]))
		for key, amount in leaves.items():
			if key.startswith(f"{prefix}."):
				for index in range(3):
					values[index] = flt(values[index] + flt(amount[index]), 2)
		return values

	indirect_prefixes = ["1.2", "2.2", "3.2", "4.2", "5.2", "6.2", "7", "8", "9", "10.2", "11"]
	direct_prefixes = ["1.1", "2.1", "3.1", "4.1", "5.1", "6.1", "10.1"]
	indirect = [0.0, 0.0, 0.0]
	direct = [0.0, 0.0, 0.0]
	for prefixes, target in ((indirect_prefixes, indirect), (direct_prefixes, direct)):
		for prefix in prefixes:
			values = section_amount(prefix)
			for index in range(3):
				target[index] = flt(target[index] + values[index], 2)

	grand = [flt(indirect[index] + direct[index], 2) for index in range(3)]
	rows = []
	for s_no, description, category, source_tab, row_type in spec:
		values = section_amount(s_no) if row_type == "Section" else leaves.get(s_no, [0.0, 0.0, 0.0])
		rows.append(
			{
				"s_no": s_no,
				"description": description,
				"category": category,
				"row_type": row_type,
				"source_tab": source_tab,
				"previous_amount": flt(values[0], 2),
				"current_amount": flt(values[1], 2),
				"to_date_amount": flt(values[2], 2),
			}
		)
	for s_no, description, values in (
		("TI", "Total Indirect Cost", indirect),
		("TD", "Total Direct Cost", direct),
		("T", "Total Expense", grand),
	):
		rows.append(
			{
				"s_no": s_no,
				"description": description,
				"category": "Subtotal" if s_no != "T" else "Total",
				"row_type": "Total",
				"source_tab": "Detail Expense",
				"previous_amount": flt(values[0], 2),
				"current_amount": flt(values[1], 2),
				"to_date_amount": flt(values[2], 2),
			}
		)
	for row in rows:
		row["previous_pct"] = _pct(row["previous_amount"], grand[0])
		row["current_pct"] = _pct(row["current_amount"], grand[1])
		row["to_date_pct"] = _pct(row["to_date_amount"], grand[2])
		row["share_pct"] = row["current_pct"]
	_set_child_rows(
		doc,
		"detail_expense",
		DETAIL_EXPENSE_TABLE,
		[row for row in rows if row.get("row_type") == "Detail"],
	)


def _bill_groups(doc):
	"""Bill no → {bill_no, title, contract_amount, rows}: every top-level group of the task tree in
	BOQ order (as in the Excel), then any other bill of Detail Revenue (subcontract)."""
	groups = {}
	for bill in _project_bills(doc.get("project")):
		groups.setdefault(
			bill.bill_no,
			{"bill_no": bill.bill_no, "title": bill.title, "contract_amount": bill.contract_amount, "rows": []},
		)
	titles = _bill_titles(doc)
	for row in doc.detail_revenue or []:
		bill_no = row.get("bill_no") or "Bill 1"
		group = groups.setdefault(
			bill_no, {"bill_no": bill_no, "title": titles.get(bill_no) or bill_no, "contract_amount": None, "rows": []}
		)
		group["rows"].append(row)
	return groups


def _detail_expense_total(doc):
	total = [0.0, 0.0, 0.0]
	for row in doc.detail_expense or []:
		if row.get("row_type") != "Detail":
			continue
		for index, fieldname in enumerate(("previous_amount", "current_amount", "to_date_amount")):
			total[index] = flt(total[index] + flt(row.get(fieldname)), 2)
	return frappe._dict(
		previous_amount=total[0],
		current_amount=total[1],
		to_date_amount=total[2],
	)


def _build_income_expense_summary(doc):
	expense_total = _detail_expense_total(doc)
	groups = _bill_groups(doc)
	income_current_total = flt(
		sum(flt(row.get("current_amount")) for row in (doc.detail_revenue or [])), 2
	)
	rows = []
	for bill_no, group in groups.items():
		revenue_rows = group["rows"]
		previous_plan = flt(sum(flt(row.get("previous_qty")) * flt(row.get("rate")) for row in revenue_rows), 2)
		current_plan = flt(sum(flt(row.get("current_planned_qty")) * flt(row.get("rate")) for row in revenue_rows), 2)
		to_date_plan = flt(previous_plan + current_plan, 2)
		previous_income = flt(sum(flt(row.get("previous_amount")) for row in revenue_rows), 2)
		current_income = flt(sum(flt(row.get("current_amount")) for row in revenue_rows), 2)
		to_date_income = flt(sum(flt(row.get("to_date_amount")) for row in revenue_rows), 2)
		share = _pct(current_income, income_current_total) / 100
		previous_expense = flt(flt(expense_total.get("previous_amount")) * share, 2)
		current_expense = flt(flt(expense_total.get("current_amount")) * share, 2)
		to_date_expense = flt(flt(expense_total.get("to_date_amount")) * share, 2)
		current_profit = flt(current_income - current_expense, 2)
		to_date_profit = flt(to_date_income - to_date_expense, 2)
		rows.append(
			{
				"section": "Bill",
				"bill_no": bill_no,
				"item": group["title"],
				"previous_plan_amount": previous_plan,
				"current_plan_amount": current_plan,
				"to_date_plan_amount": to_date_plan,
				"previous_income_amount": previous_income,
				"current_income_amount": current_income,
				"to_date_income_amount": to_date_income,
				"previous_expense_amount": previous_expense,
				"current_expense_amount": current_expense,
				"to_date_expense_amount": to_date_expense,
				"current_profit": current_profit,
				"to_date_profit": to_date_profit,
				"margin_pct": _pct(current_profit, current_income),
				"execution_share_pct": flt(share * 100, 2),
			}
		)

	def sum_field(fieldname):
		return flt(sum(flt(row.get(fieldname)) for row in rows), 2)

	total_income_current = sum_field("current_income_amount")
	total_profit = sum_field("current_profit")
	rows.append(
		{
			"section": "Total",
			"item": _("Total"),
			"previous_plan_amount": sum_field("previous_plan_amount"),
			"current_plan_amount": sum_field("current_plan_amount"),
			"to_date_plan_amount": sum_field("to_date_plan_amount"),
			"previous_income_amount": sum_field("previous_income_amount"),
			"current_income_amount": total_income_current,
			"to_date_income_amount": sum_field("to_date_income_amount"),
			"previous_expense_amount": sum_field("previous_expense_amount"),
			"current_expense_amount": sum_field("current_expense_amount"),
			"to_date_expense_amount": sum_field("to_date_expense_amount"),
			"current_profit": total_profit,
			"to_date_profit": sum_field("to_date_profit"),
			"margin_pct": _pct(total_profit, total_income_current),
			"execution_share_pct": 100.0 if rows else 0.0,
		}
	)
	_set_child_rows(doc, "income_expense_summary", INCOME_SUMMARY_TABLE, rows)


def _refresh_bill_tables(doc):
	"""Re-key Detail Revenue to the bills of the task tree and rebuild Income Expense Summary,
	Payment vs Accomplishment and Plan vs Accomplishment (nothing is saved)."""
	progress = doc.get("daily_progress") or []
	bills = _task_bills(
		[row.get("pay_item") for row in doc.get("detail_revenue") or []] + [row.task for row in progress]
	)
	for row in progress:
		bill = bills.get(row.task)
		if bill:
			row.bill_no = bill.bill_no
	# Every revenue row of a pay item takes its tree bill; the subcontract bills stay apart.
	# (Older reports have no source_row on these rows, so the pay item is the key.)
	for row in doc.get("detail_revenue") or []:
		if row.get("bill_no") in SUB_BILL_TITLES:
			continue
		bill = bills.get(row.get("pay_item"))
		if bill:
			row.bill_no = bill.bill_no
	_build_income_expense_summary(doc)
	_build_payment_vs_accomplishment(doc)
	_build_plan_vs_accomplishment(doc)


def _ipc_certified_by_bill(doc):
	"""Certified amounts per bill from the latest submitted Interim Payment Certificate that
	ends on or before the report date, or None when there is none (then the typed values
	are kept). Pay items map to the bills of Detail Revenue."""
	if not (doc.get("project") and doc.get("report_date")):
		return None
	from construction_management.contract_administration.doctype.interim_payment_certificate.interim_payment_certificate import (
		certified_by_pay_item,
	)

	ipc, items = certified_by_pay_item(doc.project, doc.report_date)
	if not ipc:
		return None
	bill_of_task = {row.get("pay_item"): row.get("bill_no") for row in doc.detail_revenue or [] if row.get("pay_item")}
	tree_bills = _task_bills([task for task in items if task not in bill_of_task])
	out = {}
	for task, item in items.items():
		bill_no = (
			bill_of_task.get(task)
			or (tree_bills.get(task) or {}).get("bill_no")
			or _bill_no_from_pay_item(item.pay_item_no)
		)
		bill = out.setdefault(
			bill_no,
			{
				"certified_previous": 0.0,
				"certified_current": 0.0,
				"certified_to_date": 0.0,
				"remarks": _("Certified in {0}").format(ipc),
			},
		)
		bill["certified_previous"] = flt(bill["certified_previous"] + flt(item.previous_amount), 2)
		bill["certified_current"] = flt(bill["certified_current"] + flt(item.this_amount), 2)
		bill["certified_to_date"] = flt(bill["certified_to_date"] + flt(item.to_date_amount), 2)
	return out


def _build_payment_vs_accomplishment(doc):
	manual = {
		row.get("bill_no"): {
			"certified_previous": flt(row.get("certified_previous")),
			"certified_current": flt(row.get("certified_current")),
			"certified_to_date": flt(row.get("certified_to_date")),
			"remarks": row.get("remarks"),
		}
		for row in _child_rows(doc, PAYMENT_TABLE)
		if row.get("bill_no") and row.get("bill_no") != TOTAL_BILL
	}
	ipc_certified = _ipc_certified_by_bill(doc)
	if ipc_certified is not None:
		manual = ipc_certified
	rows = []
	for bill_no, group in _bill_groups(doc).items():
		revenue_rows = group["rows"]
		contract = group.get("contract_amount")
		if contract is None:
			contract = flt(sum(flt(row.get("contract_amount")) for row in revenue_rows), 2)
		previous = flt(sum(flt(row.get("previous_amount")) for row in revenue_rows), 2)
		current = flt(sum(flt(row.get("current_amount")) for row in revenue_rows), 2)
		to_date = flt(sum(flt(row.get("to_date_amount")) for row in revenue_rows), 2)
		certified = manual.get(bill_no, {})
		certified_to_date = flt(certified.get("certified_to_date"))
		if not certified_to_date:
			certified_to_date = flt(certified.get("certified_previous")) + flt(
				certified.get("certified_current")
			)
		rows.append(
			{
				"bill_no": bill_no,
				"description": group["title"],
				"contract_amount": contract,
				"previous_executed": previous,
				"current_executed": current,
				"to_date_executed": to_date,
				"executed_pct": _pct(to_date, contract),
				"certified_previous": flt(certified.get("certified_previous")),
				"certified_current": flt(certified.get("certified_current")),
				"certified_to_date": flt(certified_to_date, 2),
				"variance_amount": flt(to_date - flt(certified_to_date), 2),
				"remarks": certified.get("remarks"),
			}
		)
	if rows:
		total = {"bill_no": TOTAL_BILL, "description": _("Total")}
		for field in (
			"contract_amount", "previous_executed", "current_executed", "to_date_executed",
			"certified_previous", "certified_current", "certified_to_date", "variance_amount",
		):
			total[field] = flt(sum(flt(row.get(field)) for row in rows), 2)
		total["executed_pct"] = _pct(total["to_date_executed"], total["contract_amount"])
		rows.append(total)
	_set_child_rows(doc, "payment_vs_accomplishment", PAYMENT_TABLE, rows)


def _build_plan_vs_accomplishment(doc):
	manual = {
		row.get("bill_no"): flt(row.get("price_adjustment_pct"))
		for row in _child_rows(doc, PLAN_TABLE)
		if row.get("bill_no")
	}
	summary_rows = [
		row for row in _child_rows(doc, INCOME_SUMMARY_TABLE) if row.get("section") in ("Bill", "Total")
	]
	rows = []
	for row in summary_rows:
		bill_no = row.get("bill_no") if row.get("section") == "Bill" else TOTAL_BILL
		actual = flt(row.get("current_income_amount"))
		plan = flt(row.get("current_plan_amount"))
		expense = flt(row.get("current_expense_amount"))
		plan_variance = flt(actual - plan, 2)
		expense_variance = flt(actual - expense, 2)
		adjustment = manual.get(bill_no, 0.0)
		rows.append(
			{
				"bill_no": bill_no,
				"description": row.get("item") or bill_no,
				"previous_plan_amount": flt(row.get("previous_plan_amount")),
				"current_plan_amount": plan,
				"to_date_plan_amount": flt(row.get("to_date_plan_amount")),
				"previous_actual_amount": flt(row.get("previous_income_amount")),
				"current_actual_amount": actual,
				"to_date_actual_amount": flt(row.get("to_date_income_amount")),
				"previous_expense_amount": flt(row.get("previous_expense_amount")),
				"current_expense_amount": expense,
				"to_date_expense_amount": flt(row.get("to_date_expense_amount")),
				"plan_variance_amount": plan_variance,
				"plan_variance_pct": _pct(plan_variance, plan),
				"expense_variance_amount": expense_variance,
				"expense_variance_pct": _pct(expense_variance, actual),
				"price_adjustment_pct": adjustment,
				"adjusted_amount": flt(actual * (1 + adjustment / 100), 2),
			}
		)
	_set_child_rows(doc, "plan_vs_accomplishment", PLAN_TABLE, rows)


def _calculate_totals(doc):
	def total(table, fieldname):
		return flt(sum(flt(row.get(fieldname)) for row in _child_rows(doc, table)), 2)

	summary_total = next(
		(row for row in _child_rows(doc, INCOME_SUMMARY_TABLE) if row.get("section") == "Total"), frappe._dict()
	)
	expense_total = _detail_expense_total(doc)
	planned = flt(summary_total.get("current_plan_amount"), 2)
	executed = flt(summary_total.get("current_income_amount"), 2)
	expense = flt(expense_total.get("current_amount"), 2)
	profit = flt(executed - expense, 2)

	doc.total_planned_amount = planned
	doc.total_actual_amount = executed
	doc.total_structure_income = total(STRUCTURE_INCOME_TABLE, "amount")
	doc.total_sub_work_revenue = total(SUB_WORK_EVALUATION_TABLE, "revenue_amount")
	doc.total_structure_income_sub = total(STRUCTURE_INCOME_SUB_TABLE, "amount")
	doc.total_sub_income = total(SUB_INCOME_TABLE, "current_amount")
	doc.total_expense_amount = expense
	doc.total_st_sub_expense = total(ST_SUB_EXPENSE_TABLE, "current_amount")
	doc.total_sub_expense = total(SUB_EXPENSE_TABLE, "net_current_amount")
	doc.total_profit_amount = profit
	doc.total_profit_pct = _pct(profit, executed)
	doc.total_equipment_count = len(_child_rows(doc, EQUIPMENT_TABLE))
	doc.total_actual_oh = flt(total(EQUIPMENT_TABLE, "actual_oh"), 2)
	doc.total_idle_hr = flt(total(EQUIPMENT_TABLE, "total_idle_hr"), 2)
	doc.total_down_hr = flt(total(EQUIPMENT_TABLE, "total_down_hr"), 2)
	doc.total_manpower_count = flt(total(MANPOWER_TABLE, "quantity"), 2)
	doc.total_fuel_qty = flt(total(FUEL_TABLE, "quantity"), 4)
	doc.total_material_consumed = flt(total(MATERIAL_TABLE, "consumed_qty"), 4)
	cost_totals = {
		"Equipment": 0.0,
		"Fuel": 0.0,
		"Labor": 0.0,
		"Material": 0.0,
		"Service": 0.0,
		"Subcontract": 0.0,
	}
	for row in doc.detail_expense or []:
		if row.get("row_type") != "Detail":
			continue
		category = row.get("category")
		if category in cost_totals:
			cost_totals[category] = flt(cost_totals[category] + flt(row.get("current_amount")), 2)
	doc.total_equipment_cost = cost_totals["Equipment"]
	doc.total_fuel_cost = cost_totals["Fuel"]
	doc.total_manpower_cost = cost_totals["Labor"]
	doc.total_material_cost = cost_totals["Material"]
	doc.total_service_cost = cost_totals["Service"]
	doc.total_subcontract_cost = cost_totals["Subcontract"]
	doc.total_cost = expense
	return doc


def _build_dr_summary(doc):
	evaluation_rows = list(doc.get("daily_machinery_evaluation") or []) + list(
		doc.get("daily_sub_work_evaluation") or []
	)
	structure_rows = list(doc.get("daily_structure_income") or []) + list(
		doc.get("daily_structure_income_sub") or []
	)
	actual_qty = flt(sum(flt(row.get("actual_qty")) for row in evaluation_rows), 2)
	expected_qty = flt(sum(flt(row.get("expected_qty")) for row in evaluation_rows), 2)
	planned_material = flt(sum(flt(row.get("material_qty")) for row in structure_rows), 2)
	planned_manpower = flt(sum(flt(row.get("manpower_qty")) for row in structure_rows), 2)
	consumed_material = flt(
		sum(flt(row.get("consumed_qty")) for row in doc.get("daily_material") or []), 2
	)
	actual_manpower = flt(
		sum(flt(row.get("quantity")) for row in doc.get("daily_manpower") or []), 2
	)
	summary_total = next(
		(row for row in _child_rows(doc, INCOME_SUMMARY_TABLE) if row.get("section") == "Total"),
		frappe._dict(),
	)
	expense_total = _detail_expense_total(doc)
	income = flt(summary_total.get("current_income_amount"), 2)
	expense = flt(expense_total.get("current_amount"), 2)
	profit = flt(income - expense, 2)

	doc.dr_total_operating_hr = flt(
		sum(flt(row.get("operating_hr")) for row in evaluation_rows), 2
	)
	doc.dr_average_efficiency_pct = _pct(actual_qty, expected_qty)
	doc.dr_material_utilization_pct = _pct(consumed_material, planned_material)
	doc.dr_manpower_utilization_pct = _pct(actual_manpower, planned_manpower)
	doc.dr_total_income = income
	doc.dr_total_expense = expense
	doc.dr_total_profit = profit
	doc.dr_profit_pct = _pct(profit, income)
	return doc


def dr_summary_blocks(doc):
	"""Excel "DR Summery" (daily work efficiency and fuel): one block per machine with its work
	rows (activity, station, hours, qty, actual / expected output, efficiency), its OID hour
	totals and its fuel (taken, reading difference, consumption, standard, fuel efficiency).
	Used by the DR Summary tab (mirrored in the JS) and the "Daily Report Summary" print."""
	from construction_management.construction_management.weekly_progress import plate_numbers

	doc = frappe.get_doc(doc) if isinstance(doc, dict) else doc
	own = list(doc.get("daily_machinery_evaluation") or [])
	sub = list(doc.get("daily_sub_work_evaluation") or [])
	labels = plate_numbers([row.get("plate_no") for row in own + sub])
	fuel_by_plate = {row.plate_no: row for row in doc.get("daily_fuel") or [] if row.get("plate_no")}
	subjects = {
		name: values.subject
		for name, values in _task_values([row.get("task") for row in own + sub], ["subject"]).items()
	}
	operators = {}
	plates = list({row.get("plate_no") for row in own if row.get("plate_no")})
	if plates and frappe.db.exists("DocType", "Equipment Master") and frappe.get_meta(
		"Equipment Master"
	).has_field("operators_name"):
		operators = dict(
			frappe.get_all(
				"Equipment Master",
				filters={"name": ["in", plates]},
				fields=["name", "operators_name"],
				as_list=True,
			)
		)
	blocks = {}
	for row in own + sub:
		plate = row.get("plate_no") or row.get("plate_number") or ""
		owner = (_("Sub: {0}").format(row.subcontractor) if row.get("subcontractor") else row.get("ownership")) or ""
		key = (row.get("subcontractor") or "", plate or row.get("machinery") or row.name)
		block = blocks.get(key)
		if not block:
			plate_label = labels.get(row.get("plate_no")) or row.get("plate_number") or row.get("plate_no") or ""
			block = blocks[key] = frappe._dict(
				machine=row.get("machinery") or "",
				plate=plate_label,
				operator=operators.get(row.get("plate_no")) or row.get("subcontractor") or "",
				ownership=owner,
				rows=[],
				operating_hr=0.0,
				idle_hr=0.0,
				down_hr=0.0,
				mobilization_hr=0.0,
				remarks=[],
				fuel=_dr_fuel(fuel_by_plate.get(row.get("plate_no"))),
			)
		status = row.get("oid") or "Operational"
		operational = status == "Operational"
		hours = flt(row.get("operating_hr")) if operational else flt(row.get("duration_hr"))
		qty = flt(row.get("actual_qty")) if operational else 0.0
		actual_output = flt(qty / hours, 2) if operational and hours else 0.0
		expected_output = flt(row.get("standard_output")) if operational else 0.0
		reason = row.get("idle_reason") if status == "Idle" else row.get("down_reason") if status == "Down" else ""
		block.rows.append(
			frappe._dict(
				work=(row.get("activity") or subjects.get(row.get("task")) or row.get("task") or "")
				if operational
				else " ".join(
					filter(None, [_(status), reason])
				),
				station=" - ".join(filter(None, [row.get("station_start"), row.get("station_end")])),
				station_from=row.get("station_start") or "",
				station_to=row.get("station_end") or "",
				hours=flt(hours, 2),
				qty=flt(qty, 2),
				unit=row.get("unit") or "",
				actual_output=actual_output,
				expected_output=expected_output,
				efficiency=flt(actual_output / expected_output * 100, 2) if expected_output and hours else None,
			)
		)
		block.operating_hr += flt(row.get("operating_hr"))
		block.idle_hr += flt(row.get("idle_hr"))
		block.down_hr += flt(row.get("down_hr"))
		block.mobilization_hr += flt(row.get("mobilization_hr"))
		if row.get("remarks"):
			block.remarks.append(row.remarks)
	out = []
	for block in blocks.values():
		rated = [r.efficiency for r in block.rows if r.efficiency is not None]
		block.average_efficiency = flt(sum(rated) / len(rated), 2) if rated else None
		for field in ("operating_hr", "idle_hr", "down_hr", "mobilization_hr"):
			block[field] = flt(block[field], 2)
		block.remarks = "; ".join(dict.fromkeys(block.remarks))
		out.append(block)
	return out


DR_EXPENSE_LINES = (
	# Excel "DR Summery" › Income and Expense For Main Contractor: label, Detail Expense groups.
	("Man Power Expense", ("1",)),
	("Equipment Expense", ("2",)),
	("Fuel Expense", ("3",)),
	("Material Cost", ("4", "5")),
	("Spare Part", ("6",)),
	("Consultancy Service", ("7",)),
	("Senior Staff's Service", ("8",)),
	("Miscellaneous Expense", ("9",)),
	("Sub contractors Expense", ("10",)),
	("Overhead expense", ("11",)),
)


def _expense_by_group(doc):
	"""Detail Expense this-period amounts summed per s_no prefix ("1", "1.2", …)."""
	totals = {}
	for row in doc.get("detail_expense") or []:
		if row.get("row_type") != "Detail" or not row.get("s_no"):
			continue
		parts = str(row.s_no).strip().split(".")
		for depth in range(1, len(parts) + 1):
			key = ".".join(parts[:depth])
			totals[key] = flt(totals.get(key, 0) + flt(row.get("current_amount")), 2)
	return totals


def _is_indirect_manpower(row):
	text = " ".join(str(row.get(f) or "") for f in ("description", "labor", "remarks")).lower()
	return row.get("employee_type") == "Employee" or "indirect" in text


def _task_cbds(tasks):
	"""Task → its Cost Break Down (linked, else the latest one naming the task)."""
	tasks = [task for task in set(tasks) if task]
	if not tasks or not frappe.db.exists("DocType", "Cost Break Down"):
		return {}
	out = {
		row.name: row.cost_break_down
		for row in frappe.get_all(
			"Task", filters={"name": ["in", tasks]}, fields=["name", "cost_break_down"]
		)
		if row.cost_break_down
	}
	for row in frappe.get_all(
		"Cost Break Down",
		filters={"task": ["in", [t for t in tasks if t not in out]], "docstatus": ["<", 2]},
		fields=["name", "task"],
		order_by="modified asc",
	):
		out[row.task] = row.name
	return out


def _dr_crew_rows(doc):
	"""Excel "DR Summery" crew table (material and manpower utilization) from Structure Income.

	Consumed material = Material Qty, manpower hours = Manpower Qty. The standards come from the
	task's Cost Break Down: material qty per unit of that material, and the crew's hourly output
	÷ its head count as output per man-hour."""
	rows = [
		row
		for row in list(doc.get("daily_structure_income") or []) + list(doc.get("daily_structure_income_sub") or [])
		if flt(row.get("executed_qty")) or flt(row.get("material_qty")) or flt(row.get("manpower_qty"))
	]
	if not rows:
		return []
	cbds = _task_cbds([row.get("task") for row in rows])
	cbd_docs = {name: frappe.get_doc("Cost Break Down", name) for name in set(cbds.values())}
	uoms = dict(
		frappe.get_all(
			"Material",
			filters={"name": ["in", [row.material for row in rows if row.get("material")] or [""]]},
			fields=["name", "uom"],
			as_list=True,
		)
	)
	out = []
	for index, row in enumerate(rows, 1):
		cbd = cbd_docs.get(cbds.get(row.get("task")))
		executed = flt(row.get("executed_qty"))
		consumed = flt(row.get("material_qty"))
		hours = flt(row.get("manpower_qty"))
		standard_material = None
		output_per_mh = None
		if cbd:
			line = next(
				(m for m in cbd.get("materials") or [] if row.get("material") and m.get("item") == row.material),
				None,
			)
			if line:
				standard_material = flt(line.get("qty"), 4)
			heads = sum(flt(m.get("no")) for m in cbd.get("manpowers") or [])
			if heads and flt(cbd.get("hourly_output_mp")):
				output_per_mh = flt(flt(cbd.hourly_output_mp) / heads, 4)
		actual_per_unit = flt(consumed / executed, 4) if executed and consumed else None
		material_eff = (
			flt(standard_material / actual_per_unit * 100, 2) if standard_material and actual_per_unit else None
		)
		expected = flt(hours * output_per_mh, 2) if hours and output_per_mh else None
		out.append(
			frappe._dict(
				no=index,
				activity=row.get("activity") or row.get("task") or "",
				unit=row.get("uom") or "",
				location=row.get("remarks") or "",
				executed_qty=executed,
				material=row.get("material") or "",
				material_unit=uoms.get(row.get("material")) or "",
				consumed_qty=consumed,
				actual_per_unit=actual_per_unit,
				standard_per_unit=standard_material,
				material_efficiency=material_eff,
				material_remark=(
					""
					if material_eff is None
					else _("Saving")
					if material_eff > 100
					else _("On standard")
					if material_eff == 100
					else _("Over consumption")
				),
				manpower=row.get("manpower") or "",
				manpower_hours=hours,
				output_per_mh=output_per_mh,
				expected_qty=expected,
				manpower_efficiency=flt(executed / expected * 100, 2) if expected else None,
			)
		)
	return out


def dr_summary_report(doc):
	"""Everything on the Excel "DR Summery" sheet, for the DR Summary tab and its print:
	machine blocks, crew material / manpower utilization, the structure activities summary,
	the day's income and expense for the main contractor and the manpower cost from the Daily
	Cost Reports (permanent employees = indirect manpower)."""
	doc = frappe.get_doc(doc) if isinstance(doc, dict) else doc
	expense = _expense_by_group(doc)
	summary_total = next(
		(row for row in _child_rows(doc, INCOME_SUMMARY_TABLE) if row.get("section") == "Total"),
		frappe._dict(),
	)
	income = flt(summary_total.get("current_income_amount"), 2)
	expense_lines = [frappe._dict(label=_(label), amount=flt(sum(expense.get(g, 0) for g in groups), 2)) for label, groups in DR_EXPENSE_LINES]
	total_expense = flt(sum(line.amount for line in expense_lines), 2)
	profit = flt(income - total_expense, 2)

	manpower = {"direct": [], "indirect": []}
	for row in doc.get("daily_manpower") or []:
		manpower["indirect" if _is_indirect_manpower(row) else "direct"].append(
			frappe._dict(
				position=row.get("description") or row.get("labor") or "",
				employee_type=row.get("employee_type") or "",
				quantity=flt(row.get("quantity")),
				daily_salary=flt(row.get("daily_salary")),
				previous=flt(row.get("previous_expense")),
				this_period=flt(row.get("this_period_expense")),
				to_date=flt(row.get("to_date_expense")),
				source=row.get("source_document") or "",
			)
		)

	def totals(rows):
		return frappe._dict(
			quantity=flt(sum(r.quantity for r in rows), 2),
			previous=flt(sum(r.previous for r in rows), 2),
			this_period=flt(sum(r.this_period for r in rows), 2),
			to_date=flt(sum(r.to_date for r in rows), 2),
		)

	return frappe._dict(
		blocks=dr_summary_blocks(doc),
		crew=_dr_crew_rows(doc),
		structures=[
			frappe._dict(
				activity=row.get("pipe_type") or "",
				unit=row.get("unit") or "",
				design=flt(row.get("total_qty")),
				previous=flt(row.get("previous_qty")),
				this_day=flt(row.get("this_period_qty")),
				to_date=flt(row.get("to_date_qty")),
				remaining=flt(row.get("remaining_qty")),
			)
			for row in doc.get("pipe_summary") or []
		],
		income=income,
		expense_lines=expense_lines,
		manpower_direct=flt(expense.get("1.1"), 2),
		manpower_indirect=flt(expense.get("1.2"), 2),
		total_expense=total_expense,
		profit=profit,
		profit_pct=_pct(profit, income) if income else None,
		indirect_manpower=manpower["indirect"],
		indirect_totals=totals(manpower["indirect"]),
		direct_manpower=manpower["direct"],
		direct_totals=totals(manpower["direct"]),
	)


MANPOWER_PAYROLL_TEMPLATE = "construction_management/templates/manpower_payroll.html"
PAYROLL_ITEM_FIELDS = (
	"employee_type", "employee_id", "full_name", "title", "position", "wage", "daily_wage",
	"basic_salary", "daily_salary_rate", "is_absent", "half_day",
	"ot_normal_hr", "ot_night_hr", "ot_sunday_hr", "ot_holiday_hr",
	"ot_normal_amount", "ot_night_amount", "ot_sunday_amount", "ot_holiday_amount",
	"responsibility_allowance", "professional_allowance", "project_allowance",
	"house_allowance", "transport_allowance",
	"daily_perdium_taxfree", "daily_perdium_taxed",
	"total_overtime_hour", "total_overtime_cost", "total_allowance_cost", "total_perdium_cost", "total_cost",
)
PAYROLL_SUMS = (
	"monthly_salary", "responsibility_allowance", "professional_allowance", "project_allowance",
	"house_allowance", "transport_allowance", "monthly_allowances", "total_monthly", "daily_salary", "ot_normal_hr", "ot_night_hr",
	"ot_sunday_hr", "ot_holiday_hr", "overtime_amount", "daily_allowances", "per_diem", "daily_gross", "present",
)


def manpower_payroll(project, report_date):
	"""Excel "Perm-staff" / "Fixed Term employess" sheets from the submitted Daily Cost Reports
	of the day, one row per person: permanent employees (employee_type Employee) are the
	indirect manpower, grouped by department; daily labour is the direct manpower, grouped by
	title. Totals per group and for the day."""
	empty = {"indirect": frappe._dict(groups=[], total={}), "direct": frappe._dict(groups=[], total={})}
	if not (project and report_date) or not frappe.db.exists("DocType", "Daily Cost Report Items"):
		return empty
	meta = frappe.get_meta("Daily Cost Report Items")
	fields = [f for f in PAYROLL_ITEM_FIELDS if meta.has_field(f)]
	items = frappe.db.sql(
		"""SELECT {fields}, dcr.employee_type AS report_type, dcr.name AS report
		FROM `tabDaily Cost Report Items` item
		JOIN `tabDaily Cost Report` dcr ON dcr.name = item.parent
		WHERE dcr.project = %s AND dcr.date = %s AND dcr.docstatus = 1
		ORDER BY dcr.employee_type, item.idx""".format(fields=", ".join(f"item.`{f}`" for f in fields)),
		(project, getdate(report_date)),
		as_dict=True,
	)
	departments = {}
	employee_ids = [i.get("employee_id") for i in items if (i.get("report_type") or i.get("employee_type")) == "Employee"]
	if employee_ids and frappe.get_meta("Employee").has_field("department"):
		departments = dict(
			frappe.get_all(
				"Employee", filters={"name": ["in", employee_ids]}, fields=["name", "department"], as_list=True
			)
		)
	out = {"indirect": {}, "direct": {}}
	for item in items:
		kind = "indirect" if (item.get("report_type") or item.get("employee_type")) == "Employee" else "direct"
		if kind == "indirect":
			group = (departments.get(item.get("employee_id")) or _("Other")).rsplit(" - ", 1)[0]
			monthly = flt(item.get("basic_salary"))
			daily = flt(item.get("daily_salary_rate"))
			position = item.get("position") or item.get("title") or ""
		else:
			group = (item.get("title") or item.get("position") or _("Daily Labour")).strip()
			monthly = flt(item.get("wage"))
			daily = flt(item.get("daily_wage"))
			position = group
		allowances = sum(
			flt(item.get(f))
			for f in ("responsibility_allowance", "professional_allowance", "project_allowance",
				"house_allowance", "transport_allowance")
		)
		overtime = flt(item.get("total_overtime_cost")) or sum(
			flt(item.get(f"ot_{k}_amount")) for k in ("normal", "night", "sunday", "holiday")
		)
		per_diem = flt(item.get("total_perdium_cost")) or flt(item.get("daily_perdium_taxfree")) + flt(
			item.get("daily_perdium_taxed")
		)
		absent = cint(item.get("is_absent"))
		half = cint(item.get("half_day"))
		row = frappe._dict(
			name=item.get("full_name") or item.get("employee_id") or "",
			employee=item.get("employee_id") or "",
			position=position,
			monthly_salary=monthly,
			responsibility_allowance=flt(item.get("responsibility_allowance")),
			professional_allowance=flt(item.get("professional_allowance")),
			project_allowance=flt(item.get("project_allowance")),
			house_allowance=flt(item.get("house_allowance")),
			transport_allowance=flt(item.get("transport_allowance")),
			monthly_allowances=flt(allowances, 2),
			total_monthly=flt(monthly + allowances, 2),
			daily_salary=daily,
			hourly_salary=flt(daily / 8, 2) if daily else 0.0,
			ot_normal_hr=flt(item.get("ot_normal_hr")),
			ot_night_hr=flt(item.get("ot_night_hr")),
			ot_sunday_hr=flt(item.get("ot_sunday_hr")),
			ot_holiday_hr=flt(item.get("ot_holiday_hr")),
			overtime_amount=flt(overtime, 2),
			daily_allowances=flt(item.get("total_allowance_cost"), 2),
			per_diem=flt(per_diem, 2),
			daily_gross=flt(item.get("total_cost"), 2),
			present=0.0 if absent else 0.5 if half else 1.0,
			remark=_("Absent") if absent else _("Half day") if half else "",
		)
		out[kind].setdefault(group, []).append(row)

	def summed(rows):
		return frappe._dict({f: flt(sum(flt(r.get(f)) for r in rows), 2) for f in PAYROLL_SUMS}, count=len(rows))

	result = {}
	for kind, groups in out.items():
		ordered = sorted(groups.items(), key=lambda g: g[0].lower())
		seq = 0
		group_rows = []
		for title, rows in ordered:
			rows.sort(key=lambda r: (r.position.lower(), r.name.lower()))
			for r in rows:
				seq += 1
				r.no = seq
			group_rows.append(frappe._dict(title=title, rows=rows, total=summed(rows)))
		result[kind] = frappe._dict(
			groups=group_rows, total=summed([r for g in group_rows for r in g.rows])
		)
	return result


MANPOWER_COST_TEMPLATE = "construction_management/templates/manpower_cost.html"


def _dcr_overtime_by_kind(project, dates):
	"""Overtime amount of the submitted Daily Cost Reports on these dates, per kind
	(indirect = permanent employees, direct = daily labour)."""
	out = {"indirect": 0.0, "direct": 0.0}
	dates = [getdate(d) for d in dates if d]
	if not (project and dates) or not frappe.db.exists("DocType", "Daily Cost Report Items"):
		return out
	meta = frappe.get_meta("Daily Cost Report Items")
	parts = [f"COALESCE(item.`{f}`, 0)" for f in ("ot_normal_amount", "ot_night_amount", "ot_sunday_amount", "ot_holiday_amount") if meta.has_field(f)]
	overtime = "COALESCE(NULLIF(item.total_overtime_cost, 0), {0})".format(" + ".join(parts) or "0") if meta.has_field("total_overtime_cost") else (" + ".join(parts) or "0")
	for row in frappe.db.sql(
		f"""SELECT dcr.employee_type, SUM({overtime}) AS overtime
		FROM `tabDaily Cost Report Items` item JOIN `tabDaily Cost Report` dcr ON dcr.name = item.parent
		WHERE dcr.project = %s AND dcr.date IN %s AND dcr.docstatus = 1
		GROUP BY dcr.employee_type""",
		(project, tuple(dates)),
		as_dict=True,
	):
		kind = "indirect" if row.employee_type == "Employee" else "direct"
		out[kind] = flt(out[kind] + flt(row.overtime), 2)
	return out


def manpower_cost_report(doc):
	"""Excel "ManPower Cost Report": TOTAL MANPOWER EXPENSE, 1 Permanent Employees and
	2 Temporary Employees, each Direct / Indirect with A Salary with pension, B Over Time,
	C Incentive (Quantity, Previous, This Period, To Date).

	Permanent employees (Daily Cost Report "Employee") are the indirect manpower, daily labour
	the direct manpower, as on the Indirect / Direct Manpower tabs and in Detail Expense 1.1 / 1.2.
	This period = the report's manpower rows (so it equals Detail Expense), its overtime part
	from the Daily Cost Report; previous = earlier submitted reports of the project."""
	doc = frappe.get_doc(doc) if isinstance(doc, dict) else doc
	this = {k: frappe._dict(qty=0.0, total=0.0) for k in ("indirect", "direct")}
	for row in doc.get("daily_manpower") or []:
		kind = "indirect" if _is_indirect_manpower(row) else "direct"
		this[kind].qty += flt(row.get("quantity"))
		this[kind].total += flt(row.get("this_period_expense"))
	this_ot = _dcr_overtime_by_kind(doc.get("project"), [doc.get("report_date")])

	previous = {k: frappe._dict(total=0.0) for k in ("indirect", "direct")}
	previous_ot = {"indirect": 0.0, "direct": 0.0}
	if doc.get("project") and doc.get("report_date"):
		rows = frappe.db.sql(
			"""SELECT child.employee_type, child.description, child.labor, child.remarks,
				child.this_period_expense, parent.report_date
			FROM `tabDaily Monitoring Manpower` child
			JOIN `tabDaily Monitoring` parent ON parent.name = child.parent
			WHERE parent.project = %s AND parent.docstatus = 1 AND parent.report_date < %s
				AND parent.name != %s""",
			(doc.project, getdate(doc.report_date), doc.name or ""),
			as_dict=True,
		)
		for row in rows:
			kind = "indirect" if _is_indirect_manpower(row) else "direct"
			previous[kind].total += flt(row.this_period_expense)
		previous_ot = _dcr_overtime_by_kind(doc.project, {row.report_date for row in rows})

	def line(code, label, unit="", qty=None, prev=0.0, cur=0.0, level=2):
		return frappe._dict(
			code=code, label=label, unit=unit, qty=qty, previous=flt(prev, 2), current=flt(cur, 2),
			to_date=flt(flt(prev) + flt(cur), 2), level=level,
		)

	def block(code, label, kind):
		if kind:
			cur_ot = min(flt(this_ot[kind]), this[kind].total)
			prev_ot = min(flt(previous_ot[kind]), previous[kind].total)
			cur_total, prev_total, qty = this[kind].total, previous[kind].total, this[kind].qty
		else:
			cur_ot = prev_ot = cur_total = prev_total = 0.0
			qty = None
		return [
			line(code, label, qty=qty, prev=prev_total, cur=cur_total, level=1),
			line("A", _("Salary with pension"), _("No."), qty, prev_total - prev_ot, cur_total - cur_ot),
			line("B", _("Over Time"), _("No."), None, prev_ot, cur_ot),
			line("C", _("Incentive"), _("No."), None, 0, 0),
		]

	permanent = block("1.1", _("Direct Manpower"), None) + block("1.2", _("Indirect Manpower"), "indirect")
	temporary = block("2.1", _("Direct Manpower"), "direct") + block("2.2", _("Indirect Manpower"), None)

	def head(code, label, lines):
		subs = [l for l in lines if l.level == 1]
		qty = sum(flt(l.qty) for l in subs if l.qty is not None)
		return line(code, label, qty=qty, prev=sum(l.previous for l in subs), cur=sum(l.current for l in subs), level=0)

	perm_head = head("1", _("PERMANENT EMPLOYEES"), permanent)
	temp_head = head("2", _("TEMPORARY EMPLOYEES"), temporary)
	total = line(
		"", _("TOTAL MANPOWER EXPENSE"), qty=flt(perm_head.qty) + flt(temp_head.qty),
		prev=perm_head.previous + temp_head.previous, cur=perm_head.current + temp_head.current, level=-1,
	)
	return [total, perm_head, *permanent, temp_head, *temporary]


@frappe.whitelist(methods=["POST"])
def get_manpower_cost_html(doc):
	"""The Manpower Cost tab's report (Excel "ManPower Cost Report") from the form's current values."""
	values = frappe._dict(frappe.parse_json(doc) if isinstance(doc, str) else (doc or {}))
	if values.get("name") and not values.get("__islocal"):
		frappe.get_doc("Daily Monitoring", values.name).check_permission("read")
	elif not frappe.has_permission("Daily Monitoring", "create"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	values.doctype = "Daily Monitoring"
	doc = frappe.get_doc(values)
	return frappe.render_template(
		MANPOWER_COST_TEMPLATE, {"doc": doc, "lines": manpower_cost_report(doc)}
	)


@frappe.whitelist()
def get_manpower_payroll_html(project=None, report_date=None):
	"""The Indirect Manpower and Direct Manpower tabs (Excel staff payroll sheets)."""
	if not (project and report_date):
		return {"indirect": "", "direct": ""}
	frappe.get_doc("Project", project).check_permission("read")
	payroll = manpower_payroll(project, report_date)
	return {
		kind: frappe.render_template(
			MANPOWER_PAYROLL_TEMPLATE, {"kind": kind, "payroll": payroll[kind], "report_date": report_date}
		)
		for kind in ("indirect", "direct")
	}


DR_SUMMARY_TEMPLATE = "construction_management/templates/dr_summary.html"
PROJECT_DETAIL_TEMPLATE = "construction_management/templates/project_detail.html"


def _contract_time(project):
	"""Contract dates and durations of the project: the Contract Time Detail when the site has
	one, else the Project's own fields (commencement, contract period, revised completion)."""
	ctd = _project_row(
		"Contract Time Detail",
		project,
		[
			"site_handover_date",
			"commencement_date",
			"original_duration",
			"original_completion_date",
			"approved_eot",
			"revised_completion_date",
		],
	)
	pj = (
		frappe.db.get_value(
			"Project",
			project,
			["project_commencement_date", "contract_period_in_days", "revised_completion_date", "expected_end_date"],
			as_dict=True,
		)
		if project
		else None
	) or frappe._dict()
	commencement = ctd.get("commencement_date") or pj.get("project_commencement_date")
	original = cint(ctd.get("original_duration")) or cint(pj.get("contract_period_in_days"))
	if not original and commencement and ctd.get("original_completion_date"):
		original = max(0, date_diff(ctd.original_completion_date, commencement))
	revised_completion = ctd.get("revised_completion_date") or pj.get("revised_completion_date")
	extension = cint(ctd.get("approved_eot"))
	if not extension and commencement and original and revised_completion:
		extension = max(0, date_diff(revised_completion, commencement) - original)
	if not original and commencement and (revised_completion or pj.get("expected_end_date")):
		original = max(0, date_diff(revised_completion or pj.expected_end_date, commencement))
	revised = original + extension
	completion = revised_completion or pj.get("expected_end_date")
	if not completion and commencement and revised:
		completion = frappe.utils.add_days(commencement, revised)
	return frappe._dict(
		handover_date=ctd.get("site_handover_date"),
		commencement_date=commencement,
		original_duration_days=original,
		time_extension_days=extension,
		revised_duration_days=revised,
		completion_date=completion,
	)


def _set_time_status(doc):
	"""Excel "Pro.Info" TIME STATUS: elapsed days = report date - commencement date,
	% of time elapsed = elapsed ÷ revised contract duration (calendar days)."""
	if not doc.get("project"):
		return
	time = _contract_time(doc.project)
	doc.commencement_date = time.commencement_date
	doc.completion_date = time.completion_date
	doc.original_duration_days = time.original_duration_days
	doc.time_extension_days = time.time_extension_days
	doc.revised_duration_days = time.revised_duration_days
	elapsed = (
		max(0, date_diff(doc.report_date, time.commencement_date))
		if doc.get("report_date") and time.commencement_date
		else 0
	)
	doc.elapsed_days = elapsed
	doc.remaining_days = max(0, time.revised_duration_days - elapsed) if time.revised_duration_days else 0
	doc.time_elapsed_pct = (
		flt(elapsed / time.revised_duration_days * 100, 2) if time.revised_duration_days else 0.0
	)
	return time


def _next_day_planned_amount(doc):
	"""NEXT PERIOD PLANNED AMOUNT: the planned amount of the next working day of the linked
	Weekly Plan (0 when the report is on the plan's last working day or has no plan)."""
	if not (doc.get("weekly_plan") and doc.get("report_date")) or not frappe.db.exists(
		"Weekly Plan", doc.weekly_plan
	):
		return 0.0
	from construction_management.construction_management.weekly_progress import weekly_targets

	targets = weekly_targets(frappe.get_doc("Weekly Plan", doc.weekly_plan))
	report_date = getdate(doc.report_date)
	later = sorted(day for day in (targets.get("working") or []) if getdate(day) > report_date)
	if not later:
		return 0.0
	day = later[0]
	return flt(
		sum(flt((line.get("planned_cost") or {}).get(day)) for line in (targets.get("tasks") or {}).values()), 2
	)


def _latest_ipc(doc):
	"""The latest submitted Interim Payment Certificate ending on or before the report date."""
	if not (doc.get("project") and doc.get("report_date")) or not frappe.db.exists(
		"DocType", "Interim Payment Certificate"
	):
		return None
	name = frappe.db.get_value(
		"Interim Payment Certificate",
		{"project": doc.project, "docstatus": 1, "to_date": ("<=", doc.report_date)},
		"name",
		order_by="to_date desc, ipc_no desc",
	)
	return frappe.get_doc("Interim Payment Certificate", name) if name else None


def project_detail_report(doc):
	"""Everything on the Excel "Pro.Info" sheet (project general information), for the Project
	Detail tab and its print: project and contract information, performance overview (planned /
	executed / expense from the Income Expense Summary), time status, advance payment and payment
	status (from the latest submitted IPC) and accomplishment vs time."""
	doc = frappe.get_doc(doc) if isinstance(doc, dict) else doc
	time = _set_time_status(doc) or frappe._dict()
	total = next(
		(row for row in _child_rows(doc, INCOME_SUMMARY_TABLE) if row.get("section") == "Total"),
		frappe._dict(),
	)

	def triple(prefix):
		previous = flt(total.get(f"previous_{prefix}_amount"), 2)
		current = flt(total.get(f"current_{prefix}_amount"), 2)
		return frappe._dict(previous=previous, current=current, to_date=flt(previous + current, 2))

	def ratio(a, b):
		return flt(flt(a) / flt(b) * 100, 2) if flt(b) else None

	planned, executed, expense = triple("plan"), triple("income"), triple("expense")
	contract = flt(doc.get("contract_amount"))
	revised_contract = flt(doc.get("revised_contract_amount")) or flt(
		contract + flt(doc.get("supplementary_agreement")) + flt(doc.get("variation_amount")), 2
	)
	performance = []
	for label, key in (
		(_("% EXECUTED Vs PLANNED"), "executed_planned"),
		(_("% EXPENSED Vs EXECUTED"), "expense_executed"),
		(_("PLANNED Vs CONTRACT"), "planned_contract"),
		(_("EXECUTED Vs CONTRACT"), "executed_contract"),
	):
		values = {}
		for period in ("previous", "current", "to_date"):
			values[period] = {
				"executed_planned": ratio(executed[period], planned[period]),
				"expense_executed": ratio(expense[period], executed[period]),
				"planned_contract": ratio(planned[period], contract),
				"executed_contract": ratio(executed[period], contract),
			}[key]
		performance.append(frappe._dict(label=label, **values))

	ipc = _latest_ipc(doc)
	lines = {row.code: row for row in (ipc.summary_lines if ipc else [])}

	def to_date(code):
		return flt(lines[code].to_date_amount, 2) if code in lines else None

	advance_received, advance_repaid = to_date("L"), to_date("M")
	gross = to_date("G")
	executed_vs_contract = ratio(executed.to_date, contract)
	return frappe._dict(
		time=time,
		revised_contract=revised_contract,
		planned=planned,
		executed=executed,
		expense=expense,
		performance=performance,
		next_planned=_next_day_planned_amount(doc),
		ipc=ipc,
		advance_received=advance_received,
		advance_repaid=advance_repaid,
		advance_balance=(
			flt(advance_received - advance_repaid, 2) if advance_received is not None and advance_repaid is not None else None
		),
		gross_to_date=gross,
		net_to_date=to_date("N"),
		gross_pct=ratio(gross, revised_contract) if gross is not None else None,
		executed_vs_contract=executed_vs_contract,
		time_elapsed_pct=flt(doc.get("time_elapsed_pct")),
		time_difference=(
			flt(executed_vs_contract - flt(doc.get("time_elapsed_pct")), 2) if executed_vs_contract is not None else None
		),
	)


def render_project_detail(doc, for_print=False):
	doc = frappe.get_doc(doc) if isinstance(doc, dict) else doc
	return frappe.render_template(
		PROJECT_DETAIL_TEMPLATE, {"doc": doc, "report": project_detail_report(doc), "for_print": for_print}
	)


@frappe.whitelist(methods=["POST"])
def get_project_detail_html(doc):
	"""The Project Detail tab: the Excel "Pro.Info" sheet from the form's current values."""
	values = frappe.parse_json(doc) if isinstance(doc, str) else doc
	values = frappe._dict(values or {})
	if values.get("name") and not values.get("__islocal"):
		frappe.get_doc("Daily Monitoring", values.name).check_permission("read")
	elif not frappe.has_permission("Daily Monitoring", "create"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	values.doctype = "Daily Monitoring"
	return render_project_detail(frappe.get_doc(values))


def render_dr_summary(doc, for_print=False):
	doc = frappe.get_doc(doc) if isinstance(doc, dict) else doc
	return frappe.render_template(
		DR_SUMMARY_TEMPLATE, {"doc": doc, "report": dr_summary_report(doc), "for_print": for_print}
	)


@frappe.whitelist(methods=["POST"])
def get_dr_summary_html(doc):
	"""The DR Summary tab: the Excel sheet rendered from the form's current values."""
	values = frappe.parse_json(doc) if isinstance(doc, str) else doc
	values = frappe._dict(values or {})
	if values.get("name") and not values.get("__islocal"):
		frappe.get_doc("Daily Monitoring", values.name).check_permission("read")
	elif not frappe.has_permission("Daily Monitoring", "create"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	values.doctype = "Daily Monitoring"
	return render_dr_summary(frappe.get_doc(values))


def _dr_fuel(row):
	"""Fuel of one machine for the DR Summary. Fuel efficiency = actual ÷ expected fuel (100% = on
	standard), which is Excel's hourly ÷ standard consumption for engine-hour rows."""
	if not row:
		return frappe._dict()
	actual, expected = flt(row.get("actual_fuel")), flt(row.get("expected_fuel"))
	return frappe._dict(
		taken=actual,
		reading_diff=flt(row.get("traveling_hr")),
		reading_type=row.get("reading_type") or "Hour",
		consumption=flt(row.get("actual_hourly_consumption")),
		standard=flt(row.get("standard_rate")),
		efficiency=flt(actual / expected * 100, 2) if expected else None,
	)


def _copy_child_values(row):
	values = {}
	for fieldname in [field.fieldname for field in frappe.get_meta(row.doctype).fields]:
		value = row.get(fieldname)
		if value not in (None, ""):
			values[fieldname] = value
	return values


def _merge_oid_hours_into_equipment(doc):
	oid_rows = list(doc.get("daily_oid") or [])
	if not oid_rows:
		return
	rows = []
	by_plate = {}
	for row in doc.get("daily_equipment") or []:
		values = _copy_child_values(row)
		rows.append(values)
		plate_no = values.get("plate_no")
		if plate_no and plate_no not in by_plate:
			by_plate[plate_no] = values
	for oid_row in oid_rows:
		plate_no = oid_row.get("plate_no")
		if not plate_no:
			continue
		target = by_plate.get(plate_no)
		if not target:
			target = {
				"plate_no": plate_no,
				"equipment": oid_row.get("machinery"),
				"remarks": oid_row.get("remarks") or "",
			}
			by_plate[plate_no] = target
			rows.append(target)
		target["equipment"] = target.get("equipment") or oid_row.get("machinery")
		for fieldname in OID_EQUIPMENT_FIELDS:
			target[fieldname] = oid_row.get(fieldname)
	_set_child_rows(doc, "daily_equipment", EQUIPMENT_TABLE, rows)


def _merge_cost_rows(doc, parentfield, source_rows, key_fields):
	"""Put Daily Cost Report / Stock Entry rows in, matched to existing rows by key.

	A matched row keeps what the source does not bring (planned qty, standard
	consumption, overtime, pension, remarks…); the source values win. Unmatched manual
	rows are kept, unmatched rows from an earlier fetch are dropped.
	"""
	if isinstance(key_fields, str):
		key_fields = (key_fields,)

	def keys(row):
		return {(field, row.get(field)) for field in key_fields if row.get(field)}

	existing = [_copy_child_values(row) for row in doc.get(parentfield) or []]
	used = set()
	merged = []
	for source in source_rows:
		values = dict(source)
		source_keys = keys(source)
		carried = {}
		for index, row in enumerate(existing):
			if index not in used and source_keys & keys(row):
				used.add(index)
				carried.update(row)
		merged.append({**carried, **values})
	kept_rows = [
		row for index, row in enumerate(existing) if index not in used and not row.get("source_document")
	]
	doc.set(parentfield, [])
	for values in kept_rows + merged:
		doc.append(parentfield, values)


def _ensure_manpower_link(label):
	title = str(label or "").strip()
	if not title:
		return None
	aliases = {
		"barbender": "Bar bender",
		"hellper": "Helper",
		"masson": "Mason",
	}
	title = aliases.get(title.lower(), title)
	if not frappe.db.exists("Manpower", title):
		frappe.get_doc({"doctype": "Manpower", "job_title": title}).insert(
			ignore_permissions=True
		)
	return title


def _daily_cost_rows(project=None, report_date=None):
	if not project or not report_date:
		return {"manpower": [], "material": []}

	# Absent employees are not counted, half days count 0.5 (fields from the Daily Cost Report app).
	item_meta = frappe.get_meta("Daily Cost Report Items")
	presence = "1"
	if item_meta.has_field("is_absent"):
		half = "WHEN COALESCE(dcri.half_day, 0) = 1 THEN 0.5 " if item_meta.has_field("half_day") else ""
		presence = f"CASE WHEN COALESCE(dcri.is_absent, 0) = 1 THEN 0 {half}ELSE 1 END"
	manpower_rows = frappe.db.sql(
		f"""
		SELECT
			GROUP_CONCAT(DISTINCT source_document ORDER BY source_document SEPARATOR ', ') AS source_document,
			employee_type,
			labor,
			SUM(cost) AS cost,
			SUM(presence) AS quantity,
			AVG(daily_salary) AS daily_salary
		FROM (
			SELECT
				dcr.name AS source_document,
				dcr.employee_type,
				COALESCE(NULLIF(TRIM(dcri.title), ''), NULLIF(TRIM(dcri.position), ''), dcr.employee_type) AS labor,
				{presence} AS presence,
				COALESCE(dcri.total_cost, 0) AS cost,
				COALESCE(NULLIF(dcri.daily_wage, 0), NULLIF(dcri.daily_salary_rate, 0), NULLIF(dcri.wage, 0), 0) AS daily_salary
			FROM `tabDaily Cost Report` dcr
			JOIN `tabDaily Cost Report Items` dcri ON dcri.parent = dcr.name
			WHERE dcr.project = %s AND dcr.date = %s AND dcr.docstatus = 1
		) source_rows
		GROUP BY employee_type, labor
		ORDER BY employee_type, labor
		""",
		(project, getdate(report_date)),
		as_dict=True,
	)
	manpower = []
	for row in manpower_rows:
		labor = _ensure_manpower_link(row.labor)
		if not labor:
			continue
		manpower.append(
			{
				"labor": labor,
				"employee_type": row.employee_type,
				"source_document": row.source_document,
				"description": labor,
				"unit": "Nos",
				"quantity": flt(row.quantity),
				"daily_salary": flt(row.daily_salary, 2),
				"this_period_expense": flt(row.cost, 2),
			}
		)

	material_rows = frappe.db.sql(
		"""
		SELECT
			GROUP_CONCAT(DISTINCT source_document ORDER BY source_document SEPARATOR ', ') AS source_document,
			item_code,
			item_name,
			SUM(qty) AS qty,
			uom,
			SUM(amount) AS amount,
			item_group,
			parent_item_group,
			custom_subcategory
		FROM (
			SELECT
				se.name AS source_document,
				sed.item_code,
				COALESCE(NULLIF(TRIM(sed.item_name), ''), sed.item_code) AS item_name,
				COALESCE(sed.qty, 0) AS qty,
				COALESCE(NULLIF(TRIM(sed.uom), ''), sed.stock_uom, '') AS uom,
				COALESCE(sed.amount, COALESCE(sed.qty, 0) * COALESCE(sed.basic_rate, 0)) AS amount,
				i.item_group,
				ig.parent_item_group,
				i.custom_subcategory
			FROM `tabStock Entry` se
			JOIN `tabStock Entry Detail` sed ON sed.parent = se.name
			JOIN `tabItem` i ON i.name = sed.item_code
			LEFT JOIN `tabItem Group` ig ON ig.name = i.item_group
			WHERE se.project = %s AND se.posting_date = %s AND se.docstatus = 1
				AND (se.stock_entry_type = 'Material Issue' OR se.purpose = 'Material Issue')
		) source_rows
		GROUP BY item_code, item_name, uom, item_group, parent_item_group, custom_subcategory
		ORDER BY item_name, item_code
		""",
		(project, getdate(report_date)),
		as_dict=True,
	)
	material = []
	for row in material_rows:
		item_code = row.item_code
		if not item_code:
			continue
		qty = flt(row.qty, 4)
		amount = flt(row.amount, 2)
		category = get_material_cost_category(
			row.item_group, row.parent_item_group, row.custom_subcategory
		)
		work_description = {
			"Fuel": "Lubricant",
			"Lubricant": "Lubricant",
			"Spare Parts": "Spare Part",
			"Construction Material": "Construction Material",
		}.get(category, "Miscellaneous")
		material_name = (
			frappe.db.get_value("Material", {"item": item_code}, "name")
			or frappe.db.get_value("Material", {"item": row.item_name}, "name")
			or frappe.db.get_value("Material", item_code, "name")
		)
		material.append(
			{
				"material": material_name,
				"item_code": item_code,
				"source_document": row.source_document,
				"description": row.item_name,
				"unit": row.uom,
				"unit_price": flt(amount / qty, 4) if qty else 0,
				"delivery_qty": qty,
				"consumed_qty": qty,
				"consumption_amount": amount,
				"work_description": work_description,
			}
		)
	return {"manpower": manpower, "material": material}


@frappe.whitelist()
def get_daily_costs(project=None, report_date=None):
	return _daily_cost_rows(project, report_date)


def _refresh_daily_cost_rows(doc):
	if not doc.project or not doc.report_date:
		return
	costs = _daily_cost_rows(doc.project, doc.report_date)
	_merge_cost_rows(doc, "daily_manpower", costs["manpower"], ("labor",))
	_merge_cost_rows(doc, "daily_material", costs["material"], ("item_code", "material"))


def _covers_date(row, report_date):
	start = getdate(row.start_date) if row.get("start_date") else None
	end = getdate(row.end_date) if row.get("end_date") else None
	if start and report_date < start:
		return False
	if end and report_date > end:
		return False
	return True


def _project_row(doctype, project, fields):
	"""Latest row of `doctype` for the project, reading only the fields the doctype really has.

	Sites differ (e.g. Weekly Plan has no `monthly_plan`; Contract Time Detail comes from another app),
	so a missing doctype or column gives an empty row instead of a SQL error."""
	if not frappe.db.exists("DocType", doctype):
		return frappe._dict()
	meta = frappe.get_meta(doctype)
	fields = [f for f in fields if f == "name" or meta.has_field(f)]
	if not meta.has_field("project"):
		return frappe._dict()
	rows = frappe.get_all(
		doctype,
		filters={"project": project},
		fields=fields,
		order_by="creation desc",
		limit=1,
		ignore_permissions=True,
	)
	return rows[0] if rows else frappe._dict()


def _set_project_value(values, fieldname, value):
	if value not in (None, "", 0, 0.0, False):
		values[fieldname] = value


@frappe.whitelist()
def get_project_defaults(project=None, report_date=None):
	"""Header values from the project and its plans. The Weekly Plan is only the one whose window
	covers `report_date` (none without a date): the latest plan of the project usually doesn't."""
	if not project:
		return {}

	values = {}
	project_doc = frappe.get_doc("Project", project)
	_set_project_value(values, "project_name", project_doc.get("project_name"))
	_set_project_value(values, "location", project_doc.get("location"))
	_set_project_value(values, "contract_amount", project_doc.get("revised_contract_amount"))

	contract_time = _project_row(
		"Contract Time Detail",
		project,
		["contract_amount", "signing_date", "site_handover_date", "commencement_date"],
	)
	_set_project_value(values, "contract_amount", contract_time.get("contract_amount"))

	variations = []
	if frappe.db.exists("DocType", "Project Variation"):
		variation_meta = frappe.get_meta("Project Variation")
		variation_fields = [f for f in ("client", "total_variation_amount") if variation_meta.has_field(f)]
		if variation_meta.has_field("project") and variation_fields:
			variations = frappe.get_all(
				"Project Variation",
				filters={"project": project},
				fields=variation_fields,
				ignore_permissions=True,
			)
	variation_amount = flt(sum(flt(row.get("total_variation_amount")) for row in variations), 2)
	_set_project_value(values, "variation_amount", variation_amount)
	for variation in variations:
		_set_project_value(values, "client", variation.get("client"))
		break

	master = _project_row(
		"Master Plan",
		project,
		["name", "contractor", "consultant", "client", "start_date", "end_date"],
	)
	operational = _project_row(
		"Operational Plan",
		project,
		["name", "project_calendar", "consultant", "client", "start_date", "end_date"],
	)
	monthly = _project_row(
		"Monthly Plan",
		project,
		["name", "operational_plan", "master_plan", "consultant", "client"],
	)
	weekly = _weekly_plan_for_date(project, report_date)

	_set_project_value(values, "master_plan", monthly.get("master_plan") or operational.get("project_calendar") or master.get("name"))
	_set_project_value(values, "operational_plan", monthly.get("operational_plan") or operational.get("name"))
	_set_project_value(values, "monthly_plan", weekly.get("monthly_plan") or monthly.get("name"))
	_set_project_value(values, "weekly_plan", weekly.get("name"))
	_set_project_value(values, "contractor", master.get("contractor"))
	_set_project_value(values, "consultant", master.get("consultant") or monthly.get("consultant") or operational.get("consultant") or weekly.get("consultant"))
	_set_project_value(values, "client", master.get("client") or monthly.get("client") or operational.get("client") or weekly.get("client"))
	# the project's own Client / Consultant win over the plans and variations
	_set_project_value(values, "client", project_doc.get("custom_client") or project_doc.get("customer"))
	_set_project_value(values, "consultant", project_doc.get("custom_consultant"))
	_set_project_value(values, "company", project_doc.get("company"))
	_set_project_value(values, "reporting_from", master.get("start_date") or operational.get("start_date"))
	_set_project_value(values, "reporting_to", master.get("end_date") or operational.get("end_date"))

	tasks = frappe.get_all(
		"Task",
		filters={"project": project, "docstatus": ("!=", 2)},
		fields=["custom_contract_amount"],
		ignore_permissions=True,
	)
	task_contract_amount = flt(sum(flt(row.get("custom_contract_amount")) for row in tasks), 2)
	if not flt(values.get("contract_amount")):
		_set_project_value(values, "contract_amount", task_contract_amount)

	return values


def _weekly_plan_for_date(project, report_date):
	"""The project's Weekly Plan covering report_date, with the fields the doctype has."""
	found = find_weekly_plan_for_date(project, report_date) if report_date else None
	if not found:
		return frappe._dict()
	meta = frappe.get_meta("Weekly Plan")
	fields = ["name"] + [f for f in ("monthly_plan", "consultant", "client") if meta.has_field(f)]
	return frappe.db.get_value("Weekly Plan", found["name"], fields, as_dict=True) or frappe._dict()


@frappe.whitelist()
def find_weekly_plan_for_date(project=None, report_date=None):
	"""Find a Weekly Plan covering the given report_date (optionally filtered by project)."""
	if not report_date:
		return None
	report_date = getdate(report_date)
	filters = [
		["start_date", "<=", str(report_date)],
		["end_date", ">=", str(report_date)],
	]
	if project:
		filters.append(["project", "=", project])
	rows = frappe.get_all(
		"Weekly Plan",
		filters=filters,
		fields=["name", "project", "start_date", "end_date"],
		order_by="start_date desc",
		limit=1,
		ignore_permissions=True,
	)
	return rows[0] if rows else None


@frappe.whitelist()
def get_daily_seed(weekly_plan=None, report_date=None, project=None):
	"""Build a blank Daily Monitoring day from the linked Weekly Plan."""
	if not weekly_plan:
		frappe.throw(_("Please select a Weekly Plan first."))
	if not report_date:
		frappe.throw(_("Please select a Report Date first."))

	wp = frappe.get_doc("Weekly Plan", weekly_plan)
	report_date = getdate(report_date)
	if not wp.start_date or not wp.end_date:
		frappe.throw(_("The selected Weekly Plan has no Start Date or End Date."))
	start = getdate(wp.start_date)
	end = getdate(wp.end_date)
	if report_date < start or report_date > end:
		frappe.throw(
			_("Report Date {0} is outside the Weekly Plan window {1} to {2}.").format(
				report_date, wp.start_date, wp.end_date
			)
		)

	day_no = date_diff(report_date, start) + 1
	if day_no < 1 or day_no > 7:
		frappe.throw(_("A Weekly Plan can seed only Day 1 to Day 7."))
	day_field = f"day_{day_no}"

	# Planned values for this day, per task and per resource, from the Weekly Plan.
	# The same engine feeds the Weekly Plan Progress tab, so plan and actual always match up.
	from construction_management.construction_management.weekly_progress import weekly_targets

	targets = weekly_targets(wp)
	day_key = str(report_date)
	hours_per_day = flt(wp.get("working_hour_per_day")) or 8.0

	progress = []
	for task_id, line in targets["tasks"].items():
		planned = flt(line["planned"].get(day_key))
		if not planned:
			continue
		task = frappe.db.get_value(
			"Task",
			task_id,
			[
				"project",
				"subject",
				"custom_pay_item_no",
				"custom_unit",
				"custom_unit_rate",
				"custom_contract_qty",
				"custom_todate_exexuted_qty",
			],
			as_dict=True,
		) or {}
		if project and task.get("project") != project:
			continue
		rate = flt(line["extra"].get("rate")) or flt(task.get("custom_unit_rate"))
		contract = flt(task.get("custom_contract_qty"))
		carried = flt(task.get("custom_todate_exexuted_qty"))
		progress.append(
			{
				"task": task_id,
				"bill_no": _bill_no_from_pay_item(task.get("custom_pay_item_no")),
				"pay_item": task_id,
				"activity": line["label"] or task.get("subject") or task_id,
				"uom": line["unit"] or task.get("custom_unit"),
				"contract_qty": contract,
				"revised_qty": contract,
				"planned_qty": planned,
				"executed_qty": 0,
				"previous_executed_qty": carried,
				"to_date_executed_qty": carried,
				"rate": rate,
				"planned_amount": flt(planned * rate, 2),
				"executed_amount": 0,
				"previous_amount": flt(carried * rate, 2),
				"to_date_amount": flt(carried * rate, 2),
			}
		)

	# Work Evaluation: one Operational row per machine and task, with the day's planned
	# hours, the standard output and the price share of the machine type's operation (XL-1).
	# The site adds start /
	# end time, OID status and actual qty; OID, Equipment hours and Physical Progress follow.
	evaluation = []
	equipment = {}
	machine_hours = {}
	for item in targets.get("work_items") or []:
		hours = flt(item["planned"].get(day_key))
		if not hours or not item.get("machinery"):
			continue
		# Equipment Expense rows need a plate no.: use the planned one, else look one up by type.
		plate_no = item.get("plate_no") or _equipment_master_id(item["machinery"])
		row = {
			"machinery": item["machinery"],
			"plate_no": plate_no,
			"oid": "Operational",
			"task": item["task"],
			"unit": item.get("unit"),
			"planned_hour": flt(hours, 2),
			"standard_output": flt(item.get("standard")),
			"actual_qty": 0,
		}
		if item.get("operation") or flt(item.get("price_share")):
			row["price_share"] = flt(item.get("price_share"))
		evaluation.append(row)
		machine = plate_no or item["machinery"]
		machine_hours[machine] = machine_hours.get(machine, 0) + hours
		# Equipment Expense: only the machine and its rental rate. Hours come from OID on save.
		if plate_no and plate_no not in equipment:
			meta = _equipment_defaults(plate_no)
			equipment[plate_no] = {
				"equipment": meta.get("equipment") or item["machinery"],
				"plate_no": plate_no,
				"ownership": meta.get("ownership") or "Own",
				"use_type": meta.get("use_type") or "Direct",
				"equipment_group": meta.get("equipment_group") or _equipment_group_from_text(item["machinery"]),
				"subgroup": meta.get("subgroup") or item["machinery"],
				"rental_rate_op": flt(item.get("rate")),
			}

	# A machine planned on several tasks: each of its rows carries the machine's hours for the day.
	for row in evaluation:
		row["planned_hour"] = flt(machine_hours.get(row["plate_no"] or row["machinery"]), 2)

	# Manpower and material: planned values only. Actuals come from the Daily Cost Report and
	# Stock Entries (merged on every save) or are typed in on site.
	manpower = []
	for line in targets["manpower"].values():
		planned = flt(line["planned"].get(day_key))
		if not planned:
			continue
		manpower.append(
			{
				"description": line["label"],
				"labor": line["key"],
				"unit": "Nos",
				"planned_qty": flt(planned, 4),
				# Default pay rate for a row typed on site (indexed hourly rate × hours per day).
				"daily_salary": flt(flt(line["extra"].get("hourly_rate")) * hours_per_day, 2),
			}
		)

	material = []
	for line in targets["material"].values():
		planned = flt(line["planned"].get(day_key))
		if not planned:
			continue
		material.append(
			{
				"material": line["key"],
				"description": line["label"],
				"unit": line["unit"],
				"unit_price": flt(line["extra"].get("unit_rate")),
				"planned_qty": flt(planned, 4),
				"standard_consumption": flt(line["extra"].get("standard_consumption")),
			}
		)

	# Machines and materials with history in earlier reports come too (no plan figures), so the
	# day lists them as soon as it is loaded.
	previous_equipment, previous_material = _previous_resource_rows(wp.project, report_date)
	for row in previous_equipment:
		equipment.setdefault(row["plate_no"], row)
	planned_materials = {row["material"] for row in material}
	material.extend(row for row in previous_material if row["material"] not in planned_materials)

	return {
		"weekly_plan": weekly_plan,
		"project": wp.project,
		"report_date": str(report_date),
		"day_no": day_no,
		"day_field": day_field,
		"progress": progress,
		"machinery_evaluation": evaluation,
		"equipment": list(equipment.values()),
		"manpower": manpower,
		"material": material,
		"fuel": [],
		"subcontract": [],
	}


# Work Evaluation pick lists: only the machines located at the report's project
# (Equipment Master.location is the project).
EQUIPMENT_TEXT_FIELDS = (
	"equipment_name",
	"equipment_category",
	"equipment_sub_category",
	"plate_number",
	"make",
	"model",
)


def _project_equipment(project):
	"""Equipment Master rows located at the project, each with the Machinery type it maps to."""
	if not project:
		return []
	rows = frappe.get_all(
		"Equipment Master",
		filters={"location": project},
		fields=["name", *EQUIPMENT_TEXT_FIELDS],
		order_by="plate_number asc, name asc",
	)
	names = frappe.get_all("Machinery", pluck="name")
	by_length = sorted((name for name in names if name), key=len, reverse=True)
	for row in rows:
		text = " ".join(str(row.get(field) or "") for field in EQUIPMENT_TEXT_FIELDS).lower()
		row.machinery = next((name for name in names if name and name.lower() == text), None) or next(
			(name for name in by_length if name.lower() in text), None
		)
	return rows


def _query_filters(filters):
	return frappe.parse_json(filters) if isinstance(filters, str) else (filters or {})


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def machinery_query(doctype, txt, searchfield, start, page_len, filters):
	"""Machinery types that have equipment located at the project."""
	project = _query_filters(filters).get("project")
	types = sorted({row.machinery for row in _project_equipment(project) if row.machinery})
	txt = (txt or "").lower()
	types = [name for name in types if txt in name.lower()]
	return [[name] for name in types[cint(start) : cint(start) + cint(page_len)]]


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def equipment_query(doctype, txt, searchfield, start, page_len, filters):
	"""Equipment located at the project, of the row's Machinery type when one is set."""
	filters = _query_filters(filters)
	machinery = filters.get("machinery")
	txt = (txt or "").lower()
	rows = [
		row
		for row in _project_equipment(filters.get("project"))
		if (not machinery or row.machinery == machinery)
		and (
			not txt
			or any(
				txt in str(row.get(field) or "").lower() for field in ("name", "plate_number", "equipment_name")
			)
		)
	]
	return [
		[row.name, row.plate_number or "", row.equipment_name or ""]
		for row in rows[cint(start) : cint(start) + cint(page_len)]
	]


@frappe.whitelist()
def plate_machinery(plate_no=None):
	"""The Machinery type of an Equipment Master record (by its name, category and model)."""
	if not plate_no or not frappe.db.exists("Equipment Master", plate_no):
		return None
	frappe.has_permission("Equipment Master", "read", plate_no, throw=True)
	return _equipment_defaults(plate_no).get("equipment")
