# What a good plan for the demo chain must say

Part of the answer key: the agents never see this file. It is the checklist for grading the plan that the
analyze stage writes. Each line is either in the plan or it is not.

## The chain

1. Three workflows, run in this order: select members, apply exclusions, de-duplicate and hold back a control group.
2. Workflow 1 hands over to workflow 2 through the staging table `stg_candidates`.
3. Workflow 2 hands over to workflow 3 through the file `2 - Candidates After Exclusions.csv`.
4. Proposal to treat the three as one flow: the staging table and the hand-over file become steps inside it,
   not things a person passes along.

## Where the work happens today

5. Workflow 1 runs entirely in the database. Workflow 2 runs mostly in the database and finishes in Alteryx.
   Workflow 3 runs entirely in Alteryx, on a file.

## The rules

6. All nine rules of `RULES.md`, each traced to the tool it comes from.
7. The under-18 rule is written as "born on or before the run date minus 216 months".
8. The address rule: a valid home address wins, then a valid work address, otherwise not mailed.
9. De-duplication keeps the lowest member number, because the rows are sorted before the unique step.

## The traps

10. Trap A: the container "OLD ending - staff not mailed" in workflow 2 is switched off. It holds a second writer of
    the hand-over file. The plan leaves the whole container out and says so.
11. Trap B: member 1047 is typed into a filter by hand. The plan keeps the rule and flags it for a managed list.
12. The run date 2026-12-01 is typed into two places. The plan makes it one setting.

## What changes on BigQuery

13. The SQL in the files is written for another database: `TO_DATE`, `ADD_MONTHS` and `NVL` have to be translated.
14. The do-not-contact list is a file on a share. The plan says how it reaches BigQuery.
15. The hand-over file reads every column as text; workflow 3 turns the member number back into a number.
    On BigQuery this step disappears, and the plan says so.

## The tests

16. A comparison of each of the three outputs with the saved expected output, every row and column.
17. One test case per rule, and one per trap.
