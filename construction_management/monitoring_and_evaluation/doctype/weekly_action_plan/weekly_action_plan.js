// Copyright (c) 2026, Antigravity and contributors
// For license information, please see license.txt

frappe.ui.form.on('Weekly Action Plan', {
	setup: function (frm) {
		const resource_tables = ['manpower_items', 'material_items', 'equipment_items', 'subcontractor_items'];
		resource_tables.forEach(table => {
			frm.set_query('activity', table, function() {
				let activities = (frm.doc.action_plan_items || []).map(row => row.activity).filter(a => !!a);
				return {
					filters: {
						name: ['in', activities]
					}
				};
			});
		});

		frm.set_query('activity', 'action_plan_items', function() {
			return { filters: { project: frm.doc.project } };
		});
		frm.set_query('plate_no', 'action_plan_items', function() {
			return {};
		});
	},
	refresh: function(frm) {
		calculate_total_fields(frm);
		if (!frm.is_new()) {
			frm.add_custom_button(__('Create Daily Report'), function() {
				let drr_doc = frappe.model.get_new_doc("Daily Resource Report");
				drr_doc.project = frm.doc.project;
				drr_doc.weekly_action_plan = frm.doc.name;
				drr_doc.date = frappe.datetime.get_today();
				frappe.set_route("Form", "Daily Resource Report", drr_doc.name);
			}, __("Actions"));

			frm.add_custom_button(__('Create Timesheets (Revenue)'), function() {
				frappe.call({
					method: 'construction_management.monitoring_and_evaluation.doctype.weekly_action_plan.weekly_action_plan.create_timesheets_from_wap',
					args: { wap_name: frm.doc.name },
					freeze: true,
					freeze_message: __('Creating timesheets from weekly plan...'),
					callback(r) {
						const count = (r.message || []).length;
						frappe.show_alert({
							message: __('Created or updated {0} timesheet(s)', [count]),
							indicator: 'green'
						});
						frm.reload_doc();
					}
				});
			}, __("Actions"));

			setup_wap_source_link_buttons(frm);

			frm.add_custom_button(__('Refresh Daily Reports'), function() {
				frappe.call({
					method: 'construction_management.monitoring_and_evaluation.doctype.weekly_action_plan.weekly_action_plan.refresh_daily_summaries',
					args: { wap_name: frm.doc.name },
					callback() {
						frm.reload_doc();
					}
				});
			}, __("Actions"));
		}
	},
	overhead_percentage: function(frm) {
		calculate_summary(frm);
	},
	fuel_price: function(frm) {
		(frm.doc.equipment_items || []).forEach(row => {
			calculate_equipment_cost(frm, row.doctype, row.name);
		});
		calculate_summary(frm);
	},
	action_plan_items_remove: function(frm, cdt, cdn) {
		let row = locals[cdt][cdn];
		const resource_tables = ['manpower_items', 'material_items', 'equipment_items'];
		resource_tables.forEach(table_fieldname => {
			let items = frm.doc[table_fieldname] || [];
			for (let i = items.length - 1; i >= 0; i--) {
				if (items[i].action_plan_item_name === row.name) {
					frm.doc[table_fieldname].splice(i, 1);
				}
			}
			frm.refresh_field(table_fieldname);
		});
		calculate_summary(frm);
		calculate_total_fields(frm);
	}
});

frappe.ui.form.on('Weekly Action Plan Item', {
	machinery: function(frm, cdt, cdn) {
		let row = locals[cdt][cdn];
		frappe.model.set_value(cdt, cdn, 'plate_no', '');
	},
	activity: function(frm, cdt, cdn) {
		let row = locals[cdt][cdn];
		if (row.activity) {
			frappe.call({
				method: 'construction_management.monitoring_and_evaluation.doctype.weekly_action_plan.weekly_action_plan.get_cbd_details',
				args: { task: row.activity },
				callback: function(r) {
					if (r.message) {
						frappe.model.set_value(cdt, cdn, 'unit_price_share', r.message.total_unit_cost);

						(r.message.materials || []).forEach(m => {
							let child = frm.add_child('material_items');
							frappe.model.set_value(child.doctype, child.name, 'activity', row.activity);
							frappe.model.set_value(child.doctype, child.name, 'item', m.item);
							frappe.model.set_value(child.doctype, child.name, 'unit', m.unit);
							frappe.model.set_value(child.doctype, child.name, 'consumption_rate', m.consumption_rate);
							frappe.model.set_value(child.doctype, child.name, 'unit_price', m.unit_price);
							frappe.model.set_value(child.doctype, child.name, 'action_plan_item_name', row.name);
							calculate_material_amount(frm, child.doctype, child.name);
						});
						frm.refresh_field('material_items');

						(r.message.manpower || []).forEach(m => {
							let child = frm.add_child('manpower_items');
							frappe.model.set_value(child.doctype, child.name, 'activity', row.activity);
							frappe.model.set_value(child.doctype, child.name, 'title', m.designation);
							frappe.model.set_value(child.doctype, child.name, 'no_of_workers', m.no);
							frappe.model.set_value(child.doctype, child.name, 'hours', m.uf);
							frappe.model.set_value(child.doctype, child.name, 'cost_rate', m.cost_rate);
							frappe.model.set_value(child.doctype, child.name, 'action_plan_item_name', row.name);
							calculate_manpower_total(frm, child.doctype, child.name);
						});
						frm.refresh_field('manpower_items');

						(r.message.machinery || []).forEach(m => {
							let child = frm.add_child('equipment_items');
							frappe.model.set_value(child.doctype, child.name, 'activity', row.activity);
							frappe.model.set_value(child.doctype, child.name, 'fuel_rate', m.fuel_rate);
							frappe.model.set_value(child.doctype, child.name, 'rental_rate', m.rental_rate);
							frappe.model.set_value(child.doctype, child.name, 'action_plan_item_name', row.name);
							calculate_equipment_cost(frm, child.doctype, child.name);
						});
						frm.refresh_field('equipment_items');

						calculate_summary(frm);
						calculate_total_fields(frm);
					}
				}
			});
		}
	},
	qty: function (frm, cdt, cdn) {
		calculate_expected_amount(frm, cdt, cdn);
		let row = locals[cdt][cdn];
		(frm.doc.material_items || []).forEach(mat => {
			if (mat.action_plan_item_name === row.name || (mat.activity === row.activity && !mat.action_plan_item_name)) {
				if (!mat.action_plan_item_name) frappe.model.set_value(mat.doctype, mat.name, 'action_plan_item_name', row.name);
				calculate_material_amount(frm, mat.doctype, mat.name);
			}
		});
		calculate_summary(frm);
		calculate_total_fields(frm);
	},
	unit_price_share: function (frm, cdt, cdn) {
		calculate_expected_amount(frm, cdt, cdn);
		calculate_summary(frm);
		calculate_total_fields(frm);
	},
	planned_hr: function(frm, cdt, cdn) { calculate_total_fields(frm); },
	available_hr: function(frm, cdt, cdn) { calculate_total_fields(frm); },
	expected_amount: function(frm, cdt, cdn) { calculate_total_fields(frm); },
});

frappe.ui.form.on('Weekly Action Plan Manpower', {
	activity: function(frm, cdt, cdn) {
		let row = locals[cdt][cdn];
		if (row.activity && !row.action_plan_item_name) {
			let matched = (frm.doc.action_plan_items || []).find(item => item.activity === row.activity);
			if (matched) frappe.model.set_value(cdt, cdn, 'action_plan_item_name', matched.name);
		}
		calculate_manpower_total(frm, cdt, cdn);
	},
	no_of_workers: function (frm, cdt, cdn) {
		calculate_manpower_total(frm, cdt, cdn);
		calculate_summary(frm);
		calculate_total_fields(frm);
	},
	hours: function (frm, cdt, cdn) {
		calculate_manpower_total(frm, cdt, cdn);
		calculate_summary(frm);
		calculate_total_fields(frm);
	},
	cost_rate: function (frm, cdt, cdn) {
		calculate_manpower_total(frm, cdt, cdn);
		calculate_summary(frm);
		calculate_total_fields(frm);
	},
	manpower_items_remove: function(frm) { calculate_summary(frm); calculate_total_fields(frm); },
});

frappe.ui.form.on('Weekly Action Plan Equipment', {
	activity: function(frm, cdt, cdn) {
		let row = locals[cdt][cdn];
		if (row.activity && !row.action_plan_item_name) {
			let matched = (frm.doc.action_plan_items || []).find(item => item.activity === row.activity);
			if (matched) frappe.model.set_value(cdt, cdn, 'action_plan_item_name', matched.name);
		}
		calculate_equipment_cost(frm, cdt, cdn);
	},
	total_hours: function (frm, cdt, cdn) {
		calculate_equipment_cost(frm, cdt, cdn);
		calculate_summary(frm);
		calculate_total_fields(frm);
	},
	fuel_rate: function (frm, cdt, cdn) {
		calculate_equipment_cost(frm, cdt, cdn);
		calculate_summary(frm);
		calculate_total_fields(frm);
	},
	rental_rate: function (frm, cdt, cdn) {
		calculate_equipment_cost(frm, cdt, cdn);
		calculate_summary(frm);
		calculate_total_fields(frm);
	},
	is_rental: function (frm, cdt, cdn) {
		calculate_equipment_cost(frm, cdt, cdn);
		calculate_summary(frm);
		calculate_total_fields(frm);
	},
	equipment_items_remove: function(frm) { calculate_summary(frm); calculate_total_fields(frm); },
});

frappe.ui.form.on('Weekly Action Plan Material', {
	activity: function(frm, cdt, cdn) {
		let row = locals[cdt][cdn];
		if (row.activity && !row.action_plan_item_name) {
			let matched = (frm.doc.action_plan_items || []).find(item => item.activity === row.activity);
			if (matched) frappe.model.set_value(cdt, cdn, 'action_plan_item_name', matched.name);
		}
		calculate_material_amount(frm, cdt, cdn);
	},
	consumption_rate: function (frm, cdt, cdn) {
		calculate_material_amount(frm, cdt, cdn);
		calculate_summary(frm);
		calculate_total_fields(frm);
	},
	unit_price: function (frm, cdt, cdn) {
		calculate_material_amount(frm, cdt, cdn);
		calculate_summary(frm);
		calculate_total_fields(frm);
	},
	total_qty: function (frm, cdt, cdn) {
		calculate_material_amount(frm, cdt, cdn);
		calculate_summary(frm);
		calculate_total_fields(frm);
	},
	material_items_remove: function(frm) { calculate_summary(frm); calculate_total_fields(frm); },
});

frappe.ui.form.on('Weekly Action Plan Miscellaneous', {
	amount: function(frm) {
		calculate_summary(frm);
		calculate_total_fields(frm);
	},
	miscellaneous_items_remove: function(frm) { calculate_summary(frm); calculate_total_fields(frm); },
});

function calculate_expected_amount(frm, cdt, cdn) {
	let row = locals[cdt][cdn];
	let expected_amount = (parseFloat(row.qty) || 0) * (parseFloat(row.unit_price_share) || 0);
	frappe.model.set_value(cdt, cdn, 'expected_amount', expected_amount);
}

function calculate_material_amount(frm, cdt, cdn) {
	let row = locals[cdt][cdn];
	let parent_row = (frm.doc.action_plan_items || []).find(item => item.name === row.action_plan_item_name);
	let qty = parent_row ? (parseFloat(parent_row.qty) || 0) : 0;
	let consumption = parseFloat(row.consumption_rate) || 0;
	let total_qty = qty * consumption;
	let amount = total_qty * (parseFloat(row.unit_price) || 0);
	frappe.model.set_value(cdt, cdn, 'total_qty', total_qty);
	frappe.model.set_value(cdt, cdn, 'amount', amount);
}

function calculate_manpower_total(frm, cdt, cdn) {
	let row = locals[cdt][cdn];
	let total_hours = (parseFloat(row.no_of_workers) || 0) * (parseFloat(row.hours) || 0);
	let amount = total_hours * (parseFloat(row.cost_rate) || 0);
	frappe.model.set_value(cdt, cdn, 'total_hours', total_hours);
	frappe.model.set_value(cdt, cdn, 'amount', amount);
}

function calculate_equipment_cost(frm, cdt, cdn) {
	let row = locals[cdt][cdn];
	let fuel_price = parseFloat(frm.doc.fuel_price) || 0;
	let total_hours = parseFloat(row.total_hours) || 0;
	let fuel_cost = (parseFloat(row.fuel_rate) || 0) * fuel_price * total_hours;
	let rental_cost = 0;
	if (row.is_rental) {
		rental_cost = (parseFloat(row.rental_rate) || 0) * total_hours;
	} else {
		rental_cost = (parseFloat(row.unit_rate) || 0) * total_hours;
	}
	frappe.model.set_value(cdt, cdn, 'total_cost', fuel_cost + rental_cost);
}

function sum_field(rows, key) {
	return (rows || []).reduce((s, r) => s + (parseFloat(r[key]) || 0), 0);
}

function calculate_total_fields(frm) {
	frm.set_value('total_expected_amount', sum_field(frm.doc.action_plan_items, 'expected_amount'));
	frm.set_value('total_material_amount', sum_field(frm.doc.material_items, 'amount'));
	frm.set_value('total_manpower_amount', sum_field(frm.doc.manpower_items, 'amount'));
	frm.set_value('total_equipment_amount', sum_field(frm.doc.equipment_items, 'total_cost'));
	frm.set_value('total_misc_amount', sum_field(frm.doc.miscellaneous_items, 'amount'));
}

function calculate_summary(frm) {
	calculate_total_fields(frm);
	let revenue = sum_field(frm.doc.action_plan_items, 'expected_amount');

	let material_cost = flt(frm.doc.total_material_amount);
	let manpower_cost = flt(frm.doc.total_manpower_amount);
	let equipment_cost = flt(frm.doc.total_equipment_amount);
	let misc_cost = flt(frm.doc.total_misc_amount);

	let direct_cost = material_cost + manpower_cost + equipment_cost + misc_cost;
	let overhead_percentage = parseFloat(frm.doc.overhead_percentage) || 0;
	let overhead_amount = direct_cost * (overhead_percentage / 100);
	let total_cost = direct_cost + overhead_amount;
	let projected_profit = revenue - total_cost;

	frm.set_value('total_revenue', revenue);
	frm.set_value('overhead_amount', overhead_amount);
	frm.set_value('total_cost', total_cost);
	frm.set_value('projected_profit', projected_profit);
}

function setup_wap_source_link_buttons(frm) {
	if (frm.is_new()) return;
	const source_links = [
		{ fieldname: 'activity', source_doctype: 'Task' },
		{ fieldname: 'equipment', source_doctype: 'Equipment Master' },
		{ fieldname: 'item', source_doctype: 'Material' },
		{ fieldname: 'title', source_doctype: 'Manpower' }
	];
	const seen = new Set();

	(frm.doc.action_plan_items || []).forEach(item => {
		if (item.name && !seen.has(`Weekly Action Plan Item:${item.name}`)) {
			seen.add(`Weekly Action Plan Item:${item.name}`);
			frm.add_custom_button(
				__('Action Plan Row {0}', [item.idx || '']),
				() => frappe.set_route('Form', 'Weekly Action Plan Item', item.name),
				__('Open Linked Rows')
			);
		}
		source_links.forEach(({ fieldname, source_doctype }) => {
			const source_name = item[fieldname];
			if (!source_name) return;
			const key = `${source_doctype}:${source_name}`;
			if (seen.has(key)) return;
			seen.add(key);
			frm.add_custom_button(
				__('{0}: {1}', [source_doctype, source_name]),
				() => frappe.set_route('Form', source_doctype, source_name),
				__('Open Sources')
			);
		});
	});
}
