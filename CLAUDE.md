# CLAUDE.md — construction_management

A Frappe/ERPNext app for road and building contractors. It covers bidding, cost break-down (CBD), planning (Master → Operational → Monthly → Weekly), daily site monitoring, monitoring and evaluation, and contract administration.

Known bugs and the planned fixes are tracked in [`docs/ISSUES.md`](docs/ISSUES.md). Check it before changing Master Plan, Weekly Plan or Daily Monitoring, and tick items off there as they are fixed.

## Environment

- Bench root: `/mnt/data/home/sami/project/frappe/normal` (Frappe and ERPNext **17.x develop**; `pyproject.toml` still mentions v16).
- The app is installed on site **`klc`** (the default site), together with `equipment_and_maintenance`, `hrms`, `ethiopian_payroll` and `klc_custom`.
- `required_apps = ["erpnext"]`, but the code also relies on doctypes that come from other apps:
  - `Equipment Master` (from `equipment_and_maintenance`)
  - `Daily Cost Report` / `Daily Cost Report Items`
  - `Contract Time Detail` and `Project Variation`

  Guard any new use of these doctypes.
- Default country / holiday logic falls back to `"ET"` (Ethiopia). Currency defaults to ETB.

### Commands (run from the bench root)

```bash
bench --site klc migrate                      # sync doctype JSON, run patches, rebuild dashboards/workspaces
bench --site klc run-tests --app construction_management
bench --site klc run-tests --doctype "Master Plan"
bench --site klc run-tests --module construction_management.construction_management.doctype.daily_monitoring.test_daily_monitoring
bench --site klc execute construction_management.scripts.setup_furi_hanna_boq_with_cbd.run   # DELETES and re-imports all Furi Hanna Road tasks
bench build --app construction_management     # after editing public/js
bench --site klc clear-cache
```

Lint and format with pre-commit: ruff (tabs, double quotes, line length 110), eslint, prettier, pyupgrade.

## Layout

```
construction_management/
  hooks.py                 doc_events, doctype_js, tree js, fixtures, install/migrate hooks
  task_hooks.py            Task before_insert (copy from template task), Timesheet submit/cancel → Task to-date qty/amount,
                           update_project_tasks_from_template (whitelisted)
  task_tree.py + public/js/task_tree.js   Task tree view shown as a BOQ (pay item, UOM, qty, rate, linked CBD unit cost,
                           group totals, project total on the root row; a pay item's Work Operations open as purple
                           child rows `WOP::<row>`, display only, never in a total); BOQTask (Task override):
                           amount = qty x rate, delete without loops. Task Subject is Small Text (property setters
                           in fixtures + `ensure_task_subject_text` after_migrate, which alters the column)
  dashboard_fixtures.py    after_migrate: rebuilds number cards, charts, dashboards and workspaces (via workspace_builder.py)
  workspace_builder.py     code-defined workspaces (one per module)
  permissions.py, install/ role permissions for Projects User/Manager on all app modules
  patches/v1_0/            post_model_sync patches (listed in patches.txt)
  scripts/                 one-off data scripts (Furi Hanna Road demo project)
  construction_management/ module "Construction Management": planning, daily monitoring, resource masters
  bid/                     module "Bid": Cost Break Down + CBD child tables, bid opening/evaluation doctypes
  monitoring_and_evaluation/  Weekly Action Plan, Daily Resource Report, Equipment Expense Report
  contract_administration/    subcontract agreements, claims, variations, escalation, reports
```

Whitelisted method paths follow the usual pattern `construction_management.<module>.doctype.<dt>.<dt>.<fn>`. Each big JS file sets them through a `NS` constant at the top.

## Core data model

### Task (ERPNext) = BOQ line

A project's BOQ is the ERPNext **Task tree**: group tasks are bills or sections, leaf tasks are pay items. Planning code generally reads only leaf tasks (`is_group = 0`, `status != Cancelled`).

**BOQ order = nested-set order (`lft`).** The tree, the Weekly Plan picker, Daily Monitoring and the IPC list tasks by `lft`. Drag and drop in the tree (`task_tree.move_task`: before / after a row, or onto a group's right half = inside) reorders by renumbering `lft`/`rgt` inside the moved task's top-level tree only (top-level tasks of a project can be swapped only when their ranges are adjacent). `rebuild_tree` would reset the order to name order: don't run it on Task.

Task custom fields used across the app:

| Field | Meaning |
|---|---|
| `custom_pay_item_no` | Pay item no. The bill of a pay item is its **top-level group** (`_task_bills` / JS `task_bill`: the group's pay item no., else its subject), as on the IPC; Daily Monitoring's per-bill tables (Income Expense Summary, Payment / Plan vs Accomplishment) list **every** top-level group in BOQ order as in the Excel (`_project_bills` / `get_project_bills`, contract amount = all open pay items under the group), numbered 1, 2, 3 … with the group's subject as description, then a Total row. `_bill_no_from_pay_item` (prefix) is only the fallback for tasks outside a tree |
| `custom_unit` (Link UOM) | Unit |
| `custom_contract_qty` | Contract quantity |
| `custom_unit_rate` | Unit rate |
| `custom_contract_amount` | Contract amount |
| `cost_break_down` (Link) | The task's Cost Break Down |
| `custom_todate_exexuted_qty` | To-date executed qty. **The typo "exexuted" is the real fieldname; keep it.** |
| `custom_todate_executed_amount` | To-date executed amount |
| `task_duration_in_days` | Duration in days |
| `custom_task_duration_in_hour` | Duration in hours |
| `working_hour_per_day` | Working hours per day |
| `productivity` | Productivity |
| `no_of_crew` | Number of crews |
| `hourly_output` | Hourly output |
| `custom_machinery1` (Task Machinery Table) | Machinery resource table |
| `manpower` (Task Manpower Table) | Manpower resource table |
| `material` (Task Material Table) | Material resource table |
| `custom_total_manpower_cost` | Total manpower cost |
| `custom_total_machinery_cost` | Total machinery cost |
| `custom_total_material_cost` | Total material cost |
| `custom_total_resource_cost` | Total resource cost |

The two to-date fields are recomputed by `task_hooks.update_task_todate_values` from submitted Timesheet Details (`custom_todate_executed_qty`, `custom_todate_executed_amt`).

**Project** custom fields used: `project_commencement_date`, `revised_completion_date`, `contract_period_in_days`, `revised_contract_amount`, `custom_consultant`, `custom_client` (Link Customer: Weekly Plan, Daily Monitoring and the prints take the client from it, else from ERPNext's `customer`), plus many `custom_*` cost roll-up fields. Timesheet has `custom_weekly_action_plan`.

> ⚠️ **Where these fields live.** The Task and Project custom fields and property setters ship as **fixtures** (`construction_management/fixtures/`, filters in `hooks.py`; HRMS's `total_expense_claim` is excluded). Timesheet / Timesheet Detail fields are **not** exported and exist only in the site database. Re-run `bench --site klc export-fixtures --app construction_management` after changing those fields in the Desk. ERPNext's `task.json` was once edited by hand on the dev bench to add four BOQ fields; that edit was reverted (backup: `erpnext-task-json-local-edit.patch` in the bench root) because it clashes with the fixtures on migrate. Do not edit ERPNext core.

### Resource masters (all deliberately minimal)

- `Machinery` (named by `type`; fields `make_model`, `defaullt_hourly_output` — typo is real)
- `Manpower` (named by `job_title`)
- `Material` (named by `item`; fields `uom`, `item_link` → Item)
- `Machine Type`, `Machinery Id`, `Standard Output`, `Effective Productivity`, `Labour Index` (with child `Labour Index Table`; builds the indexed labour hourly cost)

> The resource masters hold no rates: `rental_rate` / `unit_price` on the Task resource tables are typed (the dead `fetch_from`s to missing master fields were removed). Do not add fetches to fields the masters don't have.

### Cost Break Down (CBD) — `bid/doctype/cost_break_down`

Unit-rate analysis for one work item, linked to a Task (`task`, and `Task.cost_break_down` points back).

- `CBD Material` (`item`→Material, `unit`, `qty`, `rate`, `cost_per_unit = qty × rate`)
- `CBD Manpower` (`labour`→Manpower, `no`, `uf`, `indexed_hourly_cost`, `hourly_cost = no × uf × indexed_hourly_cost`)
- `CBD Machinery` (`type`→Machinery, `no`, `uf`, `hourly_rental`, `hourly_cost = no × uf × hourly_rental`, plus `hourly_output`, `shrink_factor`)
- Roll-up:
  - `material_unit_cost = Σ cost_per_unit`
  - `manpower_unit_cost = Σ manpower hourly_cost ÷ hourly_output_mp`
  - `machinery_unit_cost = Σ machinery hourly_cost ÷ hourly_output_eq`
  - `direct_cost` = sum of the three unit costs
  - `total_unit_cost = direct + overhead_cost + profit_cost`

> All CBD math lives **only in `cost_break_down.js`**; `cost_break_down.py` is an empty class. A CBD created in code (scripts, imports) is not recalculated. Port the math to `validate()` if server-side creation matters.

CBD consumers:

- the Task BOQ tree: uses the linked CBD, else the latest CBD whose `task` matches
- Master Plan resource seeding (`get_resource_plan_seed`)
- Weekly Action Plan (`get_cbd_details`)

## Planning chain

```
Project + Task tree (BOQ)
   └─ Master Plan            whole contract period, submittable, named by name1
        └─ Operational Plan  one budget year (link master_plan_name), submittable
             └─ Monthly Plan one month (link operational_plan), submittable
                  └─ Weekly Plan  ≤7-day window, submittable
                       └─ Daily Monitoring  one report_date, submittable
```

All plan levels share the holiday child table **`Holidayss`** (`day_type` ∈ Sunday / Holiday / Rainy Day / Holiday Leave, `from_date`, `to_date`, `total`, `month`). The working-day engine lives in `master_plan.py`. Lower levels import from it (`_non_working_date_set`, `_weekly_off_date_set`, `recompute_working_days`), and `monthly_plan.spread_over_days` is reused by the Weekly Plan. Change those helpers carefully: they have three or four callers.

### Master Plan (`construction_management/doctype/master_plan`, ~1.4k py / ~2.3k js)

Header: `project`. Dates and duration are fetched from Project (`start_date ← project_commencement_date`, `end_date ← revised_completion_date`). Tabs:

1. **Task List**: `wbs` table (`WBS`) filled from `get_project_tasks(project)` (leaf tasks). It holds qty, rate, amount, duration, physical weight, dates, float, predecessor, executed/remaining.
2. **Calendar**: `holiday` (Holidayss), `weekly_off`, `holiday_country` / `holiday_list`, and `no` (`Master No of working days`, one row per year with fieldnames `"1"`…`"12"`). The engine is `get_working_calendar` / `recompute_working_days`. It merges ERPNext Holiday Lists overlapping the period for the resolved country, the weekly offs and the typed rows.
3. **Workload Distribution**: `get_monthly_distribution(...)` splits each WBS task's qty across project months, in proportion to working days inside the task's window. Manual per-month overrides are stored in `distribution` (`Master Plan Distribution`: `task_id`, `month` = `"YYYY-MM"`, `qty`). Non-overridden months receive the remainder only when `auto_distribute=1`. The last auto month absorbs rounding. Months are grouped into "seasons" of `season_length_months`. `validate()` (and the JS) **throws if a task's distributed qty exceeds its contract qty**. Rows also carry the "summary parent" (lowest group task above the leaf) for grouping, via `_task_summary_parents`.
4. **Cost Distribution** / **S Curve**: rendered client-side from the same distribution payload (HTML fields only). `planning_year` scopes the view.
5. **Resource tabs**: Doz / Exc / Grader / Loader / DT / Equipment Requirement / Crew Formation / Fuel / Manpower / Material.
   - The state is a JSON blob in `resource_plan_data`. It is written by `save_resource_plan_state` with `db.set_value` (no `modified` bump) and debounced from JS.
   - Machine tabs are mirrored into child tables `resource_{doz,exc,grader,loader}_tasks` (`Master Plan Machine Task`) and `resource_dt_tasks` (`Master Plan DT Task`, with haul-cycle fields).
   - `get_resource_plan_seed` seeds rows from each task's CBD. It maps a machinery `type` to a tab by keyword (`MACHINE_KEYWORDS`) and adds CBD materials.
   - `compute_resource_plan` computes the numbers per month:
     - Machine tabs: `machines = workload ÷ (hourly_output × hours_day × working_days)`. Dump trucks use a cycle-time formula with loose factor, efficiency and availability.
     - Equipment rows pull from tab totals, tab rows or other equipment rows (iterated 4 passes to resolve references).
     - Fuel = equipment count × L/hr × hours × days (tanker = 13,000 L).
     - Manpower and Material are derived from equipment or workload, with manual cell overrides.
6. **CPM**: `compute_schedule` runs forward/backward passes on a working-day axis (FS/SS/FF/SF, lag/lead) and returns ES/EF/LS/LF, floats and the critical path. With `write_back=1` it sets `Task.exp_start_date`/`exp_end_date`. The JS still binds `Activity Sequencing` events and `run_schedule`/`get_task`, but **Master Plan JSON no longer has those fields** (sequencing UI lives on Operational Plan). Treat those handlers as dormant.

Known quirk: `amended_from` appears twice in `master_plan.json` (also in Weekly and Monthly Plan). Leave it alone unless you are deliberately cleaning the JSON.

### Operational Plan (yearly)

The JSON is rich: yearly task list (`Operational Plan Detail`), calendar, `tasks_workload_distribution` with month columns `jan`…`dec`, cashflow, activity sequencing plus critical path, and machinery/manpower/material scheduling and distribution tables.

**`operational_plan.py` and `.js` are empty stubs.** The yearly logic has not been (re)written yet. The Monthly Plan reads `op.tasks_workload_distribution`, `op.holiday` and `op.master_plan_name` directly, so those tables must be populated for the levels below to work.

### Monthly Plan

`get_monthly_plan_data(operational_plan, start_date, end_date)` reads that month's column (`MONTH_FIELDS[month]`) from the Operational Plan distribution. It spreads the quantity evenly over working days (`spread_over_days`, drift on the last day), groups the days into 7-day `week_blocks` and returns:

- `detail` → `monthly_plan_detail`
- `workload` → `weekly_task_workload` (`week_1..n`)
- `cashflow` → `weekly_task_cashflow`
- a calendar

Machinery, manpower and material use `Task *Scheduling` and `Weekly * Workload/Cashflow` tables. `master_plan` is a **Data** field here, not a Link.

### Weekly Plan

Header: `project`, `week` (Week 1–6), `start_date`/`end_date`, `working_hour_per_day`; `client` / `consultant` come from the project (`_set_client`).

- **Holidays**: a new plan (empty table) gets the holidays of the Holiday List (`holiday_list`, else the project's, else the company default; no list → the country's public holidays) **and the Sundays** as `Holidayss` rows (`get_holiday_rows`; form: "Load Holidays & Sundays" under the table, also on a date / list change), and `holidays_from_table = 1`. From then on **only the rows are days off**: deleting a row, a Sunday too, makes it a working day. Plans without the flag keep the old rule (rows + Sunday). The rule lives in `weekly_plan.non_working_days` (server, used by `weekly_progress.week_days` too) and `wp_day_off` (JS).

- **Add Tasks** (form button, and "Add Multiple Tasks" under the Tasks table) opens a picker of the project's pay items (`get_task_picker`: BOQ order, grouped by bill, with done-to-date from submitted Daily Monitoring and what remains). Tick many rows and type each planned qty; rows already in the plan are hidden. Afterwards it offers to load manpower and material from the CBDs.
- Tasks can also be entered one at a time in `weekly_plan_detail` (activity → Task; `activity_name`, `uom`, `quantity` and `rate` are fetched client-side from the Task custom fields; `planned_amount = planned × rate`).
- `validate` rebuilds **every** derived day table (task workload/cashflow, machinery, manpower, material) through `get_weekly_plan_data`, so the form only renders after open/save and calls the server (debounced, `schedule_plan_reload`) only after edits. Don't make refresh/after_save rewrite child tables: it marks the form dirty and races the save.
- **Typed day splits are kept** (`EDITABLE_DAY_TABLES`: task, machinery, manpower, material workload): a row keeps its day cells while its total (planned / qty) is unchanged, and its cashflow row follows in proportion; a changed total gets the even split again. The days may not add up to more than the total: the form trims the edited cell, `validate` throws. `weekly_progress.weekly_targets` reads these typed days (`_typed_days`), so Daily Monitoring and the Progress tab follow them.
- `get_weekly_plan_data(weekly_plan=...)` needs the plan to be saved. It spreads `planned` and `planned_amount` over the window's working days into `daily_task_workload` / `daily_task_cashflow` (`day_1`…`day_7`).
- For equipment, each `daily_task_machinery_scheduling` row gives `equipment_hour = qty_task ÷ standard × utilization`, and those hours are spread over the working days into `daily_machinery_workload` (day cells = hours; cost = hours × rental rate is shown in the HTML footer).
- Manpower and material use `daily_task_{manpower,material}_scheduling` and the `daily_*_workload/cashflow` tables.

Quirks:

- There is **no `monthly_plan` link field** and no `weekly_off` field. Without `holidays_from_table` the code falls back to Sunday through `getattr`.
- The JS registers handlers on a doctype "Weekly Plan Holiday", but the table is `Holidayss`, so those handlers never fire.
- `daily_monitoring.get_project_defaults` reads plan rows through `_project_row`, which asks only for fields the doctype has (dev's DB has a stale `Weekly Plan.monthly_plan` column; servers don't) and returns an empty row for a missing doctype.

### Daily Monitoring (`construction_management/doctype/daily_monitoring`, ~2.4k py / ~3.4k js / 850-line test)

One submittable report per `project` + `report_date`, optionally linked to the four plan levels. Validation:

- the report date must be inside `reporting_from..reporting_to` and inside the linked Weekly Plan window
- every Task link in every child table must belong to `project`
- `daily_structure_income` tasks must be structure items. **Work Type** (Task `custom_report_type`: Normal / Structure, default Normal, fixture) is on every task: Structure items go to Structure Income, Normal ones to Physical Progress. Changing it on a group changes every task under it (`report_type.set_report_type` from the tree, `cascade_on_change` on save) and a new task takes its parent's (`inherit_from_parent`, before_insert). Patch `set_task_work_type` filled existing tasks from the old rule (top-level group subject contains "structure"); the patch syncs fixtures first because patches run before them. The task tree tints Structure rows light amber and has a "Work Type" row action; draft reports move empty rows to their tab on save (`_move_empty_rows_to_their_tab`)
- submitting requires at least one `daily_progress` row

**Work Evaluation is the main input.** On every validate, `_calculate_source_rows` builds from it:

```
Work Evaluation ──► OID ──► Equipment Expense hours (overwritten for plates in OID)
      └──────────► Physical Progress executed_qty (for the tasks it covers)
Sub Work Evaluation ──► Physical Progress (pay item rate) + Sub Expense (subcontract rate); non-pay-item work ──► Sub Income
Daily Cost Report (HR) ──► Manpower;  Stock Entry (Material Issue) ──► Material   (_refresh_daily_cost_rows)
```

- **Work Evaluation** (typed): one row per machine and time slot, with machinery, plate, task, stations, start/end time, OID status (Operational/Idle/Down/Mobilization) plus reason, planned hour, actual qty, standard output and price share. The code computes hours, availability, utilization, expected qty and efficiency.
  - The machinery and plate pick lists show only equipment whose `Equipment Master.location` is the report's project (`machinery_query` / `equipment_query`; the plate sets the machinery through `plate_machinery`). The Plate Number data column is hidden in the grid (the plate link shows it); the HTML table still shows it.
  - **Availability and utilization are per machine**, not per task: `_set_machine_availability` (JS `set_machine_availability`) gives every row of one plate the machine's figures for the day (hours summed, planned = the machine's planned hours). The HTML table shows them as % in one merged cell per machine (`merge.tail_columns`, moved back by `with_hauling_columns` when truck columns are added); the HTML tables list all rows of one machine together (`group_by_machine`) so non-adjacent rows still merge.
  - **Planned hours are per machine** too: every row of a plate carries the machine's planned hours for the day (`_sync_machine_planned_hours`, JS `sync_machine_planned_hours`; the largest wins). Editing one row's planned hour copies it to the plate's other rows, and a row given a plate that already has planned hours takes them. OID `planned_oh` and the HTML grand total count them once per machine; Load Planned Day gives each row the machine's total over its tasks. The HTML table merges the planned hour cell per machine and shows efficiency as %.
  - **Dump trucks** (machinery name contains "dump"): Excel "Basic Eva." D/Truck formula. Start / End Station is the dumping section; the row adds Loading Station, Offset, L+UL time and Capacity (defaults from the activity) and computes Hauling Distance (round trip), Speed (5 / 10 / 15 km/hr) and `standard_output = capacity ÷ (distance ÷ speed + L+UL)` (`_apply_hauling`, JS `apply_hauling`). These fields show only on truck rows, and the HTML table adds the hauling columns only when it has a truck.
  - **Work Operation** (`construction_management/doctype/work_operation`) is one document per pay item (named after the Task). Its **Operations** child table (`Work Operation Item`) splits the pay item into operations (e.g. backfill = Production + Loading + Hauling + Placing), each with a `price_share`, a `standard_output`, the usual `machinery` and a "support" tick (share 0, e.g. roller behind the grader). The shares add up to the unit rate (`validate` throws above it; the form shows the total and what is still to assign), as in the field Excel's operation table. "Get Operations from CBD" fills the table from the CBD machinery lines. Weekly Plan machine rows link the **child row** (`operation` → `Work Operation Item`) through the custom `operation_query`; an operation in use cannot be removed from the table. Work Evaluation rows have **no operation field**: the task decides.
  - The task picker offers **every open pay item of the project**, planned or not, structures included; an unplanned task gets its own Physical Progress row with no planned qty. Switching a row's task resets unit, price share, operation and standard output. A task with quantities in both Work Evaluation and Structure Income counts its revenue twice: `validate` warns (`_double_counted_tasks`).
  - Each machine records only **its own** output on its operation. On a pay item that has operations, the operation of the row's machine type sets `price_share` and the default `standard_output`; a machine type with no operation there keeps its price share. Pay items without operations use the whole unit rate.
  - A task's executed qty = Σ (actual qty × price share) ÷ unit rate (`executed_equivalent_qty`, mirrored in the JS). Without operations that is the plain sum of machine qty.
- **Physical Progress**: `executed_qty` comes from Work Evaluation and `planned_qty` from the seed. Type it in only for tasks that no machine covers.
- **List All Pay Items** (`list_all_pay_items`, default on): every save adds the missing open pay items in BOQ order (`_fill_all_pay_items`), as in the Excel: structure items to Structure Income, the rest to Physical Progress, so Detail Revenue and Plan vs Accomplishment show every bill. It also adds every machine (Equipment Expense) and material with history in earlier submitted reports (`_fill_previous_resources` / `_previous_resource_rows`: details, rental rates, unit price, last closing balance as previous balance), and Load Planned Day brings them too. Work Evaluation is never filled. Task values are read in one query (`_task_values`). Structure Income previous / to date come from earlier submitted reports (DM-5, `_with_previous`).
- **Task tree in the HTML tables**: Physical Progress, Structure Income (+ Sub) and Detail Revenue show their rows in BOQ order under indented bill / section headings (`with_task_tree`, from the `lft` and group `path` that `get_task_options` returns per pay item); with List All Pay Items every group of the table's part of the tree gets its heading, also an empty one (`get_task_groups`). S.No. counts only pay items (`__seq`). The grids keep the plain rows.
- **Fuel**: unit Litre; `reading_type` Hour (engine hours, standard Lit/Hr, expected = standard × hours) or Km (Light Vehicle / Trucks, standard Km/Lit, expected = km ÷ standard). Discrepancy % = (actual − expected litres) ÷ expected for both, so over-use is positive. The previous reading, reading type, standard rate and unit price carry over from the plate's last submitted report; an Hour row without readings takes the OID operating hours (`_fill_fuel_defaults`). "Fuel Evaluation" HTML = Excel "Fuel Eva".
- **Sub Work Evaluation**: `machinery` and `plate_number` are typed (the subcontractor's own machines); the Equipment Master link `plate_no` is hidden. `price_share` (label "Subcontract Rate") is **what we pay**; `revenue_rate` (read-only) is what the client pays = the pay item's unit rate, or the share of the operation whose machinery matches the typed machine name (`sub_revenue_rate`). A row on a pay item adds Σ qty × revenue rate ÷ unit rate to that task's Physical Progress `executed_qty` (so it is in Detail Revenue like our own machines) and Σ qty × subcontract rate to **Sub Expense** (`_build_sub_expense_from_sub_work_evaluation`, rows `source_row = "sub_work_evaluation"`, per subcontractor + activity, qty-weighted rate; typed fuel deductions / remarks and typed rows are kept) → Detail Expense 10.1. Only rows **without** a task go to Sub Income (Bill 8), whose rate is typed there. Python and JS mirror each other.
- **RCP Production tab** (Excel "RCP Prodn." / "Pipe Pro. Sum"): `daily_rcp_production` (per pipe type: this day, unit rate → amount, std cement = this day × `cement_factor`, discrepancy = actual ÷ std), `daily_steel_cage` (per pipe type and Inner / Outer, keyed `row_key`; rebar Ø8 / Ø6 the same way) and the derived `pipe_summary` (expected, previous, this period, to date, remaining; every pipe type produced so far). Previous comes from earlier submitted reports; total qty, rate and factors carry over (`_calculate_rcp_production`; JS `calc_rcp_row` / `calc_steel_cage_row`).
- **OID**: grouped by plate from Work Evaluation. Only payable idle and remarks are kept from what was typed.
- **Equipment Expense**: OID hours are copied in. Rental rates (op/idle) and the equipment details are typed. A plate with no Work Evaluation row stays fully manual.
- **Manpower / Material**: rows from the Daily Cost Report and Stock Entries are merged in on every save (`_merge_cost_rows`, keyed by labor; item_code or material). A matched row keeps what the source doesn't bring (planned qty, standard consumption, overtime, pension). Overtime, pension, balances and standard consumption are typed.
- **Typed only**: Structure Income (+ Sub; Bill 6/7), Sub Work Evaluation, Fuel ("Copy Equipment to Fuel" copies the plates), Service, Subcontract, St Sub Expense, Sub Expense (apart from the rows from Sub Work Evaluation), Issues, certified amounts (Payment vs Accomplishment), price adjustment % (Plan vs Accomplishment).

**Derived tabs** (read-only, rebuilt on every validate by `_run_calculations`): Detail Revenue, Detail Expense, Income Expense Summary, Plan vs Accomplishment, Totals, DR Summary.

- **DR Summary** = the Excel "DR Summery" sheet, built **on the server only**: `dr_summary_report(doc)` (machine blocks from `dr_summary_blocks` with operator from `Equipment Master.operators_name`; crew material / manpower utilization from Structure Income rows with standards from the task's CBD: material qty per unit, `hourly_output_mp ÷ Σ no` per man-hour; structure activities = `pipe_summary`; income and expense for the main contractor from Detail Expense groups, manpower split Direct 1.1 / Indirect 1.2; the per-person manpower cost lives on the Manpower Cost / Indirect / Direct Manpower tabs, not here) rendered by the template `construction_management/templates/dr_summary.html`. The tab calls `get_dr_summary_html` with the form's current values (debounced) and has a Print button (submitted: the print format; draft: prints the tab, as the site forbids draft prints). The old `dr_*` total fields are hidden but still computed.
- **Print format "Daily Report Summary"** (`construction_management/print_format/daily_report_summary/`, A4 landscape) includes the same template and adds the letter head and signatures (`dr_summary_report` is under `jinja.methods` in `hooks.py`). Daily Monitoring has a `company` (from the project) for the letter head, which fails without one.
- **Tabs follow the field Excel's sheet order and tab colours** (`field_order` in `daily_monitoring.json`: Project Detail = "Pro.Info", Plan vs Accom., Paym. vs Accom., Inco. Exp. Summ., Detail Expense, Detail Revenue, Work Evaluation = "WE-CL", … Issues, then Totals). The colours are `DM_TAB_COLORS` in the JS (CSS on `#daily-monitoring-<tab>-tab`). Keep both when adding a tab.
- **Project Detail tab** = the Excel "Pro.Info" sheet: `project_detail_report(doc)` + template `templates/project_detail.html` (project / contract information, performance overview from the Income Expense Summary Total row with ratios vs the original contract, next working day's planned amount of the Weekly Plan, time status, advance and payment status from the latest submitted IPC up to the report date, accomplishment vs time). Tab via `get_project_detail_html` (rendered with the DR Summary), print format **"Project Detail"** (A4 portrait, letter head, signatures; drafts print the tab). **Time Status** header fields (`commencement_date`, `completion_date`, original / extension / revised duration, `elapsed_days` = report date − commencement as in the Excel, `remaining_days`, `time_elapsed_pct` of the revised duration) are set in `validate` by `_set_time_status` from the Contract Time Detail, else the Project.
- `set_html_content` (JS) shows finished HTML as is: it overrides the HTML control's `get_content`, because Frappe's `ControlHTML.refresh_input` runs `df.options` through the microtemplate engine, which cannot compile HTML with several single quotes ("Error in Template" in the console).
- Daily Cost Report fetch: absent employees count 0 and half days 0.5 in the manpower quantity.
- **Manpower Cost tab** = Excel "ManPower Cost Report" (`manpower_cost_report`, template `templates/manpower_cost.html`, JS `render_manpower_cost`, only re-fetched when the manpower rows change): TOTAL MANPOWER EXPENSE, 1 Permanent / 2 Temporary Employees, each 1.1 / 1.2 (2.1 / 2.2) Direct / Indirect with A Salary with pension, B Over Time, C Incentive. Permanent (Employee) = 1.2 Indirect, daily labour = 2.1 Direct. This period = the report's manpower rows (equals Detail Expense), the overtime part from the Daily Cost Report (`_dcr_overtime_by_kind`); previous = earlier submitted reports (their overtime from the DCRs of those dates). The `daily_manpower` grid stays below for typed rows.
- **Indirect Manpower / Direct Manpower tabs** (Excel "Perm-staff" / "Fixed Term employess"): one row per person from the submitted Daily Cost Reports of the report date (`manpower_payroll`, template `construction_management/templates/manpower_payroll.html`, styled by `DM_TABLE_CSS`). Permanent employees (`Employee`) = indirect, grouped by `Employee.department`, with monthly salary, the five allowances, daily / hourly salary, overtime hours and amount, daily allowances, per diem and daily gross; daily labour = direct, grouped by title. Totals per group and for the day equal the Manpower Cost tab. HTML only (nothing stored); JS `render_manpower_payroll` reloads on open, project / date change and save.

- "Previous" / "to-date" values come from `_previous_values()`: a SQL sum over **submitted** Daily Monitoring docs of the same project with an earlier `report_date`, keyed by task / plate_no / labor / material / description. Ordering by `report_date` matters. Backdating a report changes later ones only when they are re-saved.
- Seeding:
  - **Load Planned Day** → `get_daily_seed(weekly_plan, report_date)`, from `weekly_progress.weekly_targets`:
    - Physical Progress gets `planned_qty` per task.
    - Work Evaluation gets one Operational row per machine and task (`work_items`), with the day's `planned_hour`, the `operation` (from the Weekly Plan machine row, else matched by machine type), its `standard_output` and `price_share` (the whole task rate when the pay item has no operations). The site adds the times, status and actual qty.
    - Work Evaluation rows are **merged**, not replaced (`merge_planned_machines`, keyed by task + machinery + plate): a matching row only gets the plan fields (`EVALUATION_PLAN_FIELDS`), so typed times, OID status, stations and actual qty survive; rows the site added stay. **Get Machines from Weekly Plan** (Plan menu and the Work Evaluation grid) runs only this part of the seed.
    - Equipment Expense gets only the machine and its rental rate.
    - Manpower and material get `planned_qty` (plus a default daily salary or unit price for new rows), merged into the existing rows. The seed never writes actuals.
  - **Fetch Daily Costs** → `get_daily_costs` pulls manpower from submitted `Daily Cost Report`s and material from submitted `Stock Entry`s for that date. Manual rows are kept.
  - `find_weekly_plan_for_date` auto-resolves the plan.
  - Equipment rows resolve `Equipment Master` by name, plate or sub-category and guess the `Machinery` / equipment group from keywords.
- Deleted Sub Income rows are remembered in `sub_income_deleted_rows` so they are not regenerated. "Rebuild Sub Income" clears that list.
- **Row formulas exist in both Python and JS** (`calculate_source_rows` in the JS) so the form updates live. When you change a formula, change both and update `test_daily_monitoring.py`.

### Weekly Plan ↔ Daily Monitoring (`construction_management/weekly_progress.py`)

- `weekly_targets(wp)` is the single source of planned values per working day: each task, equipment line (keyed by plate no., else Machinery type), manpower type and material is spread over the window's working days with `spread_over_days`, so the days always add up to the weekly plan.
- Daily Monitoring "Load Planned Day" and the Weekly Plan **Progress** tab (`wp_progress_html`, `get_weekly_progress`) both use it. Actuals come from the Daily Monitoring reports linked through `weekly_plan` (draft and submitted, not cancelled): `executed_qty`/`executed_amount`, `actual_oh`/`total_rental_expense`, manpower `quantity`/`this_period_expense`, material `consumed_qty`/`consumption_amount`.
- Script Report **Weekly Plan vs Actual** (`construction_management/report/weekly_plan_vs_actual`) shows the same data per day, with filters for section and day columns.
- Manpower planned cost comes from the plan (hours × rate) while actual cost is headcount × daily salary, so their variance mixes two measures.

### Interim Payment Certificate (`contract_administration/doctype/interim_payment_certificate`)

The monthly certificate to the client, modelled on the Engineer's IPC workbook (bill sheets → BOQ Summary → Summary of Bills → Certificate). It is submittable, one per project and period, and numbered `ipc_no` per project.

- **Pay items** (`IPC Item`): "Get Quantities from Daily Monitoring" (`get_items`) lists the BOQ leaf tasks in tree order.
  - The bill is the top-level group task.
  - `previous_qty` is the previous **submitted** IPC's to-date qty.
  - `dm_qty` is Σ Physical Progress `executed_qty` of the **submitted** Daily Monitoring reports in the period (`daily_monitoring_qty`). With **Include Draft Reports** ticked, drafts count too (never cancelled ones); Get Quantities and Submit then list the drafts used.
  - `this_qty` starts from `dm_qty` and is **editable**, because the Engineer certifies the measured qty.
- **Measurement** (`IPC Measurement`): back-up rows per pay item (stations, side, No. × L × W × D × factor, or a typed qty). When a pay item has rows, their sum replaces its `this_qty` (`measured = 1`).
- **Contract terms live on the IPC**: VAT %, retention %, contingency %, advance %, advance repayment %. The typed this-period additions and deductions are variations, price adjustment, advance paid, retention release, overtime, withheld / released, material on site / recovery, and other.
- **Derived on save**:
  - `bill_summary` (`IPC Bill Summary`).
  - `summary_lines` (`IPC Summary Line`, codes A…N with previous / this / to date; previous = the previous IPC's to-date). The chain: A work done, F variations, H price adjustment, G = A + F + H, J VAT, K, L advance, M repayment (repayment % × A, capped at the advance still open), O retention (% of G), P release, U overtime, W/X withheld/released, Y/Z material on site, Q other, T total due incl. VAT, N excl. VAT.
  - `amount_in_words`.
- **Print format** "Interim Payment Certificate" (`contract_administration/print_format/interim_payment_certificate/*.html`, Jinja): Certificate (payment summary, amount due in words, signatures), Summary of Bills, Detailed Statement of Work Done (pay items per bill), Measurement Back-up. Drafts print a "DRAFT – not certified" banner. `company` (from the Project) is there for the letter head: the site's default letter head "Company Letterhead Report" calls `frappe._dict()` when a document has no company, which the print sandbox blocks.
- **Print format "IPC Certificate Sheet"** (`print_format/ipc_certificate_sheet/`): the one-page bilingual (Amharic / English) certificate of the workbook's "Certficate" sheet. It is cumulative: work to date after PA + additions − deductions (previous payments included), which equals this IPC's N. The register of earlier certificates comes from `frappe.get_all` in the template.
- **Both IPC prints follow the KLC print style** used by the site's own formats (GRV, Subcontract Payment …): the template emits `{{ letter_head }}` itself, the body is Times New Roman with black bordered Amharic/English tables, and a Prepared / Checked / Approved block shows each user's `attach_signature`. The KLC letter head ("Primary") takes the title and document no. from the **Header Setting** row for the doctype; the IPC's `letter_head` comes from the company's default letter head.
- **Rules**: an earlier draft IPC must be submitted first, periods may not overlap a submitted IPC, and an IPC cannot be cancelled while a later submitted one exists.
- **Feedback**: Daily Monitoring's Payment vs Accomplishment takes the certified previous / this / to-date per bill from the latest submitted IPC ending on or before the report date (`_ipc_certified_by_bill`, mapped through Detail Revenue's bill). Typed certified values are used only when there is no IPC.

### Monitoring & Evaluation module (separate, Timesheet-based)

Do not confuse **Weekly Action Plan** with the planning-chain Weekly Plan.

- Weekly Action Plan (`action_plan_items`, material/manpower/equipment/misc/subcontractor tables, overhead %, projected profit) generates Timesheets (`create_timesheets_from_wap`) and daily summaries.
- Daily Resource Report and Equipment Expense Report record actual cost and revenue.
- Timesheet submit feeds the Task to-date qty/amount (see `task_hooks`).

## Conventions & gotchas

- **Indent with tabs** in Python and JS. Wrap user-facing strings in `_()` / `__()`.
- Doctype changes: edit through the Desk (developer mode) or edit the JSON and then `bench migrate`. Keep `field_order` consistent. Child-table doctypes are named exactly as used in code; note the odd names `Holidayss`, `Weeekly Material Cashflow`, `Operational no working Days`.
- Heavy UIs are hand-built HTML tables in `HTML` fields, rendered from server payloads. Daily Monitoring's tables share one stylesheet (`DM_TABLE_CSS`, classes `dm-card` / `dm-table` / `dm-section` …, desk CSS variables for dark mode): add classes there, not inline styles. Big JS files are wrapped in an IIFE with a `NS` constant. Keep new code inside that pattern.
- **Equipment is shown by plate number.** `plate_no` fields store the `Equipment Master` record name (e.g. `HMBD-0001`), but the UI shows its `plate_number` (the doctype's title field): grids do this through the link title, the HTML tables through `plate_label` / `PLATE_FIELD` (Daily Monitoring) and `wp_plate_label` (Weekly Plan), and server labels through `weekly_progress.plate_numbers`. Fall back to the record name when the plate is empty.
- Client payloads arrive as JSON strings. Parse them with `frappe.parse_json` or the local `_json_arg`. Always use `flt`/`cint`.
- Distribution month keys are `"YYYY-MM"`. The yearly working-day rows use string fieldnames `"1"`…`"12"`. The Operational Plan uses `jan`…`dec`.
- **Workspaces:** the hub "Construction Management" follows the workflow (BOQ & Estimating → Planning → Site Monitoring → Payment, plus Resource Masters, Parties, ERPNext Links); Bid, Contract Administration (Client Payments / Subcontracts / …) and Monitoring and Evaluation are its children. Add new doctypes and reports there, in `workspace_builder.py`.
- **Workspaces, number cards, dashboards and charts are regenerated by `dashboard_fixtures.setup_all` on every migrate.** A Number Card is named by its **label** on insert: keep `name` and `label` equal (`_upsert_number_card` throws otherwise; a mismatch broke `install-app` on a fresh site). Edit `dashboard_fixtures.py` / `workspace_builder.py`, not the exported JSON (migrate rewrites those files, which is why they often show as modified).
- `hooks.py` has no `doctype_js` (Project and Timesheet have no client scripts here); only `task_tree.js` is shipped.
- Big form scripts are one IIFE: keep **every** `frappe.ui.form.on` inside it, or handlers lose access to its helpers. Handlers on shared child doctypes (`Holidayss`, `Activity Sequencing`, …) fire on every form that uses the table once the script has loaded, so guard them with `if (frm.doctype !== "…") return;`.
- **Never import every module of the app** (e.g. to lint): files in `scripts/` are data loaders; keep them free of import-time side effects.
- `scripts/` are site-specific data loaders (Furi Hanna Road on `klc`). Do not run them on other sites.
