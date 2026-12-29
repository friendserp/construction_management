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
		return format_currency(value, currency_of(data), decimals_of(value));
	}

	// The tree shows 2 decimals, or none for a whole number (1,080,000 / 12.50 / 0.12). The value
	// keeps up to 7 (dialogs and the form show them all); hover a rounded cell to see it in full.
	function decimals_of(value) {
		return Math.abs(flt(value) - Math.round(flt(value))) < 0.005 ? 0 : 2;
	}

	// Tooltip with the full value, only when the tree rounded it
	function full_value(value, data, money) {
		if (!flt(value) || construction_management.boq.decimals(value) <= 2) return "";
		const places = construction_management.boq.decimals(value);
		return money ? format_currency(value, currency_of(data), places) : format_number(value, null, places);
	}

	const BOQ_NUMBER = { precision: 7, boq_decimals: 1 };

	// how deep a node sits under the root: 0 = bill, 1 = section, ...
	function depth_of(node) {
		let depth = 0;
		for (let up = node.parent_node; up && !up.is_root; up = up.parent_node) depth++;
		return depth;
	}

	function fmt_qty(value) {
		if (value === null || value === undefined || value === "") {
			return "";
		}
		return format_number(value, null, decimals_of(value));
	}

	function cell(key, html, title) {
		const title_attr = title ? ` title="${esc(title)}"` : "";
		return `<span class="boq-cell boq-cell-${key}"${title_attr}>${html || ""}</span>`;
	}

	// Every level is indented by INDENT px; the pay item column gives that back (it is INDENT px
	// narrower per level), so descriptions start at the same place on every level and the number
	// columns end at the same place, however long the pay item no or description is.
	const INDENT = 18;
	const PAY_WIDTH = 112;
	const PAY_MIN = 28;

	function pay_cell(text, depth) {
		const width = Math.max(PAY_MIN, PAY_WIDTH - INDENT * Math.max(depth, 0));
		return `<span class="boq-pay" style="width:${width}px;flex-basis:${width}px">${esc(text || "")}</span>`;
	}

	function main_cell(data, is_group, depth) {
		const pay = pay_cell(data.pay_item_no, depth);
		const title = esc(data.title || data.value);
		return `<span class="boq-main" title="${esc(
			(data.pay_item_no ? data.pay_item_no + "  " : "") + (data.title || data.value)
		)}">${pay}<span class="boq-desc">${is_group ? `<strong>${title}</strong>` : title}</span></span>`;
	}

	// ── Work Type: Normal / Structure (see report_type.py) ─────────────────────────────────
	// Rows reported on Daily Monitoring's Structure Income tab get a light warm tint.
	function report_row_class(data) {
		return data.report_type === "Structure" ? " boq-in-structure" : "";
	}

	function set_report_tab(node) {
		const data = node.data || {};
		const is_group = cint(data.is_group);
		const dialog = new frappe.ui.Dialog({
			title: __("Work Type: {0}", [data.title || node.label]),
			fields: [
				{
					fieldtype: "Select",
					fieldname: "value",
					label: __("Work Type"),
					options: [
						{ value: "Normal", label: __("Normal (Physical Progress)") },
						{ value: "Structure", label: __("Structure (Structure Income)") },
					],
					default: data.report_type === "Structure" ? "Structure" : "Normal",
				},
				{
					fieldtype: "HTML",
					fieldname: "help",
					options: `<div class="text-muted small">${
						is_group
							? __("Every task under this group gets the same Work Type.")
							: __("Only this pay item.")
					} ${__("Draft Daily Monitoring reports move the item when they are next saved.")}</div>`,
				},
			],
			primary_action_label: __("Save"),
			primary_action(values) {
				frappe
					.call({
						method: "construction_management.report_type.set_report_type",
						args: { task: node.label, value: values.value || "Normal" },
						freeze: true,
					})
					.then((r) => {
						dialog.hide();
						const updated = (r.message && r.message.updated) || 1;
						frappe.show_alert({ message: __("Work Type saved on {0} tasks", [updated]), indicator: "green" }, 3);
						reload_group(node.parent_node);
						if (node.expanded) reload_group(node);
					});
			},
		});
		dialog.show();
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

	function operation_label(data, depth) {
		const support = cint(data.is_support) ? ` <span class="boq-op-tag">${__("support")}</span>` : "";
		const pct = data.share_pct === null || data.share_pct === undefined ? "" : `${format_number(data.share_pct, null, 1)}%`;
		const title = __("Operation of {0}: shown only, not added to the totals", [data.task]);
		return `<span class="boq-tree-row boq-tree-op" title="${esc(title)}">
			<span class="boq-main">${pay_cell("", depth)}<span class="boq-desc">${esc(
				data.title
			)}${support}</span></span>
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
			return operation_label(data, depth_of(node));
		}

		if (cint(data.is_group)) {
			const level = Math.min(depth_of(node), 2);
			const empty = !flt(data.amount);
			const amount = empty ? "—" : fmt_currency(data.amount, data);
			const amount_title = empty ? __("No pay items with an amount yet") : full_value(data.amount, data, true);
			return `<span class="boq-tree-row boq-tree-group boq-level-${level}${empty ? " boq-empty" : ""}${report_row_class(
				data
			)}">
				${main_cell(data, true, depth_of(node))}
				${cell("unit", "")}
				${cell("qty", "")}
				${cell("rate", "")}
				${cell("amount", amount, amount_title)}
				${cell("cbd", "")}
			</span>`;
		}

		const cbd = data.cbd
			? `<span class="boq-cbd-link" role="link" data-cbd="${esc(data.cbd)}" title="${esc(
					fmt_currency(data.cbd_total_unit_cost, data)
			  )}">${esc(data.cbd)}</span>`
			: "";

		const rate_title = full_value(data.unit_rate, data, true);
		const amount_title = full_value(data.amount, data, true);
		return `<span class="boq-tree-row boq-tree-item${report_row_class(data)}">
			${main_cell(data, false, depth_of(node))}
			${cell("unit", esc(data.uom))}
			${cell("qty", fmt_qty(data.qty), full_value(data.qty, data))}
			${cell("rate", data.unit_rate ? fmt_currency(data.unit_rate, data) : "", rate_title)}
			${cell("amount", data.amount ? fmt_currency(data.amount, data) : "", amount_title)}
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
				...BOQ_NUMBER,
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
				...BOQ_NUMBER,
				label: __("Unit Rate"),
				options: currency ? "currency" : undefined,
				depends_on: "eval:!doc.is_group",
				onchange: update_amount,
			},
			{
				fieldtype: "Currency",
				fieldname: "custom_contract_amount",
				...BOQ_NUMBER,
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
							...BOQ_NUMBER,
							label: __("Qty"),
							in_list_view: 1,
							columns: 1,
						},
						{
							fieldtype: "Currency",
							fieldname: "rate",
							...BOQ_NUMBER,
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

	// ── drag and drop: reorder pay items and groups (the BOQ order, lft) ──────────────────

	function node_of(el) {
		const tree = cur_tree;
		if (!tree || !el) return null;
		const $link = $(el).closest(".tree-link");
		const data_node = $link.data("node");
		if (data_node) return data_node;
		return Object.values(tree.nodes || {}).find((n) => n.$tree_link && n.$tree_link[0] === $link[0]) || null;
	}

	const can_drag = (node) => node && !node.is_root && !is_operation(node) && frappe.model.can_write("Task");

	function drop_position(node, event, link) {
		// a group's right half = "move inside", else before / after by the vertical half
		const rect = link.getBoundingClientRect();
		if (is_group_node(node) && !node.is_root && event.clientX > rect.left + rect.width * 0.6) return "inside";
		return event.clientY < rect.top + rect.height / 2 ? "before" : "after";
	}

	function clear_drop_marks($body) {
		$body.find(".boq-drop-before, .boq-drop-after, .boq-drop-inside").removeClass(
			"boq-drop-before boq-drop-after boq-drop-inside"
		);
	}

	function bind_drag(treeview) {
		const $body = $(treeview.body);
		let dragged = null;
		$body
			.off(".boqDrag")
			.on("mouseenter.boqDrag", ".tree-link", function () {
				const node = node_of(this);
				if (can_drag(node)) this.setAttribute("draggable", "true");
			})
			.on("dragstart.boqDrag", ".tree-link", function (e) {
				dragged = node_of(this);
				if (!can_drag(dragged)) {
					dragged = null;
					e.preventDefault();
					return;
				}
				e.originalEvent.dataTransfer.effectAllowed = "move";
				e.originalEvent.dataTransfer.setData("text/plain", dragged.label);
				$(this).addClass("boq-dragging");
			})
			.on("dragend.boqDrag", ".tree-link", function () {
				$(this).removeClass("boq-dragging");
				clear_drop_marks($body);
				dragged = null;
			})
			.on("dragover.boqDrag", ".tree-link", function (e) {
				const target = node_of(this);
				if (!dragged || !target || target === dragged || target.is_root || is_operation(target)) return;
				e.preventDefault();
				e.originalEvent.dataTransfer.dropEffect = "move";
				clear_drop_marks($body);
				$(this).addClass(`boq-drop-${drop_position(target, e.originalEvent, this)}`);
			})
			.on("dragleave.boqDrag", ".tree-link", function () {
				$(this).removeClass("boq-drop-before boq-drop-after boq-drop-inside");
			})
			.on("drop.boqDrag", ".tree-link", function (e) {
				e.preventDefault();
				const target = node_of(this);
				const moving = dragged;
				clear_drop_marks($body);
				if (!moving || !target || target === moving || target.is_root || is_operation(target)) return;
				const position = drop_position(target, e.originalEvent, this);
				const old_parent = moving.parent_node;
				const new_parent = position === "inside" ? target : target.parent_node;
				frappe
					.call({
						method: NS + "move_task",
						args: { task: moving.label, target: target.label, position },
						freeze: true,
						freeze_message: __("Moving..."),
					})
					.then(() => {
						frappe.show_alert({ message: __("Moved {0}", [moving.label]), indicator: "green" }, 3);
						reload_group(new_parent);
						if (old_parent && old_parent !== new_parent) {
							reload_group(old_parent);
							refresh_totals(old_parent);
						}
						refresh_totals(new_parent);
					});
			});
	}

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
			label: __("Work Type"),
			icon: "tag",
			condition: (node) => !node.is_root && !is_operation(node) && frappe.model.can_write("Task"),
			click: set_report_tab,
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

		// Works on Frappe 15 (folder icons, button bar under the clicked row) and 17 (row actions).
		const css = `
			.boq-task-tree .page-form,
			.boq-task-tree .page-form .standard-filter-section {
				display: flex; flex-flow: row wrap; align-items: center; gap: 8px;
			}
			.boq-task-tree .page-form .standard-filter-section { flex: 0 1 auto; min-width: 0; }
			.boq-task-tree .page-form .form-group.frappe-control {
				flex: 0 0 220px; width: 220px; max-width: 220px; margin: 0; padding: 0;
			}

			/* ── table frame ── */
			.boq-task-tree .tree, .boq-task-tree .boq-tree-header, .boq-task-tree .boq-tree-tools {
				max-width: 1240px;
			}
			.boq-task-tree .tree { padding: 4px 8px 12px; font-size: 12px; }
			.boq-task-tree .tree li { margin: 0; }
			.boq-task-tree .tree ul.tree-children { margin: 0; padding-left: 18px; }
			/* the same icon width on groups and pay items, so text starts at the same place */
			.boq-task-tree .tree .tree-link > span:first-child { width: 16px; justify-content: center; }
			.boq-task-tree .tree .tree-link {
				display: flex; width: 100%; position: relative; align-items: flex-start;
				min-height: 0; padding: 3px 6px; margin: 0; border-radius: 6px;
				font-size: 12px; font-weight: normal; border-bottom: 1px solid transparent;
			}
			.boq-task-tree .tree .tree-link:hover { background: var(--gray-50, #f8f9fa); }
			.boq-task-tree .tree .tree-link.selected,
			.boq-task-tree .tree .tree-link.active {
				background: var(--blue-50, #eef5fd); box-shadow: inset 2px 0 0 var(--blue-400, #5e9de0);
			}
			.boq-task-tree .tree a.tree-label,
			.boq-task-tree .tree a.tree-label:hover,
			.boq-task-tree .tree a.tree-label:focus {
				text-decoration: none; color: inherit; margin-left: 6px;
			}
			.boq-task-tree .tree .tree-link > .tree-label {
				flex: 1 1 0%; min-width: 0; overflow: hidden; white-space: normal; line-height: 1.4;
			}
			/* icons: small and lined up with the first text line */
			.boq-task-tree .tree .tree-link > span:first-child,
			.boq-task-tree .tree .tree-link > .node-parent {
				flex: none; display: inline-flex; margin-top: 2px; color: var(--gray-500, #8d99a6);
			}
			.boq-task-tree .tree .tree-link .icon { width: 15px; height: 15px; }
			.boq-task-tree .tree .tree-link .icon-xs { width: 12px; height: 12px; }
			.boq-task-tree .tree .tree-link > .tree-actions {
				position: absolute; right: 4px; top: 50%; transform: translateY(-50%);
			}
			/* Frappe 15: the buttons of the clicked row, as a small bar under it */
			.boq-task-tree .tree .tree-node-toolbar {
				display: inline-flex; flex-wrap: wrap; gap: 4px; margin: 2px 0 6px 28px; padding: 0;
			}
			.boq-task-tree .tree .tree-node-toolbar .btn {
				outline: none; box-shadow: none; border: 1px solid var(--border-color, #e2e6e9);
				border-radius: 6px !important; margin: 0 !important; font-size: 12px; padding: 2px 8px;
			}

			/* ── Work Type ── */
			/* rows reported on Structure Income: a light warm tint over the whole row */
			.boq-task-tree .tree .tree-link:has(.boq-in-structure) { background: #fff7ef; }
			.boq-task-tree .tree .tree-link:has(.boq-in-structure):hover { background: #fdeedf; }
			[data-theme="dark"] .boq-task-tree .tree .tree-link:has(.boq-in-structure) { background: #2e241b; }

			/* ── row layout ── */
			.boq-tree-row {
				display: flex; align-items: flex-start; gap: 10px; width: 100%; min-width: 0;
				padding-right: 56px; line-height: 1.35; font-size: 12px;
			}
			.boq-main { flex: 1 1 0; width: 0; min-width: 140px; display: flex; gap: 10px; }
			.boq-pay {
				flex: none; color: var(--gray-600, #687178); font-variant-numeric: tabular-nums;
				white-space: normal; overflow-wrap: anywhere;
			}
			.boq-desc { flex: 1 1 0; min-width: 0; white-space: normal; overflow-wrap: anywhere; }
			.boq-cell {
				flex: none; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
				font-variant-numeric: tabular-nums;
			}
			.boq-cell-unit { width: 72px; color: var(--gray-600, #687178); }
			.boq-cell-qty { width: 84px; text-align: right; }
			.boq-cell-rate { width: 128px; text-align: right; }
			.boq-cell-amount { width: 150px; text-align: right; }
			.boq-cell-cbd { width: 88px; text-align: right; }

			/* ── levels ── */
			.boq-tree-root { font-size: 13px; font-weight: 700; padding-top: 2px; padding-bottom: 2px; }
			.boq-tree-root .boq-cell-amount { color: var(--blue-600, #2b6cb0); font-size: 13px; }
			.boq-task-tree .tree > li > .tree-link,
			.boq-task-tree .tree > .tree-link {
				background: var(--gray-100, #f3f3f3); margin-bottom: 4px;
			}
			.boq-tree-group .boq-desc { font-weight: 600; }
			.boq-tree-group .boq-cell-amount { font-weight: 600; }
			.boq-tree-group.boq-level-0 { color: var(--gray-900, #1f272e); }
			.boq-tree-group.boq-level-0 .boq-desc { text-transform: uppercase; letter-spacing: .02em; }
			.boq-tree-group.boq-level-0 .boq-cell-amount { font-weight: 700; }
			.boq-tree-group.boq-level-1, .boq-tree-group.boq-level-2 { color: var(--gray-800, #383f44); }
			.boq-tree-group.boq-level-2 .boq-desc { font-weight: 500; }
			.boq-task-tree .tree-link:has(.boq-level-0) { border-top: 1px solid var(--border-color, #e2e6e9); border-radius: 0; margin-top: 4px; }
			.boq-tree-group.boq-empty .boq-cell-amount { color: var(--gray-400, #c0c6cc); font-weight: normal; }
			.boq-tree-item { color: var(--gray-800, #383f44); }
			.boq-tree-item .boq-cell-amount { color: var(--gray-900, #1f272e); }
			.boq-cbd-link {
				display: inline-block; padding: 0 6px; border-radius: 8px; cursor: pointer;
				background: var(--blue-50, #eef5fd); color: var(--blue-600, #2b6cb0); font-size: 11px;
			}
			.boq-cbd-link:hover { background: var(--blue-100, #d5e7fb); }

			/* ── Work Operation rows: coloured, shown only (not in any total) ── */
			.boq-tree-op {
				color: var(--purple-700, #6b3fa0); font-style: italic;
				background: var(--purple-50, #f6f1fd); border-left: 3px solid var(--purple-400, #a67ee5);
				border-radius: 4px; margin-left: -7px; padding-left: 4px;
			}
			.boq-op-tag {
				margin-left: 4px; padding: 0 5px; border-radius: 8px; font-style: normal;
				font-size: 11px; background: var(--purple-100, #ece1fb);
			}

			/* ── header and tools ── */
			.boq-tree-tools {
				display: flex; align-items: center; gap: 8px; padding: 10px 8px 4px; flex-wrap: wrap;
			}
			.boq-tree-tools .boq-search {
				flex: 0 1 280px; height: 28px; padding: 4px 10px; border-radius: 6px; font-size: 12px;
				border: 1px solid var(--border-color, #e2e6e9); background: var(--control-bg, #f4f5f6);
			}
			.boq-tree-tools .boq-search:focus { outline: none; border-color: var(--blue-400, #5e9de0); background: #fff; }
			.boq-tree-tools .boq-hint { color: var(--gray-500, #8d99a6); font-size: 12px; }
			.boq-tree-header {
				display: flex; align-items: center; gap: 10px; margin: 6px 0 2px; padding: 6px 69px 6px 35px;
				font-size: 10.5px; font-weight: 600; text-transform: uppercase; letter-spacing: .04em;
				color: var(--gray-600, #687178); background: var(--gray-50, #f8f9fa);
				border: 1px solid var(--border-color, #e2e6e9); border-radius: 8px;
			}
			.boq-tree-header .boq-pay { color: inherit; }
			.boq-task-tree .tree li.boq-search-hidden { display: none !important; }
			.boq-task-tree .tree .boq-search-hit > .tree-link { background: var(--yellow-50, #fffbea); }
			.boq-task-tree .tree .tree-link[draggable="true"] { cursor: grab; }
			.boq-task-tree .tree .tree-link.boq-dragging { opacity: 0.45; }
			.boq-task-tree .tree .tree-link.boq-drop-before { box-shadow: inset 0 2px 0 var(--primary, #2490ef); }
			.boq-task-tree .tree .tree-link.boq-drop-after { box-shadow: inset 0 -2px 0 var(--primary, #2490ef); }
			.boq-task-tree .tree .tree-link.boq-drop-inside { background: var(--blue-50, #e8f2fd); outline: 1px dashed var(--primary, #2490ef); }

			@media (max-width: 1199px) { .boq-cell-cbd { display: none; } }
			@media (max-width: 991px) { .boq-cell-rate, .boq-cell-unit { display: none; } }
			@media (max-width: 767px) {
				.boq-cell-qty { display: none; }
				.boq-task-tree .page-form .form-group.frappe-control { flex: 1 1 140px; max-width: none; }
			}
		`;

		$(`<style id="boq-task-tree-style">${css}</style>`).appendTo("head");
	}

	// Header and tools sit right above the tree (below the filters), in the same box as the rows,
	// so the header columns line up with theirs. The tree is rebuilt below them on a filter change.
	function add_header(treeview) {
		if (!treeview.body) {
			return;
		}
		const $body = $(treeview.body);
		$body.find(".boq-tree-header, .boq-tree-tools").remove();
		const has_search = Boolean(treeview.$search_input); // Frappe 17 has its own search box
		const $tools = $(`
			<div class="boq-tree-tools">
				${has_search ? "" : `<input type="search" class="boq-search" placeholder="${__("Search pay item no or description")}">`}
				<span class="boq-hint"></span>
			</div>
		`);
		const $header = $(`
			<div class="boq-tree-header">
				<span class="boq-main">
					<span class="boq-pay" style="width:${INDENT + PAY_WIDTH}px;flex-basis:${INDENT + PAY_WIDTH}px;padding-left:${INDENT}px">${__("Pay Item No")}</span>
					<span class="boq-desc">${__("Description")}</span>
				</span>
				<span class="boq-cell boq-cell-unit">${__("Unit")}</span>
				<span class="boq-cell boq-cell-qty">${__("Qty")}</span>
				<span class="boq-cell boq-cell-rate">${__("Unit Rate")}</span>
				<span class="boq-cell boq-cell-amount">${__("Amount")}</span>
				<span class="boq-cell boq-cell-cbd">${__("CBD")}</span>
			</div>
		`);
		const $tree = $body.children(".tree").first();
		if ($tree.length) {
			$tree.before($tools, $header);
		} else {
			$body.append($tools, $header);
		}
		if (!has_search) {
			$tools.find(".boq-search").on("input", frappe.utils.debounce((e) => search_tree(e.target.value), 300));
		}
	}

	// Frappe 15 has no tree search: load every row once, then hide what does not match.
	async function search_tree(text) {
		const tree = cur_tree;
		if (!tree || !tree.wrapper) return;
		const txt = (text || "").trim().toLowerCase();
		const $hint = $(".boq-task-tree .boq-hint");
		const $nodes = tree.wrapper.find("li.tree-node");
		$nodes.removeClass("boq-search-hidden boq-search-hit");
		if (!txt) {
			$hint.text("");
			return;
		}
		if (!tree.boq_all_loaded) {
			$hint.text(__("Loading all rows..."));
			await tree.load_children(tree.root_node, true);
			tree.boq_all_loaded = true;
			if (txt !== ($(".boq-task-tree .boq-search").val() || "").trim().toLowerCase()) return;
		}
		const $all = tree.wrapper.find("li.tree-node");
		$all.addClass("boq-search-hidden");
		let hits = 0;
		$all.each((i, li) => {
			const $li = $(li);
			const label = $li.children(".tree-link").find(".tree-label").text().toLowerCase();
			if (!label.includes(txt)) return;
			hits++;
			$li.addClass("boq-search-hit").removeClass("boq-search-hidden");
			$li.parentsUntil(tree.wrapper, "li.tree-node").removeClass("boq-search-hidden");
			$li.parents("ul.tree-children").show();
			$li.find("li.tree-node").removeClass("boq-search-hidden");
		});
		$hint.text(hits ? __("{0} matching rows", [hits]) : __("Nothing matches"));
	}

	const original_onload = settings.onload;

	settings.onload = function (treeview) {
		original_onload && original_onload(treeview);

		inject_styles();
		$(treeview.parent).addClass("boq-task-tree");
		add_header(treeview);
		bind_drag(treeview);

		$(treeview.body)
			.off("click.boqCbd")
			.on("click.boqCbd", ".boq-cbd-link", function (event) {
				event.preventDefault();
				event.stopPropagation();
				frappe.set_route("Form", "Cost Break Down", $(this).attr("data-cbd"));
			});
	};
})();
