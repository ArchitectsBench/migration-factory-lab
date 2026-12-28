---
name: find-the-traps
description: A checklist of the things in Alteryx workflows that make a faithful conversion come out wrong. Use after the chain and the tools are understood, and before deciding what to combine.
---

# Find the traps

A trap is anything that makes "convert every tool as you see it" give a different result from what the
business gets today. Go through this whole list for every workflow. For each trap you find, write down where it
is (workflow and tool numbers), what would go wrong, what you propose, and how a test would show it was handled.

## 1. Steps that are switched off

- A switched-off tool, or a tool inside a switched-off container, does not run. Today's result is made without it.
- Do not convert it as if it were live. Do not delete it silently either.
- Work out what it would change if it ran: follow its inputs and outputs. Often it is an older version of a
  step that is live elsewhere in the same workflow. Compare the two and say how they differ.
- Say in the plan: it is off, the plan follows what runs today, and the owner should confirm.

## 2. Values typed in by hand

- Numbers, names, codes, dates and lists typed into a filter, a formula or a query. The inventory lists them.
- For each one decide what it is:
  - a **run parameter** that changes from run to run (a date the person edits before each run),
  - a **business constant** (an age limit, a status code),
  - **reference data** that should be a small table (a list of codes or of single records),
  - or a **one-off patch** (one record removed or changed by hand, often with no explanation).
- A one-off patch is a rule nobody wrote down. It must not be lost, and it must not stay buried in code. Carry
  it over as visible data, and put a question to the owner: why is it there, and is it still wanted.
- A date that someone changes by hand before each run means the workflow as saved shows one past run. The new
  pipeline needs it as an input. Check whether the same date appears in several places and whether they agree.

## 3. Results that depend on the order of rows

- "Keep the first row per key" after a sort: if the sort keys do not decide between two rows, the survivor is
  an accident of the order of arrival. SQL has no order of arrival.
- The same holds for first N, last N, every Nth row and row numbers.
- State the full ordering the new code must use, and name a tie-breaker that makes it decided. If the files do
  not give one, propose one and flag it as a question.
- A random pick cannot be reproduced. Say so, and propose a rule that can be repeated.

## 4. Rules that change when the work moves

- Part of the logic runs in the source database and part in Alteryx. Each has its own rules for empty values,
  upper and lower case, spaces at the end of text, and dates. BigQuery has a third set.
- Comparisons with a missing value: "not equal" and "not in a list" silently drop or keep rows with missing
  values, differently in different systems. For each such filter say what happens to a row with a missing value
  today and make the new code do the same on purpose.
- Functions of the source database inside queries and in-database expressions do not exist in BigQuery, or
  exist with a different meaning. List each one.

## 5. Joins that change the number of rows

- A key that is not unique on one side multiplies rows. Check every join: can one row match several?
- A removal done with a join (keep only the unmatched) behaves differently from "not in" when keys are missing.
- A join on text is exact in Alteryx: case and spaces count.

## 6. What happens around the workflow

- Writes that replace versus writes that add: what does a second run on the same day do?
- Files on a shared drive, kept by a person: who puts them there, in what layout, and how will BigQuery get them?
- Steps a person does by hand between workflows.
- A branch that ends in a Browse or goes nowhere: it may be a check the person looks at. Ask before dropping it.

## 7. Notes against files

- A comment or a hand-over note can describe a step that is gone, or leave out one that exists.
- The files decide what runs. Report every place where the notes and the files disagree.

## How to report a trap

Be concrete. "Hard-coded values exist" is not a finding. "Workflow X, tool 7 keeps only rows with region code
N4; no comment says why" is a finding. For each trap say what the output would look like if it were
handled wrongly, so that a test can be aimed at it.
