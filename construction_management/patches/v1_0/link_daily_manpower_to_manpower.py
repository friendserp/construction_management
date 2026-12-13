import frappe


def _manpower_id(value):
	if not value:
		return None
	if frappe.db.exists("Manpower", value):
		return value
	for field in ("job_title",):
		found = frappe.db.get_value("Manpower", {field: value}, "name")
		if found:
			return found
	for field in ("job_title",):
		found = frappe.db.get_value("Manpower", {field: ["like", f"%{value}%"]}, "name")
		if found:
			return found
	return None


def execute():
	for row in frappe.get_all(
		"Daily Monitoring Manpower",
		fields=["name", "labor", "description"],
	):
		manpower = row.labor if row.labor and frappe.db.exists("Manpower", row.labor) else None
		manpower = manpower or _manpower_id(row.labor) or _manpower_id(row.description)
		if not manpower:
			continue
		values = {"labor": manpower}
		job_title = frappe.db.get_value("Manpower", manpower, "job_title")
		if job_title:
			values["description"] = job_title
		frappe.db.set_value(
			"Daily Monitoring Manpower", row.name, values, update_modified=False
		)
	frappe.db.commit()
