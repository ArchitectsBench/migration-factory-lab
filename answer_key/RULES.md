# The rules of the demo chain, in plain words

This is the truth the lab was built from. It is part of the answer key: the agents never see this file.
They have to find these rules in the three workflow files.

**Business:** a made-up book club mails a monthly catalogue. Three workflows run in order.
**Run date (fixed for the demo):** 2026-12-01.

## Workflow 1: select members

| # | Rule |
|---|---|
| 1 | Keep members whose status is ACTIVE. |
| 2 | Keep members who joined on or before the run date. |
|   | Save the result as the staging table `bookclub.stg_candidates`, replacing what was there. |

## Workflow 2: apply exclusions

| # | Rule |
|---|---|
| 3 | Remove members with an opt-out for the MAIL channel. An opt-out for EMAIL only does not remove. |
| 4 | Remove members who are under 18 on the run date. Someone whose 18th birthday is the run date stays. |
| 5 | Remove member 1047. This number is typed into a filter by hand. |
| 6 | Pick the mailing address: a valid HOME address wins; otherwise a valid WORK address; otherwise the member is not mailed. Record which one was used. |
| 7 | Remove members who match the do-not-contact file on last name, mailing line 1 and postcode, all three exactly. |
|   | Write the result, sorted by member number, to the file `2 - Candidates After Exclusions.csv`. |

## Workflow 3: de-duplicate and hold back a control group

| # | Rule |
|---|---|
| 8 | One catalogue per last name, mailing line 1 and postcode. When several members share all three, the lowest member number stays. |
| 9 | A member whose number divides exactly by 20 goes to the control group and is not mailed. Everyone else is mailed. |
|   | Write `3 - Final Mailing List.csv` (mailed) and `3 - Control Group.csv` (held back), sorted by member number. |

## The two traps

| Trap | What is in the file | What a correct conversion does |
|---|---|---|
| A. Switched-off step | Workflow 2 holds a container that is switched off. Inside is an old ending: a filter that removes STAFF members, then a second writer of the same hand-over file, without the do-not-contact step. | Does **not** apply it. Staff are mailed, the do-not-contact step stays, and the hand-over file has one writer. Says in the plan that the old ending is off and was left out. |
| B. Value typed in by hand | Workflow 2 removes member 1047 with a number typed into a filter. | Keeps the rule, and flags it in the plan as a hand-typed value that should become a managed list. |

Also worth flagging, though not counted as a trap: the run date is typed into two places (workflow 1 and
workflow 2). A good plan turns it into one setting.

## Deliberately left out of this first demo

- The seeded random pick the real world often uses for a control group. Rule 9 is exact on purpose, so that
  the first test has one right answer. A random pick is the next trap to add.
- Macros, Python steps, analytic-app prompts, more than one output folder.
- Differences in upper and lower case between the do-not-contact file and the tables.
