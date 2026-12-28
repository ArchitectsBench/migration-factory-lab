# Test report: Catalogue mailing

Conversion `convert-02`: **passed** after 1 of 3 allowed attempts.

Made by plain code. The converted code was compiled by Dataform and run in BigQuery. Every output was compared with the expected output, every row and every column, as text; a missing value and an empty text count as the same; the order of rows is not compared. This report holds counts only. The expected outputs themselves are not in this repository.

## Attempt 1: passed

| Today's output | Model | Rows expected | Rows made | Missing | Extra | Differing | Result |
|---|---|---|---|---|---|---|---|
| stg_candidates | `stg_selected_members` | 189 | 189 | 0 | 0 | 0 | matches |
| 2 - Candidates After Exclusions.csv | `int_candidates_after_exclusions` | 170 | 170 | 0 | 0 | 0 | matches |
| 3 - Control Group.csv | `control_group` | 19 | 19 | 0 | 0 | 0 | matches |
| 3 - Final Mailing List.csv | `final_mailing_list` | 145 | 145 | 0 | 0 | 0 | matches |

| Model or test | Kind | Ended as | Why it failed |
|---|---|---|---|
| `control_group` | table | SUCCEEDED |  |
| `final_mailing_list` | table | SUCCEEDED |  |
| `int_candidates_after_exclusions` | table | SUCCEEDED |  |
| `int_deduped_candidates` | table | SUCCEEDED |  |
| `stg_selected_members` | table | SUCCEEDED |  |
| `test_r10_disjoint_and_complete_split` | test | SUCCEEDED |  |
| `test_r10_output_group_labels` | test | SUCCEEDED |  |
| `test_r1_active_status_only` | test | SUCCEEDED |  |
| `test_r2_join_date_cutoff` | test | SUCCEEDED |  |
| `test_r3_mail_opt_outs_excluded` | test | SUCCEEDED |  |
| `test_r4_age_18_cutoff` | test | SUCCEEDED |  |
| `test_r5_manual_exclusion_1047` | test | SUCCEEDED |  |
| `test_r6_valid_address_and_home_preference` | test | SUCCEEDED |  |
| `test_r7_do_not_contact_excluded` | test | SUCCEEDED |  |
| `test_r8_lowest_member_id_kept` | test | SUCCEEDED |  |
| `test_r8_unique_name_and_address` | test | SUCCEEDED |  |
| `test_r9_mail_group_modulo_20` | test | SUCCEEDED |  |
| `test_step1_completeness` | test | SUCCEEDED |  |
| `test_step2_completeness` | test | SUCCEEDED |  |
| `test_t1_staff_not_excluded` | test | SUCCEEDED |  |

