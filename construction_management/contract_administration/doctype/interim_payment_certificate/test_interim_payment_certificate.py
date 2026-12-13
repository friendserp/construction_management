# Copyright (c) 2026, Friends ERP and contributors
# For license information, please see license.txt

from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from construction_management.contract_administration.doctype.interim_payment_certificate.interim_payment_certificate import (
	InterimPaymentCertificate,
	daily_monitoring_qty,
)


def _ipc(**values):
	doc = frappe.new_doc("Interim Payment Certificate")
	doc.update({"currency": "ETB", "vat_pct": 15, "retention_pct": 7, "advance_repayment_pct": 20})
	doc.update(values)
	return doc


def _calculate(doc, previous=None):
	with patch.object(InterimPaymentCertificate, "_previous", return_value=previous):
		doc._calculate_measurements()
		doc._calculate_items()
		doc._build_bill_summary()
		doc._build_summary_lines()
	return {row.code: row for row in doc.summary_lines}


class TestInterimPaymentCertificate(IntegrationTestCase):
	def test_items_measurement_and_chain(self):
		doc = _ipc(advance_payment=1000)
		doc.append("items", {"task": "T1", "bill": "B2", "bill_description": "Bill 2", "contract_qty": 30,
			"rate": 100, "this_qty": 12})  # edited qty
		doc.append("items", {"task": "T2", "bill": "B2", "bill_description": "Bill 2", "contract_qty": 200,
			"rate": 10, "this_qty": 999})  # replaced by measurement
		doc.append("measurements", {"task": "T2", "number": 2, "length": 10, "width": 2, "factor": 0.25})
		doc.append("measurements", {"task": "T2", "quantity": 5})  # typed, no dimensions
		lines = _calculate(doc)
		t2 = doc.items[1]
		self.assertEqual((t2.this_qty, t2.measured), (15.0, 1))  # 2 × 10 × 2 × 0.25 + 5
		self.assertEqual(doc.items[0].this_amount, 1200.0)
		self.assertEqual(lines["A"].this_amount, 1350.0)
		self.assertEqual(lines["J"].this_amount, 202.5)
		self.assertEqual(lines["M"].this_amount, 270.0)  # 20 % of A, advance 1000 open
		self.assertEqual(lines["O"].this_amount, 94.5)
		self.assertEqual(lines["T"].this_amount, 1350 + 202.5 + 1000 - 270 - 94.5)
		self.assertEqual(lines["N"].this_amount, lines["T"].this_amount - 202.5)
		self.assertEqual(len(doc.bill_summary), 1)
		self.assertEqual(doc.bill_summary[0].this_amount, 1350.0)

	def test_previous_ipc_and_advance_cap(self):
		previous = SimpleNamespace(
			items=[frappe._dict(task="T1", to_date_qty=10)],
			summary_lines=[frappe._dict(code="A", to_date_amount=1000), frappe._dict(code="L", to_date_amount=500),
				frappe._dict(code="M", to_date_amount=450)],
		)
		doc = _ipc()
		doc.append("items", {"task": "T1", "contract_qty": 30, "rate": 100, "this_qty": 5})
		lines = _calculate(doc, previous)
		item = doc.items[0]
		self.assertEqual((item.previous_qty, item.to_date_qty, item.previous_amount), (10.0, 15.0, 1000.0))
		self.assertEqual(lines["A"].previous_amount, 1000.0)
		self.assertEqual(lines["A"].to_date_amount, 1500.0)
		self.assertEqual(lines["M"].this_amount, 50.0)  # 20 % of 500 = 100, only 50 still open
		self.assertEqual(lines["M"].to_date_amount, 500.0)

	def test_duplicate_pay_item_rejected(self):
		doc = _ipc()
		doc.append("items", {"task": "T1", "rate": 1, "this_qty": 1})
		doc.append("items", {"task": "T1", "rate": 1, "this_qty": 1})
		with self.assertRaises(frappe.ValidationError):
			_calculate(doc)

	def test_draft_reports_only_when_asked(self):
		"""Daily Monitoring qty reads submitted reports, and drafts too when asked."""
		calls = []

		def fake_sql(query, values):
			calls.append(values[1])
			return [("T1", 5)]

		with patch("frappe.db.sql", side_effect=fake_sql):
			self.assertEqual(daily_monitoring_qty("P", "2027-01-01", "2027-01-31"), {"T1": 5.0})
			daily_monitoring_qty("P", "2027-01-01", "2027-01-31", include_drafts=True)
		self.assertEqual(calls, [(1,), (0, 1)])
