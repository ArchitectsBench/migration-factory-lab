# Catalogue mailing: hand-over note

This is what a developer receives. It is written the way such notes usually are: short, and not complete.

The book club mails a catalogue every month. An analyst runs three Alteryx workflows, in this order,
on the first working day of the month before the issue:

1. `1 - Select Members.yxmd` picks the members and reloads a staging table in the database.
2. `2 - Apply Exclusions.yxmd` takes out people who must not be mailed and writes a hand-over file.
3. `3 - Dedupe and Control.yxmd` makes the final mailing list and the control group.

The analyst changes the date inside the workflows before each run.

- Database connection in the workflows: `BOOKCLUB_DB`. Tables: `members`, `addresses`,
  `mail_opt_outs`, and the staging table `stg_candidates`.
- The do-not-contact list is a file kept by the membership desk on the marketing share.
- The files for an issue go to a folder named after the issue month on the marketing share.
- `data/` holds an extract of the tables and the do-not-contact file as they were on 2026-12-01.

Wanted: the same result without Alteryx, as SQL on BigQuery, with tests.
