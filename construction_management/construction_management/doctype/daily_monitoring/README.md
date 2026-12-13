# Daily Monitoring - Sheet Linkage Guide

Daily Monitoring is one document per **project** and **report date**. It collects the day's physical progress, machine output, and costs, then builds the revenue, expense, and profit reports from those entries.

## Overall flow

```text
Project + This Day
        |
        +-- Plans and Task list
        +-- Previous submitted Daily Monitoring records
        +-- Daily Cost Report (manpower)
        +-- Stock Entry - Material Issue (materials)
        +-- Equipment Master / Item / Manpower masters
        |
        v
Work Evaluation (own + subcontractor)
        |
        +-- Physical Progress
        +-- OID -> Equipment Expense
        |
        v
Structure Income (own + subcontractor) + Sub Income
        |
        v
Detail Revenue (Bill 1-8) + Detail Expense
        |
        v
Income Expense Summary
        |
        +-- Payment vs Accomplishment
        +-- Plan vs Accomplishment
        +-- Totals + DR Summary
```

Each tab has an editable child table plus a read-only HTML report preview. The HTML preview is rebuilt from the table rows; it is not manually edited.

## Sheet-by-sheet linkage

| Sheet | Data comes from | What it feeds / affects |
|---|---|---|
| **Physical Progress** | Task master. Rows can be typed, seeded from the Weekly Plan day, or rebuilt from Work Evaluation when machinery rows have a task. | Main source for **Detail Revenue** and planned/actual amounts. |
| **Structure Income** | Own structure tasks only; `amount = executed qty x rate`. Manpower/material columns here are for control only. | Added to **Detail Revenue** as **Bill 6** and counted in Structure Income total. |
| **Structure Income - Subcontractor** | Subcontract structure tasks; `amount = executed qty x rate`. | Added to **Detail Revenue** as **Bill 7** and counted in `total_structure_income_sub`. |
| **Work Evaluation** | Own machinery/equipment log: plate, OID, times, idle/down reason, task, output, price share. | Calculates operating/idle/down/mobilization hours, availability, utilization, expected output, and efficiency. Builds **Physical Progress** and **OID**. |
| **Work Evaluation - Subcontractor** | Subcontractor machinery log; price share is manual. | Calculates the same hours/efficiency; revenue is `actual qty x price share`, exposed only as `total_sub_work_revenue` (not added to Detail Revenue). |
| **OID** | Generated from own Work Evaluation, grouped by plate/machinery. | Sums planned/actual/mobilization/idle/down hours and feeds actual/idle/down/mobilization hours into **Equipment Expense**. |
| **Detail Revenue** | Generated from **Physical Progress**, **Structure Income**, **Structure Income - Subcontractor**, and **Sub Income**. Bill 6/7/8 are added for those income tables. | Feeds **Income Expense Summary**, **Payment vs Accomplishment**, **Plan vs Accomplishment**, and income totals. |
| **Equipment Expense** | Planned/actual/idle/down/mobilization hours come from **OID** by plate. Rental rates, ownership/use type, and remarks stay manual. Plate lookup brings equipment master details; previous hours come from earlier submitted docs. | Feeds **Detail Expense** section 2 and equipment cost total. |
| **Fuel Expense** | Manual meter readings/fuel qty, or copied from Equipment Expense. Previous qty/amount come from earlier submitted docs. | Feeds **Detail Expense** section 3 and fuel cost total. |
| **Manpower Cost** | Manual rows plus submitted **Daily Cost Report** rows for the same project and exact date. | Feeds **Detail Expense** section 1 and manpower cost total. |
| **Material Cost** | Manual rows plus submitted **Stock Entry** rows with type/purpose `Material Issue` for the same project and exact posting date. | Feeds **Detail Expense** sections 4/5/6/9 based on item category and material cost total. |
| **Service & Other Costs** | Manual description, quantity, and rate. | Feeds **Detail Expense** sections 7/8/9 and service cost total. |
| **Subcontract Expense** | Manual subcontractor, quantity, and rate. | Feeds **Detail Expense** section 10 and subcontract cost total. |
| **Sub Income** | Quantities are built from **Work Evaluation - Subcontractor** by subcontractor/activity; existing rates, previous quantities, locations, and remarks are retained. New rows start from the Work Evaluation price share. `amount = qty x rate`. | Added to **Detail Revenue** as **Bill 8** and counted in `total_sub_income`. |
| **St. Sub Expense** | Manual subcontractor expense; `amount = qty x rate`. | Added to **Detail Expense** sections 10.1/10.2 and counted in `total_st_sub_expense`. |
| **Sub Expense** | Manual subcontractor expense with previous/current fuel deductions. | Net amounts after fuel deduction are added to **Detail Expense** sections 10.1/10.2 and counted in `total_sub_expense`. |
| **Detail Expense** | Generated from all expense tabs, including **St. Sub Expense** and net **Sub Expense**. Section/total rows are rebuilt in HTML from saved detail rows. Optional 11% overhead is added here. | Feeds expense, profit, and total cost in **Income Expense Summary** and **Totals**. |
| **Income Expense Summary** | Generated from **Detail Revenue** by bill plus total **Detail Expense**. Expense is allocated to bills by each bill's income share. | Feeds profit, profit %, and plan/actual totals. |
| **Payment vs Accomplishment** | Contract/executed values come from Detail Revenue; certified payment values and remarks are manual. | Standalone report; does not change Totals. |
| **Plan vs Accomplishment** | Plan, actual, and expense values come from Income Expense Summary; price adjustment % is manual. | Standalone report; does not change Totals. |
| **DR Summary** | Computed from Work Evaluation, Structure Income, material/manpower tables, Detail Expense, and Income Expense Summary. | Shows operating hours, average efficiency, material/manpower utilization, total income/expense/profit, and computed HTML. |
| **Issues** | Manual log for mobilization, problems, accidents, delays, and safety. | Standalone record only. |
| **Totals** | Calculated from the generated reports and source-table counts/sums. | Shows planned amount, income, expense, profit, cost breakdown, hours, quantity, and summary HTML. |

## Main actions

- **Select Project**: fills project name, contract values, plans, parties, and reporting dates.
- **Select Weekly Plan**: fills reporting dates and the monthly/operational/master plan links.
- **Change This Day**: sets the day name, fetches manpower/material source costs, and recalculates everything.
- **Load Planned Day**: clears and refills Physical Progress, Equipment, Manpower, and Material from the Weekly Plan day row.
- **Fetch Daily Costs**: merges manpower from Daily Cost Report and materials from Stock Entry. Manual rows are kept; old sourced rows are replaced.
- **Save / Submit**: client recalculates first; the server recalculates again on validate/before submit so stored numbers are consistent.

## Rules to remember

- Only **submitted** Daily Cost Reports and Stock Entries count as cost sources.
- Source dates must match `This Day` exactly; there is no date-range matching.
- A structure task is detected when its top-most parent Task subject contains "structure".
- Sourced manpower/material rows carry a `source_document`; manual rows do not.
- Material category comes from the Item master through the Daily Resource Report category helper.
- Work Evaluation rows with a task can replace Physical Progress rows.
- OID is built only from own Work Evaluation; subcontractor Work Evaluation does not feed OID.
- OID hour fields overwrite matching Equipment Expense rows by plate number; rental rates, ownership/use type, and manual remarks are retained.
- Subcontractor Work Evaluation quantities flow into **Sub Income**, which becomes Bill 8. Work Evaluation revenue itself is still not added directly to Detail Revenue.
- Sub Income sync groups operational Work Evaluation rows by subcontractor and activity, updates matching Sub Income rows, adds missing rows, and removes stale auto-generated rows. Manual Sub Income rows that do not match Work Evaluation are preserved.
- Deleting an auto-generated Sub Income row records that subcontractor/activity key as excluded, so recalculation does not recreate it. Use **Rebuild Sub Income** to clear exclusions and restore generated rows.
- Own Structure Income is Bill 6, subcontractor Structure Income is Bill 7, and Sub Income is Bill 8.
- St. Sub Expense uses `qty x rate`; Sub Expense uses `qty x rate` minus fuel deductions.
- DR Summary is computed HTML, not a child table.
- Work Evaluation and subcontractor Work Evaluation HTML previews insert a subtotal row after each plate/machine group, followed by a grand total.
- Previous/to-date values come only from earlier submitted Daily Monitoring docs for the same project.
- Numeric zero cells display as blank; all-zero grand total rows are hidden in HTML.
- All report tables are horizontally scrollable.
- Calculation logic exists in both the browser file and server controller; keep them in sync when changing formulas.

## Main code files

- `daily_monitoring.json` - tabs, child tables, and total fields.
- `daily_monitoring.js` - browser calculations, lookups, buttons, HTML layouts, and report rebuild order.
- `daily_monitoring.py` - server calculations, validation, source queries, project defaults, and daily seed.
- `test_daily_monitoring.py` - regression tests for the main rules and source-cost linkage.
