"""Fill the Task Work Type (Normal / Structure) on existing tasks.

Before, a task counted as Structure when the subject of its top-level group contained
"structure"; that is written into the field now, so Daily Monitoring reports stay the same.
The short-lived values "Physical Progress" / empty become Normal; "Structure" is kept."""

import frappe

FIELD = "custom_report_type"


def execute():
	if not frappe.get_meta("Task").has_field(FIELD):
		# Patches run before fixtures are synced: on a site without the field, create it now.
		from frappe.utils.fixtures import sync_fixtures

		sync_fixtures("construction_management")
		frappe.clear_cache(doctype="Task")
		if not frappe.get_meta("Task").has_field(FIELD):
			return
	tasks = frappe.get_all("Task", fields=["name", "subject", "parent_task", FIELD])
	by_name = {row.name: row for row in tasks}

	def was_structure(row):
		# the nearest task with a value set wins, else the top-level group's subject
		seen = set()
		while row.name not in seen:
			seen.add(row.name)
			if row.get(FIELD) == "Structure":
				return True
			if row.get(FIELD) == "Physical Progress":
				return False
			if not (row.parent_task and row.parent_task in by_name):
				break
			row = by_name[row.parent_task]
		return "structure" in (row.subject or "").lower()

	structure, normal = [], []
	for row in tasks:
		(structure if was_structure(row) else normal).append(row.name)
	for value, names in (("Structure", structure), ("Normal", normal)):
		for start in range(0, len(names), 500):
			frappe.db.sql(
				f"update `tabTask` set `{FIELD}` = %s where name in %s",
				(value, tuple(names[start : start + 500])),
			)
