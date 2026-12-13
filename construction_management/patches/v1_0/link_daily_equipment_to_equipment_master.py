import frappe


def _equipment_master_id(value):
	if not value:
		return None
	if frappe.db.exists("Equipment Master", value):
		return value
	for field in ("plate_number", "equipment_name", "equipment_sub_category"):
		found = frappe.db.get_value("Equipment Master", {field: value}, "name")
		if found:
			return found
	for field in ("plate_number", "equipment_name", "equipment_sub_category"):
		found = frappe.db.get_value(
			"Equipment Master", {field: ["like", f"%{value}%"]}, "name"
		)
		if found:
			return found
	return None


def execute():
	for row in frappe.get_all(
		"Daily Monitoring Equipment",
		filters={"plate_no": ["is", "set"]},
		fields=["name", "plate_no"],
	):
		if frappe.db.exists("Equipment Master", row.plate_no):
			continue
		equipment_master = _equipment_master_id(row.plate_no)
		if equipment_master:
			frappe.db.set_value(
				"Daily Monitoring Equipment",
				row.name,
				"plate_no",
				equipment_master,
				update_modified=False,
			)
	frappe.db.commit()
