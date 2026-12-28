# Migration Plan: Catalogue Mailing

## 1. Summary

Every month, an analyst runs three Alteryx workflows in order to build the next issue's catalogue mailing list and a held-back control group. Step 1 picks active members who joined on or before a run date and reloads a database staging table. Step 2 removes mail opt-outs, under-18s, one manually excluded member, members without a valid address, and matches on a membership-desk do-not-contact file, then writes a CSV hand-over file. Step 3 keeps one member per last name and mailing address (lowest member ID) and splits every member ID divisible by 20 into a control group CSV and the rest into a final mailing list CSV.

This plan proposes replacing all three workflows with one Dataform SQL pipeline on BigQuery made of five models (`stg_selected_members`, `int_candidates_after_exclusions`, `int_deduped_candidates`, `final_mailing_list`, `control_group`). A single `run_date` project variable will drive both date checks without editing code, and `do_not_contact.csv` plus the manual exclusion will sit in BigQuery tables. Dataform assertions and row-by-row checks at every hand-over point and final output will verify parity.

## 2. The chain

| Order | Workflow | Reads | Writes | Hands over to | Through |
|---|---|---|---|---|---|
| 1 | `1 - Select Members` | `members` (table) | `stg_candidates` (table, delete & reload) | `2 - Apply Exclusions` | Table: `stg_candidates` |
| 2 | `2 - Apply Exclusions` | `stg_candidates`, `mail_opt_outs`, `addresses` (tables); `\\bookclub-fs\marketing\membership-desk\do_not_contact.csv` (file) | `\\bookclub-fs\marketing\catalogue\2027-01\2 - Candidates After Exclusions.csv` (file, overwrite) | `3 - Dedupe and Control` | File: `\\bookclub-fs\marketing\catalogue\2027-01\2 - Candidates After Exclusions.csv` |
| 3 | `3 - Dedupe and Control` | `\\bookclub-fs\marketing\catalogue\2027-01\2 - Candidates After Exclusions.csv` (file) | `\\bookclub-fs\marketing\catalogue\2027-01\3 - Final Mailing List.csv` (file, overwrite); `\\bookclub-fs\marketing\catalogue\2027-01\3 - Control Group.csv` (file, overwrite) | None | Final results |

Notes and workflow files agree on the order (`1` -> `2` -> `3`). Step 1 runs entirely inside `BOOKCLUB_DB`. Step 2 runs inside `BOOKCLUB_DB` through tool 10, pulls rows into Alteryx at tool 11 (`LockInStreamOut`), and joins `do_not_contact.csv` inside Alteryx. Step 3 runs entirely inside Alteryx.

- **Sources** (read, not written by any workflow):
  - `BOOKCLUB_DB.members` (database table)
  - `BOOKCLUB_DB.mail_opt_outs` (database table)
  - `BOOKCLUB_DB.addresses` (database table)
  - `\\bookclub-fs\marketing\membership-desk\do_not_contact.csv` (CSV file kept by hand by the membership desk)
- **Hand-overs** (written by one workflow and read by the next only because the work was split into files):
  - `BOOKCLUB_DB.stg_candidates` (reloaded by `1 - Select Members`, read by `2 - Apply Exclusions`)
  - `\\bookclub-fs\marketing\catalogue\2027-01\2 - Candidates After Exclusions.csv` (overwritten by `2 - Apply Exclusions`, read by `3 - Dedupe and Control`)
- **Results** (written and not read by any workflow):
  - `\\bookclub-fs\marketing\catalogue\2027-01\3 - Final Mailing List.csv` (overwritten by `3 - Dedupe and Control`)
  - `\\bookclub-fs\marketing\catalogue\2027-01\3 - Control Group.csv` (overwritten by `3 - Dedupe and Control`)
- **Done by hand today**:
  - Running the three workflows in sequence on the first working day of the month before the issue.
  - Editing the hardcoded run date (`2026-12-01`) inside the workflow files before each run.
  - Editing the hardcoded issue-month folder (`2027-01`) in the CSV input and output paths of workflows 2 and 3 before each run.
  - Updating `do_not_contact.csv` by hand on the marketing network share.

## 3. The rules

| ID | Rule | Exact values | Evidence |
|---|---|---|---|
| **R1** | Keep only active members (`status` equals `'ACTIVE'`; missing `status` is dropped). | `'ACTIVE'` | `1 - Select Members`, tools 2, 3 |
| **R2** | Keep only members whose `join_date` is on or before the run date (`2026-12-01` in the saved workflow; missing `join_date` is dropped). | `'2026-12-01'` | `1 - Select Members`, tool 4 |
| **R3** | Remove any member who has at least one opt-out record in `mail_opt_outs` where `channel` equals `'MAIL'`. | `'MAIL'` | `2 - Apply Exclusions`, tools 3, 4, 5 |
| **R4** | Keep only members aged 18 or over on the run date (`birth_date` on or before 216 months prior to `2026-12-01`, i.e. `2008-12-01`; missing `birth_date` is dropped). | `'2026-12-01'`, `-216` | `2 - Apply Exclusions`, tool 6 |
| **R5** | Remove member `1047` (excluded at the request of the membership desk). | `1047` | `2 - Apply Exclusions`, tool 7 |
| **R6** | Keep only members with at least one valid address (`is_valid = 'Y'`). Use their valid `'HOME'` address first, or fall back to their valid `'WORK'` address, and label `address_source` as `'HOME'` or `'WORK'`. | `'Y'`, `'HOME'`, `'WORK'` | `2 - Apply Exclusions`, tools 8, 9 |
| **R7** | Remove candidates who match a row in `do_not_contact.csv` on `last_name`, `mail_line1 = line1`, and `mail_postcode = postcode` (exact case and spacing as in Alteryx). | `last_name`, `line1`, `postcode` | `2 - Apply Exclusions`, tools 15, 16 |
| **R8** | Keep only the 8 mailing columns (`member_id`, `first_name`, `last_name`, `mail_line1`, `mail_city`, `mail_state`, `mail_postcode`, `address_source`) and keep one row per `(last_name, mail_line1, mail_postcode)`, choosing the lowest `member_id`. | `member_id` Ascending; `last_name`, `mail_line1`, `mail_postcode` | `3 - Dedupe and Control`, tools 3, 4, 5 |
| **R9** | Assign `mail_group = 'CONTROL'` when `member_id` is divisible by `20`, and `'MAIL'` otherwise. | `20`, `'CONTROL'`, `'MAIL'` | `3 - Dedupe and Control`, tool 6 |
| **R10** | Split the deduplicated list into the final mailing list (`mail_group = 'MAIL'`) and the control group (`mail_group = 'CONTROL'`), keeping all 9 columns including `mail_group`. | `'MAIL'` | `3 - Dedupe and Control`, tools 7, 8, 9 |

## 4. Traps

- **T1 — Switched-off staff exclusion branch** (`2 - Apply Exclusions`, tools 12, 13, 14, 19)
  - *What would go wrong*: Tool 13 (`[member_type] != "STAFF"`) is inside disabled container 12 (`"OLD ending - staff not mailed (switched off)"`). If converted as live, staff members would be dropped even though today's output includes them. Also note the old branch did not apply `do_not_contact.csv`, while `member_type` is still carried to workflow 3 tool 3 only to be dropped.
  - *Proposal*: Follow what runs today (do not exclude `STAFF`) and ask the owner to confirm this change was intentional.
  - *Test*: Include active `STAFF` members in test data and assert they remain in `int_candidates_after_exclusions` and the final outputs (unless caught by another rule).

- **T2 — Run date and issue-month paths hardcoded in multiple places** (`2 - Apply Exclusions`, tools 6, 18, 19; also `1 - Select Members` tools 1, 4 and `3 - Dedupe and Control` tools 2, 8, 9)
  - *What would go wrong*: `2026-12-01` appears in both workflow 1 tool 4 and workflow 2 tool 6, yet the note in workflow 1 tool 1 only says to update tool 4. An analyst updating only tool 4 would apply a new join-date cutoff with a stale 18th-birthday cutoff. Issue folder `2027-01` is also hardcoded in five file paths across workflows 2 and 3.
  - *Proposal*: Use one Dataform project variable `run_date` for both R2 and R4, and parameterize `issue_month` for any CSV export step.
  - *Test*: Run with a test `run_date` and verify both the join-date boundary (R2) and age-18 boundary (R4) shift to match that single date.

- **T3 — Undocumented one-off exclusion of `member_id = 1047`** (`2 - Apply Exclusions`, tool 7)
  - *What would go wrong*: `"member_id" <> 1047` has only the note "Removed at the request of the membership desk", with no reason or end date, and is absent from `do_not_contact.csv` and `mail_opt_outs`. Dropping it changes today's output; burying it in SQL leaves it invisible.
  - *Proposal*: Carry `1047` over in a small, visible reference table (`manual_member_exclusions`) joined out in `int_candidates_after_exclusions`, and ask the owner if it should move to `do_not_contact.csv` or be retired.
  - *Test*: Include an otherwise eligible active `member_id = 1047` row and assert it is absent from `int_candidates_after_exclusions` and both final outputs.

- **T4 — `addresses` query can multiply rows, mix fields, and mislabel other address types** (`2 - Apply Exclusions`, tools 8, 9)
  - *What would go wrong*: Tool 8 selects `DISTINCT member_id` from all `is_valid = 'Y'` rows, then `LEFT JOIN`s `HOME` (`h`) and `WORK` (`w`) without deduplicating either side. Multiple valid `HOME` or `WORK` rows for one member multiply candidate rows; valid rows with `address_type` other than `'HOME'`/`'WORK'` produce all-`NULL` mail columns falsely labelled `'WORK'`; and field-by-field `NVL(h.col, w.col)` can mix `HOME` and `WORK` fields if a `HOME` row has a blank column.
  - *Proposal*: Inspect `addresses` data and ask the owner. Pick one winning address row per `member_id` (preferring `'HOME'` over `'WORK'` among valid rows) with a deterministic tie-breaker, and avoid `NULL`-address `'WORK'` rows unless they exist in today's output.
  - *Test*: Include members with 2 valid `HOME` rows, 1 valid `HOME` + 2 valid `WORK` rows, and a valid `'OTHER'` address row; compare row counts and chosen address against expected output.

- **T5 — `ADD_MONTHS(..., -216)` vs BigQuery date math on leap years** (`2 - Apply Exclusions`, tool 6)
  - *What would go wrong*: Source DB `ADD_MONTHS(DATE '2026-02-28', -216)` maps Feb 28 of a non-leap year to Feb 29 of a leap year (`2008-02-29`), whereas BigQuery `DATE_ADD` / `DATE_SUB` lands on `2008-02-28`. Using `DATE_DIFF(..., YEAR)` in BigQuery would also be wrong because it ignores month and day.
  - *Proposal*: Use `DATE_ADD(run_date, INTERVAL -216 MONTH)` (never `DATE_DIFF(..., YEAR)`), document the Feb 28/29 edge case, and ask the owner whether leap-day births should match Oracle `ADD_MONTHS` or strict calendar date.
  - *Test*: Test exact-day boundaries (`birth_date = 2008-12-01` vs `2008-12-02` for `2026-12-01`, and `2008-02-29` when `run_date = 2026-02-28`).

- **T6 — Case sensitivity, trailing spaces, and `NULL` vs empty string across DB, Alteryx, and CSV** (`2 - Apply Exclusions`, tools 11, 15, 16; also `3 - Dedupe and Control`, tools 2, 5)
  - *What would go wrong*: Tool 16 (`Join` with `do_not_contact.csv`) and workflow 3 tool 5 (`Unique`) run in Alteryx, where text comparison is exact (case and trailing spaces count). Writing step 2's hand-over to CSV also turns database `NULL`s into empty strings `""`, changing whether blank keys match or group together.
  - *Proposal*: Keep exact case and spacing in BigQuery to match today's Alteryx behaviour, normalize blank CSV strings consistently when loading `do_not_contact.csv`, and ask the owner if case-insensitive or trimmed matching is wanted instead.
  - *Test*: Include pairs differing only in case (`Smith` vs `SMITH`), trailing spaces, and `NULL`/empty address fields in `do_not_contact.csv` and candidates.

- **T7 — Missing values (`NULL`) in filters and anti-joins** (`2 - Apply Exclusions`, tools 4, 5, 6, 7, 16; also `1 - Select Members`, tools 3, 4)
  - *What would go wrong*: Comparisons like `<> 1047`, `= 'ACTIVE'`, and `<=` drop `NULL`s. Worse, converting tool 16's unmatched-left join into SQL `NOT IN` would drop every row if any `do_not_contact` row had a `NULL` key.
  - *Proposal*: Use `LEFT JOIN ... WHERE dnc.last_name IS NULL` or `NOT EXISTS` for `do_not_contact`, and keep explicit `IS NOT NULL` semantics matching today's filters.
  - *Test*: Include rows with `NULL` `status`, `join_date`, `birth_date`, and a `do_not_contact` row with a `NULL`/blank field to confirm valid candidates are not wiped out.

- **T8 — Network-share CSV source (`do_not_contact.csv`) and CSV outputs** (`2 - Apply Exclusions`, tools 15, 18; also `3 - Dedupe and Control`, tools 8, 9)
  - *What would go wrong*: BigQuery cannot read `\\bookclub-fs\...` directly. Also `do_not_contact.csv` has a 4th column `added_date` that tool 15 reads but tool 16 ignores, and print/mailing teams may still expect CSV files in monthly folders.
  - *Proposal*: Load `do_not_contact.csv` into a BigQuery source table (ignoring `added_date` in the match logic) before each run, and add an export step to produce the two final CSVs if downstream teams still require files.
  - *Test*: Verify `do_not_contact` rows with past and future `added_date` values are all treated as active exclusions, and verify CSV export columns match today's layout.

- **T9 — `Unique` tie-breaking and deduplication grain (`last_name` + address vs `household_id`)** (`3 - Dedupe and Control`, tools 4, 5)
  - *What would go wrong*: Tool 4 sorts only by `member_id` ascending before tool 5 keeps the first row per `(last_name, mail_line1, mail_postcode)`. If a `member_id` ever had >1 row from T4, the survivor is arbitrary. Also, deduplication ignores `household_id` and `first_name`: same-last-name members at one address collapse to one catalogue, while different-last-name members at one address both receive catalogues.
  - *Proposal*: Use `ROW_NUMBER() OVER (PARTITION BY last_name, mail_line1, mail_postcode ORDER BY member_id ASC, address_source ASC, mail_city ASC, mail_state ASC)` with `QUALIFY ... = 1` so ordering is always deterministic, and confirm the dedupe grain with the owner.
  - *Test*: Include two members with the same `(last_name, mail_line1, mail_postcode)` (only lowest `member_id` survives) and two members with the same address/household but different `last_name` (both survive).

- **T10 — Notes and workflow files disagree** (`1 - Select Members`, tool 1; also `2 - Apply Exclusions` tools 1, 7, 12, 13 and `3 - Dedupe and Control` tool 6)
  - *What would go wrong*: Relying on `README.md` or TextBoxes would miss the second run date in workflow 2 tool 6, miss `member_id = 1047`, miss the switched-off `STAFF` filter, miss that missing-address members are dropped, and misread `Mod(member_id, 20) = 0` ("every 20th member number") as every 20th row in sequence.
  - *Proposal*: Follow the workflow XML logic over the notes, keep `MOD(member_id, 20) = 0`, and surface all discrepancies in Open Questions.
  - *Test*: Verify control-group assignment depends strictly on `MOD(member_id, 20) = 0`, not row position.

## 5. What to combine

The three workflows become one five-model Dataform pipeline in BigQuery:

1. **`stg_selected_members`** — Selects active members who joined on or before `run_date`. Replaces `1 - Select Members` tools 2, 3, 4. Preserves the Step 1 hand-over boundary for testing.
2. **`int_candidates_after_exclusions`** — Excludes `MAIL` opt-outs, under-18s, `manual_member_exclusions` (`1047`), and `do_not_contact` matches, and attaches the preferred valid mailing address (`HOME` then `WORK`). Replaces `2 - Apply Exclusions` tools 3, 4, 5, 6, 7, 8, 9, 15, 16. Preserves the Step 2 hand-over boundary for testing.
3. **`int_deduped_candidates`** — Keeps the 8 mailing columns, deduplicates to the lowest `member_id` per `(last_name, mail_line1, mail_postcode)`, and computes `mail_group` (`CONTROL` vs `MAIL`). Replaces `3 - Dedupe and Control` tools 3, 4, 5, 6.
4. **`final_mailing_list`** — Outputs the `mail_group = 'MAIL'` rows (9 columns). Replaces `3 - Dedupe and Control` tools 7, 8.
5. **`control_group`** — Outputs the `mail_group = 'CONTROL'` rows (9 columns). Replaces `3 - Dedupe and Control` tools 7, 9.

**What disappears and why**:
- Staging table write/read (`1 - Select Members` tool 6, `2 - Apply Exclusions` tool 2) and intermediate CSV write/read (`2 - Apply Exclusions` tools 17, 18; `3 - Dedupe and Control` tool 2): replaced by Dataform `ref()` dependencies.
- `LockInStreamOut` (`2 - Apply Exclusions` tool 11): no database-to-Alteryx transfer when everything runs in BigQuery.
- Pass-through/cleanup `Select` tools (`1 - Select Members` tool 5, `2 - Apply Exclusions` tool 10): unnecessary column plumbing in SQL.
- Switched-off old branch (`2 - Apply Exclusions` tools 12, 13, 14, 19): dead code, not carried over (pending owner sign-off).

## 6. What changes on BigQuery

| Topic | Today | On BigQuery | Could change result? |
|---|---|---|---|
| **SQL dialect & functions** | Source DB (`BOOKCLUB_DB`) uses `TO_DATE`, `ADD_MONTHS`, `NVL`, and double-quoted identifiers (`"status"`). | Standard BigQuery SQL: `PARSE_DATE`/variable `DATE`, `DATE_ADD`, `IFNULL`/`COALESCE`, backticks or unquoted names. | Yes — on Feb 28 of a non-leap year, Oracle `ADD_MONTHS(..., -216)` returns Feb 29 of the leap year whereas BigQuery `DATE_ADD` returns Feb 28. |
| **Execution engine boundary** | Rules R1–R6 run in `BOOKCLUB_DB`; R7–R10 run in Alteryx after CSV/stream export. | All rules R1–R10 run in BigQuery. | Yes — `NULL` vs `""`, case sensitivity, and trailing spaces can behave differently without explicit handling. |
| **CSV type coercion** | Workflow 3 tool 2 reads CSV columns as `V_String(254)`, then tool 3 casts `member_id` to `Int64`. | `member_id` stays `INT64` end-to-end; date columns keep `DATE` types until dropped. | No — avoids string-to-int parse risks, provided source `member_id` is already integer. |
| **Row ordering & deduplication** | Workflow 3 tool 4 sorts rows in memory, then tool 5 `Unique` keeps the first arrival. | BigQuery tables are unordered; `ROW_NUMBER() OVER (...)` + `QUALIFY` enforces explicit order with tie-breakers. | Yes — only if `member_id` was non-unique due to `addresses` duplicates (T4). |
| **File I/O & encoding** | Reads/writes Latin-1 (`CodePage 28591`) CSVs with BOM on `\\bookclub-fs\...`. | Reads BigQuery tables (including loaded `do_not_contact`); writes BigQuery tables (UTF-8 if exported to CSV). | Yes — non-ASCII characters in names/addresses could differ between Latin-1 and UTF-8 if exported. |
| **Write mode** | All outputs replace/overwrite on each run (`CreateMode=Delete` / CSV overwrite). | Dataform `table` models replace on each run (idempotent for a given `run_date` and source snapshot). | No — matches today's overwrite behaviour. |

## 7. Values that change per run, and reference data

| Workflow | Tool | Values | Meaning | Treatment | Notes |
|---|---|---|---|---|---|
| `1 - Select Members` | 3 | `ACTIVE` | Active member status code | `constant` | Keep in SQL filter (`status = 'ACTIVE'`). |
| `1 - Select Members` | 4 | `2026-12-01` | Run-date cutoff for `join_date` | `run_parameter` | Becomes Dataform project variable `run_date`. |
| `2 - Apply Exclusions` | 3 | `MAIL` | Opt-out channel for physical mail | `constant` | Keep in SQL filter (`channel = 'MAIL'`). |
| `2 - Apply Exclusions` | 6 | `-216`, `2026-12-01` | Age-18 cutoff (`-216` months from run date) | `run_parameter` | `2026-12-01` uses `run_date`; `-216` months (18 years) stays a business constant. |
| `2 - Apply Exclusions` | 7 | `1047` | Member ID excluded at membership desk request | `one_off_patch` | Move into visible reference table `manual_member_exclusions`; ask owner why and if still needed. |
| `2 - Apply Exclusions` | 8 | `HOME`, `WORK`, `Y` | Valid address flag and address type preference | `constant` | Keep in SQL address selection logic. |
| `2 - Apply Exclusions` | 13 | `STAFF` | Excluded staff member type in disabled branch | `not_carried_over` | Switched off today; not migrated unless owner requests re-enabling. |
| `3 - Dedupe and Control` | 6 | `20`, `CONTROL`, `MAIL` | Control group modulo divisor and group labels | `constant` | Keep `MOD(member_id, 20) = 0` and `'CONTROL'`/`'MAIL'` labels. |
| `3 - Dedupe and Control` | 7 | `MAIL` | Filter value for final mailing list | `constant` | Splits `MAIL` (`final_mailing_list`) from `CONTROL` (`control_group`). |

## 8. Tests

| ID | Checks | How | Covers |
|---|---|---|---|
| **Q1** | Step 1 hand-over parity (`stg_selected_members` vs `stg_candidates`) | Row-by-row, column-by-column comparison keyed on `member_id`; report missing, extra, and differing values. | R1, R2, T2, T7 |
| **Q2** | Step 2 hand-over parity (`int_candidates_after_exclusions` vs `2 - Candidates After Exclusions.csv`) | Row-by-row, column-by-column comparison keyed on `member_id`, plus rule-funnel counts after R3–R7. | R3, R4, R5, R6, R7, T1, T2, T3, T4, T5, T6, T7, T8 |
| **Q3** | Final results parity (`final_mailing_list` and `control_group` vs Step 3 CSVs) | Row-by-row, column-by-column comparison keyed on `member_id` across all 9 columns (including `mail_group`), plus funnel counts after R8–R10. | R8, R9, R10, T9, T10 |
| **Q4** | Active status and join-date boundary | Assert `status = 'ACTIVE'` passes while `'INACTIVE'`/NULL fail; `join_date = 2026-12-01` stays, `2026-12-02` and NULL `join_date` are dropped. | R1, R2, T7 |
| **Q5** | Mail opt-out exclusion | Assert members with `channel = 'MAIL'` are dropped (even with multiple opt-out rows), while other channels (e.g. `'EMAIL'`) stay. | R3, T7 |
| **Q6** | Age-18 exact day, leap-year edge, and single `run_date` sync | Assert `birth_date = 2008-12-01` stays and `2008-12-02` and NULL are dropped for `2026-12-01`; test `run_date = 2026-02-28` (`2008-02-29` edge) and confirm shifting `run_date` shifts both R2 and R4 together. | R4, T2, T5, T7 |
| **Q7** | Manual exclusion (`1047`) and staff inclusion | Assert active eligible `member_id = 1047` is excluded while active eligible `member_type = 'STAFF'` members stay. | R5, T1, T3, T10 |
| **Q8** | Address preference, missing address drop, and multi-row safety | Assert `HOME` beats `WORK`, valid `WORK` is used if no valid `HOME`, invalid/missing addresses drop the member, and test >1 valid `HOME`/`WORK` or `'OTHER'` valid addresses for multiplication or NULL addresses. | R6, T4 |
| **Q9** | Do-not-contact match, case/spaces, NULL safety, and `added_date` | Assert exact `(last_name, line1, postcode)` matches are excluded regardless of `added_date`; test case differences, trailing spaces, and `NULL`/blank keys in `do_not_contact` so valid rows are never wiped out. | R7, T6, T7, T8 |
| **Q10** | Dedupe grain, survivor order, and modulo-20 split | Assert duplicate `(last_name, mail_line1, mail_postcode)` keeps lowest `member_id`, different `last_name` at same address both stay, and `MOD(member_id, 20) = 0` routes strictly to `control_group` regardless of row count. | R8, R9, R10, T9, T10 |
| **Q11** | Structural invariants and idempotency (Dataform assertions) | Assert unique non-null `member_id` in outputs, unique `(last_name, mail_line1, mail_postcode)` in `int_deduped_candidates`, non-null required columns, disjoint `final_mailing_list` + `control_group` summing to `int_deduped_candidates`, lineage back to `members`, and identical results across two runs. | R1, R6, R8, R9, R10, T4, T9 |

**Test data requirement**: The test dataset must include at least one row for each edge case in Q4–Q10. From the workflow files alone, we cannot tell whether the `2026-12-01` extract in `data/` already contains all of these cases (for example, `member_id = 1047`, multiple valid addresses, or leap-day birthdays).

## 9. Open questions for the owner

1. **Should staff members (`member_type = 'STAFF'`) still be mailed?** Today's workflow has the staff filter switched off (`2 - Apply Exclusions` tools 12–14, 19). Converting as-is will continue mailing staff.
2. **Why is `member_id = 1047` excluded (`2 - Apply Exclusions` tool 7), and is this permanent?** Determines whether `1047` should stay in a visible exclusion table, move into `do_not_contact.csv` / `mail_opt_outs`, or be removed.
3. **Can `addresses` contain multiple valid `HOME` or `WORK` rows per `member_id`, or valid rows with another `address_type`?** Tool 8 does not deduplicate `HOME`/`WORK` rows and labels non-`HOME`/`WORK` valid addresses as `'WORK'` with blank address fields. We need to know which tie-breaker and behaviour are intended.
4. **How will `do_not_contact.csv` be ingested into BigQuery, and should matching remain case- and space-sensitive?** Determines the ingestion dependency from the marketing share and whether exact Alteryx matching vs normalized matching is desired.
5. **Do downstream consumers still need monthly CSV files (`3 - Final Mailing List.csv`, `3 - Control Group.csv`), or will they use BigQuery tables?** Determines whether an automated Cloud Storage / share export job must accompany the Dataform pipeline.
6. **How should 18th-birthday cutoffs behave on Feb 28 of a non-leap year?** Determines whether BigQuery should replicate Oracle `ADD_MONTHS` (`2026-02-28` -> `2008-02-29`) or standard calendar `DATE_ADD` (`2008-02-28`).
7. **Is deduplication intentionally by `(last_name, mail_line1, mail_postcode)` rather than `household_id`?** `household_id` is selected in Step 1 and dropped in Step 3 tool 3; confirm households with different last names are meant to get separate catalogues.
8. **Does the `2026-12-01` source extract contain examples of every rule edge and trap (e.g. `1047`, `STAFF`, duplicate addresses, case mismatches)?** Determines if synthetic test rows must be added so Q4–Q10 actually exercise every risk.

## 10. Every tool accounted for

### `1 - Select Members` (6 tools)

| Tool ID | Kind | Decision | Goes to / Reason |
|---|---|---|---|
| 1 | `TextBox` | `not_logic` | Workflow description note; no data logic |
| 2 | `LockInInput` | `convert` | `stg_selected_members` |
| 3 | `LockInFilter` | `convert` | `stg_selected_members` |
| 4 | `LockInFilter` | `convert` | `stg_selected_members` |
| 5 | `LockInSelect` | `drop` | No-op select; no columns dropped, renamed, or retyped |
| 6 | `LockInOutput` | `drop` | Staging table write replaced by Dataform model `stg_selected_members` |

### `2 - Apply Exclusions` (19 tools)

| Tool ID | Kind | Decision | Goes to / Reason |
|---|---|---|---|
| 1 | `TextBox` | `not_logic` | Workflow description note; no data logic |
| 2 | `LockInInput` | `drop` | Staging table read replaced by Dataform `ref()` to `stg_selected_members` |
| 3 | `LockInInput` | `convert` | `int_candidates_after_exclusions` |
| 4 | `LockInJoin` | `convert` | `int_candidates_after_exclusions` |
| 5 | `LockInFilter` | `convert` | `int_candidates_after_exclusions` |
| 6 | `LockInFilter` | `convert` | `int_candidates_after_exclusions` |
| 7 | `LockInFilter` | `convert` | `int_candidates_after_exclusions` |
| 8 | `LockInInput` | `convert` | `int_candidates_after_exclusions` |
| 9 | `LockInJoin` | `convert` | `int_candidates_after_exclusions` |
| 10 | `LockInSelect` | `drop` | Join key cleanup (`optout_member_id`, `addr_member_id`) not needed in SQL `SELECT` |
| 11 | `LockInStreamOut` | `drop` | Database-to-Alteryx transfer unnecessary when all logic runs in BigQuery |
| 12 | `ToolContainer` | `switched_off` | Disabled container for old staff-exclusion branch |
| 13 | `Filter` | `switched_off` | Inside disabled container 12; staff filter does not run today |
| 14 | `Sort` | `switched_off` | Inside disabled container 12; does not run today |
| 15 | `DbFileInput` | `convert` | `int_candidates_after_exclusions` |
| 16 | `Join` | `convert` | `int_candidates_after_exclusions` |
| 17 | `Sort` | `drop` | Sort before CSV hand-over; SQL tables are unordered and step 3 re-sorts |
| 18 | `DbFileOutput` | `drop` | Hand-over CSV write replaced by Dataform model `int_candidates_after_exclusions` |
| 19 | `DbFileOutput` | `switched_off` | Inside disabled container 12; old hand-over CSV write does not run |

### `3 - Dedupe and Control` (9 tools)

| Tool ID | Kind | Decision | Goes to / Reason |
|---|---|---|---|
| 1 | `TextBox` | `not_logic` | Workflow description note; no data logic |
| 2 | `DbFileInput` | `drop` | Hand-over CSV read replaced by Dataform `ref()` to `int_candidates_after_exclusions` |
| 3 | `AlteryxSelect` | `convert` | `int_deduped_candidates` |
| 4 | `Sort` | `convert` | `int_deduped_candidates` |
| 5 | `Unique` | `convert` | `int_deduped_candidates` |
| 6 | `Formula` | `convert` | `int_deduped_candidates` |
| 7 | `Filter` | `convert` | `final_mailing_list` and `control_group` |
| 8 | `DbFileOutput` | `convert` | `final_mailing_list` |
| 9 | `DbFileOutput` | `convert` | `control_group` |
