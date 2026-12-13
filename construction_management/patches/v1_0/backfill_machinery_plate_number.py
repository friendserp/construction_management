import frappe


def execute():
	plate_numbers = {}
	rows = frappe.get_all(
		"Daily Monitoring Machinery Evaluation",
		fields=["name", "plate_no", "plate_number"],
		filters={"plate_no": ["is", "set"]},
	)
	for row in rows:
		if not row.plate_no:
			continue
		if row.plate_no not in plate_numbers:
			plate_numbers[row.plate_no] = frappe.db.get_value(
				"Equipment Master", row.plate_no, "plate_number"
			)
		value = plate_numbers[row.plate_no]
		if value and value != row.plate_number:
			frappe.db.set_value(
				"Daily Monitoring Machinery Evaluation",
				row.name,
				"plate_number",
				value,
				update_modified=False,
			)
	frappe.db.commit()
