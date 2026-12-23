# Copyright (c) 2026, Friends ERP and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class CostBreakDown(Document):
	def on_trash(self):
		# The Task points back at its CBD; clear that so the CBD can be deleted (and the Task after it).
		frappe.db.set_value("Task", {"cost_break_down": self.name}, "cost_break_down", None, update_modified=False)
