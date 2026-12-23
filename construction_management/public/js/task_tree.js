frappe.provide("frappe.treeview_settings");

// Task tree shown as a BOQ. Pay item no and description sit on the left and follow the tree's
// indent; unit, qty, rate, amount and CBD are fixed columns on the right, so they line up at
// every level. A group (bill or section) shows the total amount of all pay items under it, and
// the root row the total of the project. A pay item with a Work Operation opens to show its
// operations as coloured rows; their amounts are shown only and never added to any total.
(function () {
	const settings = frappe.treeview_settings["Task"];
	if (!settings) {
		return;
	}

	const NS = "construction_management.task_tree.";
	const esc = (value) => frappe.utils.escape_html(value == null ? "" : String(value));

	settings.get_tree_nodes = NS + "get_boq_tree_nodes";

	const is_operation = (node) => Boolean(node && node.data && cint(node.data.is_operation));
	const is_group_node = (node) => Boolean(node && (node.is_root || cint(node.data && node.data.is_group)));

	function tree_filter(fieldname) {
		const fields = settings.page && settings.page.fields_dict;
		return (fields && fields[fieldname] && fields[fieldname].get_value()) || null;
	}

	function currency_of(data) {
		return (
			(data && data.currency) ||
			(frappe.boot.sysdefaults && frappe.boot.sysdefaults.currency) ||
			"ETB"
		);
	}

	function fmt_currency(value, data) {
		if (value === null || value === undefined || value === "") {
			return "";
		}
		return format_currency(value, currency_of(data));
	}

	function fmt_qty(value) {
		if (value === null || value === undefined || value === "") {
			return "";
		}
		return format_number(value, null, 2);
	}

	function cell(key, html, title) {
		const title_attr = title ? ` title="${esc(title)}"` : "";
		return `<span class="boq-cell boq-cell-${key}"${title_attr}>${html || ""}</span>`;
	}

	function main_cell(data, is_group) {
		const pay = data.pay_item_no ? `<span class="boq-pay">${esc(data.pay_item_no)}</span>` : "";
		const title = esc(data.title || data.value);
		return `<span class="boq-main" title="${esc(
			(data.pay_item_no ? data.pay_item_no + "  " : "") + (data.title || data.value)
		)}">${pay}<span class="boq-desc">${is_group ? `<strong>${title}</strong>` : title}</span></span>`;
	}

	function root_label(node) {
		const data = node.data || {};
		const amount = data.amount === undefined ? "" : fmt_currency(data.amount || 0, data);
		return `<span class="boq-tree-row boq-tree-group boq-tree-root">
			<span class="boq-main"><span class="boq-desc"><strong>${esc(
				__(node.label || node.title || "")
			)}</strong></span></span>
			${cell("unit", "")}
			${cell("qty", "")}
			${cell("rate", "")}
			${cell("amount", `<strong>${amount}</strong>`, __("Total of the pay items"))}
			${cell("cbd", "")}
		</span>`;
	}

	function operation_label(data) {
		const support = cint(data.is_support) ? ` <span class="boq-op-tag">${__("support")}</span>` : "";
		const machine = data.machinery ? `<span class="boq-op-machine">${esc(data.machinery)}</span>` : "";
		const pct = data.share_pct === null || data.share_pct === undefined ? "" : `${format_number(data.share_pct, null, 1)}%`;
		const title = __("Operation of {0}: shown only, not added to the totals", [data.task]);
		return `<span class="boq-tree-row boq-tree-op" title="${esc(title)}">
			<span class="boq-main"><span class="boq-op-mark"></span><span class="boq-desc">${esc(
				data.title
			)}${support}${machine}</span></span>
			${cell("unit", esc(data.uom))}
			${cell("qty", fmt_qty(data.qty))}
			${cell("rate", data.unit_rate ? fmt_currency(data.unit_rate, data) : "", __("Price share"))}
			${cell("amount", data.amount ? fmt_currency(data.amount, data) : "", __("Price share x qty"))}
			${cell("cbd", pct, __("Share of the unit rate"))}
		</span>`;
	}

	settings.get_label = function (node) {
		const data = node.data || {};
		if (node.is_root) {
			return root_label(node);
		}
		if (!data.value) {
			return esc(__(node.label || node.title || ""));
		}
		if (cint(data.is_operation)) {
			return operation_label(data);
		}

		if (cint(data.is_group)) {
			return `<span class="boq-tree-row boq-tree-group">
				${main_cell(data, true)}
				${cell("unit", "")}
				${cell("qty", "")}
				${cell("rate", "")}
				${cell("amount", `<strong>${fmt_currency(data.amount || 0, data)}</strong>`)}
				${cell("cbd", "")}
			</span>`;
		}

		const cbd = data.cbd
			? `<span class="boq-cbd-link" role="link" data-cbd="${esc(data.cbd)}" title="${esc(
					fmt_currency(data.cbd_total_unit_cost, data)
			  )}">${esc(data.cbd)}</span>`
			: "";

		return `<span class="boq-tree-row">
			${main_cell(data, false)}
			${cell("unit", esc(data.uom))}
			${cell("qty", fmt_qty(data.qty))}
			${cell("rate", data.unit_rate ? fmt_currency(data.unit_rate, data) : "")}
			${cell("amount", data.amount ? fmt_currency(data.amount, data) : "")}
			${cell("cbd", cbd)}
		</span>`;
	};

	function refresh_label(node) {
		if (!node || !node.$tree_link) return;
		node.$tree_link.find("a.tree-label").first().html(" " + settings.get_label(node));
	}

	// ── dialogs ────────────────────────────────────────────────────────────

	// Description on top, then Pay Item No | Unit, Qty | Unit Rate, Amount.
	function boq_fields(currency) {
		return [
			{ fieldtype: "Small Text", fieldname: "subject", label: __("Description"), reqd: 1 },
			{ fieldtype: "Section Break", fieldname: "boq_section" },
			{ fieldtype: "Data", fieldname: "custom_pay_item_no", label: __("Pay Item No") },
			{
				fieldtype: "Float",
				fieldname: "custom_contract_qty",
				label: __("Qty"),
				depends_on: "eval:!doc.is_group",
				onchange: update_amount,
			},
			{ fieldtype: "Column Break", fieldname: "boq_col" },
			{
				fieldtype: "Link",
				fieldname: "custom_unit",
				label: __("Unit"),
				options: "UOM",
				depends_on: "eval:!doc.is_group",
			},
			{
				fieldtype: "Currency",
				fieldname: "custom_unit_rate",
				label: __("Unit Rate"),
				options: currency ? "currency" : undefined,
				depends_on: "eval:!doc.is_group",
				onchange: update_amount,
			},
			{
				fieldtype: "Currency",
				fieldname: "custom_contract_amount",
				label: __("Amount"),
				options: currency ? "currency" : undefined,
				read_only: 1,
				depends_on: "eval:!doc.is_group",
			},
			currency && {
				fieldtype: "Link",
				fieldname: "currency",
				options: "Currency",
				hidden: 1,
				default: currency,
			},
		].filter(Boolean);
	}

	function update_amount() {
		const dialog = cur_dialog;
		if (!dialog || !dialog.fields_dict.custom_contract_amount) return;
		const qty = flt(dialog.get_value("custom_contract_qty"));
		const rate = flt(dialog.get_value("custom_unit_rate"));
		if (qty && rate) dialog.set_value("custom_contract_amount", qty * rate);
	}

	function edit_line(node) {
		const data = node.data || {};
		const is_group = cint(data.is_group);
		const fields = is_group ? boq_fields().slice(0, 3) : boq_fields(currency_of(data));
		const dialog = new frappe.ui.Dialog({
			title: __("Edit {0}", [data.title || node.label]),
			fields: fields,
			primary_action_label: __("Save"),
			primary_action(values) {
				frappe
					.call({
						method: NS + "set_boq_line",
						args: {
							name: node.label,
							subject: values.subject,
							pay_item_no: values.custom_pay_item_no,
							uom: is_group ? data.uom : values.custom_unit,
							qty: is_group ? data.qty : values.custom_contract_qty,
							rate: is_group ? data.unit_rate : values.custom_unit_rate,
						},
						freeze: true,
					})
					.then((r) => {
						if (r.exc) return;
						dialog.hide();
						frappe.show_alert({ message: __("Saved"), indicator: "green" });
						reload_group(node.parent_node);
					});
			},
		});
		dialog.show();
		dialog.set_values({
			currency: is_group ? undefined : currency_of(data),
			subject: data.title,
			custom_pay_item_no: data.pay_item_no,
			custom_unit: data.uom,
			custom_contract_qty: data.qty,
			custom_unit_rate: data.unit_rate,
			custom_contract_amount: data.amount,
		});
	}

	function add_lines(node) {
		const dialog = new frappe.ui.Dialog({
			title: __("Add Tasks under {0}", [(node.data && node.data.title) || node.label]),
			size: "extra-large",
			fields: [
				{
					fieldname: "lines",
					fieldtype: "Table",
					label: __("Tasks"),
					in_place_edit: true,
					data: [{}],
					fields: [
						{
							fieldtype: "Data",
							fieldname: "pay_item_no",
							label: __("Pay Item No"),
							in_list_view: 1,
							columns: 1,
						},
						{
							fieldtype: "Small Text",
							fieldname: "subject",
							label: __("Description"),
							in_list_view: 1,
							reqd: 1,
							columns: 3,
						},
						{
							fieldtype: "Link",
							fieldname: "uom",
							label: __("Unit"),
							options: "UOM",
							in_list_view: 1,
							columns: 1,
						},
						{
							fieldtype: "Float",
							fieldname: "qty",
							label: __("Qty"),
							in_list_view: 1,
							columns: 1,
						},
						{
							fieldtype: "Currency",
							fieldname: "rate",
							label: __("Unit Rate"),
							in_list_view: 1,
							columns: 2,
						},
						{
							fieldtype: "Check",
							fieldname: "is_group",
							label: __("Is Group"),
							in_list_view: 1,
							columns: 1,
						},
					],
				},
			],
			primary_action_label: __("Add"),
			primary_action(values) {
				const lines = (values.lines || []).filter((row) => row.subject);
				if (!lines.length) {
					frappe.msgprint(__("Enter a description for at least one task."));
					return;
				}
				frappe
					.call({
						method: NS + "add_boq_lines",
						args: {
							data: lines,
							parent: node.label,
							project: settings.page.fields_dict.project.get_value(),
						},
						freeze: true,
					})
					.then((r) => {
						if (r.exc) return;
						dialog.hide();
						frappe.show_alert({
							message: __("Added {0} tasks", [(r.message || []).length]),
							indicator: "green",
						});
						reload_group(node);
					});
			},
		});
		dialog.show();
	}

	function delete_task(node) {
		const title = esc((node.data && node.data.title) || node.label);
		const message = cint(node.data && node.data.is_group)
			? __("Delete {0} and every task under it? This cannot be undone.", [title.bold()])
			: __("Permanently delete {0}?", [title.bold()]);
		frappe.warn(
			__("Delete Task"),
			message,
			() => {
				frappe
					.call({
						method: NS + "delete_task_tree",
						args: { name: node.label },
						freeze: true,
						freeze_message: __("Deleting..."),
					})
					.then((r) => {
						if (r.exc) return;
						const count = r.message || 1;
						frappe.show_alert({
							message:
								count > 1 ? __("Deleted {0} tasks", [count]) : __("Deleted {0}", [title]),
							indicator: "green",
						});
						reload_group(node.parent_node);
					});
			},
			__("Delete")
		);
	}

	// ── refresh: a reload of a group's tasks also refreshes the totals above it ──

	function refresh_totals(group) {
		const groups = [];
		for (let up = group; up && !up.is_root; up = up.parent_node) groups.push(up);
		refresh_root_total();
		if (!groups.length) return;
		frappe.call(NS + "get_group_totals", { names: groups.map((g) => g.label) }).then((r) => {
			groups.forEach((g) => {
				if (!r.message || r.message[g.label] === undefined || !g.data) return;
				g.data.amount = r.message[g.label];
				refresh_label(g);
			});
		});
	}

	function refresh_root_total() {
		const root = cur_tree && cur_tree.root_node;
		if (!root) return;
		frappe
			.call(NS + "get_root_total", { project: tree_filter("project"), task: tree_filter("task") })
			.then((r) => {
				if (!root.data) root.data = {};
				root.data.amount = r.message || 0;
				refresh_label(root);
			});
	}

	// Operation rows are not tasks: hide the Task buttons (edit, add, move, rename, delete) on them,
	// and add children only under a group. Wraps the conditions of the tree's own buttons too.
	function guard_toolbar(tree) {
		Object.values(tree.toolbar || {}).forEach((item) => {
			if (!item || item.boq_guarded || item.boq_operation) return;
			const condition = item.condition;
			const adds = ["Add Child", "Add Multiple"].some((label) => item.label === __(label));
			item.condition = (node) =>
				!is_operation(node) && (!adds || is_group_node(node)) && (!condition || condition(node));
			item.boq_guarded = true;
		});
	}

	// The tree is rebuilt on every filter change, so wrap each new one.
	function watch_tree() {
		const tree = cur_tree; // the frappe.ui.Tree of the open tree page
		if (!tree || tree.boq_watched) return;
		tree.boq_watched = true;
		guard_toolbar(tree);
		refresh_root_total();
		const load_children = tree.load_children.bind(tree);
		tree.load_children = function (node, deep) {
			// a first expand already brings fresh totals; only a reload needs them again
			const reloading = Boolean(node && node.loaded);
			const result = load_children(node, deep);
			if (reloading && !deep && !node.is_root) {
				Promise.resolve(result).then(() => refresh_totals(node));
			}
			return result;
		};
	}

	function reload_group(group) {
		const tree = cur_tree;
		if (!tree) return;
		watch_tree();
		tree.load_children(group || tree.root_node, false);
	}

	settings.on_get_node = watch_tree;

	// the Add Task dialog
	settings.fields = [
		boq_fields()[0],
		{
			fieldtype: "Check",
			fieldname: "is_group",
			label: __("Is Group"),
			description: __("A group (bill or section) holds pay items. It shows their total."),
		},
		...boq_fields().slice(1),
	];
	settings.ignore_fields = ["parent_task", "custom_contract_amount"];

	settings.toolbar = [
		{
			label: __("Edit BOQ Line"),
			icon: "pencil-line",
			condition: (node) => !node.is_root && frappe.model.can_write("Task"),
			click: edit_line,
		},
		{
			label: __("Add Multiple"),
			icon: "list-plus",
			condition: (node) => is_group_node(node) && frappe.model.can_create("Task"),
			click: add_lines,
		},
		{
			label: __("Open Work Operation"),
			icon: "settings",
			inline: true,
			boq_operation: true,
			condition: (node) => is_operation(node) && frappe.model.can_read("Work Operation"),
			click: (node) => frappe.set_route("Form", "Work Operation", node.data.work_operation),
		},
		{
			label: __("Delete"),
			icon: "trash",
			danger: true,
			condition: (node) => !node.is_root && frappe.model.can_delete("Task"),
			click: delete_task,
			btnClass: "hidden-xs",
		},
	];
	settings.extend_toolbar = true;

	// ── styles and header ──────────────────────────────────────────────────

	function inject_styles() {
		if (document.getElementById("boq-task-tree-style")) {
			return;
		}

		const css = `
			.boq-task-tree .page-form,
			.boq-task-tree .page-form .standard-filter-section {
				display: flex; flex-flow: row wrap; align-items: center; gap: 8px;
			}
			.boq-task-tree .page-form .standard-filter-section { flex: 0 1 auto; min-width: 0; }
			.boq-task-tree .page-form .form-group.frappe-control {
				flex: 0 0 180px; width: 180px; max-width: 180px; margin: 0; padding: 0;
			}
			/* a fixed spot for the hover buttons, so the columns never move */
			.boq-task-tree .tree .tree-link { width: 100%; position: relative; }
			.boq-task-tree .tree .tree-link > .tree-actions {
				position: absolute; right: 4px; top: 50%; transform: translateY(-50%);
			}
			.boq-task-tree .tree .tree-link > .tree-label {
				flex: 1 1 0%; min-width: 0; overflow: hidden; white-space: normal;
			}
			/* compact rows: a long description wraps instead of making the row wide */
			.boq-task-tree .tree, .boq-task-tree .boq-tree-header { max-width: 1180px; }
			.boq-task-tree .tree .tree-link {
				min-height: 0; padding-top: 2px; padding-bottom: 2px; align-items: flex-start;
			}
			.boq-task-tree .tree .tree-link > .node-parent,
			.boq-task-tree .tree .tree-link > span:first-child { margin-top: 2px; }
			.boq-task-tree .tree ul.tree-children { margin-top: 0; margin-bottom: 0; }
			.boq-task-tree .tree li.tree-node { padding-top: 0; padding-bottom: 0; }
			.boq-tree-row {
				display: flex; align-items: flex-start; gap: 8px; width: 100%; min-width: 0;
				padding-right: 56px; font-size: var(--text-sm, 12.5px); line-height: 1.35;
			}
			/* width 0 + grow: a long description never pushes the row wider than the tree */
			.boq-main {
				flex: 1 1 0; width: 0; min-width: 120px; display: flex; gap: 8px;
			}
			.boq-pay {
				flex: none; min-width: 44px; color: var(--ink-gray-5, var(--text-muted));
				font-variant-numeric: tabular-nums;
			}
			.boq-desc {
				min-width: 0; max-width: 520px; white-space: normal; overflow-wrap: anywhere;
			}
			.boq-cell {
				flex: none; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
				font-variant-numeric: tabular-nums;
			}
			/* Work Operation rows: coloured, shown only (not in any total) */
			.boq-tree-op {
				color: var(--purple-700, #6b3fa0); font-style: italic;
				background: var(--purple-50, #f6f1fd); border-left: 3px solid var(--purple-400, #a67ee5);
				border-radius: 4px; margin-left: -4px; padding-left: 4px;
			}
			.boq-op-machine {
				margin-left: 6px; color: var(--purple-500, #8a5cd0); font-style: normal;
				font-size: var(--text-xs, 11px);
			}
			.boq-op-machine::before { content: "· "; }
			.boq-op-tag {
				margin-left: 4px; padding: 0 5px; border-radius: 8px; font-style: normal;
				font-size: var(--text-xs, 11px); background: var(--purple-100, #ece1fb);
			}
			.boq-tree-root .boq-cell-amount { color: var(--ink-gray-9, var(--text-color)); }
			.boq-cell-unit { width: 48px; }
			.boq-cell-qty { width: 84px; text-align: right; }
			.boq-cell-rate { width: 96px; text-align: right; }
			.boq-cell-amount { width: 124px; text-align: right; }
			.boq-cell-cbd { width: 84px; text-align: right; }
			.boq-tree-header {
				display: flex; align-items: center; gap: 8px; padding: 4px 64px 4px 12px;
				font-size: var(--text-sm, 12px); font-weight: 600;
				color: var(--ink-gray-5, var(--text-muted));
				border-bottom: 1px solid var(--outline-gray-2, var(--border-color));
				margin-bottom: 4px;
			}
			.boq-tree-header .boq-main { padding-left: 28px; }
			.boq-cbd-link { text-decoration: underline; cursor: pointer; white-space: nowrap; }
			.boq-cbd-link:hover { color: var(--ink-gray-9, var(--text-color)); }
			@media (max-width: 1199px) {
				.boq-cell-cbd { display: none; }
			}
			@media (max-width: 991px) {
				.boq-cell-rate, .boq-cell-unit { display: none; }
			}
			@media (max-width: 767px) {
				.boq-cell-qty { display: none; }
				.boq-task-tree .page-form .form-group.frappe-control { flex: 1 1 140px; max-width: none; }
			}
		`;

		$(`<style id="boq-task-tree-style">${css}</style>`).appendTo("head");
	}

	// the header sits in the same box as the rows, so its columns line up with theirs
	function add_header(treeview) {
		if (!treeview.body) {
			return;
		}
		const $body = $(treeview.body);
		$body.find(".boq-tree-header").remove();
		$body.prepend(`
			<div class="boq-tree-header">
				<span class="boq-main">${__("Pay Item No")} · ${__("Description")}</span>
				<span class="boq-cell boq-cell-unit">${__("Unit")}</span>
				<span class="boq-cell boq-cell-qty">${__("Qty")}</span>
				<span class="boq-cell boq-cell-rate">${__("Unit Rate")}</span>
				<span class="boq-cell boq-cell-amount">${__("Amount")}</span>
				<span class="boq-cell boq-cell-cbd">${__("CBD")}</span>
			</div>
		`);
	}

	const original_onload = settings.onload;

	settings.onload = function (treeview) {
		original_onload && original_onload(treeview);

		inject_styles();
		$(treeview.parent).addClass("boq-task-tree");
		add_header(treeview);

		$(treeview.body)
			.off("click.boqCbd")
			.on("click.boqCbd", ".boq-cbd-link", function (event) {
				event.preventDefault();
				event.stopPropagation();
				frappe.set_route("Form", "Cost Break Down", $(this).attr("data-cbd"));
			});
	};
})();
