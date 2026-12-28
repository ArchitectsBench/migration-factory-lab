---
name: bigquery-target
description: What changes when a chain of Alteryx workflows becomes SQL on BigQuery in a Dataform project, and how to decide what to combine. Use when proposing the target shape.
---

# The target: BigQuery, as a Dataform project

## Shape

- One pipeline of SQL models with declared dependencies, instead of several workflows run by hand in order.
- Sources are declared once. Each model is a table or a view. Tests are assertions that run with the pipeline.
- Values that change per run are project variables, set when the pipeline is started. Nobody edits code to run it.

## What to combine

- A hand-over that exists only because the work was split into files (a staging table reloaded by one workflow
  and read by the next, a file written by one and read by the next) becomes a dependency between models. The
  write step and the read step both disappear. Keep the hand-over point as a named model when it is a useful
  place to test or to look at the data.
- Moves between the database and Alteryx disappear: everything runs in one place.
- Do not put everything into one statement. Aim for a few models, each with one job that a person can name
  (pick, exclude, de-duplicate, split). Name them, and say which tools each one replaces.
- Keep every result the business receives today, in the same grain and with the same columns, unless the owner
  agrees to a change. If a result is a file today, say how the file will be produced, or that a table replaces it.
- Sources kept as files by people have to arrive in BigQuery somehow. Say that this is needed and propose how
  (a loaded table, an external table). It is a dependency of the project, and a question for the owner.

## SQL from another database

Queries and in-database expressions in the workflows use the source database's functions. Common ones and
what they become in BigQuery:

| Source function | BigQuery | Mind |
|---|---|---|
| `NVL(a, b)` | `IFNULL(a, b)` or `COALESCE(a, b)` | |
| `NVL2`, `DECODE` | `IF`, `CASE` | `DECODE` treats two missing values as equal; `CASE` does not |
| `TO_DATE(text, mask)` | `PARSE_DATE(format, text)` or a `DATE` literal | The format letters differ |
| `TO_CHAR(date, mask)` | `FORMAT_DATE(format, date)` | |
| `ADD_MONTHS(d, n)` | `DATE_ADD(d, INTERVAL n MONTH)` | Check the last days of a month: the two do not always land on the same day |
| `MONTHS_BETWEEN` | `DATE_DIFF(..., MONTH)` | See below |
| `SYSDATE`, `TRUNC(SYSDATE)` | `CURRENT_DATE()` or, better, the run date as a variable | A result that depends on today cannot be re-run for a past date |
| `TRUNC(date)` | `DATE(...)`, `DATE_TRUNC` | |
| `SUBSTR`, `INSTR`, `LENGTH` | `SUBSTR`, `STRPOS`, `LENGTH` | |
| `ROWNUM` | `ROW_NUMBER() OVER (ORDER BY ...)` | Needs an explicit order |
| `MINUS` | `EXCEPT DISTINCT` | |
| `a || b` | `CONCAT(a, b)` or `a || b` | A missing value makes the whole result missing in BigQuery |
| `MOD(a, b)` | `MOD(a, b)` | Both sides must be whole numbers |
| `TO_NUMBER(text)` | `SAFE_CAST(text AS INT64)` | Decide what a value that is not a number becomes |

## Differences that change results

- **Date differences.** `DATE_DIFF(a, b, YEAR)` counts how many times the year changes between the two dates.
  It does not count full years. Any rule about full years or full months between two dates must be written so
  that the day of the month counts. State the rule in words, with the exact day on which a row starts to
  qualify, and let the converter write SQL that does exactly that.
- **Missing values.** `x != 'A'` and `x NOT IN (...)` are neither true nor false for a missing `x`, so the row is
  dropped. If today's logic keeps such rows, the SQL must say so explicitly.
- **Empty text and missing values** are two things in BigQuery. In some source databases they are one.
- **Text comparison** is exact: case and trailing spaces count.
- **Order.** A table has no order. Anything that today relies on sorted rows needs `ROW_NUMBER()` with a full
  `ORDER BY` including a tie-breaker, or `QUALIFY`.
- **Types.** Decide the type of every key column once (whole number or text) so that joins do not fail to match.
  A number kept as text with leading zeros is the usual accident.
- **Replace or add.** A model that is rebuilt on every run replaces its table. If a workflow adds rows today,
  say whether history must be kept.

## What to write in the plan

A list of changes, each with: what happens today, what happens on BigQuery, and whether the result could differ.
Name the proposed models and, for each, the workflows and tools it replaces. Name the run variables.
