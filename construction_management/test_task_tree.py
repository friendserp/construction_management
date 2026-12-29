# Copyright (c) 2026, Friends ERP and Contributors
# See license.txt

"""Task BOQ tree: amounts, group totals, and deleting tasks without going in circles."""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt

from construction_management import task_tree


class TestTaskTree(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.db.rollback)

	def task(self, subject, parent=None, group=False, **values):
		return frappe.get_doc(
			{"doctype": "Task", "subject": subject, "parent_task": parent, "is_group": int(group), **values}
		).insert()

	def line(self, subject, parent, qty, rate, **values):
		return self.task(subject, parent, custom_contract_qty=qty, custom_unit_rate=rate, **values)

	def depends_on(self, name):
		return [row.task for row in frappe.get_doc("Task", name).depends_on]

	def refused(self, text):
		return self.assertRaisesRegex(frappe.ValidationError, text)

	def test_amount_is_qty_times_rate_and_a_lump_sum_is_kept(self):
		task = self.line("Excavation", None, 120, 180)
		self.assertEqual(task.custom_contract_amount, 21600)

		task.custom_contract_qty = 100
		task.save()
		self.assertEqual(task.custom_contract_amount, 18000)

		lump = self.task("Mobilisation", custom_contract_qty=1, custom_contract_amount=50000)
		self.assertEqual(lump.custom_contract_amount, 50000)

	def test_each_group_shows_the_total_of_the_pay_items_under_it(self):
		bill = self.task("Bill 2", group=True)
		section = self.task("Section 2.1", bill.name, group=True)
		self.line("Common excavation", section.name, 100, 10)
		self.line("Rock excavation", section.name, 10, 50)
		self.line("Embankment", bill.name, 2, 25)

		nodes = {n["value"]: n for n in task_tree.get_boq_tree_nodes("Task", parent=bill.name)}
		self.assertEqual(nodes[section.name]["amount"], 1500)
		self.assertEqual(task_tree.get_group_totals([bill.name, section.name]), {bill.name: 1550, section.name: 1500})

	def test_deleting_a_child_leaves_the_parent_alone(self):
		parent = self.task("Bill 1", group=True)
		child = self.task("Clearing", parent.name)
		other = self.task("Topsoil", parent.name)
		self.assertEqual(self.depends_on(parent.name), [child.name, other.name])

		# A parent that fails its own checks used to block deleting its child.
		frappe.db.set_value("Task", parent.name, "progress", 150, update_modified=False)
		frappe.delete_doc("Task", child.name)

		self.assertFalse(frappe.db.exists("Task", child.name))
		self.assertEqual(self.depends_on(parent.name), [other.name])

	def test_a_task_and_its_cost_break_down_can_be_deleted_in_either_order(self):
		parent = self.task("Bill 2", group=True)
		first = self.task("Excavation", parent.name)
		second = self.task("Rock", parent.name)
		for task in (first, second):
			cbd = frappe.get_doc({"doctype": "Cost Break Down", "task": task.name}).insert(ignore_mandatory=True)
			frappe.db.set_value("Task", task.name, "cost_break_down", cbd.name)
			task.cbd = cbd.name

		# Task first: the CBD stays and no longer points at it.
		frappe.delete_doc("Task", first.name)
		self.assertFalse(frappe.db.exists("Task", first.name))
		self.assertIsNone(frappe.db.get_value("Cost Break Down", first.cbd, "task"))

		# CBD first: the task no longer points at it, and can then be deleted too.
		frappe.delete_doc("Cost Break Down", second.cbd)
		self.assertIsNone(frappe.db.get_value("Task", second.name, "cost_break_down"))
		frappe.delete_doc("Task", second.name)
		self.assertFalse(frappe.db.exists("Task", second.name))

	def test_a_parent_with_child_tasks_gets_a_clear_message(self):
		parent = self.task("Bill 1", group=True)
		self.task("Clearing", parent.name)
		with self.refused("has child tasks"):
			frappe.delete_doc("Task", parent.name)

	def test_a_task_other_tasks_depend_on_gets_a_clear_message(self):
		parent = self.task("Bill 1", group=True)
		first = self.task("Clearing", parent.name)
		self.task("Topsoil", parent.name, depends_on=[{"task": first.name}])
		with self.refused("depend on"):
			frappe.delete_doc("Task", first.name)

	def test_delete_task_tree_removes_a_group_and_everything_under_it(self):
		bill = self.task("Bill 2", group=True)
		section = self.task("Section 2.1", bill.name, group=True)
		rock = self.task("Rock", section.name)
		self.task("Common", section.name, depends_on=[{"task": rock.name}])
		keep = self.task("Embankment", bill.name)

		self.assertEqual(task_tree.delete_task_tree(section.name), 3)
		self.assertEqual(frappe.get_all("Task", filters={"parent_task": bill.name}, pluck="name"), [keep.name])
		self.assertEqual(self.depends_on(bill.name), [keep.name])

	def test_delete_task_tree_deletes_nothing_when_an_outside_task_depends_on_it(self):
		bill = self.task("Bill 2", group=True)
		section = self.task("Section 2.1", bill.name, group=True)
		rock = self.task("Rock", section.name)
		self.task("Embankment", bill.name, depends_on=[{"task": rock.name}])

		with self.refused("depend on tasks inside it"):
			task_tree.delete_task_tree(section.name)
		self.assertTrue(frappe.db.exists("Task", section.name))
		self.assertTrue(frappe.db.exists("Task", rock.name))

	def test_get_subtree_finishes_on_a_parent_cycle(self):
		first = self.task("First", group=True)
		second = self.task("Second", first.name, group=True)
		frappe.db.set_value("Task", first.name, "parent_task", second.name, update_modified=False)
		self.assertEqual(sorted(task_tree.get_subtree(first.name)), sorted([first.name, second.name]))

	def test_add_boq_lines_and_set_boq_line(self):
		bill = self.task("Bill 3", group=True)
		created = task_tree.add_boq_lines(
			[
				{"subject": "Culvert", "pay_item_no": "3.01", "uom": "Nos", "qty": 4, "rate": 2500},
				{"subject": ""},
			],
			bill.name,
		)
		self.assertEqual(len(created), 1)
		task = frappe.get_doc("Task", created[0])
		self.assertEqual(
			(task.parent_task, task.custom_pay_item_no, task.custom_unit, task.custom_contract_amount),
			(bill.name, "3.01", "Nos", 10000),
		)

		result = task_tree.set_boq_line(task.name, pay_item_no="3.02", uom="Nos", qty=5, rate=2500)
		self.assertEqual(result["amount"], 12500)
		self.assertEqual(frappe.db.get_value("Task", task.name, "custom_pay_item_no"), "3.02")

	def test_qty_rate_and_amount_keep_seven_decimals(self):
		bill = self.task("Bill 5", group=True)
		line = self.line("Fine grading", bill.name, 0.1234566, 2.5)
		line.reload()
		self.assertEqual(flt(line.custom_contract_qty, 7), 0.1234566)
		self.assertEqual(flt(line.custom_contract_amount, 7), 0.3086415)
		total = task_tree.get_group_totals([bill.name])[bill.name]
		self.assertEqual(flt(total, 7), 0.3086415)

		result = task_tree.set_boq_line(line.name, qty=1, rate=0.1234566)
		self.assertEqual(flt(result["amount"], 7), 0.1234566)

	def test_operations_show_under_their_pay_item_and_stay_out_of_the_totals(self):
		bill = self.task("Bill 4", group=True)
		line = self.line("Backfill", bill.name, 10, 100)
		plain = self.line("Topsoil", bill.name, 5, 20)
		frappe.get_doc(
			{
				"doctype": "Work Operation",
				"task": line.name,
				"operations": [
					{"operation_name": "Loading", "price_share": 60, "standard_output": 50},
					{"operation_name": "Rolling", "price_share": 0, "is_support": 1},
					{"operation_name": "Placing", "price_share": 40},
				],
			}
		).insert()

		nodes = {n["value"]: n for n in task_tree.get_boq_tree_nodes("Task", parent=bill.name)}
		self.assertEqual((nodes[line.name]["expandable"], nodes[line.name].get("has_operations")), (1, 1))
		self.assertFalse(nodes[plain.name]["expandable"])
		self.assertEqual(nodes[line.name]["amount"], 1000)

		ops = task_tree.get_boq_tree_nodes("Task", parent=line.name)
		self.assertEqual([op["title"] for op in ops], ["Loading", "Rolling", "Placing"])
		self.assertTrue(all(op["is_operation"] and op["value"].startswith(task_tree.OPERATION_PREFIX) for op in ops))
		self.assertEqual([op["amount"] for op in ops], [600, 0, 400])
		self.assertEqual(ops[0]["share_pct"], 60)

		# operations never add to a total: the bill and the root still count the tasks only
		self.assertEqual(task_tree.get_group_totals([bill.name]), {bill.name: 1100})
		self.assertEqual(task_tree.get_root_total(task=bill.name), 1100)
		project = frappe.get_doc({"doctype": "Project", "project_name": "_Test BOQ Root Total"}).insert()
		self.line("Gabion", None, 3, 100, project=project.name)
		self.assertEqual(task_tree.get_root_total(project=project.name), 300)
		self.assertGreaterEqual(task_tree.get_root_total(), 1400)

	def test_a_subject_longer_than_140_characters_is_kept(self):
		subject = "Excavation in unsuitable material " * 8
		task = self.task(subject.strip())
		self.assertEqual(frappe.db.get_value("Task", task.name, "subject"), subject.strip())
		self.assertEqual(frappe.get_meta("Task").get_field("subject").fieldtype, "Small Text")

	def test_move_task_reorders_and_moves_between_groups(self):
		project = frappe.get_doc({"doctype": "Project", "project_name": "_Test BOQ Move"}).insert()
		bill_1 = self.task("Bill 1", group=True, project=project.name).name
		bill_2 = self.task("Bill 2", group=True, project=project.name).name
		a, b, c = (self.task(s, bill_1, project=project.name).name for s in ("A", "B", "C"))
		d = self.task("D", bill_2, project=project.name).name

		def order(parent):
			return frappe.get_all("Task", filters={"parent_task": parent}, order_by="lft asc", pluck="name")

		task_tree.move_task(c, a, "before")
		self.assertEqual(order(bill_1), [c, a, b])
		task_tree.move_task(c, b, "after")
		self.assertEqual(order(bill_1), [a, b, c])
		task_tree.move_task(a, d, "before")  # into another bill
		self.assertEqual((order(bill_1), order(bill_2)), ([b, c], [a, d]))
		task_tree.move_task(b, bill_2, "inside")
		self.assertEqual(order(bill_2), [a, d, b])
		# the nested set is still consistent: each bill's range holds exactly its tasks
		for bill in (bill_1, bill_2):
			lft, rgt = frappe.db.get_value("Task", bill, ["lft", "rgt"])
			inside = frappe.get_all("Task", filters={"lft": [">", lft], "rgt": ["<", rgt]}, pluck="name")
			self.assertEqual(sorted(inside), sorted(order(bill)))
		# the tree lists the children in that order
		nodes = task_tree.get_boq_tree_nodes(parent=bill_2, project=project.name)
		self.assertEqual([n["value"] for n in nodes], [a, d, b])
		self.assertRaises(frappe.ValidationError, task_tree.move_task, bill_2, a, "inside")

	def test_work_type_defaults_to_normal_and_cascades(self):
		from construction_management import report_type

		project = frappe.get_doc({"doctype": "Project", "project_name": "_Test BOQ Work Type"}).insert()
		road = self.task("Road Works", group=True, project=project.name).name
		culverts = self.task("Culverts", road, group=True, project=project.name).name
		pipe = self.task("Pipe culvert", culverts, project=project.name).name
		cut = self.task("Cut to spoil", road, project=project.name).name
		bridges = self.task("Structures", group=True, project=project.name)
		deck = self.task("Deck slab", bridges.name, project=project.name).name

		def work_type(*names):
			return [frappe.db.get_value("Task", name, report_type.FIELD) for name in names]

		# Every task is Normal by default, whatever its name.
		self.assertEqual(work_type(road, culverts, pipe, cut, bridges.name, deck), ["Normal"] * 6)
		# Set on a section from the tree: the section and everything under it.
		result = report_type.set_report_type(culverts, "Structure")
		self.assertEqual(result["updated"], 2)
		self.assertEqual(work_type(culverts, pipe, cut), ["Structure", "Structure", "Normal"])
		# A new task under a Structure group is Structure.
		box = self.task("Box culvert", culverts, project=project.name).name
		self.assertEqual(work_type(box), ["Structure"])
		# Saving a group with a new Work Type on its form passes it down too.
		bridges.reload()
		bridges.set(report_type.FIELD, "Structure")
		bridges.save()
		self.assertEqual(work_type(deck), ["Structure"])
		# The tree gets each row's Work Type for its colour.
		nodes = {n["value"]: n for n in task_tree.get_boq_tree_nodes(parent=road, project=project.name)}
		self.assertEqual((nodes[culverts]["report_type"], nodes[cut]["report_type"]), ("Structure", "Normal"))
		with self.refused("Work Type must be"):
			report_type.set_report_type(cut, "Somewhere")
