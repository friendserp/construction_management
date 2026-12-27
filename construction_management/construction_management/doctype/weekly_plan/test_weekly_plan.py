# Copyright (c) 2026, Friends ERP and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, getdate

from construction_management.construction_management.doctype.weekly_plan.weekly_plan import (
	_distribute_resources,
	_validate_window,
	calc_manpower_row,
	calc_material_row,
	get_task_picker,
	get_weekly_plan_data,
	get_weekly_resources,
)

WP = "construction_management.construction_management.doctype.weekly_plan.weekly_plan"


class TestWeeklyPlan(FrappeTestCase):
	def test_window_max_seven_days(self):
		"""WP-1: 7 days is fine, 8 days is rejected (only day_1..day_7 exist)."""
		_validate_window("2027-01-04", "2027-01-10")
		self.assertRaises(frappe.ValidationError, _validate_window, "2027-01-04", "2027-01-11")
		self.assertRaises(frappe.ValidationError, _validate_window, "2027-01-10", "2027-01-04")

	def test_distribution_uses_rows_sent_by_form(self):
		"""WP-2: unsaved rows from the form drive the distribution (no saved doc needed)."""
		data = get_weekly_plan_data(
			start_date="2027-01-04",  # Monday
			end_date="2027-01-10",  # Sunday
			detail=[{"activity": "TASK-1", "activity_name": "Excavation", "planned": 60, "rate": 10}],
			holidays=[{"day_type": "Holiday", "from_date": "2027-01-06", "to_date": "2027-01-06"}],
			machinery=[],
		)
		row = data["workload"][0]
		self.assertEqual(row["planned"], 60)
		days = [row[f"day_{i}"] for i in range(1, 8)]
		# Mon, Tue, Thu, Fri, Sat are working; Wed is the holiday, Sun the weekly off.
		self.assertEqual(days, [12, 12, 0, 12, 12, 12, 0])
		self.assertAlmostEqual(sum(data["cashflow"][0][f"day_{i}"] for i in range(1, 8)), 600)

	def test_equipment_distribution_is_hours(self):
		"""Equipment day cells are planned hours (sum = equipment_hour); cost = hours × rate."""
		data = get_weekly_plan_data(
			start_date="2027-01-11",  # Monday
			end_date="2027-01-17",  # Sunday
			detail=[{"activity": "TASK-1", "activity_name": "Clearing", "planned": 3, "rate": 10}],
			holidays=[],
			machinery=[{"task_id": "TASK-1", "id_mac": "Dozer", "standard": 0.12, "utilization": 1,
				"qty_task": 3, "equipment_hour": 25, "rental_rate": 8152.96}],
		)
		row = data["machinery_workload"][0]
		days = [row[f"day_{i}"] for i in range(1, 8)]
		self.assertEqual(days, [4.1667] * 5 + [4.1665, 0])  # 25 h over Mon..Sat
		self.assertAlmostEqual(sum(days), 25)
		self.assertEqual(row["qty"], 25)
		self.assertAlmostEqual(row["total_cost"], 203824.0)

	def test_manpower_row_calculation(self):
		"""WPR-2: hours from standard; cost = workers × UF × rate × hours."""
		row = frappe._dict(qty=2, uf=0.1, rental_rate=213.94, hourly_output=0.12)
		calc_manpower_row(row, 0.6)
		self.assertAlmostEqual(row.task_duration_in_hour, 5.0)
		self.assertAlmostEqual(row.qty_task, 0.6)
		self.assertAlmostEqual(row.total_hourly_cost, 42.788)
		self.assertAlmostEqual(row.working_hour, 1.0)
		self.assertAlmostEqual(row.total_cost, 213.94)
		# blank UF counts as full use; no standard keeps hand-entered hours
		row = frappe._dict(qty=3, uf=0, rental_rate=10, task_duration_in_hour=4)
		calc_manpower_row(row, 99)
		self.assertAlmostEqual(row.task_duration_in_hour, 4)
		self.assertAlmostEqual(row.total_cost, 120)

	def test_material_row_calculation(self):
		"""WPR-2/3: qty = planned × consumption per unit; cost = qty × rate."""
		row = frappe._dict(consumption_per_unit=108, unit_rate=82.76)
		calc_material_row(row, 0.5)
		self.assertAlmostEqual(row.qty_task, 0.5)
		self.assertAlmostEqual(row.qty, 54)
		self.assertAlmostEqual(row.total_cost, 4469.04)

	def test_get_weekly_resources_from_task_tables(self):
		"""WPR-1: Task resource tables are scaled to the week; names resolve to masters."""
		task = frappe._dict(
			name="T1", subject="Clearing", cost_break_down=None, hourly_output=0.12,
			manpower=[frappe._dict(id_map=None, job_title="Daily Labour", qty=4, uf=1, rental_rate=49.87)],
			material=[frappe._dict(id_mat=None, item1="Spoil", uom="M3", qty=108, unit_price=82.76)],
		)
		with (
			patch("frappe.db.exists", side_effect=lambda dt, name=None: dt in ("Task", "Manpower")),
			patch("frappe.has_permission", return_value=True),
			patch("frappe.get_doc", return_value=task),
		):
			data = get_weekly_resources(detail=[{"activity": "T1", "planned": 0.6}], working_hour_per_day=8)
		mp, mat = data["manpower"][0], data["material"][0]
		self.assertEqual(mp.id_map, "Daily Labour")
		self.assertAlmostEqual(mp.task_duration_in_hour, 5.0)
		self.assertAlmostEqual(mp.total_cost, 4 * 49.87 * 5)
		self.assertIsNone(mat.id_mat)  # "Spoil" is not a Material record here
		self.assertAlmostEqual(mat.qty, 64.8)
		self.assertAlmostEqual(mat.total_cost, 5362.85)  # 64.8 × 82.76, rounded to 2 dp
		self.assertEqual(data["missing"], [])

	def test_distribute_resources_over_working_days(self):
		"""WPR-6: manpower and material qty spread over working days; days sum to the planned qty."""
		start = getdate("2027-01-04")
		days = [add_days(start, i) for i in range(7)]
		day_index = {d: i + 1 for i, d in enumerate(days)}
		working = days[:6]  # Sunday off
		manpower = [frappe._dict(task_id="T1", task_name="A", id_map="Daily Labour", job_title="Daily Labour",
			qty=4, uf=1, rental_rate=50, hourly_output=1)]
		material = [frappe._dict(task_id="T1", task_name="A", id_mat="Cement", item1="Cement", uom="Bag",
			consumption_per_unit=2, unit_rate=10)]
		out = _distribute_resources(manpower, material, {"T1": 12}, days, day_index, working, 8)
		wl = out["manpower_workload"][0]
		self.assertAlmostEqual(wl["qty"], 4)  # the planned No. of Workers
		cells = [wl[f"day_{i}"] for i in range(1, 8)]
		self.assertEqual(cells, [0.6667, 0.6667, 0.6667, 0.6667, 0.6667, 0.6665, 0])
		self.assertAlmostEqual(sum(cells), 4)  # never more than planned
		self.assertAlmostEqual(wl["rate"], 400)
		self.assertAlmostEqual(wl["total_cost"], 2400)  # 4 × 1 × 50 × 12 h
		self.assertEqual(out["manpower_cashflow"], [])
		mwl = out["material_workload"][0]
		self.assertAlmostEqual(mwl["qty"], 24)
		self.assertEqual([mwl[f"day_{i}"] for i in range(1, 8)], [4, 4, 4, 4, 4, 4, 0])
		self.assertAlmostEqual(out["material_cashflow"][0]["total_cost"], 240)

	def test_resource_rows_must_use_week_tasks(self):
		"""WPR-5: a resource row for a task not in the Tasks tab is rejected."""
		doc = frappe.new_doc("Weekly Plan")
		doc.append("weekly_plan_detail", {"activity": "T1", "planned": 5})
		doc.append("daily_task_material_scheduling", {"task_id": "T2"})
		self.assertRaises(frappe.ValidationError, doc._validate_tasks)
		doc.daily_task_material_scheduling[0].task_id = "T1"
		doc._validate_tasks()

	def test_weekly_progress_plan_vs_actual(self):
		"""Progress tab: planned per day from the plan, actuals from linked Daily Monitoring."""
		from construction_management.construction_management import weekly_progress as wpg

		wp = frappe.new_doc("Weekly Plan")
		wp.update({"name": "WP-TEST", "start_date": "2027-01-04", "end_date": "2027-01-10"})
		wp.append("weekly_plan_detail", {"activity": "T1", "activity_name": "A", "planned": 60, "rate": 10})
		wp.append("daily_task_machinery_scheduling", {"task_id": "T1", "id_mac": "Grader",
			"equipment_hour": 12, "rental_rate": 100})
		dm = frappe.new_doc("Daily Monitoring")
		dm.report_date = "2027-01-04"
		dm.append("daily_progress", {"task": "T1", "activity": "A", "executed_qty": 12, "executed_amount": 120})
		# reported with a plate: still matched to the Grader planned by type
		dm.append("daily_equipment", {"equipment": "Grader", "plate_no": "GR-1", "actual_oh": 1.5,
			"total_rental_expense": 150})
		reports = [frappe._dict(name="DM-1", report_date=getdate("2027-01-04"), docstatus=0, shift="Day")]
		with (
			patch.object(wpg, "daily_monitoring_reports", return_value=reports),
			patch("frappe.get_doc", return_value=dm),
		):
			data = wpg.build_progress(wp)
		task = data["sections"]["tasks"][0]
		self.assertAlmostEqual(task["planned"]["2027-01-04"], 10)
		self.assertAlmostEqual(task["actual"]["2027-01-04"], 12)
		self.assertAlmostEqual(task["planned_total"], 60)
		self.assertAlmostEqual(task["pct"], 20)
		grader = data["sections"]["equipment"][0]
		self.assertAlmostEqual(grader["planned"]["2027-01-04"], 2)
		self.assertAlmostEqual(grader["actual_total"], 1.5)
		self.assertEqual(len(data["sections"]["equipment"]), 1)
		s = data["summary"]
		self.assertAlmostEqual(s["physical_pct"], 20)  # 120 of 600
		self.assertAlmostEqual(s["schedule_pct"], 120)  # 120 of 100 planned to Monday
		self.assertEqual((s["reported_days"], s["working_days"]), (1, 6))

	def test_task_picker_lists_pay_items_by_bill(self):
		"""Add Tasks dialog: leaf tasks in BOQ order with their bill; groups and cancelled tasks left out."""
		project = frappe.get_doc({"doctype": "Project", "project_name": "_Test WP Picker"}).insert(
			ignore_permissions=True
		)

		def task(subject, parent=None, is_group=0, **extra):
			return frappe.get_doc({
				"doctype": "Task", "subject": subject, "project": project.name, "is_group": is_group,
				"parent_task": parent, **extra,
			}).insert(ignore_permissions=True)

		bill_1 = task("Bill 1", is_group=1)
		task("Clearing", bill_1.name, custom_pay_item_no="101", custom_contract_qty=10, custom_unit_rate=5)
		task("Old item", bill_1.name, custom_pay_item_no="102", status="Cancelled")
		bill_2 = task("Bill 2", is_group=1)
		task("Excavation", bill_2.name, custom_pay_item_no="201", custom_contract_qty=4, custom_unit_rate=2)

		data = get_task_picker(project.name, "2026-01-01")
		self.assertEqual([b["label"] for b in data["bills"]], ["Bill 1", "Bill 2"])
		self.assertEqual([t["pay_item_no"] for t in data["tasks"]], ["101", "201"])
		first, second = data["tasks"]
		self.assertEqual((first["bill"], first["rate"], first["remaining"]), (bill_1.name, 5, 10))
		self.assertEqual(second["bill"], bill_2.name)
		self.assertEqual(get_task_picker(None), {"tasks": [], "bills": []})

	def _week_plan_with_task(self, holiday=None):
		project = frappe.get_doc({"doctype": "Project", "project_name": "_Test WP Days"}).insert(ignore_permissions=True)
		task = frappe.get_doc({
			"doctype": "Task", "subject": "Excavation", "project": project.name,
			"custom_contract_qty": 1000, "custom_unit_rate": 10,
		}).insert(ignore_permissions=True)
		# 2027-03-01 is a Monday: six working days, Sunday off.
		return frappe.get_doc({
			"doctype": "Weekly Plan", "project": project.name, "week": "Week 1",
			"start_date": "2027-03-01", "end_date": "2027-03-07", "working_hour_per_day": 10,
			"weekly_plan_detail": [{"activity": task.name, "activity_name": "Excavation", "rate": 10,
				"planned": 60, "planned_amount": 600}],
			# a typed table keeps the Holiday List out (2027-03-02 is Adwa Victory Day in ET)
			"holiday": holiday if holiday is not None else [
				{"day_type": "Sunday", "from_date": "2027-03-07", "to_date": "2027-03-07"}
			],
		}).insert(ignore_permissions=True)

	def test_new_plan_loads_holidays_and_rows_decide(self):
		from construction_management.construction_management.doctype.weekly_plan.weekly_plan import (
			get_holiday_rows,
		)
		from construction_management.construction_management.weekly_progress import week_days

		rows = get_holiday_rows("2027-03-01", "2027-03-07")
		self.assertIn(("Sunday", "2027-03-07"), [(r["day_type"], r["from_date"]) for r in rows])

		wp = self._week_plan_with_task(holiday=[])
		self.assertEqual(wp.holidays_from_table, 1)
		self.assertIn("2027-03-07", [str(r.from_date) for r in wp.holiday])
		self.assertNotIn(getdate("2027-03-07"), week_days(wp)[1])
		# removing the Sunday row makes Sunday a working day
		wp.set("holiday", [r for r in wp.holiday if str(r.from_date) != "2027-03-07"])
		wp.weekly_plan_detail[0].planned = 70  # a new total is spread again, now over Sunday too
		wp.weekly_plan_detail[0].planned_amount = 700
		wp.save()
		self.assertIn(getdate("2027-03-07"), week_days(wp)[1])
		self.assertTrue(wp.daily_task_workload[0].day_7)

	def test_typed_day_split_is_kept_until_planned_changes(self):
		wp = self._week_plan_with_task()
		self.assertEqual([wp.daily_task_workload[0].get(f"day_{i}") for i in range(1, 8)], [10, 10, 10, 10, 10, 10, 0])

		wl = wp.daily_task_workload[0]
		for i, v in enumerate([30, 30, 0, 0, 0, 0, 0], 1):
			wl.set(f"day_{i}", v)
		wp.save()
		self.assertEqual([wp.daily_task_workload[0].get(f"day_{i}") for i in range(1, 8)], [30, 30, 0, 0, 0, 0, 0])
		# the money follows the typed quantities
		self.assertEqual([wp.daily_task_cashflow[0].get(f"day_{i}") for i in range(1, 4)], [300, 300, 0])
		# Daily Monitoring "Load Planned Day" and the Progress tab use the typed split too
		from construction_management.construction_management.weekly_progress import weekly_targets

		line = weekly_targets(wp)["tasks"][wp.weekly_plan_detail[0].activity]
		self.assertEqual((line["planned"]["2027-03-01"], line["planned"]["2027-03-03"]), (30, 0))
		self.assertEqual(line["planned_cost"]["2027-03-02"], 300)

		wp.weekly_plan_detail[0].planned = 120
		wp.weekly_plan_detail[0].planned_amount = 1200
		wp.save()
		self.assertEqual(wp.daily_task_workload[0].day_1, 20)  # total changed: even split again

	def test_days_may_not_exceed_planned(self):
		wp = self._week_plan_with_task()
		wp.daily_task_workload[0].day_1 = 55  # 55 + 5 × 10 = 105 > 60
		with self.assertRaises(frappe.ValidationError):
			wp.save()

