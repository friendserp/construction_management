# Copyright (c) 2026, Friends ERP and contributors
# For license information, please see license.txt

from frappe.tests import IntegrationTestCase

from construction_management.construction_management.doctype.work_operation.work_operation import split_rate


class TestWorkOperation(IntegrationTestCase):
	def test_split_rate_adds_up(self):
		self.assertEqual(split_rate(195, [1, 1, 1]), [65.0, 65.0, 65.0])
		parts = split_rate(100, [1, 2])
		self.assertEqual(parts, [33.33, 66.67])
		self.assertEqual(split_rate(10, [0, 0]), [5.0, 5.0])
