import frappe


def execute():
	"""Daily Monitoring got a Company (for the letter head on its prints): take it from the project."""
	if not frappe.db.has_column("Daily Monitoring", "company"):
		return
	frappe.db.sql(
		"""
		update `tabDaily Monitoring` dm
		join `tabProject` p on p.name = dm.project
		set dm.company = p.company
		where ifnull(dm.company, '') = '' and ifnull(p.company, '') != ''
		"""
	)
