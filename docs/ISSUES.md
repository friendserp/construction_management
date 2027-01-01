# Modification tracker

Things to fix or adjust in `construction_management`, found by reading the code and checking live data on site `klc` (2026-12-12).
See `CLAUDE.md` for how the modules fit together.

Status: `[ ]` open · `[x]` done. IDs are stable; reference them in commits (e.g. `fix(WP-2): ...`).

**Priority**
- **P0**: produces wrong numbers or silently destroys data
- **P1**: breaks the Master → Weekly → Daily flow
- **P2**: robustness, validation, performance
- **P3**: cleanup

---

## Snapshot of live data (klc)

| Check | Result |
|---|---|
| Master Plans | 5, all for *Furi Hanna Road*, all draft. No way to tell which one is "the" plan |
| Operational Plan / Monthly Plan | 2 / **0** |
| Weekly Plans | 1: `WP-00001`, 2027-01-04 → 2027-01-11, **8 days** (only 7 day columns exist) |
| Daily Monitoring | 5, all draft, **none linked to a Weekly Plan**, **2 reports for 2026-11-26** |
| Submitted documents anywhere in the chain | **0**, so every "previous / to-date" value in Daily Monitoring is 0 |
| Leaf tasks | 425: 157 without `exp_start_date`, **397 without a Cost Break Down** |

---

## Cross-cutting / setup

- [ ] **X-1 (P0)** Task, Project and Timesheet custom fields live only in the `klc` database. `hooks.py` declares fixtures, but there is no `fixtures/` folder. **Fix:** `bench --site klc export-fixtures --app construction_management` and commit the result.
- [ ] **X-2 (P0)** ERPNext core `task.json` was edited by hand. The four BOQ fields were added and the `subject` field **lost its `fieldtype`**. **Fix:** after X-1, `git checkout erpnext/projects/doctype/task/task.json` in the erpnext repo and rely on the fixtures.
- [x] **X-3 (P1)** `hooks.py` → `doctype_js` lists `public/js/project.js` and `public/js/timesheet.js`, which don't exist. Remove the entries or create the files. ✅ 2026-12-13: entries removed from `hooks.py`.
- [ ] **X-4 (P1)** Cost Break Down totals are calculated only in `cost_break_down.js`, so a CBD created by script or import has no totals. **Fix:** port `calculate_all` and the row formulas to `CostBreakDown.validate()`.
- [x] **X-5 (P2)** Some `fetch_from` fields point at fields that no longer exist on Machinery, Manpower or Material: `machinery_name`, `total_hourly_cost`, `indexed_hourly_cost`, `total_cost`, `is_major_*`. **Fix:** either add a rate field to each master (recommended: `hourly_rate` on Machinery, `indexed_hourly_cost` on Manpower, `unit_price` on Material) or remove the fetches. ✅ 2026-12-13: fetches repointed where a real field exists (`Task Machinery Table.type ← id_mac.type`, `Standard Output.machinery_name ← machinery_id.type`); the rest removed, and rental rate / unit price are now typed (no master holds them). Also fixed: `Activity Sequencing.duration ← custom_task_duration_in_hour`, `Bid Task.length_of_project ← project.project_length`, `Price Escalation Claim.client ← project.customer` (location fetch removed).
- [ ] **X-6 (P2)** `equipment_and_maintenance` (for `Equipment Master`), `Daily Cost Report`, `Contract Time Detail` and `Project Variation` are used but not declared. Add `equipment_and_maintenance` to `required_apps`, and guard the others with `frappe.db.exists("DocType", ...)`.
- [ ] **X-7 (P2)** There's no "active plan" concept, and downstream code picks the latest record by `creation`. **Fix:** allow one submitted Master Plan per project (validate on submit) and make downstream links point to it explicitly.
- [x] **X-8 (P0) Deleting tasks went in circles.** A Task and its Cost Break Down point at each other, so neither could be deleted first; and deleting a child re-saved its parent, so any problem on the parent blocked the child. ✅ 2026-12-23: `BOQTask.on_trash` unlinks the CBD and only drops the child from the parent's Dependencies; `CostBreakDown.on_trash` clears `Task.cost_break_down`; the tree deletes a group with all its tasks (`delete_task_tree`). Tests: `test_task_tree.py`.
- [x] **X-9 (P1) Task tree: columns misaligned, no amount, no totals, BOQ fields not editable from the tree.** ✅ 2026-12-23: aligned columns with Amount, each group shows the total of its pay items, Add / Edit BOQ Line / Add Multiple take pay item no, unit, qty and unit rate; `custom_contract_amount` = qty × rate (lump sums kept). 2026-12-23: qty, unit rate and amount keep up to 7 decimals (field precision 7, `public/js/boq_decimals.js` shows only the decimals that are not zero, in the tree, form, list and dialogs).

---

## Master Plan

- [x] **MP-1 (P0) Loading tasks rewrites every Task's dates in a forced chain.**
  - What happens: `load_tasks` → `maybe_auto_schedule` → `run_schedule_engine` with `write_back: 1`. `ensure_sequencing` writes into `activity_sequencing`, which is **not a field on Master Plan**. With no edges, `compute_schedule` chains *all* tasks Finish-to-Start in creation order, then writes `exp_start_date`/`exp_end_date` back to every Task.
  - Result: parallel work becomes impossible, and planners' dates are overwritten without warning.
  - **Fix:**
    - Never auto-schedule on load. Make scheduling an explicit button, and default `write_back` to 0 with a confirmation.
    - With no sequencing, keep the existing Task dates instead of chaining.
    - Remove the dormant `Activity Sequencing` handlers, or add the table back on purpose.
  - ✅ Done 2026-12-12: auto-schedule removed from task load and calendar builds; no invented chain without sequencing (tasks keep their own start); `write_back` only when the caller passes `write_back`.

- [x] **MP-2 (P0) `compute_schedule(write_back=1)` doesn't check permissions.** Any logged-in user can rewrite dates on any Task. **Fix:** `frappe.has_permission("Task", "write", task, throw=True)` per task, or require write access on the Master Plan.
  - ✅ Done 2026-12-12: `frappe.has_permission("Task", "write", ..., throw=True)` per task before any write.

- [ ] **MP-3 (P0) Workload distribution is empty unless every month is typed by hand.**
  - The JS always sends `auto_distribute: 0`, so months without a manual override get **0**.
  - The S-curve, cost distribution and every resource tab therefore show nothing for untouched tasks.
  - **Fix:** default to auto-distribution (working-day proportional) with manual overrides on top, and add a "Clear overrides" action.
- [ ] **MP-4 (P1) The distribution is not saved in a form the next level can use.**
  - Only manual overrides are stored (`distribution`). The full month × task matrix exists only in the browser.
  - The Operational Plan, which is meant to take the year's slice, has nothing to read.
  - **Fix:** on save/submit, write the computed matrix to `distribution` (or a new table), and add `get_master_plan_slice(master_plan, year)` for the Operational Plan.
- [ ] **MP-5 (P1) `load_tasks` throws away planning work.** It clears `wbs`, resets the resource-plan JSON and machine tables (`rp_reset_state`) and leaves orphan `distribution` rows. **Fix:** merge instead (update existing rows by `task_id`, add new ones, flag removed ones), and keep resource state for unchanged tasks.
- [ ] **MP-6 (P1) Several WBS columns are never filled:** `series`, `activity_physical_weight`, `productivity`, `predecessor`. Also, `amount` uses `custom_contract_amount`, which may be 0. **Fix:**
  - `amount = qty × rate` as a fallback
  - weight = amount ÷ Σ amount
  - productivity from the Task or its CBD
  - series from the pay-item prefix
- [x] **MP-7 (P1)** `get_project_tasks` sorts by `creation`, but BOQ order is the tree order (`lft`). Sort by `lft`. ✅ 2026-12-13: `get_project_tasks` sorts by `lft`.
- [ ] **MP-8 (P1) Resource plan edits bypass the document lifecycle.** `save_resource_plan_state` uses `db.set_value(update_modified=False)` even on **submitted** plans and without a version entry. **Fix:** block it when `docstatus != 0`, or store resource plans in a separate doctype.
- [ ] **MP-9 (P1) Resource seeding depends on CBDs that mostly don't exist** (397 of 425 tasks). Also, `get_resource_plan_seed` matches machine tabs by keyword in the Machinery name. **Fix:** report which tasks had no CBD, and add a `machine_category` (Doz/Exc/Grader/Loader/DT) Select on Machinery instead of keyword guessing.
- [ ] **MP-10 (P2) CPM silently hides bad input.**
  - Cycles: `_topo_order` falls back to input order instead of raising an error.
  - Tasks running past the project end are clamped to the last day.
  - **Fix:** raise on a cycle (name the tasks) and return a warning list for clamped tasks.
- [ ] **MP-11 (P2) Two weekly-off code paths disagree.** `recompute_working_days` takes the Sundays only from typed rows and ignores `weekly_off`, while `get_monthly_distribution` adds `weekly_off`. Use one rule everywhere.
- [ ] **MP-12 (P2) Default season length differs:** 4 in the JS, 6 in Python. Labels differ too: "1st Season" vs "Season 1". Pick one.
- [ ] **MP-13 (P2) Every form refresh makes two or more server calls** (`recompute_working_days` + `get_monthly_distribution`). Cache them by a hash of the inputs, or only recompute when the inputs change.
- [x] **MP-14 (P3)** `amended_from` is defined twice in the JSON (also in Weekly and Monthly Plan). Remove the duplicate. ✅ 2026-12-13: duplicate removed in Master, Monthly, Operational and Weekly Plan.
- [ ] **MP-15 (P3)** `_distribute_resources` and the `machinery/manpower/material` args are dead: the JS always sends `[]`. Remove them, or wire them up as part of MP-4.

## Operational Plan / Monthly Plan (the missing middle of the chain)

- [ ] **OP-1 (P1) Operational Plan has no code** (empty `.py` and `.js`), but the Monthly Plan depends on its `tasks_workload_distribution`, `holiday` and `master_plan_name`. **Fix:**
  - "Get from Master Plan": copy the selected year's WBS rows, month quantities (`jan`…`dec`), holidays and resource schedules from the submitted Master Plan (needs MP-4).
  - validate that Σ month quantities ≤ contract qty
- [ ] **OP-2 (P1) Monthly Plan has no server validation.** Add these checks:
  - the month falls inside the Operational Plan year
  - only one submitted Monthly Plan per (project, month)
  - `master_plan` is a **Data** field; make it a Link
- [ ] **OP-3 (P1) "Executed" columns are never filled in any plan level:** `up_to_end_of_previous_month_executed`, `this_month_executed`, `to_date_executed`. Fill them from submitted Daily Monitoring progress (see DM-6).

## Weekly Plan

- [x] **WP-1 (P0) Plans longer than 7 days lose data.** `Daily Task Workload` / `Cashflow` only have `day_1…day_7`. `WP-00001` spans 8 days, so day 8's quantity is dropped and Daily Monitoring can't seed day 8. **Fix:** in `validate()`, require `end_date - start_date ≤ 6`, and derive `end_date = start_date + 6` from the dates or the `week` selector.
  - ✅ Done 2026-12-12: `_validate_window` in `validate()` and `get_weekly_plan_data`; the form defaults and clamps End Date to Start + 6. `WP-00001` (8 days) must be shortened before its next save.

- [x] **WP-2 (P0) Editing `planned` reloads stale saved values over the user's edit.**
  - The grid change listener calls `load_weekly_plan(force=true)`. The server reads the **saved** document, so it returns the old `planned` values and overwrites the daily workload.
  - `apply_weekly_calendar` also rebuilds the holiday table from saved rows, which drops unsaved holiday edits.
  - **Fix:** send the current `weekly_plan_detail` and holidays from the form (like the Master Plan does), or recompute only after save.
  - ✅ Done 2026-12-12: the form sends its live detail/holiday/machinery rows; the holiday table is never cleared and rebuilt from the server.

- [x] **WP-3 (P0) Machinery workload holds cost, but Daily Monitoring reads it as hours.**
  - `daily_machinery_workload.day_N` holds **cost** (`equipment_hour × rental_rate` spread over days).
  - `daily_monitoring.get_daily_seed` reads `day_N` as `planned_oh` (hours).
  - **Fix:** store hours per day (`equipment_hour` spread), and show cost separately or compute it.
  - ✅ Done: Daily Monitoring now takes planned operating hours from `weekly_progress.weekly_targets` (equipment hours spread over working days), not from the cost-valued workload table.
- [x] **WP-4 (P1) Manpower and material are never distributed.** `get_weekly_plan_data` builds only task workload/cashflow and machinery. `daily_manpower_workload`, `daily_material_workload` and their cashflows are never filled. The manpower/material scheduling rows have no client calculation either (no `total_cost`, no hours). **Fix:**
  - mirror the machinery logic: qty from the Task resource tables or CBD × planned qty
  - spread that over the working days
- [ ] **WP-5 (P1) The Weekly Plan is disconnected from the Monthly Plan.**
  - There's no `monthly_plan` Link (the JSON field was removed but the DB column remains, and Daily Monitoring still queries it).
  - Tasks are entered by hand, and `planned` isn't checked against the month's week allocation or the remaining contract qty.
  - **Fix:**
    - add a `monthly_plan` Link back
    - "Get from Monthly Plan" fills `weekly_plan_detail` from `weekly_task_workload.week_N`
    - warn when Σ planned > remaining qty
- [ ] **WP-6 (P1) The weekly off is hard-coded to Sunday.** Python reads `wp.weekly_off`, which doesn't exist, so it falls back to Sunday, and the JS hard-codes `weekday === 0`. Add a `weekly_off` field (inherited from the Monthly or Master Plan) and use it in both places.
  - Partly done 2026-12-27: plans loaded from the Holiday List (`holidays_from_table`) take Sundays from the table rows, so a removed Sunday is a working day (`non_working_days` / `wp_day_off`). Plans without the flag still hard-code Sunday.
- [x] **WP-7 (P2)** JS handlers are registered on `"Weekly Plan Holiday"`, but the table doctype is `Holidayss`, so editing holidays never re-renders the calendar. Rename the handler. ✅ 2026-12-13: handlers registered on `Holidayss`, guarded to Weekly Plan forms.
- [ ] **WP-8 (P2)** Weekly Plan `validate()` only fixes holiday totals. Also validate:
  - every task belongs to `project`
  - `planned ≥ 0`
  - no duplicate tasks
  - no overlapping submitted Weekly Plans for the same project
- [ ] **WP-9 (P2)** The `week` (Week 1–6) selector has no effect. Use it to derive the dates inside the Monthly Plan window, or remove it.
- [ ] **WP-10 (P2)** `refresh` triggers `load_weekly_plan` on every load, which is a server round-trip each time. Only load on an explicit action or after save.

### Weekly Plan: manpower & material (detailed review, 2026-12-12)

WP-4 in detail. `weekly_plan.js` and `weekly_plan.py` contain **no code at all** for the six manpower/material tables, so everything below is plain manual entry with no calculation. On klc, all six tables are empty on `WP-00001`. Source data does exist to fill them: task `TASK-2026-00519` has 5 manpower and 1 material rows in its Task resource tables, and CBD `CBD-00053`.

The intended model, from the CBD:
- **Material:** need = planned task qty × consumption per unit of work (`CBD Material.qty`); cost = need × rate.
- **Manpower:** hours = task qty ÷ standard (out/hr) (`hourly_output_mp`); hourly cost = no. of workers × UF × indexed hourly cost; total cost = hourly cost × hours.

**Scheduling tables (`Daily Task Manpower Scheduling`, `Daily Task Material Scheduling`)**
- [x] **WPR-1 (P1) No way to fill them.**
  - There's no "Get resources" action. Rows aren't created from the Task resource tables (`manpower`, `material` on Task) or from the task's CBD when a task is added to `weekly_plan_detail`.
  - Machinery has the same gap, but at least it calculates once filled.
  - **Fix:** add a button that builds rows for every task in `weekly_plan_detail` from the Task tables, falling back to the CBD.
  - ✅ Done: **Resources → Get Manpower & Material** (`get_weekly_resources`) builds the rows from the Task resource tables, falling back to the CBD. Manpower/Material links are resolved by name, and tasks with no data are listed.

- [x] **WPR-2 (P1) No calculations.** Nothing computes `total_hourly_cost`, `total_cost` or the hours, and `task_name`/`job_title`/`item1` aren't fetched when `task_id`, `id_map` or `id_mat` is picked. **Fix:** add client handlers that mirror the machinery ones:
  - manpower: `working_hour = planned ÷ hourly output`, `total_hourly_cost = qty × uf × rental_rate`, `total_cost = total_hourly_cost × working_hour`
  - material: `qty = planned × consumption per unit`, `total_cost = qty × unit_rate`
  - recalculate when the task's `planned` changes (machinery already does this through `qty_task`)
  - ✅ Done: `calc_manpower_row` / `calc_material_row` run in Python on every save and are mirrored in JS. Changing a task's `planned` recalculates its rows. UF blank or 0 counts as 1.

- [x] **WPR-3 (P1) Material has no "consumption per unit" column.** `qty` is ambiguous: it holds either the total quantity or the per-unit rate. Daily Monitoring treats it as per-unit (see WPR-8). **Fix:** add `consumption_per_unit` and keep `qty` as the computed total for the week.
  - ✅ Done: new `consumption_per_unit` field; `qty` is now the read-only weekly total.

- [x] **WPR-4 (P2) Wrong or misleading columns.**
  - `task_duration_in_hour` is labelled **"Duration in days"** in both tables, and is shown in the material grid.
  - `rental_rate` on manpower is labelled "Indexed hourly cost". Rename it to `hourly_rate`, or relabel it consistently.
  - `year` makes no sense in a weekly plan.
  - `working_hour` and `uf` mean nothing for material.
  - Hide or remove these columns and fix the labels.
  - ✅ Done: labels fixed (Standard (out/hr), Hours, Task Qty, Man-hours, Hourly Rate (Indexed), Total Qty (Week)), matching the equipment table; year, uf and working_hour hidden on material; start/end dates hidden; names fetched.

- [x] **WPR-5 (P2) Task picker isn't restricted.** `set_query` limits `task_id` to the week's tasks only for the machinery and workload tables. Manpower and material accept any Task, even from another project. **Fix:** apply the same filter, and validate on the server that every `task_id` is in `weekly_plan_detail` (part of WP-8).
  - ✅ Done: `set_query` on all ten task tables, plus server `_validate_tasks` (tasks in project; resource rows only for the week's tasks).

**Workload / cashflow tables (`Daily Manpower/Material Workload`, `Daily Manpower/Material Cashflow`)**
- [x] **WPR-6 (P1) Never generated.** `get_weekly_plan_data` returns only task workload/cashflow and machinery workload, so the four tables stay empty unless typed day by day. **Fix:** spread over the week's working days with the same `spread_over_days` used for tasks:
  - manpower workload: headcount per working day (`qty × uf`), plus hours
  - manpower cashflow: `total_cost`
  - material workload: `qty`
  - material cashflow: `total_cost`
  - ✅ Done: rebuilt on every save (`_rebuild_resource_distribution`) and live in the form. Manpower = the planned No. of Workers split over the working days like material and equipment (days always sum to the planned qty; 0 on days off), rate = hourly × h/day; the Daily Manpower Cashflow table is hidden and cost per day is shown in the Manpower Summary HTML.

- [x] **WPR-7 (P2) The table shapes don't match each other.**
  - `Daily Material Cashflow` has no `task_name` and no `total_cost`; Manpower Cashflow has `total_cost`.
  - `Daily Manpower Workload` has `rate` but no `total_cost`.
  - Make the four tables consistent: task_id, task_name, resource id/name, unit, total, day_1..7.
  - ✅ Done: added `total_cost` to Daily Manpower Workload, and `task_name` + `total_cost` to Daily Material Cashflow.

- [x] **WPR-9 (P2) No summary view.** Machinery has `wp_equipment_html`; manpower and material have nothing. **Fix:** add `wp_manpower_html` and `wp_material_html` showing daily totals per resource (headcount, hours, qty, cost).
  - ✅ Done: new `wp_manpower_html` / `wp_material_html` summaries (daily headcount or qty and cost per resource).

**How Daily Monitoring reads these tables (`get_daily_seed`)**
- [x] **WPR-8 (P0) Material "standard consumption" is wrong.** `standard_consumption += row.qty` adds up the scheduling `qty`, which is the task's *total* material for the week. Daily Monitoring then computes expected = `standard_consumption × executed_qty`, which overstates expected consumption massively and makes the material variance meaningless. **Fix:** seed `standard_consumption` from the per-unit consumption (WPR-3).
  - ✅ Done: seeded from the per-unit consumption, weighted by planned qty across tasks.

- [x] **WPR-10 (P0) Material unit price is wrong.** It's taken from the workload as `total_cost ÷ day_N qty`, i.e. the week's cost divided by one day's quantity, so it's inflated by roughly the number of working days. **Fix:** use the scheduling `unit_rate` (or the Material/Item price), never a ratio of totals.
  - ✅ Done: unit price = scheduling `unit_rate` (fallback: week cost ÷ week qty).

- [x] **WPR-11 (P0) Manpower hourly rate is used as a daily salary.** `daily_salary = row.rental_rate`, but that column is the *indexed hourly cost*. Daily Monitoring computes gross = daily salary × quantity, so labour cost is understated about 8×. **Fix:** `daily_salary = hourly rate × working hours per day` (from the plan's `working_hour_per_day`, default 8).
  - ✅ Done: daily salary = hourly rate × `working_hour_per_day` (default 8).

- [x] **WPR-12 (P0) Shared resources lose quantities.** Seed rows are keyed by resource (`id_map` / `id_mat`) across all tasks, but `quantity` / `planned_qty` are **assigned** (`entry["quantity"] = planned`), not summed. When two tasks use the same labour type or material that day, only the last task's quantity survives. **Fix:** sum with `+=`, or keep one seed row per (task, resource).
  - ✅ Done: the day's quantities are summed across tasks.

## Daily Monitoring

- [x] **DM-1 (P0) Machinery Evaluation replaces the Physical Progress table.** If any Work Evaluation row has a task, `_build_physical_progress_from_machinery_evaluation` (Python and JS) **rebuilds `daily_progress` from scratch**, which:
  - drops progress rows for tasks not in the evaluation (seeded planned rows, manual entries)
  - uses the machine's **`price_share` as the revenue rate** instead of the task unit rate, so revenue is understated
  - **Fix:**
    - merge into existing rows by task (add executed qty, keep planned)
    - always take the rate from the Task (`custom_unit_rate`)
  - ✅ Done 2026-12-12: merged by task (Python and JS); other rows, planned qty and rate kept; new rows take the Task unit rate. Behavior change: revenue now uses the task rate, not `price_share`.
  - ~~2026-12-12 (follow-up): largest machine total per task~~ — replaced by XL-1 (operations, Σ qty × price share ÷ rate).

- [x] **DM-2 (P0) "Previous" values freeze at first save.**
  - `previous_executed_qty`, the equipment/fuel/manpower/material/service "previous" fields, and others are only filled when empty (`in (None, "")`). Once saved as 0 or any value, they never refresh, even if an earlier report is submitted or corrected later.
  - **Fix:** always recompute "previous" values on validate for drafts. Freeze them only on submit.
  - ✅ Done 2026-12-12: `_refresh_previous()` recomputes on every draft save and at submit, then freezes. Manpower `qty_previous` is now summed too.

- [ ] **DM-3 (P0) "Previous" mixes two sources.** Progress falls back to `Task.custom_todate_exexuted_qty` (from Timesheets) when there are no submitted reports, then switches to summing Daily Monitoring once one is submitted. That double-counts or jumps. **Fix:** choose one source of truth. Recommended: Daily Monitoring itself, with an optional "opening executed qty" per task for the start of the project.
- [x] **DM-4 (P0) Duplicate reports for the same day are allowed** (two exist for 2026-11-26), which double-counts "previous" values once both are submitted. **Fix:** validate one non-cancelled report per (project, report_date), or per (project, report_date, shift) if both shifts are real.
  - ✅ Done 2026-12-12: `_validate_unique_report()`, one report per project/date/shift (Both clashes with anything). `DM-00005` and `DM-00006` (both 26 Nov, Day) must be merged or one deleted.

- [x] **DM-5 (P0) Structure income has no history.** Structure Income and Sub rows always use `previous = 0`, `to_date = today`. Apply `_previous_values` to them as well, keyed by task.
  - ✅ Done 2026-12-27: Detail Revenue takes previous qty / amount of Structure Income and Sub from earlier submitted reports (`_with_previous`).
- [ ] **DM-6 (P1) Submitting a report doesn't feed back to the plans.** `on_submit` only sets the status, so Task to-date qty, the Weekly Plan's executed columns and the Master Plan's `executed_qty` never see site progress. **Fix:** on submit and cancel, recompute `Task.custom_todate_exexuted_qty` / `custom_todate_executed_amount` from submitted Daily Monitoring (and Timesheets if they are kept). Resolve DM-3 first.
- [x] **DM-7 (P1) Seeding can produce rows that can't be saved.** `get_daily_seed` falls back to `plate_no = Machinery name` when there's no matching Equipment Master, but `validate` requires the plate to exist in Equipment Master, so the save fails. It also reads `row.working_hour` from Daily Task Machinery Scheduling (no such field; always 0). **Fix:** leave `plate_no` empty with a warning, and use `equipment_hour`.
  - ✅ Done: planned hours come from `equipment_hour`; the plate is the planned one, else looked up in Equipment Master by type. If none is found the row stays without a plate and the save asks for one.
  - Since 2026-12-12 the seed fills **Work Evaluation** (one row per machine and task with planned hours), not Equipment Expense hours; Equipment Expense gets only the machine and rental rate, and its hours follow from OID.
- [ ] **DM-8 (P1) Reports aren't linked to the plan they report against.** None of the 5 reports have a `weekly_plan`, so Plan vs Accomplishment has no plan. **Fix:** require `weekly_plan` (or resolve it automatically via `find_weekly_plan_for_date`) before Load Planned Day / submit, and show a clear banner when none covers the date.
- [ ] **DM-9 (P1) Income/expense summary drops expense when there is no income.** Expense is split across bills by revenue share. With zero income, the share is 0 for every bill, so the summary **total expense is 0** while Detail Expense shows the cost. **Fix:** add an "Unallocated" row, or compute the summary total from `_detail_expense_total` directly.
- [ ] **DM-10 (P1) The "plan" columns aren't plans.** In the income/expense summary, `previous_plan_amount` = previous **executed** qty × rate. Use previous planned qty (sum of earlier reports' `planned_qty`).
- [ ] **DM-11 (P1) Hard-coded bill numbers.** Structure Income is always "Bill 6", Structure Sub "Bill 7", and Sub Income "Bill 8". This collides with real BOQ bills that carry the same numbers. **Fix:** derive the bill from the task's top-level group or `custom_pay_item_no`, and use separate labels such as "Sub Income" for non-BOQ revenue.
- [ ] **DM-12 (P2) Expense categories come from free-text matching.** Direct/indirect and own/rental are guessed by searching text (`"indirect"`, `"rental"`, `"lubricant"`, `"spare"`…) across description and remarks. Use the explicit fields (`use_type`, `ownership`, material category) and fall back to text only when they are empty.
- [ ] **DM-13 (P2)** The overhead is a hard-coded **11 %**, in both Python and JS. Make it a field (default 11) on Daily Monitoring or a settings doctype.
- [ ] **DM-14 (P2) All calculations are duplicated in JS** (`calc_*` / `build_*`, ~2,000 lines), so every formula change has to be made twice and they drift apart. **Fix:**
  - add a whitelisted `preview(doc)` that runs `_run_calculations` on a doc and returns it
  - have the form call that method (debounced) instead of repeating the formulas
  - keep only lightweight row-level JS for instant feedback
- [ ] **DM-15 (P2) Overtime pay may ignore headcount.** Manpower overtime = hours × factor × daily salary ÷ 8 and is **not multiplied by quantity**, while salary and pension are. Confirm whether the overtime fields are total or per-person hours, then label or fix accordingly.
- [ ] **DM-16 (P2) N+1 queries.** `_calculate_source_rows` and `_prepare_*` run one `frappe.db.get_value` per row. `_machinery_for_text` loads every Machinery name per equipment row. Batch-fetch Task and Machinery data once per validate.
- [ ] **DM-17 (P3)** The `status` Select duplicates `docstatus`. Keep it only for list views, or drop it.

---

## Daily Monitoring vs the field Excel daily report (XL)

Reference: the contractor's working daily report workbook "DR-Oblo Dermi (July 17, 2021).xlsx" (54 sheets). Its chain is:

```
WE-CL (own) / WE-Tamirat, WE-Biyafi (subcontractors) ──► OID ──► Equipment Exp.      Fuel Eva ──► Fuel. Exp.
WE-CL activity totals (SUMIF) + Str. Income Amt. + RCP / Pipe / Slab sheets ──► Physical P.Report ──► Financial P.Report ──► Detail Revenue
ManPower (Perm-/Tem- payroll) + Material + Service + Equipment Exp. + Fuel Exp. + Sub Contractor ──► Detail Expense
Detail Revenue + Detail Expense + Sub Income + price adjustment ──► Inco. Exp. Summ. ──► Plan vs Accom., Paym. vs Accom.
```

What already matches: Work Evaluation hours by status and reason code, the OID buckets, the Equipment Expense formula ((OH + Mob) × op rate + payable idle × idle rate), Fuel (engine hours vs standard rate), the Material cost report (balance, consumed × price), the Detail Expense structure and categories, Payment vs Accomplishment (certified typed, variance), Sub Income (qty × rate), previous / to-date logic.

- [x] **XL-1 (P0) Executed qty and revenue per operation, not per machine fleet.** In the Excel a BOQ item is split into operation sub-items (e.g. backfill: Production 48.51, Loading 7.38, Hauling 66.11, Placing 73 = BOQ rate 195). Each machine records only **its own** output on its operation. The sub-item qty is the **sum** over all machines doing that operation (two dozers excavating, three trucks hauling). Support machines (roller on "Capping Compaction") record 0. Revenue = Σ qty × operation rate, and Detail Revenue shows the BOQ item as amount ÷ BOQ rate.
  - ✅ Done 2026-12-12: new doctype **Work Operation**, one per pay item, with an Operations child table `Work Operation Item` (operation, price share, standard output, usual machinery, support flag; shares ≤ unit rate; operations in use cannot be removed). Work Evaluation and Weekly Plan machine rows link an `operation` (auto-picked by machine type); executed qty = Σ actual qty × price share ÷ unit rate (Python + JS); the fleet split by rental cost is gone. "Get Operations from CBD" fills the table from the CBD machinery lines. Sub Work Evaluation still uses one price per subcontractor row.
- [x] **XL-2 (P1) Price share and standard output come from one table per activity (operation).** The Excel looks both up from the activity name (e.g. "Hard rock Excavation after blasting": 46.49 ETB, 80 m³/h), independent of machine type. Ours: price share defaults to the full task unit rate on every machine row (WE amounts overstate revenue), and standard output is typed or seeded. ✅ 2026-12-12: covered by Work Operation (per pay item rather than one global activity list, since the shares must add up to each pay item's rate).
- [ ] **XL-3 (P1) Payable idle uses the 8-hour rule.** Excel: payable idle = max(0, 8 − (OH + Down + OP idle + WC idle + Mob)), so operator (OP) and weather (WC) idle are never payable and idle only tops a machine up to 8 h. Ours: payable idle defaults to **all** idle hours.
- [ ] **XL-4 (P1) Income Expense Summary layout.** Excel: an **income** block by bill plus "From Price Adjustment", "From Other Sources" and "From Sub-contractor", and an **expense** block by category (Manpower direct/indirect, Equipment own/rental, Fuel, Lubricant, Material, Spare part, Consultancy, Senior staff, Misc., Sub-contractor, Overhead). Each block has planned vs executed for previous / this / to-date, then total profit and KPIs (planned/actual income vs contract, planned/actual profit %). Ours: one row per bill with the expense **allocated by revenue share** (not in the Excel), and "plan" = previous executed (DM-10). Planned expense needs a budget source.
- [ ] **XL-5 (P1) Plan vs Accomplishment.** Excel:
  - a summary of planned / accomplished amount and actual / planned expense for previous, this and to-date
  - an "Unaccomplished items" list per bill (to-date planned − accomplished, reason, accountability)
  - price escalation per IPC series: P(n) = 0.3 + 0.11·Fn/Fo + 0.11·Bn/Bo + 0.07·Rn/Ro + 0.08·Cn/Co + 0.33·(En/Eo)·(Zo/Zn), from base and current indices (fuel, bitumen, rebar, cement, equipment, currency); adjustment = executed amount × (P(n) − 1)
  - a P&L summary

  Ours: one typed adjustment % per bill.
- [ ] **XL-6 (P1) Structure work.**
  - Excel "Str. Income Amt." records a crew (foreman), activity and location, plus manpower by trade with morning / afternoon hours (giving man-hours) and the executed qty. The unit price share gives income. Standard output per mason-hour gives expected qty and the discrepancy. Material consumed is compared against standard consumption.
  - Its qty feeds the **BOQ pay items** in Physical Progress.
  - Ours keeps structure income on the hard-coded "Bill 6/7" (DM-11), with manpower / material as quantities only.
- [ ] **XL-7 (P1) Overhead base.** The Excel's 11 % excludes item 9 (Miscellaneous); ours includes every leaf.
- [ ] **XL-8 (P1) Subcontractor expense is linked.** "Sub Expense" qty = the "Sub Income" qty of the same line × the subcontractor rate (e.g. earn 89, pay 45 per m³). "St. Sub Expense" qty comes from the structure crews' executed qty. Ours: both typed by hand.
  - ✅ 2027-01-01 (Sub Expense part): Sub Work Evaluation rows on a pay item count in Physical Progress / Detail Revenue at the pay item's rate (or the operation share of the machine type), and qty × the typed Subcontract Rate builds Sub Expense → Detail Expense. Still typed: St. Sub Expense.
- [ ] **XL-9 (P2) Manpower.**
  - The Excel splits Permanent / Temporary × Direct / Indirect, built from payroll sheets per site.
  - Temporary gross = daily salary × qty + overtime, with **no pension**. Permanent daily gross = monthly salary ÷ 26 + allowances ÷ 26 + 11 % pension.
  - Overtime hours are totals per line, as ours (so DM-15 matches).
  - Ours adds pension × qty for every row.
- [ ] **XL-10 (P2) OID "Planned OH".** Excel = OH + Mob + idle + down (the recorded shift). The Work Evaluation "Planned Hour" is the machine's shift (11 h) and drives availability. Ours = Σ planned hours from the Weekly Plan. Both are useful; label them clearly.
- [ ] **XL-11 (P2) Utilization.** Work Evaluation row: (OH + Mob) ÷ (OH + idle + Mob). Equipment evaluation: OH ÷ available, as ours. Pick one.
- [ ] **XL-12 (P2) Equipment to-date idle** counts payable idle hours in the Excel; ours counts total idle.
- [ ] **XL-13 (P2) Detail Revenue** lists the whole BOQ every day, with weight % = item share of the contract amount. Ours lists only rows with progress, and weight = share of this period's revenue.
- [ ] **XL-14 (P3) Sheets with no counterpart yet.**
  - Planning and productivity: Productivity, Crew Evaluation, Crew Profitability (actual vs standard material / manpower / equipment per crew), Equipment efficiency II + Summary II (availability / utilization per equipment type), Fuel evaluation detail, Construction material evaluation, Labour output evaluation.
  - Production sheets: Drilling, Blasting, Crusher, RCP / guide-post production, bridge / slab reinforcement.
  - Our Issues tab covers Accident / Mobilization / Problems.

## Interim Payment Certificate (IPC)

- [x] **IPC-1** Generate the client's IPC from Daily Monitoring. ✅ 2026-12-13:
  - new submittable doctype **Interim Payment Certificate** with tables IPC Item, IPC Measurement, IPC Bill Summary and IPC Summary Line
  - qty from submitted Daily Monitoring, editable (Engineer's measurement), with measurement back-up rows
  - contract terms on the IPC, and previous values from the previous submitted IPC
  - Daily Monitoring's certified amounts are read from it
- [x] **IPC-2 (P1) Print formats** matching the workbook. ✅ 2026-12-13: print format "Interim Payment Certificate" (Certificate, Summary of Bills, Detailed Statement per bill, Measurement Back-up). Also "IPC Certificate Sheet" (one-page bilingual certificate like the workbook's Certificate sheet, with the register of earlier certificates). Still missing: the Retention / VAT / IPC registers across certificates, and the bilingual (Amharic) certificate labels.
- [ ] **X-8 (P2) Default letter head breaks printing** of any doctype without a `company` field: "Company Letterhead Report" uses `frappe._dict()`, which the Jinja sandbox refuses. The site also has two letter heads marked default ("Company Letterhead Report" and "Primary"). Fix the template (e.g. `{% set company = {} %}`) and keep one default.
- [ ] **IPC-3 (P1) Price adjustment** is typed. Link it to `Price Escalation Claim`, or compute it with the P(n) formula (see XL-5).
- [ ] **IPC-4 (P2) Variations** are one typed amount. Revised qty / rate per pay item from `Project Variation` are not used yet.
- [ ] **IPC-5 (P2)** Provisional sums and dayworks are listed as ordinary pay items. The workbook deducts provisional sums (line B) before contingency.

## Suggested order of work

1. **Stop the data damage first:** MP-1, MP-2, WP-1, WP-2, DM-1, DM-2, DM-4. These are small and contained.
2. **Make the numbers right:** WP-3, DM-3, DM-5, DM-9, DM-10, DM-11, MP-3.
3. **Connect the chain:**
   - MP-4 → OP-1 → OP-2 → WP-5 → DM-8 → DM-6 → OP-3
   - WP-4 (= WPR-1…WPR-12; do WPR-8, 10, 11, 12 first, they're small), MP-5 and MP-6 fit alongside
4. **Make it portable:** X-1, X-2, X-3, X-4, X-6.
5. **Robustness and cleanup:** everything else (P2/P3), with DM-14 as its own refactor.

For each fix, add or extend a test next to the doctype (`test_master_plan.py`, `test_daily_monitoring.py`; Weekly Plan has no tests yet). Note that running tests against `klc` writes to a live site, so prefer a dedicated test site.

## Audit 2026-12-13

- [x] **A-1 (P0) `scripts/setup_furi_hanna_boq_with_cbd.py` ran on import.** The module called `run()` at import time, which deletes every Furi Hanna Road task by raw SQL and re-imports the BOQ. An audit that imported every module triggered it on klc. ✅ The call is gone; run it explicitly with `...setup_furi_hanna_boq_with_cbd.run`. The tasks were restored under their original names (renamed back, units and CBD links restored, the 103 empty CBDs and 5 duplicate UOMs it created deleted). **Lost:** values typed only on the old task records (status, progress, productivity, crews, CPM dates); rerun CPM with write-back from the plan in use. Backup taken first: `sites/klc/private/backups/20261213_174736-klc-database.sql.gz`.
- [x] **A-2 (P1) Weekly Plan child-row handlers threw `ReferenceError`.** The handlers for Weekly Plan Detail, machinery, manpower, material and holidays sat after the IIFE's closing line, but call helpers private to it (`recalc_resource_rows`, `render_wp_equipment`, `load_weekly_plan`, …). ✅ The IIFE now wraps the whole file.
- [x] **A-3 (P2) Master Plan handlers on shared child tables fired on other forms.** `Holidayss` (shared by all plan levels) and `Activity Sequencing` (shared with Operational Plan) handlers ran Master Plan's recompute against whatever form was open. ✅ Guarded to Master Plan forms.
- [x] **A-4 (P2) Weekly Plan `field_order`** missed `task_cashflow_distribution` and `daily_task_cashflow`. ✅ Added.
- [x] **A-5 (P2) Workspaces had none of the planning chain**, Daily Monitoring, Work Operation, the resource masters, the IPC or either report. ✅ Hub rebuilt around the workflow (see CLAUDE.md), Contract Administration split into Client Payments / Subcontracts, Monitoring links to the site reports. New number cards (Weekly Plans, Submitted Daily Reports, Executed Amount, Certified Work) and charts (Executed Amount by Project, Certified Work by Project).
- [ ] **A-6 (P2) Header Setting cannot be saved:** rows 32 and 36 point to doctypes that no longer exist (Training Requirements And Schedule, Daily Labour Payroll), so the whole document fails link validation. Fix or delete those rows (site data, klc_custom).

