import frappe

from construction_management.construction_management.doctype.daily_monitoring.daily_monitoring import (
	_equipment_defaults,
	_equipment_master_id,
)


def _sibling_plate_no(parent, equipment, plate_no):
	sources = frappe.get_all(
		"Daily Monitoring Equipment",
		filters={"parent": parent},
		fields=["equipment", "plate_no"],
	)
	for source in sources:
		if not source.plate_no or not frappe.db.exists("Equipment Master", source.plate_no):
			continue
		if source.equipment == equipment or source.plate_no == plate_no:
			return source.plate_no
	return None


def execute():
	for row in frappe.get_all(
		"Daily Monitoring Fuel",
		fields=["name", "parent", "equipment", "plate_no"],
	):
		master = row.plate_no if row.plate_no and frappe.db.exists("Equipment Master", row.plate_no) else None
		master = master or _sibling_plate_no(row.parent, row.equipment, row.plate_no)
		master = master or _equipment_master_id(row.plate_no) or _equipment_master_id(row.equipment)
		if not master:
			continue

		values = _equipment_defaults(master)
		frappe.db.set_value(
			"Daily Monitoring Fuel",
			row.name,
			{
				"plate_no": master,
				"equipment": values.get("equipment") or row.equipment,
				"ownership": values.get("ownership") or "Own",
				"use_type": values.get("use_type") or "Direct",
				"equipment_group": values.get("equipment_group"),
				"subgroup": values.get("subgroup"),
			},
			update_modified=False,
		)
	frappe.db.commit()
