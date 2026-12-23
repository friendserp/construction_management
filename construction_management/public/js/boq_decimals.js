// BOQ qty, unit rate and amount keep up to 7 decimals (precision 7 on the fields) and are shown
// with only the decimals they need: 1,200 / 12.50 / 0.1234566, never 12.5000000.
// Loaded with the Task form, list and tree (hooks.py).
frappe.provide("construction_management.boq");

(function () {
	const boq = construction_management.boq;
	if (boq.decimals) {
		return;
	}

	boq.PRECISION = 7;
	boq.FIELDS = [
		"custom_contract_qty",
		"custom_unit_rate",
		"custom_contract_amount",
	];

	// Decimals to show: those that are not zero, up to 7; `min` (2 for money) when there are any.
	boq.decimals = function (value, min) {
		const fixed = Math.abs(flt(value, boq.PRECISION)).toFixed(boq.PRECISION);
		const places = (fixed.split(".")[1] || "").replace(/0+$/, "").length;
		return places ? Math.max(places, min || 0) : 0;
	};

	// Task's BOQ fields, and dialog fields marked with boq_decimals: 1
	const is_boq = (df) =>
		Boolean(df && (df.boq_decimals || (df.parent === "Task" && boq.FIELDS.includes(df.fieldname))));

	const formatters = frappe.form.formatters;
	const base_float = formatters.Float;
	const base_currency = formatters.Currency;

	formatters.Float = function (value, df, options, doc) {
		if (!is_boq(df) || value === null || value === undefined || value === "") {
			return base_float.apply(this, arguments);
		}
		return formatters._right(format_number(value, null, boq.decimals(value)), options);
	};

	formatters.Currency = function (value, df, options, doc) {
		if (!is_boq(df) || value === null || value === undefined || value === "") {
			return base_currency.apply(this, arguments);
		}
		const currency = frappe.meta.get_field_currency(df, doc);
		const text = format_currency(value, currency, boq.decimals(value, 2));
		return options && options.only_value ? text : formatters._right(text, options);
	};

	// The input box too (Currency inherits from Float)
	const Float = frappe.ui.form.ControlFloat;
	const base_input = Float.prototype.format_for_input;
	Float.prototype.format_for_input = function (value) {
		if (!is_boq(this.df) || value === null || value === undefined || isNaN(Number(value))) {
			return base_input.apply(this, arguments);
		}
		const min = this.df.fieldtype === "Currency" ? 2 : 0;
		return format_number(value, this.get_number_format(), boq.decimals(value, min));
	};
})();
