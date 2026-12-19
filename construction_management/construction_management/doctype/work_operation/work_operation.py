# Copyright (c) 2026, Friends ERP and contributors
# For license information, please see license.txt

"""Work Operation: the operations of one BOQ pay item, with their price shares (XL-1).

One Work Operation per pay item (leaf Task, named after it); its **Operations** table
(``Work Operation Item``) lists the operations, each done by its own machines: e.g.
backfill = Production 48.51 + Loading 7.38 + Hauling 66.11 + Placing 73 = unit rate 195.
Every machine records only its own output on its operation. In Daily Monitoring:

	operation qty      = Σ actual qty of the machines on that operation
	pay item revenue   = Σ operation qty × price share
	pay item executed  = revenue ÷ pay item unit rate   (equivalent qty)

Work Evaluation and Weekly Plan machine rows link the operation row (``Work Operation
Item``) through ``operation_query``. A pay item without operations is treated as one
operation whose price share is the whole rate (plain sum of machine qty).
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

ROUNDING = 0.01
ITEM = "Work Operation Item"
OPERATION_READERS = ("Work Operation", "Daily Monitoring", "Weekly Plan")
ITEM_FIELDS = [
	"name",
	"parent",
	"idx",
	"operation_name",
	"machinery",
	"price_share",
	"standard_output",
	"is_support",
]


class WorkOperation(Document):
	def validate(self):
		task = frappe.db.get_value(
			"Task",
			self.task,
			["project", "is_group", "custom_unit_rate", "subject", "custom_pay_item_no"],
			as_dict=True,
		)
		if not task:
			frappe.throw(_("Task {0} does not exist.").format(self.task))
		if cint(task.is_group):
			frappe.throw(_("Operations belong to a pay item (leaf task), not to the group {0}.").format(self.task))
		self.project = task.project
		self.task_unit_rate = flt(task.custom_unit_rate)

		seen = set()
		for row in self.operations:
			row.operation_name = (row.operation_name or "").strip()
			key = row.operation_name.lower()
			if key in seen:
				frappe.throw(_("Operation {0} appears twice (row {1}).").format(row.operation_name, row.idx))
			seen.add(key)
			if flt(row.price_share) < 0:
				frappe.throw(_("Price share cannot be negative (row {0}).").format(row.idx))
			if cint(row.is_support):
				row.price_share = 0

		self._check_removed_operations()
		rate = flt(task.custom_unit_rate)
		self.total_price_share = flt(sum(flt(row.price_share) for row in self.operations), 2)
		self.remaining_price_share = flt(rate - self.total_price_share, 2) if rate else 0
		label = task.custom_pay_item_no or task.subject or self.task
		if rate and self.total_price_share > rate + ROUNDING:
			frappe.throw(
				_("The price shares of pay item {0} add up to {1}, more than its unit rate {2}.").format(
					label,
					frappe.format(self.total_price_share, "Currency"),
					frappe.format(rate, "Currency"),
				)
			)
		if rate and self.total_price_share < rate - ROUNDING:
			frappe.msgprint(
				_("Price shares of pay item {0}: {1} of {2} assigned, {3} still to assign.").format(
					label,
					frappe.format(self.total_price_share, "Currency"),
					frappe.format(rate, "Currency"),
					frappe.format(self.remaining_price_share, "Currency"),
				),
				indicator="orange",
				alert=True,
			)


	def _check_removed_operations(self):
		"""Work Evaluation and Weekly Plan rows link operation rows by name: an operation in
		use cannot be removed (rename it or change its share instead)."""
		before = self.get_doc_before_save()
		if not before:
			return
		kept = {row.name for row in self.operations}
		for row in before.operations:
			if row.name in kept:
				continue
			for doctype, label in (
				("Daily Monitoring Machinery Evaluation", _("Daily Monitoring")),
				("Daily Task Machinery Scheduling", _("Weekly Plan")),
			):
				parent = frappe.db.get_value(doctype, {"operation": row.name}, "parent")
				if parent:
					frappe.throw(
						_("Operation {0} is used in {1} {2} and cannot be removed.").format(
							row.operation_name, label, parent
						)
					)


def _as_operation(row):
	row = frappe._dict(row)
	row.task = row.parent
	row.sequence = row.idx
	return row


def task_operations(tasks):
	"""{task: [operation, ...]} in table order, for the given tasks."""
	tasks = [task for task in set(tasks or []) if task]
	if not tasks or not frappe.db.exists("DocType", ITEM):
		return {}
	out = {}
	for row in frappe.get_all(
		ITEM,
		filters={"parenttype": "Work Operation", "parent": ("in", tasks)},
		fields=ITEM_FIELDS,
		order_by="parent asc, idx asc",
	):
		out.setdefault(row.parent, []).append(_as_operation(row))
	return out


def get_operation_row(name):
	"""One operation row by name (``Work Operation Item``), or None."""
	if not name:
		return None
	row = frappe.db.get_value(ITEM, {"name": name, "parenttype": "Work Operation"}, ITEM_FIELDS, as_dict=True)
	return _as_operation(row) if row else None


def resolve_operation(operations_by_task, task, machinery=None, operation=None):
	"""The operation a machine row works on: the one named, else the task's operation for
	that machine type (first in table order). None when the task has no matching operation."""
	operations = operations_by_task.get(task) or []
	if operation:
		return next((row for row in operations if row.name == operation), None)
	if machinery:
		return next((row for row in operations if row.machinery == machinery), None)
	return None


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def operation_query(doctype, txt, searchfield, start, page_len, filters):
	"""Link search for an operation row, filtered by ``task`` (or ``project``)."""
	filters = frappe.parse_json(filters) or {}
	conditions = {"parenttype": "Work Operation"}
	if filters.get("task"):
		conditions["parent"] = filters["task"]
	elif filters.get("project"):
		conditions["parent"] = (
			"in",
			frappe.get_all("Work Operation", filters={"project": filters["project"]}, pluck="name") or [""],
		)
	rows = frappe.get_all(
		ITEM,
		filters=conditions,
		or_filters={"name": txt, "operation_name": ("like", f"%{txt}%")} if txt else None,
		fields=["name", "operation_name", "parent", "price_share"],
		order_by="parent asc, idx asc",
		start=start,
		page_length=page_len,
	)
	return [
		(row.name, row.operation_name, f"{row.parent} · {frappe.format(row.price_share, 'Currency')}")
		for row in rows
	]


@frappe.whitelist()
def get_operation(name):
	"""Operation row values for the forms (pay item, price share, standard output)."""
	# The operation is picked on Daily Monitoring and Weekly Plan rows: users of those forms may
	# read it without a role on Work Operation itself.
	if not any(frappe.has_permission(dt, "read") for dt in OPERATION_READERS):
		frappe.throw(_("Not permitted to read Work Operation"), frappe.PermissionError)
	row = get_operation_row(name)
	return row or {}


@frappe.whitelist()
def get_operations_from_cbd(task):
	"""Operation rows from the machinery lines of the task's Cost Break Down, splitting the
	unit rate by each machine's share of the CBD hourly machinery cost. A starting point:
	rename the operations and adjust the shares afterwards."""
	meta = frappe.db.get_value("Task", task, ["cost_break_down", "custom_unit_rate"], as_dict=True) or {}
	cbd_name = meta.get("cost_break_down") or frappe.db.get_value(
		"Cost Break Down", {"task": task, "docstatus": ("<", 2)}, "name", order_by="modified desc"
	)
	if not cbd_name:
		frappe.throw(_("Pay item {0} has no Cost Break Down.").format(task))
	cbd = frappe.get_doc("Cost Break Down", cbd_name)
	lines = [row for row in cbd.get("machineries") or [] if row.get("type")]
	if not lines:
		frappe.throw(_("Cost Break Down {0} has no machinery.").format(cbd_name))
	rate = flt(meta.get("custom_unit_rate")) or flt(cbd.get("total_unit_cost"))
	shares = split_rate(rate, [flt(row.get("hourly_cost")) for row in lines])
	rows, used = [], set()
	for row, share in zip(lines, shares):
		name, suffix = row.type, 2
		while name.lower() in used:
			name = f"{row.type} {suffix}"
			suffix += 1
		used.add(name.lower())
		rows.append(
			{
				"operation_name": name,
				"machinery": row.type,
				"price_share": share,
				"standard_output": flt(row.get("hourly_output")) or flt(cbd.get("hourly_output_eq")),
			}
		)
	return rows


def split_rate(rate, weights):
	"""Split ``rate`` in proportion to ``weights`` (equal when they are all 0), rounded to 2
	decimals with the last part absorbing the rounding so the parts add up to ``rate``."""
	if not weights:
		return []
	total = sum(flt(weight) for weight in weights)
	parts = []
	for weight in weights[:-1]:
		share = flt(weight) / total if total else 1 / len(weights)
		parts.append(flt(rate * share, 2))
	parts.append(flt(rate - sum(parts), 2))
	return parts
