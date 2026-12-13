import frappe

from construction_management.construction_management.doctype.daily_monitoring.daily_monitoring import (
	_calculate_machinery_evaluation_row,
)


def execute():
	for row in frappe.get_all(
		"Daily Monitoring Machinery Evaluation",
		fields=[
			"name",
			"oid",
			"start_time",
			"end_time",
			"planned_hour",
			"actual_qty",
			"price_share",
			"standard_output",
		],
	):
		values = frappe._dict(row)
		_calculate_machinery_evaluation_row(values)
		frappe.db.set_value(
			"Daily Monitoring Machinery Evaluation",
			row.name,
			{
				"expected_qty": values.expected_qty,
				"expected_amount": values.expected_amount,
				"efficiency_pct": values.efficiency_pct,
			},
			update_modified=False,
		)
	frappe.db.commit()
