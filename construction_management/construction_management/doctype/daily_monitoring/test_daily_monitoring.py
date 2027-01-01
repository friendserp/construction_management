# Copyright (c) 2026, Friends ERP and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt

from construction_management.construction_management.doctype.daily_monitoring.daily_monitoring import (
	_task_bills,
	manpower_cost_report,
	get_manpower_payroll_html,
	manpower_payroll,
	dr_summary_report,
	render_dr_summary,
	_build_detail_expense,
	_fill_previous_resources,
	EQUIPMENT_TABLE,
	MATERIAL_TABLE,
	_build_detail_revenue,
	_build_dr_summary,
	_build_income_expense_summary,
	_build_oid_rows,
	_build_payment_vs_accomplishment,
	_build_plan_vs_accomplishment,
	_apply_work_operation,
	_apply_hauling,
	_project_equipment,
	_set_machine_availability,
	_sync_machine_planned_hours,
	station_metres,
	truck_capacity_for,
	truck_speed,
	_ipc_certified_by_bill,
	_build_physical_progress_from_machinery_evaluation,
	executed_equivalent_qty,
	_merge_cost_rows,
	_build_sub_expense_from_sub_work_evaluation,
	_build_sub_income_from_sub_work_evaluation,
	_double_counted_tasks,
	_project_row,
	get_project_defaults,
	_calculate_equipment_row,
	_calculate_fuel_row,
	_calculate_machinery_evaluation_row,
	_calculate_manpower_row,
	_calculate_material_row,
	_calculate_progress_row,
	_calculate_source_rows,
	_refresh_previous,
	_calculate_structure_income_row,
	_calculate_structure_income_sub_row,
	_calculate_service_row,
	_calculate_sub_amount_row,
	_calculate_subcontract_row,
	_calculate_sub_work_evaluation_row,
	_calculate_totals,
	_merge_oid_hours_into_equipment,
	_refresh_daily_cost_rows,
	_run_calculations,
	get_daily_costs,
	get_daily_seed,
	get_task_groups,
	get_task_options,
	_calculate_rcp_production,
	_calculate_rcp_row,
	_calculate_steel_cage_row,
	_fill_all_pay_items,
	_fill_fuel_defaults,
	dr_summary_blocks,
	render_project_detail,
	sub_revenue_rate,
	_set_time_status,
)

DM = "construction_management.construction_management.doctype.daily_monitoring.daily_monitoring"


class TestDailyMonitoring(FrappeTestCase):
	def test_progress_row(self):
		row = frappe._dict(
			planned_qty=10,
			executed_qty=8,
			previous_executed_qty=20,
			rate=100,
			contract_qty=100,
		)
		_calculate_progress_row(row)
		self.assertEqual(row.planned_amount, 1000.0)
		self.assertEqual(row.executed_amount, 800.0)
		self.assertEqual(row.previous_amount, 2000.0)
		self.assertEqual(row.to_date_executed_qty, 28.0)
		self.assertEqual(row.to_date_amount, 2800.0)
		self.assertEqual(row.accomplishment_pct, 80.0)
		self.assertEqual(row.to_date_pct, 28.0)
		self.assertEqual(row.planned_variance_pct, -20.0)
		self.assertEqual(row.contract_variance_pct, -72.0)

	def test_structure_income_row(self):
		row = frappe._dict(rate=100, executed_qty=3)
		_calculate_structure_income_row(row)
		self.assertEqual(row.amount, 300.0)

	def test_structure_income_sub_row(self):
		row = frappe._dict(rate=70, executed_qty=2)
		_calculate_structure_income_sub_row(row)
		self.assertEqual(row.amount, 140.0)

	def test_sub_work_evaluation_row(self):
		row = frappe._dict(
			machinery="Excavator",
			task="TASK-SUB",
			oid="Operational",
			start_time="07:00:00",
			end_time="11:00:00",
			actual_qty=12,
			price_share=80,
			planned_hour=4,
			standard_output=4,
		)
		_calculate_sub_work_evaluation_row(row)
		self.assertEqual(row.duration_hr, 4.0)
		self.assertEqual(row.operating_hr, 4.0)
		self.assertEqual(row.amount, 960.0)
		self.assertEqual(row.revenue_amount, 0.0)
		row.revenue_rate = 95
		_calculate_sub_work_evaluation_row(row)
		self.assertEqual(row.revenue_amount, 1140.0)
		self.assertEqual(row.expected_qty, 16.0)
		self.assertEqual(row.expected_amount, 1280.0)
		self.assertEqual(row.efficiency_pct, 75.0)
		self.assertEqual(row.available_hr, 4.0)
		self.assertEqual(row.availability_pct, 100.0)
		self.assertEqual(row.utilization_pct, 100.0)

	def test_oid_rows_group_machinery_hours(self):
		doc = frappe.new_doc("Daily Monitoring")
		doc.set(
			"daily_machinery_evaluation",
			[
				frappe._dict(
					plate_no="PLATE-1",
					machinery="Excavator",
					oid="Operational",
					planned_hour=8,
					duration_hr=5,
					operating_hr=5,
				),
				frappe._dict(
					plate_no="PLATE-1",
					machinery="Excavator",
					oid="Idle",
					idle_reason="OP",
					duration_hr=2,
				),
				frappe._dict(
					plate_no="PLATE-1",
					machinery="Excavator",
					oid="Down",
					down_reason="DS",
					duration_hr=1,
				),
				frappe._dict(
					plate_no="PLATE-1",
					machinery="Excavator",
					oid="Mobilization",
					duration_hr=1,
					mobilization_hr=1,
				),
			],
		)
		_build_oid_rows(doc)
		self.assertEqual(len(doc.daily_oid), 1)
		row = doc.daily_oid[0]
		self.assertEqual(row.planned_oh, 8.0)  # the machine's planned hours, once
		self.assertEqual(row.actual_oh, 5.0)
		self.assertEqual(row.mobilization_hr, 1.0)
		self.assertEqual(row.total_idle_hr, 2.0)
		self.assertEqual(row.idle_op, 2.0)
		self.assertEqual(row.payable_idle_hr, 2.0)
		self.assertEqual(row.non_payable_idle_hr, 0.0)
		self.assertEqual(row.total_down_hr, 1.0)
		self.assertEqual(row.down_ds, 1.0)
		self.assertEqual(row.total_oh, 8.0)

	def test_oid_hours_merge_into_equipment(self):
		doc = frappe.new_doc("Daily Monitoring")
		doc.set(
			"daily_equipment",
			[
				frappe._dict(
					plate_no="PLATE-1",
					equipment="Excavator",
					ownership="Own",
					actual_oh=1,
					rental_rate_op=200,
					rental_rate_idle=100,
					remarks="Manual remarks",
				)
			],
		)
		doc.set(
			"daily_oid",
			[
				frappe._dict(
					plate_no="PLATE-1",
					machinery="Excavator",
					planned_oh=8,
					actual_oh=5,
					mobilization_hr=1,
					idle_op=2,
					payable_idle_hr=2,
					total_idle_hr=2,
				)
			],
		)
		_merge_oid_hours_into_equipment(doc)
		self.assertEqual(len(doc.daily_equipment), 1)
		row = doc.daily_equipment[0]
		self.assertEqual(row.planned_oh, 8.0)
		self.assertEqual(row.actual_oh, 5.0)
		self.assertEqual(row.mobilization_hr, 1.0)
		self.assertEqual(row.idle_op, 2.0)
		self.assertEqual(row.payable_idle_hr, 2.0)
		self.assertEqual(row.rental_rate_op, 200.0)
		self.assertEqual(row.rental_rate_idle, 100.0)
		self.assertEqual(row.remarks, "Manual remarks")

	def test_oid_rows_without_plate_do_not_create_equipment_row(self):
		doc = frappe.new_doc("Daily Monitoring")
		doc.set(
			"daily_machinery_evaluation",
			[
				frappe._dict(
					machinery="Excavator",
					oid="Operational",
					planned_hour=8,
					duration_hr=4,
					operating_hr=4,
				)
			],
		)
		_build_oid_rows(doc)
		self.assertEqual(len(doc.daily_oid), 1)
		self.assertFalse(doc.daily_oid[0].get("plate_no"))
		_merge_oid_hours_into_equipment(doc)
		self.assertEqual(len(doc.daily_equipment), 0)

	def test_sub_amount_rows(self):
		income = frappe._dict(previous_qty=2, this_period_qty=3, rate=100)
		_calculate_sub_amount_row(income)
		self.assertEqual(income.to_date_qty, 5.0)
		self.assertEqual(income.previous_amount, 200.0)
		self.assertEqual(income.current_amount, 300.0)
		self.assertEqual(income.to_date_amount, 500.0)

		expense = frappe._dict(
			previous_qty=2,
			this_period_qty=3,
			rate=500,
			fuel_deduction_previous=50,
			fuel_deduction_current=100,
		)
		_calculate_sub_amount_row(expense, True)
		self.assertEqual(expense.current_amount, 1500.0)
		self.assertEqual(expense.fuel_deduction_to_date, 150.0)
		self.assertEqual(expense.net_previous_amount, 950.0)
		self.assertEqual(expense.net_current_amount, 1400.0)
		self.assertEqual(expense.net_to_date_amount, 2350.0)

	def test_detail_revenue_includes_subcontract_bills(self):
		doc = frappe.new_doc("Daily Monitoring")
		doc.set(
			"daily_structure_income_sub",
			[
				frappe._dict(
					task="TASK-SUB-STRUCTURE",
					activity="Substructure",
					uom="M3",
					contract_qty=10,
					rate=70,
					executed_qty=2,
				)
			],
		)
		doc.set(
			"daily_sub_income",
			[
				frappe._dict(
					subcontractor="SUB-1",
					activity="Sub income",
					uom="M3",
					rate=50,
					previous_qty=1,
					this_period_qty=2,
					previous_amount=50,
					current_amount=100,
					to_date_amount=150,
				)
			],
		)
		_build_detail_revenue(doc)
		bills = {row.bill_no: row for row in doc.detail_revenue}
		self.assertEqual(len(doc.detail_revenue), 2)
		self.assertEqual(bills["Bill 7"].current_amount, 140.0)
		self.assertEqual(bills["Bill 8"].current_amount, 100.0)
		self.assertEqual(bills["Bill 8"].to_date_amount, 150.0)

	def test_sub_income_is_built_from_sub_work_evaluation(self):
		doc = frappe.new_doc("Daily Monitoring")
		doc.set(
			"daily_sub_work_evaluation",
			[
				frappe._dict(
					subcontractor="SUB-1",
					activity="Cut to Spoil",
					unit="M3",
					oid="Operational",
					actual_qty=10,
					price_share=89,
				),
				frappe._dict(
					subcontractor="SUB-1",
					activity="Cut to Spoil",
					unit="M3",
					oid="Operational",
					actual_qty=5,
					price_share=89,
				),
				frappe._dict(
					subcontractor="SUB-2",
					activity="Stone Hauling",
					unit="M3",
					oid="Operational",
					actual_qty=7,
					price_share=94.6,
				),
				frappe._dict(
					subcontractor="SUB-2",
					activity="Idle",
					unit="M3",
					oid="Idle",
					actual_qty=99,
					price_share=94.6,
				),
			],
		)
		doc.set(
			"daily_sub_income",
			[
				frappe._dict(
					subcontractor="SUB-1",
					activity="Cut to Spoil",
					uom="M3",
					rate=80,
					previous_qty=2,
					location="Station A",
					remarks="Keep manual values",
				),
				frappe._dict(
					subcontractor="MANUAL",
					activity="Manual row",
					uom="M3",
					rate=10,
					previous_qty=1,
				),
				frappe._dict(
					subcontractor="OLD",
					activity="Stale row",
					uom="M3",
					rate=10,
					previous_qty=1,
					source_row="sub_work_evaluation",
				),
			],
		)
		_build_sub_income_from_sub_work_evaluation(doc)
		rows = {(row.subcontractor, row.activity): row for row in doc.daily_sub_income}
		matched = rows[("SUB-1", "Cut to Spoil")]
		self.assertEqual(matched.this_period_qty, 15.0)
		self.assertEqual(matched.rate, 80.0)
		self.assertEqual(matched.previous_qty, 2.0)
		self.assertEqual(matched.location, "Station A")
		self.assertEqual(matched.remarks, "Keep manual values")
		self.assertEqual(matched.source_row, "sub_work_evaluation")
		generated = rows[("SUB-2", "Stone Hauling")]
		self.assertEqual(generated.this_period_qty, 7.0)
		# the subcontract rate is what we pay: the income rate is typed on Sub Income
		self.assertFalse(flt(generated.get("rate")))
		self.assertEqual(generated.previous_qty, 0.0)
		self.assertIn(("MANUAL", "Manual row"), rows)
		self.assertNotIn(("OLD", "Stale row"), rows)
		self.assertNotIn(("SUB-2", "Idle"), rows)

		for row in doc.daily_sub_income:
			_calculate_sub_amount_row(row)
		_build_detail_revenue(doc)
		bill_8 = [row for row in doc.detail_revenue if row.bill_no == "Bill 8"]
		self.assertEqual(sum(row.current_amount for row in bill_8), 1200.0)

	def test_sub_work_on_a_pay_item_is_progress_and_expense_not_sub_income(self):
		"""A subcontractor machine on a pay item: qty in Physical Progress at the pay item's rate
		(revenue), qty x subcontract rate in Sub Expense (cost), nothing in Sub Income."""
		doc = frappe.new_doc("Daily Monitoring")
		doc.set(
			"daily_sub_work_evaluation",
			[
				frappe._dict(subcontractor="SUB-1", task="TASK-BF", activity="Backfill", unit="M3", oid="Operational", actual_qty=10, price_share=45, revenue_rate=89),
				frappe._dict(subcontractor="SUB-1", task="TASK-BF", activity="Backfill", unit="M3", oid="Operational", actual_qty=20, price_share=48, revenue_rate=89),
				frappe._dict(subcontractor="SUB-1", task="TASK-BF", activity="Backfill", unit="M3", oid="Idle", actual_qty=99, price_share=45),
			],
		)
		doc.set(
			"daily_sub_expense",
			[
				frappe._dict(subcontractor="SUB-1", activity="Backfill", fuel_deduction_current=100, remarks="typed"),
				frappe._dict(subcontractor="MANUAL", activity="Typed", rate=5, this_period_qty=2),
			],
		)
		with patch(f"{DM}._previous_sub_income_quantities", return_value={}):
			_build_sub_income_from_sub_work_evaluation(doc)
			_build_sub_expense_from_sub_work_evaluation(doc)
		self.assertEqual(len(doc.get("daily_sub_income") or []), 0)
		expense = {(row.subcontractor, row.activity): row for row in doc.daily_sub_expense}
		generated = expense[("SUB-1", "Backfill")]
		self.assertEqual(generated.this_period_qty, 30.0)
		self.assertEqual(generated.rate, 47.0)  # (10 x 45 + 20 x 48) / 30
		self.assertEqual(generated.fuel_deduction_current, 100)
		self.assertEqual(generated.remarks, "typed")
		self.assertIn(("MANUAL", "Typed"), expense)
		_calculate_sub_amount_row(generated, True)
		self.assertEqual(generated.current_amount, 1410.0)
		self.assertEqual(generated.net_current_amount, 1310.0)

		with patch("frappe.get_all", return_value=[frappe._dict(name="TASK-BF", custom_unit_rate=89)]):
			_build_physical_progress_from_machinery_evaluation(doc)
		self.assertEqual(len(doc.daily_progress), 1)
		self.assertEqual(doc.daily_progress[0].task, "TASK-BF")
		self.assertEqual(doc.daily_progress[0].executed_qty, 30.0)

	def test_time_status_and_project_detail(self):
		"""Excel Pro.Info: elapsed = report date - commencement; % = elapsed ÷ revised duration."""
		doc = frappe.new_doc("Daily Monitoring")
		doc.project = "PROJ-X"
		doc.report_date = "2021-07-17"
		doc.contract_amount = 706719311.58
		doc.variation_amount = -6850166.93
		doc.set(
			"income_expense_summary",
			[frappe._dict(section="Total", previous_plan_amount=800, current_plan_amount=200, previous_income_amount=900, current_income_amount=150, previous_expense_amount=500, current_expense_amount=100)],
		)
		time = frappe._dict(
			handover_date=None,
			commencement_date="2018-10-08",
			original_duration_days=1095,
			time_extension_days=0,
			revised_duration_days=1095,
			completion_date="2021-10-07",
		)
		with patch(f"{DM}._contract_time", return_value=time):
			_set_time_status(doc)
			self.assertEqual(doc.elapsed_days, 1013)
			self.assertEqual(doc.remaining_days, 82)
			self.assertEqual(doc.time_elapsed_pct, 92.51)
			html = render_project_detail(doc)
		self.assertIn("PROJECT GENERAL INFORMATION", html)
		self.assertIn("1,013", html)
		self.assertIn("92.51%", html)
		self.assertIn("1,050.00", html)  # executed to date

	def test_sub_revenue_rate(self):
		tasks = {"TASK-BF": frappe._dict(custom_unit_rate=195)}
		operations = {"TASK-BF": [frappe._dict(machinery="Dump Truck", price_share=66.11)]}
		row = frappe._dict(task="TASK-BF", oid="Operational", machinery="dump truck ")
		self.assertEqual(sub_revenue_rate(row, tasks, operations), 66.11)
		row.machinery = "Grader"
		self.assertEqual(sub_revenue_rate(row, tasks, operations), 195.0)
		row.oid = "Idle"
		self.assertEqual(sub_revenue_rate(row, tasks, operations), 0.0)
		self.assertEqual(sub_revenue_rate(frappe._dict(oid="Operational"), tasks, operations), 0.0)

	def test_deleted_sub_income_row_is_not_recreated(self):
		doc = frappe.new_doc("Daily Monitoring")
		doc.set(
			"daily_sub_work_evaluation",
			[
				frappe._dict(
					subcontractor="SUB-1",
					activity="Plaster",
					unit="M2",
					oid="Operational",
					actual_qty=10,
					price_share=320,
				)
			],
		)
		doc.sub_income_deleted_rows = '["sub-1|plaster"]'
		_build_sub_income_from_sub_work_evaluation(doc)
		self.assertEqual(len(doc.daily_sub_income), 0)

		doc.sub_income_deleted_rows = ""
		_build_sub_income_from_sub_work_evaluation(doc)
		self.assertEqual(len(doc.daily_sub_income), 1)
		self.assertEqual(doc.daily_sub_income[0].activity, "Plaster")
		self.assertEqual(doc.daily_sub_income[0].this_period_qty, 10.0)

	def test_detail_expense_includes_subcontract_tables(self):
		doc = frappe.new_doc("Daily Monitoring")
		doc.apply_overhead = 0
		st_sub = frappe._dict(
			contractor="ST-SUB",
			description="Direct sub",
			previous_qty=1,
			this_period_qty=2,
			rate=100,
		)
		sub = frappe._dict(
			contractor="SUB",
			description="Direct sub",
			previous_qty=1,
			this_period_qty=2,
			rate=500,
			fuel_deduction_previous=50,
			fuel_deduction_current=100,
		)
		_calculate_sub_amount_row(st_sub)
		_calculate_sub_amount_row(sub, True)
		doc.set("daily_st_sub_expense", [st_sub])
		doc.set("daily_sub_expense", [sub])
		_build_detail_expense(doc)
		direct_sub = next(row for row in doc.detail_expense if row.s_no == "10.1")
		self.assertEqual(direct_sub.current_amount, 1100.0)
		self.assertEqual(direct_sub.previous_amount, 550.0)
		self.assertEqual(direct_sub.to_date_amount, 1650.0)

	def test_dr_summary(self):
		doc = frappe.new_doc("Daily Monitoring")
		doc.set(
			"daily_machinery_evaluation",
			[frappe._dict(actual_qty=12, expected_qty=16, operating_hr=4)],
		)
		doc.set(
			"daily_sub_work_evaluation",
			[frappe._dict(actual_qty=3, expected_qty=4, operating_hr=2)],
		)
		doc.set(
			"daily_structure_income",
			[frappe._dict(material_qty=10, manpower_qty=5)],
		)
		doc.set(
			"daily_structure_income_sub",
			[frappe._dict(material_qty=5, manpower_qty=5)],
		)
		doc.set("daily_material", [frappe._dict(consumed_qty=6)])
		doc.set("daily_manpower", [frappe._dict(quantity=4)])
		doc.set(
			"income_expense_summary",
			[
				frappe._dict(
					section="Total",
					current_income_amount=1000,
					current_plan_amount=800,
				)
			],
		)
		doc.set(
			"detail_expense",
			[frappe._dict(row_type="Detail", current_amount=400)],
		)
		_build_dr_summary(doc)
		self.assertEqual(doc.dr_total_operating_hr, 6.0)
		self.assertEqual(doc.dr_average_efficiency_pct, 75.0)
		self.assertEqual(doc.dr_material_utilization_pct, 40.0)
		self.assertEqual(doc.dr_manpower_utilization_pct, 40.0)
		self.assertEqual(doc.dr_total_income, 1000.0)
		self.assertEqual(doc.dr_total_expense, 400.0)
		self.assertEqual(doc.dr_total_profit, 600.0)
		self.assertEqual(doc.dr_profit_pct, 60.0)

	def test_detail_revenue_includes_structure_income(self):
		doc = frappe.new_doc("Daily Monitoring")
		doc.set(
			"daily_progress",
			[
				frappe._dict(
					task="TASK-2026-00519",
					bill_no="Bill 2",
					activity="Clearing and Grubbing",
					uom="Ha",
					contract_qty=100,
					rate=10,
					executed_qty=2,
					executed_amount=20,
				)
			],
		)
		doc.set(
			"daily_structure_income",
			[
				frappe._dict(
					task="TASK-2026-00536",
					activity="Excavation of soft material",
					uom="M3",
					contract_qty=100,
					rate=100,
					executed_qty=3,
					amount=300,
				)
			],
		)
		_build_detail_revenue(doc)
		self.assertEqual(len(doc.detail_revenue), 2)
		self.assertEqual(
			flt(sum(flt(row.current_amount) for row in doc.detail_revenue)), 320.0
		)

	def test_daily_costs_from_source_documents(self):
		data = get_daily_costs("Furi Hanna Road", "2026-10-30")
		manpower = {row["labor"]: row for row in data["manpower"]}
		material = {row["item_code"]: row for row in data["material"]}
		self.assertEqual(manpower["Daily Labour"]["quantity"], 32)  # 34 rows, 2 absent
		self.assertEqual(manpower["Daily Labour"]["this_period_expense"], 17056.25)
		self.assertEqual(manpower["Daily Labour"]["employee_type"], "Daily Labour Employee")
		self.assertEqual(manpower["Project Manager"]["this_period_expense"], 7906.0)
		self.assertEqual(manpower["Project Manager"]["employee_type"], "Employee")
		self.assertEqual(len(material), 2)
		self.assertEqual(material["14301-004-0186"]["description"], "Radiator Cap")
		self.assertEqual(material["14301-004-0186"]["consumed_qty"], 1.0)
		self.assertEqual(material["14301-004-0186"]["consumption_amount"], 1500.0)
		self.assertEqual(material["14301-009-0138"]["consumption_amount"], 2400.0)
		self.assertEqual(material["14301-004-0186"]["work_description"], "Spare Part")

		doc = frappe.new_doc("Daily Monitoring")
		doc.project = "Furi Hanna Road"
		doc.report_date = "2026-10-30"
		_run_calculations(doc)
		self.assertEqual(doc.total_manpower_cost, 121190.95)
		self.assertEqual(doc.total_material_cost, 3900.0)

	def test_refresh_daily_cost_rows_keeps_manual_rows(self):
		doc = frappe.new_doc("Daily Monitoring")
		doc.project = "Furi Hanna Road"
		doc.report_date = "2026-10-30"
		doc.set(
			"daily_manpower",
			[
				frappe._dict(labor="Helper", description="Helper", quantity=2, daily_salary=100),
				frappe._dict(labor="Cleaner", source_document="OLD-DCR", quantity=9),
			],
		)
		doc.set(
			"daily_material",
			[
				frappe._dict(description="Manual Item", unit="Nos", consumed_qty=1),
				frappe._dict(item_code="OLD-ITEM", source_document="OLD-SIV"),
			],
		)
		_refresh_daily_cost_rows(doc)
		self.assertTrue(any(row.labor == "Helper" for row in doc.daily_manpower))
		self.assertFalse(any(row.source_document == "OLD-DCR" for row in doc.daily_manpower))
		self.assertTrue(any(row.labor == "Cleaner" and row.source_document for row in doc.daily_manpower))
		self.assertTrue(any(row.description == "Manual Item" for row in doc.daily_material))
		self.assertFalse(any(row.source_document == "OLD-SIV" for row in doc.daily_material))
		self.assertTrue(any(row.item_code == "14301-004-0186" for row in doc.daily_material))

	def test_task_options_split_structure_and_other(self):
		options = get_task_options("Furi Hanna Road", "all")
		structure = {option["name"] for option in options if option["group"] == "structure"}
		other = {option["name"] for option in options if option["group"] == "other"}
		self.assertIn("TASK-2026-00536", structure)
		self.assertIn("TASK-2026-00519", other)
		self.assertNotIn("TASK-2026-00536", other)

	def test_unplanned_structure_task_in_work_evaluation(self):
		"""Any pay item of the project can be evaluated, also one outside the plan."""
		task = frappe.db.get_value(
			"Task", "TASK-2026-00536", ["custom_unit_rate", "custom_contract_qty"], as_dict=True
		)
		doc = frappe.new_doc("Daily Monitoring")
		doc.project = "Furi Hanna Road"
		doc.report_date = "2031-01-06"
		doc.append("daily_progress", {"task": "TASK-2026-00519", "planned_qty": 5})
		doc.append(
			"daily_machinery_evaluation",
			{
				"machinery": "Excavator",
				"oid": "Operational",
				"task": "TASK-2026-00536",
				"start_time": "07:00:00",
				"end_time": "11:00:00",
				"actual_qty": 12,
				"price_share": task.custom_unit_rate,
			},
		)
		with patch(f"{_calculate_source_rows.__module__}.task_operations", return_value={}):
			doc.run_method("validate")
		row = next(r for r in doc.daily_progress if r.task == "TASK-2026-00536")
		self.assertEqual((row.executed_qty, flt(row.planned_qty)), (12, 0))
		self.assertEqual(row.executed_amount, flt(12 * task.custom_unit_rate, 2))
		self.assertEqual(next(r.planned_qty for r in doc.daily_progress if r.task == "TASK-2026-00519"), 5)

	def test_double_counted_tasks(self):
		doc = frappe._dict(
			daily_machinery_evaluation=[frappe._dict(task="A", actual_qty=3), frappe._dict(task="B", actual_qty=0)],
			daily_structure_income=[
				frappe._dict(task="A", executed_qty=3),
				frappe._dict(task="B", executed_qty=2),
				frappe._dict(task="C", executed_qty=1),
			],
		)
		self.assertEqual(_double_counted_tasks(doc), ["A"])

	def test_project_row_skips_missing_fields(self):
		# Weekly Plan has no `monthly_plan`; a server without the stale column must not get a SQL error.
		project = frappe.db.get_value("Weekly Plan", {}, "project") or "_No Project"
		row = _project_row("Weekly Plan", project, ["name", "monthly_plan", "no_such_column_xyz"])
		self.assertNotIn("monthly_plan", row)
		self.assertNotIn("no_such_column_xyz", row)
		self.assertEqual(_project_row("No Such Doctype XYZ", project, ["name"]), {})
		if frappe.db.exists("Project", project):
			self.assertIsInstance(get_project_defaults(project), dict)

	def test_machinery_evaluation_row(self):
		row = frappe._dict(
			machinery="Excavator",
			task="TASK-1",
			oid="Operational",
			start_time="07:00:00",
			end_time="11:00:00",
			actual_qty=12,
			price_share=100,
			planned_hour=4,
			standard_output=4,
		)
		_calculate_machinery_evaluation_row(row)
		self.assertEqual(row.duration_hr, 4.0)
		self.assertEqual(row.operating_hr, 4.0)
		self.assertEqual(row.amount, 1200.0)
		self.assertEqual(row.output_per_hr, 3.0)
		self.assertEqual(row.expected_qty, 16.0)
		self.assertEqual(row.expected_amount, 1600.0)
		self.assertEqual(row.efficiency_pct, 75.0)
		self.assertEqual(row.available_hr, 4.0)
		self.assertEqual(row.availability_master_pct, 100.0)
		self.assertEqual(row.availability_resource_pct, 100.0)
		self.assertEqual(row.utilization_pct, 100.0)
		self.assertEqual(row.performance_pct, 100.0)

	def test_machinery_evaluation_expected_from_operating_hours(self):
		row = frappe._dict(
			machinery="Excavator",
			task="TASK-1",
			oid="Operational",
			start_time="07:00:00",
			end_time="11:00:00",
			actual_qty=12,
			price_share=100,
			standard_output=4,
		)
		_calculate_machinery_evaluation_row(row)
		self.assertEqual(row.operating_hr, 4.0)
		self.assertEqual(row.expected_qty, 16.0)
		self.assertEqual(row.expected_amount, 1600.0)
		self.assertEqual(row.efficiency_pct, 75.0)
		self.assertEqual(row.available_hr, 4.0)
		self.assertEqual(row.availability_master_pct, 100.0)
		self.assertEqual(row.utilization_pct, 100.0)

	def test_expected_qty_uses_operating_not_planned_hours(self):
		row = frappe._dict(
			machinery="Excavator",
			oid="Operational",
			start_time="07:00:00",
			end_time="11:00:00",
			planned_hour=10,
			standard_output=4,
			price_share=100,
		)
		_calculate_machinery_evaluation_row(row)
		self.assertEqual(row.operating_hr, 4.0)
		self.assertEqual(row.expected_qty, 16.0)
		self.assertEqual(row.expected_amount, 1600.0)

	def test_sub_expected_qty_uses_operating_not_planned_hours(self):
		row = frappe._dict(
			machinery="Excavator",
			oid="Operational",
			start_time="07:00:00",
			end_time="11:00:00",
			planned_hour=10,
			standard_output=4,
			price_share=80,
		)
		_calculate_sub_work_evaluation_row(row)
		self.assertEqual(row.operating_hr, 4.0)
		self.assertEqual(row.expected_qty, 16.0)
		self.assertEqual(row.expected_amount, 1280.0)

	def test_machinery_evaluation_availability_and_utilization(self):
		row = frappe._dict(
			machinery="Excavator",
			oid="Down",
			start_time="07:00:00",
			end_time="11:00:00",
			planned_hour=8,
			id="Down",
		)
		_calculate_machinery_evaluation_row(row)
		self.assertEqual(row.available_hr, 0.0)
		self.assertEqual(row.availability_master_pct, 0.0)
		self.assertEqual(row.availability_resource_pct, 0.0)
		self.assertEqual(row.utilization_pct, 0.0)
		self.assertEqual(row.performance_pct, 0.0)

	def test_physical_progress_from_machinery_evaluation(self):
		doc = frappe.new_doc("Daily Monitoring")
		doc.set(
			"daily_progress",
			[
				frappe._dict(
					task="TASK-1",
					activity="Excavation",
					uom="Cum",
					contract_qty=100,
					planned_qty=8,
					rate=90,
				)
			],
		)
		doc.set(
			"daily_machinery_evaluation",
			[
				frappe._dict(
					machinery="Excavator",
					task="TASK-1",
					oid="Operational",
					start_time="07:00:00",
					end_time="11:00:00",
					unit="Cum",
					actual_qty=12,
					price_share=100,
					standard_output=4,
				)
			],
		)
		_build_physical_progress_from_machinery_evaluation(doc)
		self.assertEqual(len(doc.daily_progress), 1)
		self.assertEqual(doc.daily_progress[0].get("executed_qty"), 12.0)
		self.assertEqual(doc.daily_progress[0].get("contract_qty"), 100.0)
		# DM-1: the Task unit rate on the progress row is kept; price_share is not revenue.
		self.assertEqual(doc.daily_progress[0].get("rate"), 90)
		self.assertEqual(doc.daily_progress[0].get("planned_qty"), 8)

	def test_progress_merge_keeps_other_rows(self):
		"""DM-1: evaluation merges into progress; rows for other tasks survive."""
		doc = frappe.new_doc("Daily Monitoring")
		doc.set(
			"daily_progress",
			[
				frappe._dict(task="TASK-1", planned_qty=8, rate=90, executed_qty=3),
				frappe._dict(task="TASK-2", planned_qty=5, rate=40, executed_qty=2),
			],
		)
		doc.set(
			"daily_machinery_evaluation",
			[
				frappe._dict(task="TASK-1", actual_qty=7, price_share=10, unit="Cum"),
				frappe._dict(task="TASK-1", actual_qty=5, price_share=10, unit="Cum"),
				frappe._dict(task="TASK-3", actual_qty=4, price_share=10, unit="M2"),
			],
		)
		_build_physical_progress_from_machinery_evaluation(doc)
		rows = {row.task: row for row in doc.daily_progress}
		self.assertEqual(set(rows), {"TASK-1", "TASK-2", "TASK-3"})
		self.assertEqual(rows["TASK-1"].executed_qty, 12.0)
		self.assertEqual(rows["TASK-1"].rate, 90)
		self.assertEqual(rows["TASK-2"].executed_qty, 2)
		self.assertEqual(rows["TASK-2"].rate, 40)
		self.assertEqual(rows["TASK-3"].executed_qty, 4.0)
		self.assertEqual(rows["TASK-3"].uom, "M2")
		self.assertFalse(rows["TASK-3"].get("rate"))

	def test_progress_sums_operations_weighted_by_price_share(self):
		"""XL-1: machines record their own output; executed = Σ qty × share ÷ unit rate."""
		doc = frappe.new_doc("Daily Monitoring")
		row = frappe._dict
		doc.set(
			"daily_machinery_evaluation",
			[
				row(task="T1", machinery="Excavator", actual_qty=300, price_share=48.51),  # production
				row(task="T1", machinery="Excavator", actual_qty=200, price_share=48.51),
				row(task="T1", machinery="Loader", actual_qty=500, price_share=7.38),  # loading
				row(task="T1", machinery="Dump Truck", actual_qty=250, price_share=66.11),  # hauling
				row(task="T1", machinery="Dump Truck", actual_qty=250, price_share=66.11),
				row(task="T1", machinery="Dozer", actual_qty=500, price_share=73),  # placing
				row(task="T1", machinery="Roller", actual_qty=0, price_share=0),  # support
				row(task="T2", machinery="Grader", actual_qty=40),  # no operations, no share: full qty
				row(task="T2", machinery="Grader", actual_qty=60),
			],
		)
		rates = [frappe._dict(name="T1", custom_unit_rate=195), frappe._dict(name="T2", custom_unit_rate=20)]
		with patch("frappe.get_all", return_value=rates):
			_build_physical_progress_from_machinery_evaluation(doc)
		progress = {r.task: r.executed_qty for r in doc.daily_progress}
		self.assertAlmostEqual(progress["T1"], 500.0)
		self.assertAlmostEqual(progress["T2"], 100.0)
		# Only hauling done today: the pay item advances by its hauling share.
		self.assertAlmostEqual(executed_equivalent_qty(row(actual_qty=195, price_share=66.11), 195), 66.11)

	def test_work_operation_sets_price_share(self):
		"""XL-1: the task decides: the operation of the row's machine type gives price share and
		std output. A machine with no operation on the pay item keeps its price share."""
		ops = {
			"T1": [
				frappe._dict(name="OP-1", task="T1", operation_name="Grading", machinery="Grader",
					price_share=7.5, standard_output=120, is_support=0),
				frappe._dict(name="OP-2", task="T1", operation_name="Compaction", machinery="Roller",
					price_share=0, standard_output=0, is_support=1),
			]
		}
		grader = frappe._dict(idx=1, task="T1", machinery="Grader", price_share=10)
		_apply_work_operation(grader, ops)
		self.assertEqual((grader.price_share, grader.standard_output), (7.5, 120))
		self.assertNotIn("operation", grader)
		roller = frappe._dict(idx=2, task="T1", machinery="Roller", price_share=10, standard_output=4)
		_apply_work_operation(roller, ops)
		self.assertEqual((roller.price_share, roller.standard_output), (0, 4))
		loader = frappe._dict(idx=3, task="T1", machinery="Loader", price_share=10)
		_apply_work_operation(loader, ops)  # no operation for loaders: no error, share kept
		self.assertEqual(loader.price_share, 10)
		plain = frappe._dict(idx=4, task="T9", machinery="Loader", price_share=None)
		_apply_work_operation(plain, ops)
		self.assertIsNone(plain.price_share)  # no operations: the task rate is applied later

	def test_station_metres(self):
		self.assertEqual(station_metres("128+000"), 128000)
		self.assertEqual(station_metres("km 128+450.5"), 128450.5)
		self.assertEqual(station_metres("129500"), 129500)
		self.assertIsNone(station_metres(""))
		self.assertIsNone(station_metres(None))

	def test_dump_truck_standard_output_from_hauling(self):
		"""Excel D/Truck rows: loading at 128+000, dumping 129+000 to 130+000 -> 3 km round trip,
		10 km/hr, 0.15 hr L+UL, 12 m3 -> 12 / (3 / 10 + 0.15) = 26.67 m3/hr."""
		row = frappe._dict(machinery="Dump Truck", loading_station="128+000", station_start="129+000",
			station_end="130+000", standard_output=50)
		_apply_hauling(row, "Common excavation")
		self.assertEqual(row.is_dump_truck, 1)
		self.assertEqual((row.hauling_distance_km, row.truck_speed_kmh), (3.0, 10))
		self.assertEqual((row.truck_capacity_m3, row.load_unload_hr), (12, 0.15))
		self.assertAlmostEqual(row.standard_output, 26.6667, places=3)
		# Offset adds both ways; capacity and L+UL time follow the activity unless typed.
		pipe = frappe._dict(machinery="Dump Truck", loading_station="100+000", station_start="100+500",
			offset_km=0.5)
		_apply_hauling(pipe, "Pipe culvert supply")
		self.assertEqual((pipe.hauling_distance_km, pipe.truck_speed_kmh), (2.0, 5))
		self.assertEqual((pipe.truck_capacity_m3, pipe.load_unload_hr), (6, 1.5))
		self.assertAlmostEqual(pipe.standard_output, 6 / (2 / 5 + 1.5), places=3)
		self.assertEqual(truck_capacity_for("Backfill with selected material"), 10)
		self.assertEqual(truck_speed(12), 15)
		# No loading station: the typed standard output stays.
		typed = frappe._dict(machinery="Dump Truck", station_start="1+000", standard_output=30)
		_apply_hauling(typed, "")
		self.assertEqual((typed.hauling_distance_km, typed.standard_output), (0, 30))
		# Other machines carry no hauling values.
		dozer = frappe._dict(
			machinery="Dozer", loading_station="1+000", truck_capacity_m3=12, standard_output=80
		)
		_apply_hauling(dozer, "")
		self.assertEqual(
			(dozer.is_dump_truck, dozer.loading_station, dozer.truck_capacity_m3, dozer.standard_output),
			(0, None, None, 80),
		)

	def test_availability_and_utilization_are_per_machine(self):
		"""A machine on two tasks gets one availability / utilization for the day."""
		rows = [
			frappe._dict(name="a", plate_no="EQ-1", machinery="Grader", oid="Operational", planned_hour=8,
				start_time="07:00:00", end_time="10:00:00"),
			frappe._dict(name="b", plate_no="EQ-1", machinery="Grader", oid="Operational", planned_hour=8,
				start_time="10:00:00", end_time="13:00:00"),
			frappe._dict(name="c", plate_no="EQ-1", machinery="Grader", oid="Idle", idle_reason="OP",
				planned_hour=8, start_time="13:00:00", end_time="15:00:00"),
			frappe._dict(name="d", plate_no="EQ-2", machinery="Dozer", oid="Operational", planned_hour=8,
				start_time="07:00:00", end_time="11:00:00"),
		]
		for row in rows:
			_calculate_machinery_evaluation_row(row)
		_set_machine_availability(rows, "availability_master_pct")
		# EQ-1: available 8 of 8 planned hours, operating 6 of 8 available.
		for row in rows[:3]:
			self.assertEqual((row.availability_master_pct, row.utilization_pct), (100.0, 75.0))
		self.assertEqual((rows[3].availability_master_pct, rows[3].utilization_pct), (50.0, 100.0))

	def test_planned_hours_are_per_machine(self):
		"""All rows of one plate carry the machine's planned hours; OID counts them once."""
		rows = [
			frappe._dict(name="a", plate_no="EQ-1", machinery="Grader", oid="Operational", planned_hour=8,
				duration_hr=3, operating_hr=3),
			frappe._dict(name="b", plate_no="EQ-1", machinery="Grader", oid="Operational", planned_hour=0,
				duration_hr=3, operating_hr=3),
			frappe._dict(name="c", plate_no="EQ-2", machinery="Dozer", oid="Operational", planned_hour=0,
				duration_hr=4, operating_hr=4),
		]
		_sync_machine_planned_hours(rows)
		self.assertEqual([row.planned_hour for row in rows], [8, 8, 0])
		doc = frappe.new_doc("Daily Monitoring")
		doc.set("daily_machinery_evaluation", rows)
		_build_oid_rows(doc)
		planned = {row.plate_no: row.planned_oh for row in doc.daily_oid}
		self.assertEqual(planned, {"EQ-1": 8.0, "EQ-2": 4.0})  # no plan: hours on site

	def test_project_equipment_filters_by_location(self):
		equipment = [
			frappe._dict(name="EQ-1", equipment_name="Dump Truck Sino", plate_number="3-12345"),
			frappe._dict(name="EQ-2", equipment_name="Motor Grader", plate_number="3-555"),
		]
		with patch("frappe.get_all", side_effect=[equipment, ["Dump Truck", "Grader", "Dozer"]]) as get_all:
			rows = _project_equipment("P1")
		self.assertEqual(get_all.call_args_list[0].kwargs["filters"], {"location": "P1"})
		self.assertEqual([row.machinery for row in rows], ["Dump Truck", "Grader"])
		self.assertEqual(_project_equipment(None), [])

	def test_planned_machines_take_their_operation_share(self):
		"""XL-1: Load Planned Day gives each machine its operation's price share."""
		from construction_management.construction_management import weekly_progress

		ops = {"T1": [
			frappe._dict(name="OP-1", task="T1", operation_name="Grading", machinery="Grader",
				price_share=7.5, standard_output=120, is_support=0),
			frappe._dict(name="OP-2", task="T1", operation_name="Compaction", machinery="Roller",
				price_share=0, standard_output=0, is_support=1),
		]}
		items = [
			{"task": "T1", "machinery": "Grader", "operation": None, "standard": 0},
			{"task": "T1", "machinery": "Roller", "operation": "OP-2", "standard": 3},
			{"task": "T2", "machinery": "Dozer", "operation": None, "standard": 5},
		]
		tasks = {"T1": {"unit": "M2", "extra": {"rate": 10}}, "T2": {"unit": "M3", "extra": {"rate": 40}}}
		with patch.object(weekly_progress, "task_operations", return_value=ops):
			weekly_progress._set_price_shares(items, tasks)
		self.assertEqual((items[0]["operation"], items[0]["price_share"], items[0]["standard"]), ("OP-1", 7.5, 120))
		self.assertEqual((items[1]["operation"], items[1]["price_share"], items[1]["standard"]), ("OP-2", 0, 3))
		self.assertEqual((items[2]["operation"], items[2]["price_share"]), (None, 40))

	def test_payment_takes_certified_amounts_from_ipc(self):
		"""Payment vs Accomplishment reads the certified amounts of the latest submitted IPC."""
		doc = frappe.new_doc("Daily Monitoring")
		doc.update({"project": "P", "report_date": "2027-02-10"})
		doc.set("detail_revenue", [frappe._dict(pay_item="T1", bill_no="201"), frappe._dict(pay_item="T2", bill_no="201")])
		items = {
			"T1": frappe._dict(task="T1", pay_item_no="201 P1", previous_amount=0, this_amount=100, to_date_amount=100),
			"T2": frappe._dict(task="T2", pay_item_no="201 P2", previous_amount=50, this_amount=10, to_date_amount=60),
			"T9": frappe._dict(task="T9", pay_item_no="301-1", previous_amount=0, this_amount=7, to_date_amount=7),
		}
		with patch(
			"construction_management.contract_administration.doctype.interim_payment_certificate."
			"interim_payment_certificate.certified_by_pay_item",
			return_value=("IPC-1", items),
		):
			certified = _ipc_certified_by_bill(doc)
		self.assertEqual(certified["201"]["certified_to_date"], 160.0)
		self.assertEqual(certified["201"]["certified_previous"], 50.0)
		self.assertEqual(certified["301"]["certified_current"], 7.0)

	def test_cost_rows_keep_planned_values(self):
		"""A Daily Cost Report / Stock Entry row takes over the seeded row and keeps its plan."""
		doc = frappe.new_doc("Daily Monitoring")
		doc.set(
			"daily_manpower",
			[
				frappe._dict(labor="Helper", planned_qty=4, daily_salary=300, normal_overtime=2),
				frappe._dict(labor="Mason", planned_qty=1),
			],
		)
		doc.set("daily_material", [frappe._dict(material="Cement", planned_qty=10, standard_consumption=0.3)])
		_merge_cost_rows(
			doc, "daily_manpower",
			[{"labor": "Helper", "source_document": "DCR-1", "quantity": 5, "daily_salary": 350}], ("labor",),
		)
		_merge_cost_rows(
			doc, "daily_material",
			[{"material": "Cement", "item_code": "CEM", "source_document": "SE-1", "consumed_qty": 9}],
			("item_code", "material"),
		)
		manpower = {row.labor: row for row in doc.daily_manpower}
		self.assertEqual(len(doc.daily_manpower), 2)
		self.assertEqual((manpower["Helper"].quantity, manpower["Helper"].daily_salary), (5, 350))
		self.assertEqual((manpower["Helper"].planned_qty, manpower["Helper"].normal_overtime), (4, 2))
		self.assertEqual(manpower["Mason"].planned_qty, 1)
		self.assertEqual(len(doc.daily_material), 1)
		cement = doc.daily_material[0]
		self.assertEqual((cement.item_code, cement.consumed_qty, cement.planned_qty), ("CEM", 9, 10))
		self.assertEqual(cement.standard_consumption, 0.3)

	def test_refresh_previous_only_on_save_or_submit(self):
		"""DM-2: previous values refresh on draft save / submit, never after submit."""
		doc = frappe.new_doc("Daily Monitoring")
		self.assertFalse(_refresh_previous(doc))
		doc._action = "save"
		self.assertTrue(_refresh_previous(doc))
		doc._action = "submit"
		doc.docstatus = 1
		self.assertTrue(_refresh_previous(doc))
		doc._action = "update_after_submit"
		self.assertFalse(_refresh_previous(doc))
		doc._action = "cancel"
		doc.docstatus = 2
		self.assertFalse(_refresh_previous(doc))

	def test_previous_values_recomputed_on_save(self):
		"""DM-2: a stale stored previous value is replaced by the submitted history."""
		doc = frappe.new_doc("Daily Monitoring")
		doc.project = "PROJ-X"
		doc.report_date = "2026-01-10"
		doc.set("daily_progress", [frappe._dict(task="TASK-1", rate=10, previous_executed_qty=99)])
		doc._action = "save"

		def fake_previous(project, report_date, child_doctype, key_field, value_fields, exclude=None):
			if child_doctype == "Daily Monitoring Progress":
				return {"TASK-1": frappe._dict(previous_qty=25)}
			return {}

		with (
			patch(f"{DM}._previous_values", side_effect=fake_previous),
			patch(f"{DM}._previous_sub_income_quantities", return_value={}),
			patch("frappe.db.get_value", return_value=None),
		):
			_calculate_source_rows(doc)
		self.assertEqual(doc.daily_progress[0].previous_executed_qty, 25.0)

	def test_duplicate_report_blocked(self):
		"""DM-4: one report per project/date/shift; Day + Night may coexist."""
		doc = frappe.new_doc("Daily Monitoring")
		doc.project = "PROJ-X"
		doc.report_date = "2026-01-10"
		doc.shift = "Day"
		with patch("frappe.get_all", return_value=[frappe._dict(name="DM-1", shift="Day")]):
			self.assertRaises(frappe.ValidationError, doc._validate_unique_report)
		with patch("frappe.get_all", return_value=[frappe._dict(name="DM-1", shift="Both")]):
			self.assertRaises(frappe.ValidationError, doc._validate_unique_report)
		with patch("frappe.get_all", return_value=[frappe._dict(name="DM-1", shift="Night")]):
			doc._validate_unique_report()
		with patch("frappe.get_all", return_value=[]):
			doc._validate_unique_report()

	def test_equipment_row(self):
		row = frappe._dict(
			actual_oh=8,
			mobilization_hr=0.5,
			idle_op=1,
			down_ds=0.5,
			rental_rate_op=200,
			rental_rate_idle=100,
		)
		_calculate_equipment_row(row)
		self.assertEqual(row.total_idle_hr, 1.0)
		self.assertEqual(row.total_down_hr, 0.5)
		self.assertEqual(row.payable_idle_hr, 1.0)
		self.assertEqual(row.non_payable_idle_hr, 0.0)
		self.assertEqual(row.to_date_operational_hr, 8.0)
		self.assertEqual(row.to_date_mobilization_hr, 0.5)
		self.assertEqual(row.rental_expense_op, 1600.0)
		self.assertEqual(row.rental_expense_idle, 100.0)
		self.assertEqual(row.total_rental_expense, 1800.0)

	def test_fuel_row(self):
		row = frappe._dict(
			previous_engine_hr=100,
			current_engine_hr=140,
			standard_rate=1.125,
			actual_fuel=40,
			unit_price=1.5,
			previous_qty=10,
			previous_amount=15,
		)
		_calculate_fuel_row(row)
		self.assertEqual(row.traveling_hr, 40.0)
		self.assertEqual(row.expected_fuel, 45.0)
		self.assertEqual(row.actual_hourly_consumption, 1.0)
		self.assertEqual(row.fuel_discrepancy_pct, -11.11)
		self.assertEqual(row.quantity, 40.0)
		self.assertEqual(row.amount, 60.0)
		self.assertEqual(row.to_date_qty, 50.0)
		self.assertEqual(row.to_date_amount, 75.0)

	def test_fuel_row_by_km(self):
		# Km rows: standard in Km/Lit, expected fuel = km / standard, actual rate = km / litres
		row = frappe._dict(reading_type="Km", previous_engine_hr=1000, current_engine_hr=1120, standard_rate=4, actual_fuel=40)
		_calculate_fuel_row(row)
		self.assertEqual((row.traveling_hr, row.expected_fuel, row.actual_hourly_consumption), (120.0, 30.0, 3.0))
		# discrepancy on litres (actual vs expected), so over-use is positive for Km and Hour rows alike
		self.assertEqual(row.fuel_discrepancy_pct, 33.33)

	def test_fuel_defaults_carry_over(self):
		row = frappe._dict(equipment_group="Trucks")
		_fill_fuel_defaults(row, {"current_engine_hr": 5000, "standard_rate": 3.5, "unit_price": 90})
		self.assertEqual((row.reading_type, row.previous_engine_hr, row.standard_rate, row.unit_price), ("Km", 5000, 3.5, 90))
		dozer = frappe._dict(equipment_group="Dozer")
		_fill_fuel_defaults(dozer, {}, operating_hours=7.5)
		self.assertEqual((dozer.reading_type, dozer.traveling_hr), ("Hour", 7.5))

	def test_rcp_production_rows(self):
		row = _calculate_rcp_row(frappe._dict(previous_qty=10, this_day_qty=4, unit_rate=1000, cement_factor=0.33 * 4.4, actual_cement=6.4))
		self.assertEqual((row.to_date_qty, row.amount, row.std_cement), (14.0, 4000.0, 5.808))
		self.assertEqual(row.cement_discrepancy_pct, 110.19)
		cage = _calculate_steel_cage_row(frappe._dict(this_day_qty=2, unit_rate=50, rebar8_factor=4.258333, rebar6_factor=18, actual_rebar8=9, actual_rebar6=36))
		self.assertEqual((cage.to_date_qty, cage.amount, cage.std_rebar8, cage.std_rebar6), (2.0, 100.0, 8.5167, 36.0))
		self.assertEqual((cage.rebar8_discrepancy_pct, cage.rebar6_discrepancy_pct), (105.67, 100.0))

	def test_pipe_summary(self):
		doc = frappe.new_doc("Daily Monitoring")
		doc.update({"project": "_Test RCP", "report_date": "2027-01-10"})
		doc.append("daily_rcp_production", {"pipe_type": '42"', "total_qty": 100, "this_day_qty": 5, "unit_rate": 10})
		previous = {'42"': frappe._dict(previous_qty=20), '48"': frappe._dict(previous_qty=7)}
		last = {'48"': frappe._dict(pipe_type='48"', total_qty=50, unit_rate=12), '42"': frappe._dict(pipe_type='42"', total_qty=100)}
		with patch(f"{DM}._previous_values", side_effect=lambda p, d, table, *a, **k: previous if "RCP" in table else {}), patch(
			f"{DM}._last_rows", side_effect=lambda doc, table, *a: last if "RCP" in table else {}
		), patch(f"{DM}._refresh_previous", return_value=True):
			_calculate_rcp_production(doc)
		row = doc.daily_rcp_production[0]
		self.assertEqual((row.previous_qty, row.to_date_qty, row.amount), (20, 25, 50))
		summary = {r.pipe_type: r for r in doc.pipe_summary}
		self.assertEqual((summary['42"'].to_date_qty, summary['42"'].remaining_qty), (25, 75))
		# a pipe type not produced today still shows its history
		self.assertEqual((summary['48"'].this_period_qty, summary['48"'].to_date_qty, summary['48"'].remaining_qty), (0, 7, 43))

	def test_dr_summary_blocks(self):
		doc = frappe.new_doc("Daily Monitoring")
		doc.set("daily_machinery_evaluation", [
			{"machinery": "Grader", "plate_number": "GR-1", "ownership": "Own", "task": "T1", "activity": "Sub-grade",
			 "oid": "Operational", "operating_hr": 4, "duration_hr": 4, "actual_qty": 400, "standard_output": 125},
			{"machinery": "Grader", "plate_number": "GR-1", "ownership": "Own", "oid": "Idle", "idle_reason": "Rain",
			 "duration_hr": 2, "idle_hr": 2},
			{"machinery": "Grader", "plate_number": "GR-1", "ownership": "Own", "task": "T2", "activity": "Base",
			 "oid": "Operational", "operating_hr": 2, "duration_hr": 2, "actual_qty": 150, "standard_output": 100},
		])
		blocks = dr_summary_blocks(doc)
		self.assertEqual(len(blocks), 1)
		block = blocks[0]
		self.assertEqual((block.plate, block.operating_hr, block.idle_hr), ("GR-1", 6, 2))
		self.assertEqual([r.efficiency for r in block.rows], [80.0, None, 75.0])
		self.assertEqual(block.average_efficiency, 77.5)
		self.assertEqual(block.rows[1].work, "Idle Rain")

	def test_bills_are_top_level_groups(self):
		project = frappe.get_doc({"doctype": "Project", "project_name": "_Test DM Bills"}).insert(ignore_permissions=True)

		def task(subject, parent=None, group=0, item=None):
			return frappe.get_doc({"doctype": "Task", "subject": subject, "project": project.name, "parent_task": parent,
				"is_group": group, "custom_pay_item_no": item}).insert(ignore_permissions=True).name

		general = task("General", group=1, item="1000")
		section = task("Insurance", parent=general, group=1, item="b")
		item = task("Contractor's all risk", parent=section, item="a")
		other = task("Bill No. 2: Earthworks", group=1)
		cut = task("Cut to spoil", parent=other, item="ii")
		bills = _task_bills([item, cut])
		self.assertEqual((bills[item].bill_no, bills[item].title), ("1000", "General"))
		self.assertEqual(bills[cut].bill_no, "Bill No. 2: Earthworks")
		doc = frappe.new_doc("Daily Monitoring")
		doc.project = project.name
		doc.set("daily_progress", [{"task": item, "executed_qty": 1, "rate": 10}, {"task": cut}])
		_calculate_source_rows(doc)
		self.assertEqual([r.bill_no for r in doc.daily_progress], ["1000", "Bill No. 2: Earthworks"])
		doc.set("detail_revenue", [{"bill_no": "1000", "pay_item": item, "contract_amount": 5}])
		_build_payment_vs_accomplishment(doc)
		# Every top-level group, also one without work, in BOQ order, then the Total row (as in the Excel).
		self.assertEqual(
			[(r.bill_no, r.description) for r in doc.payment_vs_accomplishment],
			[("1000", "General"), ("Bill No. 2: Earthworks", "Bill No. 2: Earthworks"), ("Total", "Total")],
		)

	def test_manpower_payroll_from_daily_cost_report(self):
		date = frappe.db.sql(
			"""select project, date from `tabDaily Cost Report` where docstatus = 1
			and employee_type = 'Employee' order by date desc limit 1""",
			as_dict=True,
		)
		if not date:
			self.skipTest("needs a submitted Daily Cost Report")
		project, day = date[0].project, date[0].date
		payroll = manpower_payroll(project, day)
		people = [r for g in payroll["indirect"].groups for r in g.rows]
		self.assertTrue(people and all(r.name for r in people))
		self.assertEqual([r.no for r in people], list(range(1, len(people) + 1)))
		costs = get_daily_costs(project, day)["manpower"]
		self.assertAlmostEqual(
			payroll["indirect"].total.daily_gross,
			sum(r["this_period_expense"] for r in costs if r["employee_type"] == "Employee"),
			delta=1,
		)
		html = get_manpower_payroll_html(project, str(day))
		self.assertIn("Total sum for this Day (Indirect)", html["indirect"])
		self.assertIn(people[0].name, html["indirect"])

	def test_manpower_cost_report_like_excel(self):
		doc = frappe.new_doc("Daily Monitoring")
		doc.set("daily_manpower", [
			{"labor": "PM", "description": "Project Manager", "employee_type": "Employee", "quantity": 1, "this_period_expense": 900},
			{"labor": "Guard", "description": "Guard", "employee_type": "Daily Labour Employee", "quantity": 4, "this_period_expense": 400},
		])
		with patch(
			"construction_management.construction_management.doctype.daily_monitoring.daily_monitoring._dcr_overtime_by_kind",
			return_value={"indirect": 100.0, "direct": 0.0},
		):
			lines = {(l.code, l.label): l for l in manpower_cost_report(doc)}
		self.assertEqual([l.label for l in manpower_cost_report(doc)][:2], ["TOTAL MANPOWER EXPENSE", "PERMANENT EMPLOYEES"])
		self.assertEqual(lines[("", "TOTAL MANPOWER EXPENSE")].current, 1300.0)
		self.assertEqual((lines[("1.2", "Indirect Manpower")].current, lines[("1.2", "Indirect Manpower")].qty), (900.0, 1.0))
		self.assertEqual(lines[("2.1", "Direct Manpower")].current, 400.0)
		self.assertEqual(lines[("1.1", "Direct Manpower")].current, 0.0)

	def test_dr_summary_report_like_excel(self):
		project = frappe.get_doc({"doctype": "Project", "project_name": "_Test DR Summary"}).insert(ignore_permissions=True)
		task = frappe.get_doc({"doctype": "Task", "subject": "Masonry", "project": project.name}).insert(
			ignore_permissions=True
		)
		material = frappe.get_all("Material", pluck="name", limit=1)
		labour = frappe.get_all("Manpower", pluck="name", limit=1)
		if not material or not labour:
			self.skipTest("needs a Material and a Manpower record")
		cbd = frappe.get_doc({
			"doctype": "Cost Break Down", "task": task.name, "hourly_output_mp": 1,
			"materials": [{"item": material[0], "qty": 1.3}],
			"manpowers": [{"labour": labour[0], "no": 4, "uf": 1}],
		}).insert(ignore_permissions=True, ignore_mandatory=True)
		self.assertTrue(cbd.name)
		doc = frappe.new_doc("Daily Monitoring")
		doc.project = project.name
		doc.set("daily_structure_income", [{
			"task": task.name, "activity": "Masonry", "uom": "m3", "executed_qty": 10,
			"material": material[0], "material_qty": 15, "manpower": labour[0], "manpower_qty": 32,
		}])
		doc.set("daily_manpower", [
			{"labor": labour[0], "description": "Project Manager", "employee_type": "Employee", "quantity": 1,
			 "this_period_expense": 900, "previous_expense": 100, "to_date_expense": 1000},
			{"labor": labour[0], "description": "Mason", "employee_type": "Daily Labour Employee", "quantity": 4,
			 "this_period_expense": 400},
		])
		doc.set("income_expense_summary", [{"section": "Total", "current_income_amount": 2000}])
		doc.set("detail_expense", [
			{"s_no": "1.1.1", "row_type": "Detail", "current_amount": 400},
			{"s_no": "1.2.1", "row_type": "Detail", "current_amount": 900},
			{"s_no": "5.1", "row_type": "Detail", "current_amount": 200},
			{"s_no": "1.2", "row_type": "Section", "current_amount": 999},
		])
		report = dr_summary_report(doc)
		crew = report.crew[0]
		# 15 used on 10 m3 = 1.5 per unit against 1.3 standard; 4 men give 1 m3/hr = 0.25 per man-hour.
		self.assertEqual((crew.actual_per_unit, crew.standard_per_unit), (1.5, 1.3))
		self.assertEqual(crew.material_efficiency, 86.67)
		self.assertEqual((crew.output_per_mh, crew.expected_qty, crew.manpower_efficiency), (0.25, 8.0, 125.0))
		self.assertEqual((report.manpower_direct, report.manpower_indirect), (400.0, 900.0))
		self.assertEqual([r.position for r in report.indirect_manpower], ["Project Manager"])
		self.assertEqual(report.indirect_totals.to_date, 1000.0)
		lines = {line.label: line.amount for line in report.expense_lines}
		self.assertEqual((lines["Man Power Expense"], lines["Material Cost"]), (1300.0, 200.0))
		self.assertEqual((report.total_expense, report.profit, report.profit_pct), (1500.0, 500.0, 25.0))
		html = render_dr_summary(doc)
		for text in ("DAILY WORK EFFICIENCY AND MATERIAL UTILIZATION", "Income and Expense For Main Contractor",
				"Indirect Manpower", "86.67%"):
			self.assertIn(text, html)

	def test_all_pay_items_listed_in_boq_order(self):
		project = frappe.get_doc({"doctype": "Project", "project_name": "_Test DM All Items"}).insert(ignore_permissions=True)

		def task(subject, parent=None, group=0):
			return frappe.get_doc({"doctype": "Task", "subject": subject, "project": project.name,
				"parent_task": parent, "is_group": group}).insert(ignore_permissions=True).name

		road = task("Road Works", group=1)
		structure = task("Structure Works", group=1)
		frappe.db.set_value("Task", structure, "custom_report_type", "Structure")  # Work Type
		t1, t2 = task("Excavation", road), task("Sub-base", road)
		s1 = task("Box culvert", structure)
		doc = frappe.new_doc("Daily Monitoring")
		doc.update({"project": project.name, "list_all_pay_items": 1})
		doc.append("daily_progress", {"task": t2, "executed_qty": 5})
		_fill_all_pay_items(doc)
		self.assertEqual([r.task for r in doc.daily_progress], [t1, t2])
		self.assertEqual(doc.daily_progress[1].executed_qty, 5)
		self.assertEqual([r.task for r in doc.daily_structure_income], [s1])
		doc.list_all_pay_items = 0
		doc.set("daily_progress", [])
		_fill_all_pay_items(doc)
		self.assertEqual(doc.daily_progress, [])

		# The HTML tables draw the tree from each pay item's group path, bill first.
		sub = task("Earthworks", road, group=1)
		t3 = task("Embankment", sub)
		options = {o["name"]: o for o in get_task_options(project.name, "all")}
		self.assertEqual([g["subject"] for g in options[t3]["path"]], ["Road Works", "Earthworks"])
		self.assertEqual([g["subject"] for g in options[t1]["path"]], ["Road Works"])
		self.assertLess(options[t1]["lft"], options[t3]["lft"])
		# Every group comes as a heading, also one with no pay item under it.
		empty = task("Empty Section", road, group=1)
		groups = {g["name"]: g for g in get_task_groups(project.name)}
		self.assertEqual(set(groups), {road, structure, sub, empty})
		self.assertEqual([g["subject"] for g in groups[empty]["path"]], ["Road Works"])
		self.assertEqual((groups[road]["structure"], groups[structure]["structure"]), (0, 1))

	def test_daily_report_tab_moves_empty_rows(self):
		from construction_management import report_type

		project = frappe.get_doc({"doctype": "Project", "project_name": "_Test DM Tab"}).insert(ignore_permissions=True)

		def task(subject, parent=None, group=0):
			return frappe.get_doc({"doctype": "Task", "subject": subject, "project": project.name,
				"parent_task": parent, "is_group": group}).insert(ignore_permissions=True).name

		road = task("Road Works", group=1)
		culverts = task("Culverts", road, group=1)
		pipe, slab = task("Pipe culvert", culverts), task("Slab culvert", culverts)
		cut = task("Cut to spoil", road)
		doc = frappe.new_doc("Daily Monitoring")
		doc.update({"project": project.name, "list_all_pay_items": 1})
		_fill_all_pay_items(doc)
		self.assertEqual([r.task for r in doc.daily_progress], [pipe, slab, cut])
		doc.daily_progress[1].executed_qty = 3  # typed figures keep a row where it is

		report_type.set_report_type(culverts, "Structure")
		_fill_all_pay_items(doc)
		self.assertEqual([r.task for r in doc.daily_progress], [slab, cut])
		self.assertEqual([r.task for r in doc.daily_structure_income], [pipe])
		self.assertEqual(get_task_groups(project.name)[1]["report_type"], "Structure")

	def test_previous_equipment_and_material_listed(self):
		last = {
			EQUIPMENT_TABLE: {"PL-1": frappe._dict(plate_no="PL-1", equipment="Dozer", rental_rate_op=900)},
			MATERIAL_TABLE: {
				"Cement": frappe._dict(material="Cement", unit="Bag", unit_price=10, current_balance=40),
				"Sand": frappe._dict(material="Sand", item_code="SAND", unit="m3", current_balance=5),
			},
		}
		doc = frappe.new_doc("Daily Monitoring")
		doc.update({"project": "_Test", "report_date": "2027-01-10", "list_all_pay_items": 1})
		doc.append("daily_material", {"item_code": "SAND", "consumed_qty": 2})
		with patch(f"{DM}._last_rows", side_effect=lambda d, table, *a: last.get(table, {})):
			_fill_previous_resources(doc)
		self.assertEqual([(r.plate_no, r.rental_rate_op) for r in doc.daily_equipment], [("PL-1", 900)])
		# Sand is already there by item code; Cement comes with its balance carried over.
		self.assertEqual([r.get("material") or r.item_code for r in doc.daily_material], ["SAND", "Cement"])
		self.assertEqual(doc.daily_material[1].previous_balance, 40)
		self.assertEqual(doc.daily_material[1].unit_price, 10)
		doc.daily_equipment, doc.daily_material = [], []
		doc.list_all_pay_items = 0
		with patch(f"{DM}._last_rows", side_effect=lambda d, table, *a: last.get(table, {})):
			_fill_previous_resources(doc)
		self.assertEqual(doc.daily_equipment, [])

	def test_structure_income_has_history(self):
		doc = frappe.new_doc("Daily Monitoring")
		doc.update({"project": "_Test", "report_date": "2027-01-10"})
		doc.append("daily_structure_income", {"task": "S1", "contract_qty": 10, "rate": 100, "executed_qty": 1})
		previous = {"S1": frappe._dict(previous_qty=3, previous_amount=300)}
		with patch(f"{DM}._previous_values", side_effect=lambda p, d, table, *a, **k: previous if table.endswith("Structure Income") else {}):
			_build_detail_revenue(doc)
		row = doc.detail_revenue[0]
		self.assertEqual((row.previous_qty, row.to_date_qty, row.to_date_amount, row.execution_pct), (3, 4, 400, 40))

	def test_manpower_row(self):
		row = frappe._dict(
			quantity=3,
			daily_salary=50,
			normal_overtime=2,
			previous_expense=100,
		)
		_calculate_manpower_row(row)
		self.assertEqual(row.gross_salary, 168.75)
		self.assertEqual(row.this_period_expense, 168.75)
		self.assertEqual(row.qty_to_date, 3.0)
		self.assertEqual(row.to_date_expense, 268.75)

	def test_material_row(self):
		row = frappe._dict(
			previous_balance=20,
			delivery_qty=10,
			consumed_qty=12,
			unit_price=25,
			standard_consumption=1.25,
			executed_qty=12,
			consumption_qty=15,
		)
		_calculate_material_row(row)
		self.assertEqual(row.current_balance, 18.0)
		self.assertEqual(row.consumption_amount, 300.0)
		self.assertEqual(row.to_date_consumption_amount, 300.0)
		self.assertEqual(row.expected_qty, 15.0)
		self.assertEqual(row.difference_qty, 0.0)
		self.assertEqual(row.difference_pct, 0.0)
		self.assertEqual(row.difference_amount, 0.0)

	def test_service_row(self):
		row = frappe._dict(qty_previous=2, qty_this_period=4, rate=125)
		_calculate_service_row(row)
		self.assertEqual(row.qty_to_date, 6.0)
		self.assertEqual(row.amount_previous, 250.0)
		self.assertEqual(row.amount_this_period, 500.0)
		self.assertEqual(row.amount_to_date, 750.0)

	def test_subcontract_row(self):
		row = frappe._dict(qty_previous=2, qty_this_period=3, rate=500, previous_amount=1000)
		_calculate_subcontract_row(row)
		self.assertEqual(row.qty_to_date, 5.0)
		self.assertEqual(row.current_amount, 1500.0)
		self.assertEqual(row.to_date_amount, 2500.0)

	def test_report_tabs_and_totals(self):
		doc = frappe.new_doc("Daily Monitoring")
		doc.apply_overhead = 0
		doc.set(
			"daily_progress",
			[
				frappe._dict(
					bill_no="Bill 1",
					pay_item="PI-1",
					activity="Excavation",
					uom="Cum",
					contract_qty=100,
					rate=100,
					planned_qty=10,
					executed_qty=8,
					previous_executed_qty=20,
					to_date_executed_qty=28,
					previous_amount=2000,
					executed_amount=800,
					to_date_amount=2800,
					to_date_pct=28,
				),
				frappe._dict(
					bill_no="Bill 2",
					pay_item="PI-2",
					activity="Backfill",
					uom="Cum",
					contract_qty=50,
					rate=200,
					planned_qty=5,
					executed_qty=4,
					previous_executed_qty=10,
					to_date_executed_qty=14,
					previous_amount=2000,
					executed_amount=800,
					to_date_amount=2800,
					to_date_pct=28,
				),
			],
		)
		doc.set("daily_manpower", [frappe._dict(this_period_expense=500, previous_expense=100)])
		doc.set("daily_equipment", [frappe._dict(total_rental_expense=700)])
		doc.set("daily_fuel", [frappe._dict(amount=100, previous_amount=50)])
		doc.set(
			"daily_material",
			[frappe._dict(consumption_amount=200, previous_consumption_amount=40)],
		)
		doc.set("daily_service", [frappe._dict(amount_previous=10, amount_this_period=60)])
		doc.set("daily_subcontract", [frappe._dict(previous_amount=20, current_amount=120)])

		_build_detail_revenue(doc)
		_build_detail_expense(doc)
		_build_income_expense_summary(doc)
		doc.set(
			"payment_vs_accomplishment",
			[frappe._dict(bill_no="Bill 1", certified_previous=100, certified_current=200)],
		)
		doc.set("plan_vs_accomplishment", [frappe._dict(bill_no="Bill 2", price_adjustment_pct=5)])
		_build_payment_vs_accomplishment(doc)
		_build_plan_vs_accomplishment(doc)
		_calculate_totals(doc)

		self.assertEqual(len(doc.detail_revenue), 2)
		self.assertEqual(doc.detail_revenue[0].get("current_amount"), 800.0)
		self.assertEqual(doc.detail_revenue[0].get("revenue_share_pct"), 50.0)
		self.assertEqual(len(doc.detail_expense), 32)
		self.assertEqual(doc.detail_expense[0].get("s_no"), "1.1.1")
		self.assertEqual(doc.detail_expense[0].get("description"), "Salary with Pension")
		self.assertEqual(doc.detail_expense[1].get("s_no"), "1.1.2")
		self.assertEqual(doc.detail_expense[-1].get("s_no"), "11")
		self.assertEqual(doc.detail_expense[-1].get("description"), "Overhead expense (Indirect)")
		self.assertEqual(doc.detail_expense[-1].get("current_amount"), 0.0)
		self.assertEqual(len(doc.income_expense_summary), 3)
		self.assertEqual(doc.income_expense_summary[-1].get("current_profit"), -80.0)
		self.assertEqual(doc.payment_vs_accomplishment[0].get("certified_to_date"), 300.0)
		self.assertEqual(doc.payment_vs_accomplishment[0].get("variance_amount"), 2500.0)
		self.assertEqual(doc.plan_vs_accomplishment[1].get("adjusted_amount"), 840.0)
		self.assertEqual(doc.total_planned_amount, 2000.0)
		self.assertEqual(doc.total_actual_amount, 1600.0)
		self.assertEqual(doc.total_structure_income, 0.0)
		self.assertEqual(doc.total_expense_amount, 1680.0)
		self.assertEqual(doc.total_profit_amount, -80.0)
		self.assertEqual(doc.total_subcontract_cost, 120.0)
		self.assertEqual(doc.total_cost, 1680.0)

	def test_seed_manpower_and_material_from_weekly_plan(self):
		"""Planned values of the day come from the Weekly Plan, per task and per resource."""
		wp = frappe.new_doc("Weekly Plan")
		wp.update({"name": "WP-TEST", "project": None, "start_date": "2027-01-04",
			"end_date": "2027-01-10", "working_hour_per_day": 8})  # Mon..Sun, 6 working days
		wp.append("weekly_plan_detail", {"activity": "T1", "activity_name": "A", "planned": 6, "rate": 10})
		wp.append("weekly_plan_detail", {"activity": "T2", "activity_name": "B", "planned": 12, "rate": 5})
		wp.append("daily_task_machinery_scheduling", {"task_id": "T1", "id_mac": "Grader", "plate_no": "GR-1",
			"standard": 2, "equipment_hour": 30, "rental_rate": 100})
		wp.append("daily_task_machinery_scheduling", {"task_id": "T1", "id_mac": "Roller", "plate_no": "RL-1",
			"standard": 2, "equipment_hour": 30, "rental_rate": 33.3333333})
		wp.append("daily_task_manpower_scheduling", {"task_id": "T1", "id_map": "Daily Labour",
			"job_title": "Daily Labour", "qty": 6, "rental_rate": 49.87, "total_cost": 600})
		wp.append("daily_task_manpower_scheduling", {"task_id": "T2", "id_map": "Daily Labour",
			"job_title": "Daily Labour", "qty": 12, "rental_rate": 49.87, "total_cost": 1200})
		wp.append("daily_task_material_scheduling", {"task_id": "T1", "id_mat": "Spoil", "item1": "Spoil",
			"uom": "M3", "consumption_per_unit": 108, "qty": 648, "unit_rate": 82.76})
		wp.append("daily_task_material_scheduling", {"task_id": "T2", "id_mat": "Spoil", "item1": "Spoil",
			"uom": "M3", "consumption_per_unit": 50, "qty": 600, "unit_rate": 82.76})
		with (
			patch("frappe.get_doc", return_value=wp),
			patch("frappe.db.get_value", return_value={}),
			patch("frappe.db.exists", return_value=False),
			patch(f"{DM}._equipment_defaults", return_value={}),
		):
			data = get_daily_seed(weekly_plan="WP-TEST", report_date="2027-01-04")
		self.assertEqual([r["planned_qty"] for r in data["progress"]], [1, 2])  # 6 ÷ 6 and 12 ÷ 6
		# Machines go to Work Evaluation (planned hours); the site enters times and actual qty.
		evaluation = data["machinery_evaluation"]
		self.assertEqual(len(evaluation), 2)
		grader = evaluation[0]
		self.assertEqual((grader["machinery"], grader["plate_no"], grader["task"], grader["oid"]),
			("Grader", "GR-1", "T1", "Operational"))
		self.assertAlmostEqual(grader["planned_hour"], 5)  # 30 h ÷ 6 days
		self.assertEqual(grader["standard_output"], 2)
		self.assertEqual(grader["actual_qty"], 0)
		# T1 has no Work Operations: every machine carries the whole task rate (plain sum).
		self.assertAlmostEqual(grader["price_share"], 10)
		self.assertAlmostEqual(evaluation[1]["price_share"], 10)
		self.assertNotIn("operation", grader)
		# Equipment Expense gets only the machine and its rate; hours come from OID on save.
		equipment = {row["plate_no"]: row for row in data["equipment"]}
		self.assertEqual(set(equipment), {"GR-1", "RL-1"})
		self.assertEqual(equipment["GR-1"]["rental_rate_op"], 100)
		self.assertNotIn("planned_oh", equipment["GR-1"])
		self.assertNotIn("actual_oh", equipment["GR-1"])
		self.assertEqual(len(data["manpower"]), 1)
		labour = data["manpower"][0]
		self.assertAlmostEqual(labour["planned_qty"], 3)  # (6 + 12) workers ÷ 6 days
		self.assertNotIn("quantity", labour)  # actual comes from the Daily Cost Report / site
		self.assertAlmostEqual(labour["daily_salary"], 398.96)  # 49.87/h × 8 h
		material = data["material"][0]
		self.assertAlmostEqual(material["unit_price"], 82.76)
		self.assertAlmostEqual(material["standard_consumption"], 69.333333)  # (108×6 + 50×12) ÷ 18, 6 dp
		self.assertAlmostEqual(material["planned_qty"], 208)  # (648 + 600) ÷ 6
