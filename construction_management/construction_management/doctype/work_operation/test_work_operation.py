# Copyright (c) 2026, Friends ERP and contributors
# For license information, please see license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from construction_management.construction_management.doctype.work_operation.work_operation import get_operation, split_rate


class TestWorkOperation(IntegrationTestCase):
	def test_split_rate_adds_up(self):
		self.assertEqual(split_rate(195, [1, 1, 1]), [65.0, 65.0, 65.0])
		parts = split_rate(100, [1, 2])
		self.assertEqual(parts, [33.33, 66.67])
		self.assertEqual(split_rate(10, [0, 0]), [5.0, 5.0])

	def test_get_operation_for_daily_monitoring_users(self):
		# A Daily Monitoring user picks operations without a role on Work Operation itself.
		name = frappe.db.get_value("Work Operation Item", {"parenttype": "Work Operation"}, "name")
		if not name:
			self.skipTest("no Work Operation Item on this site")
		target = "construction_management.construction_management.doctype.work_operation.work_operation.frappe.has_permission"
		with patch(target, side_effect=lambda dt, *a, **k: dt == "Daily Monitoring"):
			self.assertEqual(get_operation(name).get("name"), name)
		with patch(target, return_value=False):
			self.assertRaises(frappe.PermissionError, get_operation, name)
