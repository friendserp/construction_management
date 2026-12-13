import frappe


def execute():
	for row in frappe.get_all(
		"Daily Monitoring Manpower",
		filters={"labor": ["is", "set"]},
		fields=["name", "labor"],
	):
		frappe.db.set_value(
			"Daily Monitoring Manpower",
			row.name,
			"description",
			row.labor,
			update_modified=False,
		)
	frappe.db.commit()
