---
name: same-result-as-today
description: What it takes for a rebuilt pipeline to give exactly the rows and columns today's workflows give. Use while writing each model and before finishing.
---

# The same result as today

Your outputs are compared with today's outputs as text, every row and every column. The order of rows is not
compared. A missing value and an empty text count as the same in the comparison. Everything else must be equal.

## Columns

- Each output has exactly today's columns, with today's names, in today's order. Take them from the last tool that
  shapes the data before the output tool (usually a Select, or the query of an in-database stream).
- A column added along the way and dropped before the output must not appear. A column renamed along the way has
  its last name.
- An output that is a hand-over between two workflows has the columns the first workflow wrote, not the columns
  the second one kept.

## Rows

- Build every rule exactly as the tool has it: the same comparison (`<` is not `<=`), the same values, the same
  fields.
- A filter's unknown case: a row whose condition is NULL does not pass a filter. If today's step lets such rows
  through on the other output and that output is used, handle NULL on purpose.
- An exclusion removes a row when at least one match exists. It must not multiply rows when several matches exist.
- A join that brings in a value from another table can multiply or drop rows. Check the grain before and after:
  how many rows per key go in, how many come out, and what happens to a key without a match.
- A choice between alternatives ("take this one if there is one, else that one, else none") must give exactly one
  row per key or none, in today's priority, and must behave as today when a key has several candidates of the
  same kind.

## Order-dependent steps

"First row per key" is only defined by the order the rows arrive in. Find the sort that feeds it and use exactly
those fields and directions in the `ORDER BY` of the window. If today's order leaves ties, say so in your summary
and add the smallest tie-breaker that cannot change today's result on the data described.

## Values

- Text is compared exactly: letter case, spaces, punctuation.
- A date prints as `YYYY-MM-DD`. A whole number prints without decimals. Do not format numbers or dates in the
  SQL unless today's workflow does.
- A label written by a formula today is written with exactly today's text.
- Date arithmetic: translate the function, keep the amount and the unit, and keep the direction of the comparison.

## What is switched off, typed in or patched

- Tools that are switched off do not run today. Do not build them, unless a decision says to.
- A value typed into a tool applies today. Build it: as a run parameter when it changes per run, as a constant or
  as a small reference list otherwise, as the plan says.
- A single record or a short list removed or changed by hand is part of today's result. Build it where the plan
  puts it, and make it easy to see: a named step with a comment, never buried in a longer condition.

## Before you finish

For each output, walk once more from the source tables to the output and ask: which rows can enter, which rule
removes which rows, what is the grain at each step, which columns leave. Then compare your column list with the
tool that shapes today's output, name by name.
