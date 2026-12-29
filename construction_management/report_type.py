"""Work Type of a BOQ line: Normal or Structure (Task field ``custom_report_type``, default Normal).

Structure items are reported on Daily Monitoring's Structure Income tab, Normal items on Physical
Progress. Every task carries its own value: changing it on a bill or section changes every task
under it, and a new task takes the Work Type of its parent group.
"""

import frappe
from frappe import _

STRUCTURE = "Structure"
NORMAL = "Normal"
WORK_TYPES = (NORMAL, STRUCTURE)
FIELD = "custom_report_type"


def has_field():
	return frappe.get_meta("Task").has_field(FIELD)


def report_type(task, cache):
	"""The Work Type of ``task`` and the task it is read from: (type, source task, own).

	A task normally has its own value. One without (created before the field existed, or in
	code that skipped the default) follows the nearest task above it that has one."""
	seen = set()
	current = task
	while current in cache and current not in seen:
		seen.add(current)
		row = cache[current]
		value = row.get(FIELD)
		if value in WORK_TYPES:
			return value, current, current == task
		current = row.parent_task
	return NORMAL, None, False


def is_structure(task, cache):
	return report_type(task, cache)[0] == STRUCTURE


def _descendants(task):
	row = frappe.db.get_value("Task", task, ["lft", "rgt", "project"], as_dict=True)
	if not row or not row.lft or not row.rgt:
		return []
	filters = {"lft": [">", row.lft], "rgt": ["<", row.rgt]}
	if row.project:
		filters["project"] = row.project
	return frappe.get_all("Task", filters=filters, pluck="name")


def cascade(task, value):
	"""Give every task under ``task`` the same Work Type."""
	names = _descendants(task)
	if names:
		frappe.db.set_value("Task", {"name": ["in", names]}, FIELD, value, update_modified=False)
	return len(names)


@frappe.whitelist(methods=["POST"])
def set_report_type(task: str, value: str = NORMAL):
	"""Set the Work Type of a task and of every task under it (task tree action)."""
	value = value or NORMAL
	if value not in WORK_TYPES:
		frappe.throw(_("Work Type must be {0} or {1}.").format(NORMAL, STRUCTURE))
	if not has_field():
		frappe.throw(_("Run bench migrate first: the Work Type field is missing on Task."))
	frappe.has_permission("Task", "write", task, throw=True)
	frappe.db.set_value("Task", task, FIELD, value)
	return {"value": value, "updated": cascade(task, value) + 1}


# ── Task doc events ───────────────────────────────────────────────────────────────────────


def inherit_from_parent(doc, method=None):
	"""before_insert: a new task under a Structure group is Structure too."""
	if not has_field() or not doc.get("parent_task"):
		return
	parent = frappe.db.get_value("Task", doc.parent_task, FIELD)
	if parent == STRUCTURE and doc.get(FIELD) in (None, "", NORMAL):
		doc.set(FIELD, STRUCTURE)
	elif not doc.get(FIELD):
		doc.set(FIELD, parent or NORMAL)


def cascade_on_change(doc, method=None):
	"""on_update: a group whose Work Type changed passes it to every task under it."""
	if not has_field() or not doc.get("is_group") or not doc.get(FIELD):
		return
	if doc.has_value_changed(FIELD):
		cascade(doc.name, doc.get(FIELD))
