# Copyright (c) 2026, Friends ERP and contributors
# For license information, please see license.txt

"""Interim Payment Certificate (IPC): the monthly certificate of work done for the client.

Modelled on the Engineer's IPC workbook (Bill sheets → BOQ Summary → Summary of Bills →
Certificate):

* **Pay items** (``items``): the BOQ leaf tasks with contract qty and rate. ``previous_qty``
  is the to-date qty of the previous submitted IPC; ``dm_qty`` is the executed qty of the
  submitted Daily Monitoring reports in the period and seeds ``this_qty``, which stays
  editable (the Engineer certifies the measured qty). Measurement rows of a pay item
  (``measurements``: stations, side, No. × L × W × D × factor) replace its ``this_qty``.
* **Summary of Bills** (``bill_summary``): per bill (top-level group of the Task tree).
* **Payment summary** (``summary_lines``): previous / this period / to date for each line of
  the certificate chain. Previous comes from the previous IPC's to-date column.

	A  Work done                       Σ pay item amounts
	F  Variation orders                typed
	H  Price adjustment                typed
	G  Subtotal                        A + F + H
	J  VAT                             VAT % × G
	K  Subtotal incl. VAT              G + J
	L  Advance payment                 typed (+)
	M  Advance repayment               repayment % × A, capped at the advance not yet repaid (−)
	O  Retention                       retention % × G (−)
	P  Release of retention            typed (+)
	U  Engineer staff overtime         typed (−)
	W  Amount withheld (Cl. 41.4)      typed (−)
	X  Amount released (Cl. 41.4)      typed (+)
	Y  Material on site (Cl. 60.3)     typed (+)
	Z  Recovery of material on site    typed (−)
	Q  Other addition / deduction      typed (±)
	T  Total payment due incl. VAT     K + L − M − O + P − U − W + X + Y − Z + Q
	N  Net payment due excl. VAT       T − J
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, date_diff, flt, getdate, money_in_words

DOCTYPE = "Interim Payment Certificate"
QTY_PRECISION = 4

# code, description, line type
SUMMARY_LINES = (
	("A", "Work done", "Subtotal"),
	("F", "Variation orders", "Addition"),
	("H", "Price adjustment (Pn)", "Addition"),
	("G", "Subtotal (A + F + H)", "Subtotal"),
	("J", "VAT", "Addition"),
	("K", "Subtotal including VAT (G + J)", "Subtotal"),
	("L", "Plus advance payment", "Addition"),
	("M", "Less repayment of advance", "Deduction"),
	("O", "Less retention", "Deduction"),
	("P", "Plus release of retention", "Addition"),
	("U", "Less engineer staff overtime (incl. VAT)", "Deduction"),
	("W", "Less amount withheld (Clause 41.4)", "Deduction"),
	("X", "Plus amount released (Clause 41.4)", "Addition"),
	("Y", "Plus material on site (Clause 60.3)", "Addition"),
	("Z", "Less recovery of material on site", "Deduction"),
	("Q", "Other addition / deduction", "Addition"),
	("T", "Total payment due including VAT", "Net"),
	("N", "Net payment due excluding VAT", "Net"),
)


class InterimPaymentCertificate(Document):
	def validate(self):
		if getdate(self.from_date) > getdate(self.to_date):
			frappe.throw(_("Period From must be on or before Period To."))
		self._set_contract_details()
		self._set_previous_ipc()
		self._validate_no_overlap()
		self._calculate_measurements()
		self._calculate_items()
		self._build_bill_summary()
		self._build_summary_lines()

	def before_submit(self):
		if not self.items:
			frappe.throw(_("Add the pay items before submitting."))
		draft = frappe.db.get_value(
			DOCTYPE,
			{
				"project": self.project,
				"docstatus": 0,
				"to_date": ("<", self.from_date),
				"name": ("!=", self.name),
			},
			"name",
		)
		if draft:
			frappe.throw(_("Submit the earlier IPC {0} first.").format(draft))
		if cint(self.include_draft_reports):
			drafts = draft_reports(self.project, self.from_date, self.to_date)
			if drafts:
				frappe.msgprint(
					_(
						"This certificate counts {0} Daily Monitoring report(s) that are still drafts: {1}. Their quantities may change after certification."
					).format(len(drafts), ", ".join(drafts)),
					indicator="orange",
					title=_("Certified from draft reports"),
				)
		# Previous values may have changed since the draft was saved.
		self._set_previous_ipc()
		self._calculate_items()
		self._build_bill_summary()
		self._build_summary_lines()

	def before_cancel(self):
		later = frappe.db.get_value(
			DOCTYPE,
			{"project": self.project, "docstatus": 1, "from_date": (">", self.to_date)},
			"name",
		)
		if later:
			frappe.throw(_("Cancel the later IPC {0} first: its previous values come from this one.").format(later))

	# ------------------------------------------------------------------ header

	def _set_contract_details(self):
		project = frappe.db.get_value(
			"Project",
			self.project,
			[
				"project_commencement_date",
				"revised_completion_date",
				"expected_end_date",
				"contract_period_in_days",
				"custom_consultant",
				"customer",
				"company",
			],
			as_dict=True,
		)
		if not project:
			frappe.throw(_("Project {0} does not exist.").format(self.project))
		self.commencement_date = project.project_commencement_date
		self.completion_date = project.revised_completion_date or project.expected_end_date
		self.contract_period_days = cint(project.contract_period_in_days) or (
			date_diff(self.completion_date, self.commencement_date)
			if self.completion_date and self.commencement_date
			else 0
		)
		if self.commencement_date and self.contract_period_days:
			elapsed = date_diff(self.to_date, self.commencement_date)
			self.time_elapsed_pct = flt(max(0, elapsed) / self.contract_period_days * 100, 2)
		self.consultant = self.consultant or project.custom_consultant
		self.employer = self.employer or project.customer
		self.company = self.company or project.company
		if not self.letter_head and self.company:
			self.letter_head = frappe.db.get_value("Company", self.company, "default_letter_head")
		self.contractor = self.contractor or self.company
		self.currency = self.currency or frappe.db.get_default("currency") or "ETB"
		if not cint(self.ipc_no):
			numbers = frappe.get_all(
				DOCTYPE,
				filters={"project": self.project, "docstatus": ("<", 2), "name": ("!=", self.name)},
				pluck="ipc_no",
			)
			self.ipc_no = max([cint(number) for number in numbers] or [0]) + 1
		duplicate = frappe.db.get_value(
			DOCTYPE,
			{"project": self.project, "ipc_no": self.ipc_no, "docstatus": ("<", 2), "name": ("!=", self.name)},
			"name",
		)
		if duplicate:
			frappe.throw(_("IPC No. {0} of this project already exists ({1}).").format(self.ipc_no, duplicate))

	def _set_previous_ipc(self):
		self.previous_ipc = frappe.db.get_value(
			DOCTYPE,
			{
				"project": self.project,
				"docstatus": 1,
				"to_date": ("<", self.from_date),
				"name": ("!=", self.name),
			},
			"name",
			order_by="to_date desc",
		)

	def _validate_no_overlap(self):
		overlap = frappe.db.get_value(
			DOCTYPE,
			{
				"project": self.project,
				"docstatus": 1,
				"name": ("!=", self.name),
				"from_date": ("<=", self.to_date),
				"to_date": (">=", self.from_date),
			},
			"name",
		)
		if overlap:
			frappe.throw(_("The period overlaps the submitted IPC {0}.").format(overlap))

	def _previous(self):
		"""Previous IPC document (cached), or None."""
		if not hasattr(self, "_previous_doc") or getattr(self, "_previous_name", None) != self.previous_ipc:
			self._previous_name = self.previous_ipc
			self._previous_doc = frappe.get_doc(DOCTYPE, self.previous_ipc) if self.previous_ipc else None
		return self._previous_doc

	# ------------------------------------------------------------------ pay items

	@frappe.whitelist()
	def get_items(self):
		"""Fill the pay items from the BOQ and this period's Daily Monitoring qty.

		Every BOQ pay item with a contract qty, rate or progress is listed (tree order).
		``this_qty`` is reset to the Daily Monitoring qty; remarks of existing rows are kept.
		"""
		if not (self.project and self.from_date and self.to_date):
			frappe.throw(_("Select the project and the period first."))
		self._set_previous_ipc()
		previous = {row.task: row for row in (self._previous().items if self._previous() else [])}
		dm_qty = daily_monitoring_qty(
			self.project, self.from_date, self.to_date, include_drafts=cint(self.include_draft_reports)
		)
		remarks = {row.task: row.remarks for row in self.items or [] if row.remarks}
		self.set("items", [])
		for task in boq_pay_items(self.project):
			prev = previous.get(task.name)
			qty = flt(dm_qty.get(task.name), QTY_PRECISION)
			if not (flt(task.custom_contract_qty) or flt(task.custom_unit_rate) or qty or prev):
				continue
			self.append(
				"items",
				{
					"task": task.name,
					"pay_item_no": task.custom_pay_item_no,
					"description": task.subject,
					"unit": task.custom_unit,
					"bill": task.bill,
					"bill_description": task.bill_description,
					"contract_qty": flt(task.custom_contract_qty),
					"rate": flt(task.custom_unit_rate),
					"previous_qty": flt(prev.to_date_qty) if prev else 0,
					"dm_qty": qty,
					"this_qty": qty,
					"remarks": remarks.get(task.name),
				},
			)
		self._calculate_measurements()
		self._calculate_items()
		self._build_bill_summary()
		self._build_summary_lines()
		drafts = draft_reports(self.project, self.from_date, self.to_date)
		if drafts and cint(self.include_draft_reports):
			frappe.msgprint(
				_("Quantities include {0} draft Daily Monitoring report(s): {1}. They may still change.").format(
					len(drafts), ", ".join(drafts)
				),
				indicator="orange",
				title=_("Draft reports counted"),
			)
		elif drafts:
			frappe.msgprint(
				_(
					"{0} draft Daily Monitoring report(s) in the period are not counted: {1}. Submit them, or tick Include Draft Reports."
				).format(len(drafts), ", ".join(drafts)),
				indicator="blue",
				title=_("Draft reports not counted"),
			)
		return len(self.items)

	def _calculate_measurements(self):
		for row in self.measurements or []:
			dims = [flt(value) for value in (row.length, row.width, row.depth) if flt(value)]
			if dims:
				quantity = (flt(row.number) or 1) * (flt(row.factor) or 1)
				for value in dims:
					quantity *= value
				row.quantity = flt(quantity, QTY_PRECISION)

	def _calculate_items(self):
		measured = {}
		for row in self.measurements or []:
			measured[row.task] = flt(measured.get(row.task)) + flt(row.quantity)
		previous = {row.task: row for row in (self._previous().items if self._previous() else [])}
		items = {row.task for row in self.items or []}
		for task in measured:
			if task not in items:
				frappe.throw(_("Measurement rows for {0}: add the pay item to the Pay Items table first.").format(task))
		seen = set()
		for row in self.items or []:
			if row.task in seen:
				frappe.throw(_("Pay item {0} appears twice (row {1}).").format(row.task, row.idx))
			seen.add(row.task)
			prev = previous.get(row.task)
			row.previous_qty = flt(prev.to_date_qty) if prev else 0
			if row.task in measured:
				row.this_qty = flt(measured[row.task], QTY_PRECISION)
				row.measured = 1
			else:
				row.measured = 0
			row.this_qty = flt(row.this_qty, QTY_PRECISION)
			row.to_date_qty = flt(row.previous_qty + row.this_qty, QTY_PRECISION)
			rate = flt(row.rate)
			row.contract_amount = flt(flt(row.contract_qty) * rate, 2)
			row.previous_amount = flt(row.previous_qty * rate, 2)
			row.this_amount = flt(row.this_qty * rate, 2)
			row.to_date_amount = flt(row.previous_amount + row.this_amount, 2)
			row.remaining_amount = flt(row.contract_amount - row.to_date_amount, 2)
			row.progress_pct = _pct(row.to_date_qty, row.contract_qty)
			row.currency = self.currency
			if flt(row.contract_qty) and row.to_date_qty > flt(row.contract_qty) + 1e-6:
				frappe.msgprint(
					_("{0}: to-date qty {1} is above the contract qty {2}.").format(
						row.pay_item_no or row.task, row.to_date_qty, row.contract_qty
					),
					indicator="orange",
					alert=True,
				)
		self.contract_amount = flt(sum(flt(row.contract_amount) for row in self.items or []), 2)

	def _build_bill_summary(self):
		bills = {}
		for row in self.items or []:
			key = row.bill or ""
			bill = bills.setdefault(
				key,
				frappe._dict(
					bill=row.bill,
					bill_description=row.bill_description or _("Other"),
					contract_amount=0.0,
					previous_amount=0.0,
					this_amount=0.0,
					to_date_amount=0.0,
				),
			)
			for fieldname in ("contract_amount", "previous_amount", "this_amount", "to_date_amount"):
				bill[fieldname] = flt(bill[fieldname] + flt(row.get(fieldname)), 2)
		self.set("bill_summary", [])
		for bill in bills.values():
			bill.previous_pct = _pct(bill.previous_amount, bill.contract_amount)
			bill.this_pct = _pct(bill.this_amount, bill.contract_amount)
			bill.to_date_pct = _pct(bill.to_date_amount, bill.contract_amount)
			bill.remaining_amount = flt(bill.contract_amount - bill.to_date_amount, 2)
			bill.currency = self.currency
			self.append("bill_summary", bill)

	# ------------------------------------------------------------------ payment summary

	def _build_summary_lines(self):
		previous_doc = self._previous()
		prev = {row.code: flt(row.to_date_amount) for row in (previous_doc.summary_lines if previous_doc else [])}
		this = {}
		this["A"] = flt(sum(flt(row.this_amount) for row in self.items or []), 2)
		this["F"] = flt(self.variation_amount)
		this["H"] = flt(self.price_adjustment)
		this["G"] = flt(this["A"] + this["F"] + this["H"], 2)
		this["J"] = flt(this["G"] * flt(self.vat_pct) / 100, 2)
		this["K"] = flt(this["G"] + this["J"], 2)
		this["L"] = flt(self.advance_payment)
		advance_open = flt(prev.get("L")) + this["L"] - flt(prev.get("M"))
		repayment = flt(this["A"] * flt(self.advance_repayment_pct) / 100, 2)
		this["M"] = flt(max(0.0, min(repayment, advance_open)), 2)
		this["O"] = flt(this["G"] * flt(self.retention_pct) / 100, 2)
		this["P"] = flt(self.retention_release)
		this["U"] = flt(self.overtime_deduction)
		this["W"] = flt(self.amount_withheld)
		this["X"] = flt(self.amount_released)
		this["Y"] = flt(self.material_on_site)
		this["Z"] = flt(self.material_recovery)
		this["Q"] = flt(self.other_adjustment)
		this["T"] = flt(
			this["K"]
			+ this["L"]
			- this["M"]
			- this["O"]
			+ this["P"]
			- this["U"]
			- this["W"]
			+ this["X"]
			+ this["Y"]
			- this["Z"]
			+ this["Q"],
			2,
		)
		this["N"] = flt(this["T"] - this["J"], 2)

		self.set("summary_lines", [])
		for code, description, line_type in SUMMARY_LINES:
			label = description
			if code == "J":
				label = f"{description} ({flt(self.vat_pct):g}% of G)"
			elif code == "O":
				label = f"{description} ({flt(self.retention_pct):g}% of G)"
			elif code == "M" and flt(self.advance_repayment_pct):
				label = f"{description} ({flt(self.advance_repayment_pct):g}% of A)"
			elif code == "Q" and self.other_adjustment_description:
				label = self.other_adjustment_description
			self.append(
				"summary_lines",
				{
					"code": code,
					"description": label,
					"line_type": line_type,
					"previous_amount": flt(prev.get(code), 2),
					"this_amount": this[code],
					"to_date_amount": flt(flt(prev.get(code)) + this[code], 2),
					"currency": self.currency,
				},
			)
		self.work_done_this = this["A"]
		self.vat_amount = this["J"]
		self.net_due_incl_vat = this["T"]
		self.net_due_excl_vat = this["N"]
		to_date_work = flt(prev.get("A")) + this["A"]
		self.work_certified_pct = _pct(to_date_work, self.contract_amount)
		self.amount_in_words = money_in_words(this["T"], self.currency)


def _pct(value, total):
	return flt(flt(value) / flt(total) * 100, 2) if flt(total) else 0.0


def boq_pay_items(project):
	"""Leaf tasks of the project in BOQ (tree) order, with their bill (top-level group)."""
	tasks = frappe.get_all(
		"Task",
		filters={"project": project, "status": ("!=", "Cancelled")},
		fields=[
			"name",
			"subject",
			"parent_task",
			"is_group",
			"custom_pay_item_no",
			"custom_unit",
			"custom_contract_qty",
			"custom_unit_rate",
		],
		order_by="lft asc",
	)
	by_name = {task.name: task for task in tasks}
	out = []
	for task in tasks:
		if cint(task.is_group):
			continue
		top, seen = task, set()
		while top.parent_task and top.parent_task in by_name and top.name not in seen:
			seen.add(top.name)
			top = by_name[top.parent_task]
		task.bill = top.name if top.name != task.name else None
		task.bill_description = top.subject if task.bill else None
		out.append(task)
	return out


def daily_monitoring_qty(project, from_date, to_date, include_drafts=False):
	"""{task: executed qty} of the Daily Monitoring reports dated in the period: submitted
	ones, plus drafts when ``include_drafts``. Cancelled reports never count."""
	statuses = (0, 1) if include_drafts else (1,)
	rows = frappe.db.sql(
		"""
		select progress.task, sum(progress.executed_qty)
		from `tabDaily Monitoring Progress` progress
		inner join `tabDaily Monitoring` dm on dm.name = progress.parent
		where dm.project = %s and dm.docstatus in %s
			and dm.report_date between %s and %s
			and progress.parenttype = 'Daily Monitoring' and progress.parentfield = 'daily_progress'
			and ifnull(progress.task, '') != ''
		group by progress.task
		""",
		(project, statuses, from_date, to_date),
	)
	return {task: flt(qty) for task, qty in rows}


def draft_reports(project, from_date, to_date):
	"""Names of the draft Daily Monitoring reports of the project dated in the period."""
	return frappe.get_all(
		"Daily Monitoring",
		filters={"project": project, "docstatus": 0, "report_date": ("between", [from_date, to_date])},
		order_by="report_date asc",
		pluck="name",
	)


def certified_by_pay_item(project, report_date):
	"""Certified amounts of the latest submitted IPC ending on or before ``report_date``:
	(ipc name, {task: {previous, this, to_date}}). Used by Daily Monitoring's Payment vs
	Accomplishment."""
	if not frappe.db.exists("DocType", DOCTYPE):
		return None, {}
	name = frappe.db.get_value(
		DOCTYPE,
		{"project": project, "docstatus": 1, "to_date": ("<=", report_date)},
		"name",
		order_by="to_date desc",
	)
	if not name:
		return None, {}
	rows = frappe.get_all(
		"IPC Item",
		filters={"parent": name, "parenttype": DOCTYPE},
		fields=["task", "pay_item_no", "previous_amount", "this_amount", "to_date_amount"],
	)
	return name, {row.task: row for row in rows}
