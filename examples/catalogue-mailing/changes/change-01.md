# change-01

Asked for in plain words:

    Hold back every 10th member number instead of every 20th.

- Asked by Nara on 2026-12-18T17:08:31Z.
- Made by an AI agent in `convert-02`, starting from the files tested in `convert-01`. Not edited by hand.
- Result: **passed** after 1 of 3 allowed attempts. Every output was compared with the expected output of the change, also the outputs the change should not move.

Files that differ from before the change, as plain code found them:

- changed: `conversion.json`
- changed: `dataform/definitions/int_deduped_candidates.sqlx`
- changed: `dataform/definitions/tests/test_r10_output_group_labels.sqlx`
- changed: `dataform/definitions/tests/test_r9_mail_group_modulo_20.sqlx`

The approved plan in `plan/` was written before this change and is not edited. Where the plan and this note disagree, the code follows this note.
