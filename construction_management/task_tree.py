"""Task tree shown as a BOQ, and the Task changes it needs.

Group tasks show the total of every pay item under them. Deleting a task used to go in circles:
ERPNext saves the parent again when a child is deleted (so any problem on the parent blocks the
child), and a Task and its Cost Break Down point at each other, so neither could be deleted
first. ``BOQTask`` and ``delete_task_tree`` fix that.

A pay item with a Work Operation shows its operations as child rows (``OPERATION_PREFIX`` + the
Work Operation Item name). They are display rows only: group and project totals add up tasks, never
operations. Task Subject is a Small Text (``ensure_task_subject_text``) so long BOQ descriptions fit.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, get_link_to_form

from erpnext.projects.doctype.task.task import Task

BOQ_FIELDS = ("custom_pay_item_no", "custom_unit", "custom_contract_qty", "custom_unit_rate")
OPERATION_PREFIX = "WOP::"

# Qty, unit rate and amount keep up to 7 decimals (precision 7 on the custom fields).
BOQ_PRECISION = 7


class BOQTask(Task):
	def validate(self):
		super().validate()
		self.set_contract_amount()

	def set_contract_amount(self):
		"""Amount = Qty x Unit Rate. A lump sum (no rate) keeps the amount it was given."""
		qty, rate = flt(self.get("custom_contract_qty")), flt(self.get("custom_unit_rate"))
		if not (qty and rate):
			return
		changed = self.is_new() or not flt(self.get("custom_contract_amount")) or any(
			self.has_value_changed(f) for f in ("custom_contract_qty", "custom_unit_rate")
		)
		if changed:
			self.custom_contract_amount = flt(qty * rate, BOQ_PRECISION)

	def on_trash(self):
		children = frappe.get_all("Task", filters={"parent_task": self.name}, pluck="name", limit=6)
		if children:
			frappe.throw(
				_("{0} has child tasks: {1}. Delete them first, or use Delete in the Task tree, "
				  "which deletes a group with all its tasks.").format(
					get_link_to_form("Task", self.name), _task_links(children)
				),
				title=_("Task Has Child Tasks"),
			)

		blocking = _dependents(self.name, exclude=self.parent_task)
		if blocking:
			frappe.throw(
				_("Other tasks depend on {0}: {1}. Remove it from their Dependencies first.").format(
					get_link_to_form("Task", self.name), _task_links(blocking)
				),
				title=_("Task Is a Dependency"),
			)

		unlink_from_parent(self.name, self.parent_task)
		# The Cost Break Down stays; it just no longer points at the deleted task.
		frappe.db.set_value("Cost Break Down", {"task": self.name}, "task", None, update_modified=False)
		self.update_nsm_model()


def unlink_from_parent(task, parent_task):
	"""Drop the task from its parent's Dependencies without saving (and re-checking) the parent."""
	if not parent_task or not frappe.db.exists("Task", parent_task):
		return
	frappe.db.delete("Task Depends On", {"parenttype": "Task", "parent": parent_task, "task": task})
	remaining = frappe.get_all(
		"Task Depends On", filters={"parenttype": "Task", "parent": parent_task}, pluck="task", order_by="idx asc"
	)
	depends_on_tasks = "".join(f"{name}," for name in dict.fromkeys(remaining))
	frappe.db.set_value("Task", parent_task, "depends_on_tasks", depends_on_tasks, update_modified=False)


def _dependents(task, exclude=None):
	parents = frappe.get_all(
		"Task Depends On", filters={"parenttype": "Task", "task": task}, pluck="parent", distinct=True
	)
	return [name for name in parents if name != exclude]


def _task_links(names, limit=5):
	links = ", ".join(get_link_to_form("Task", name) for name in names[:limit])
	if len(names) > limit:
		links += " " + _("and more")
	return links


def get_subtree(task):
	"""The task and every task under it, parents first. Safe even if the data has a cycle."""
	order, seen, level = [task], {task}, [task]
	while level:
		children = frappe.get_all("Task", filters={"parent_task": ["in", level]}, pluck="name")
		level = [name for name in children if name not in seen]
		seen.update(level)
		order.extend(level)
	return order


@frappe.whitelist(methods=["POST"])
def delete_task_tree(name: str):
	"""Delete a task and every task under it, deepest first. If one cannot go, none go."""
	root = frappe.get_doc("Task", name)
	root.check_permission("delete")
	names = get_subtree(name)
	for task in names[1:]:
		frappe.has_permission("Task", "delete", doc=task, throw=True)

	outside = [
		row.parent
		for row in frappe.get_all(
			"Task Depends On",
			filters={"parenttype": "Task", "task": ["in", names], "parent": ["not in", names]},
			fields=["parent", "task"],
		)
		if not (row.task == name and row.parent == root.parent_task)
	]
	if outside:
		frappe.throw(
			_("Tasks outside this group depend on tasks inside it: {0}. Remove those Dependencies first.").format(
				_task_links(list(dict.fromkeys(outside)))
			),
			title=_("Task Is a Dependency"),
		)

	# Dependencies between the tasks being deleted go with them.
	frappe.db.delete("Task Depends On", {"parenttype": "Task", "parent": ["in", names], "task": ["in", names]})
	for task in reversed(names):
		frappe.delete_doc("Task", task)
	return len(names)


def _group_total(lft, rgt):
	"""Total contract amount of the pay items (leaf tasks) inside a group."""
	if not (lft and rgt):
		return 0.0
	return flt(
		frappe.db.sql(
			"""select sum(custom_contract_amount) from `tabTask`
			where lft > %s and rgt < %s and is_group = 0 and status != 'Cancelled'""",
			(lft, rgt),
		)[0][0]
	)


@frappe.whitelist()
def get_group_totals(names: str | list):
	"""Current totals of group tasks, to refresh the tree after an edit."""
	names = frappe.parse_json(names) if isinstance(names, str) else names
	totals = {}
	for name in names or []:
		if not frappe.has_permission("Task", "read", doc=name):
			continue
		lft, rgt = frappe.db.get_value("Task", name, ["lft", "rgt"]) or (None, None)
		totals[name] = _group_total(lft, rgt)
	return totals


@frappe.whitelist()
def get_root_total(project: str | None = None, task: str | None = None):
	"""Total of the tree's root: the filtered group task, else the project, else every task."""
	if task:
		frappe.has_permission("Task", "read", doc=task, throw=True)
		lft, rgt = frappe.db.get_value("Task", task, ["lft", "rgt"]) or (None, None)
		return _group_total(lft, rgt)
	frappe.has_permission("Task", "read", throw=True)
	condition = "and project = %(project)s" if project else ""
	return flt(
		frappe.db.sql(
			f"""select sum(custom_contract_amount) from `tabTask`
			where is_group = 0 and status != 'Cancelled' {condition}""",
			{"project": project},
		)[0][0]
	)


@frappe.whitelist(methods=["POST"])
def set_boq_line(
	name: str,
	subject: str | None = None,
	pay_item_no: str | None = None,
	uom: str | None = None,
	qty: float | None = None,
	rate: float | None = None,
):
	"""Save a task's pay item no, unit, qty and unit rate from the tree."""
	doc = frappe.get_doc("Task", name)
	doc.check_permission("write")
	if subject:
		doc.subject = subject
	doc.custom_pay_item_no = pay_item_no or None
	doc.custom_unit = uom or None
	doc.custom_contract_qty = flt(qty, BOQ_PRECISION)
	doc.custom_unit_rate = flt(rate, BOQ_PRECISION)
	doc.save()
	return {"amount": doc.custom_contract_amount, "subject": doc.subject}


@frappe.whitelist(methods=["POST"])
def add_boq_lines(data: str | list, parent: str, project: str | None = None):
	"""Add several pay items under ``parent``, each with pay item no, unit, qty and unit rate."""
	rows = frappe.parse_json(data) or []
	is_root = parent in ("All Tasks", project) or not frappe.db.exists("Task", parent)
	if not is_root:
		frappe.has_permission("Task", "read", doc=parent, throw=True)
	values = {
		"doctype": "Task",
		"parent_task": None if is_root else parent,
		"project": project if is_root else frappe.db.get_value("Task", parent, "project"),
	}
	created = []
	for row in rows:
		if not row.get("subject"):
			continue
		doc = frappe.get_doc(
			{
				**values,
				"subject": row.get("subject"),
				"is_group": cint(row.get("is_group")),
				"custom_pay_item_no": row.get("pay_item_no") or None,
				"custom_unit": row.get("uom") or None,
				"custom_contract_qty": flt(row.get("qty"), BOQ_PRECISION),
				"custom_unit_rate": flt(row.get("rate"), BOQ_PRECISION),
			}
		)
		doc.insert()
		created.append(doc.name)
	return created


@frappe.whitelist()
def get_boq_tree_nodes(
	doctype="Task", parent=None, task=None, project=None, is_root=False, **kwargs
):
	"""Task tree nodes enriched with the BOQ columns shown in the tree view."""
	from erpnext.projects.doctype.task.task import get_children

	if parent and not cint(is_root) and not task and _is_pay_item(parent):
		return _operation_nodes(parent)

	nodes = get_children(
		doctype, parent=parent, task=task, project=project, is_root=is_root
	)
	if not nodes:
		return []

	names = [node.get("value") for node in nodes if node.get("value")]
	detail_rows = frappe.get_all(
		"Task",
		filters={"name": ["in", names]},
		fields=[
			"name",
			"is_group",
			"custom_pay_item_no",
			"custom_unit_rate",
			"custom_contract_qty",
			"custom_unit",
			"custom_contract_amount",
			"cost_break_down",
			"project",
			"company",
			"lft",
			"rgt",
		],
	)
	details = {row.name: row for row in detail_rows}
	with_operations = _tasks_with_operations([row.name for row in detail_rows if not row.is_group])

	cbd_direct = {}
	direct_names = [row.get("cost_break_down") for row in detail_rows if row.get("cost_break_down")]
	if direct_names:
		for row in frappe.get_all(
			"Cost Break Down",
			filters={"name": ["in", direct_names]},
			fields=["name", "total_unit_cost"],
		):
			cbd_direct[row.name] = row

	cbd_by_task = {}
	if names:
		for row in frappe.db.sql(
			"""
			SELECT c.task, c.name, c.total_unit_cost
			FROM `tabCost Break Down` c
			INNER JOIN (
				SELECT task, MAX(modified) AS modified
				FROM `tabCost Break Down`
				WHERE task IN %(names)s
				GROUP BY task
			) latest
				ON latest.task = c.task AND latest.modified = c.modified
			""",
			{"names": names},
			as_dict=True,
		):
			cbd_by_task[row.task] = row

	for node in nodes:
		name = node.get("value")
		detail = details.get(name) or frappe._dict()

		node["is_group"] = int(detail.get("is_group") or 0)
		node["pay_item_no"] = detail.get("custom_pay_item_no") or ""
		node["unit_rate"] = flt(detail.get("custom_unit_rate"))
		qty = detail.get("custom_contract_qty")
		node["qty"] = flt(qty) if qty is not None else None
		node["uom"] = detail.get("custom_unit") or ""
		node["project"] = detail.get("project")
		node["currency"] = _currency(detail.get("company"))
		node["amount"] = flt(detail.get("custom_contract_amount"))
		if node["is_group"]:
			node["amount"] = _group_total(detail.get("lft"), detail.get("rgt"))
		elif name in with_operations:
			# opens to show its operations; still a pay item, not a group
			node["expandable"] = 1
			node["has_operations"] = 1

		linked = detail.get("cost_break_down")
		if linked and linked in cbd_direct:
			node["cbd"] = linked
			node["cbd_total_unit_cost"] = flt(cbd_direct[linked].get("total_unit_cost"))
		else:
			cbd = cbd_by_task.get(name) or frappe._dict()
			node["cbd"] = cbd.get("name")
			node["cbd_total_unit_cost"] = (
				flt(cbd.get("total_unit_cost")) if cbd.get("name") else None
			)

	return nodes


def _is_pay_item(name):
	return frappe.db.get_value("Task", name, "is_group") == 0


def _tasks_with_operations(tasks):
	if not tasks or not frappe.db.exists("DocType", "Work Operation Item"):
		return set()
	return set(
		frappe.get_all(
			"Work Operation Item",
			filters={"parenttype": "Work Operation", "parent": ("in", tasks)},
			pluck="parent",
			distinct=True,
		)
	)


def _operation_nodes(task):
	"""The task's Work Operation rows as tree nodes. Amount = price share x task qty, shown only."""
	frappe.has_permission("Task", "read", doc=task, throw=True)
	if not frappe.db.exists("DocType", "Work Operation Item"):
		return []
	detail = frappe.db.get_value(
		"Task", task, ["custom_contract_qty", "custom_unit", "custom_unit_rate", "company"], as_dict=True
	)
	qty, rate = flt(detail.custom_contract_qty), flt(detail.custom_unit_rate)
	currency = _currency(detail.company)
	nodes = []
	for row in frappe.get_all(
		"Work Operation Item",
		filters={"parenttype": "Work Operation", "parent": task},
		fields=["name", "operation_name", "machinery", "price_share", "standard_output", "is_support"],
		order_by="idx asc",
	):
		share = flt(row.price_share)
		nodes.append(
			{
				"value": OPERATION_PREFIX + row.name,
				"title": row.operation_name or row.name,
				"expandable": 0,
				"is_group": 0,
				"is_operation": 1,
				"task": task,
				"work_operation": task,
				"machinery": row.machinery or "",
				"is_support": cint(row.is_support),
				"standard_output": flt(row.standard_output),
				"uom": detail.custom_unit or "",
				"qty": qty,
				"unit_rate": share,
				"amount": flt(share * qty),
				"share_pct": flt(share / rate * 100, 1) if rate else None,
				"currency": currency,
			}
		)
	return nodes


def ensure_task_subject_text():
	"""after_migrate: Task Subject as Small Text (BOQ descriptions run past 140 characters).

	The property setters also ship as fixtures, but a fixture import never alters the table, so
	this makes sure the column follows (and drops the index a TEXT column cannot keep)."""
	from frappe.custom.doctype.property_setter.property_setter import make_property_setter

	for prop, value, prop_type in (("search_index", "0", "Check"), ("fieldtype", "Small Text", "Select")):
		if frappe.db.get_value(
			"Property Setter", {"doc_type": "Task", "field_name": "subject", "property": prop}, "value"
		) != value:
			make_property_setter(
				"Task", "subject", prop, value, prop_type, validate_fields_for_doctype=False,
				is_system_generated=False,
			)
	column_type = frappe.db.sql(
		"""select data_type from information_schema.columns
		where table_schema = database() and table_name = 'tabTask' and column_name = 'subject'"""
	)
	if column_type and column_type[0][0].lower() not in ("text", "mediumtext", "longtext"):
		# an index on the varchar would block the change to TEXT on some MariaDB versions
		for key in {row[2] for row in frappe.db.sql("show index from `tabTask` where Column_name = 'subject'")}:
			if key != "PRIMARY":
				frappe.db.sql_ddl(f"alter table `tabTask` drop index `{key}`")
		frappe.clear_cache(doctype="Task")
		frappe.db.updatedb("Task")


def _currency(company):
	currency = company and frappe.get_cached_value("Company", company, "default_currency")
	return currency or frappe.db.get_default("currency") or "ETB"
