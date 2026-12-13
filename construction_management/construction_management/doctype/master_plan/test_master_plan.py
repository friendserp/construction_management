# Copyright (c) 2026, Friends ERP and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from construction_management.construction_management.doctype.master_plan.master_plan import (
	_task_summary_parents,
	compute_schedule,
)


class TestMasterPlan(FrappeTestCase):
	def test_summary_parent_is_lowest_group(self):
		bill = frappe.get_doc({"doctype": "Task", "subject": "Test Bill", "is_group": 1}).insert()
		group = frappe.get_doc({
			"doctype": "Task",
			"subject": "Test Lowest Group",
			"parent_task": bill.name,
			"is_group": 1,
		}).insert()
		leaf = frappe.get_doc({
			"doctype": "Task",
			"subject": "Test Leaf",
			"parent_task": group.name,
			"is_group": 0,
		}).insert()

		meta = _task_summary_parents([leaf.name])[leaf.name]
		self.assertEqual(meta["summary_parent_id"], group.name)
		self.assertEqual(meta["summary_parent_name"], "Test Lowest Group")

	def test_schedule_without_sequencing_keeps_task_starts(self):
		"""MP-1: no sequencing means no invented Finish-to-Start chain."""
		tasks = [
			{"task_id": "T1", "task_name": "A", "duration": 3, "start_date": "2027-01-04"},
			{"task_id": "T2", "task_name": "B", "duration": 2, "start_date": "2027-01-04"},
		]
		with patch("frappe.db.set_value") as set_value:
			data = compute_schedule(
				start_date="2027-01-04", end_date="2027-02-28", holidays=[], tasks=tasks,
				sequencing=[], write_back=0,
			)
		set_value.assert_not_called()
		rows = {r["task_id"]: r for r in data["rows"]}
		self.assertEqual(rows["T1"]["start_date"], "2027-01-04")
		self.assertEqual(rows["T2"]["start_date"], "2027-01-04")  # parallel, not chained

	def test_schedule_write_back_requires_permission(self):
		"""MP-2: write-back checks Task write permission before touching any task."""
		tasks = [{"task_id": "T1", "task_name": "A", "duration": 1}]
		with (
			patch("frappe.has_permission", side_effect=frappe.PermissionError),
			patch("frappe.db.set_value") as set_value,
		):
			self.assertRaises(
				frappe.PermissionError, compute_schedule,
				start_date="2027-01-04", end_date="2027-01-31", holidays=[], tasks=tasks,
				sequencing=[], write_back=1,
			)
		set_value.assert_not_called()
