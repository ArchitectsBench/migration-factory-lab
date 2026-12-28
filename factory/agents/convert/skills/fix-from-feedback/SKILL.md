---
name: fix-from-feedback
description: How to read the message that comes back after a failed test and find the cause. Use whenever you are told that something did not pass.
---

# Fixing from feedback

The message is made by plain code. It holds facts only: what the shape check found, what Dataform's compiler
said, which model or test failed in BigQuery and why, and for each compared output the counts and the names of
the columns that differ. It never holds an expected row or value. Do not ask for them and do not guess them.

## Work in this order

1. Shape check findings: fix each one exactly. They are about files and `conversion.json`, not about logic.
2. Compile errors: the file and the message are given. Usually a wrong `ref`, a missing config, a stray semicolon.
3. A model that failed in BigQuery: read the reason. It is BigQuery's own error for your SQL.
4. Outputs that do not match: see the table below. Start with the earliest output in the chain that does not
   match; later ones often differ only because of it.
5. A test of yours that failed while the outputs match: the test is wrong. Fix the test, not the model.

## Reading a comparison

| What you are told | Likely causes, to check in the workflow files |
|---|---|
| Columns missing or extra | The output's field list: a field dropped, kept, or renamed in the last shaping tool. |
| Columns in a different order | The same tool: its field order. |
| Your model made more rows than expected | A rule is missing or too loose; a comparison lets the boundary value through; a join multiplies rows; a step that removes records by hand is not built. |
| Your model made fewer rows than expected | A rule is too strict; an inner join drops keys that have no match; you built something that is switched off or only proposed; NULL fails a condition that today lets the row through. |
| Same number of rows, some missing and as many extra | A choice picks a different record: a tie-break, a sort direction, a priority. |
| Rows on both sides differ in one column | That column's expression: a label, a priority between alternatives, NULL against empty text, a date or number written differently. |
| Rows could not be matched by key | The key you named is not unique in your output, or not a column of it. |

## How to find the cause

- Go back to the workflow file and read the tool's settings again, word by word. Most mismatches come from one
  operator, one field or one output anchor read wrongly.
- Use the counts. If 3 rows are extra, look for a rule that would remove about 3 rows. If a column differs in a
  third of the rows, look for a branch of an expression, not a typo.
- Change one cause at a time when you can tell them apart. Say in your reply what you changed and why.
- Do not weaken or delete a test to get a pass. Do not add a condition that has no source in the workflow files,
  the plan or a decision.
