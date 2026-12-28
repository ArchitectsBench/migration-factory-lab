---
name: alteryx-to-bigquery-sql
description: How common Alteryx tools and in-database queries translate into BigQuery SQL. Use while writing each model.
---

# From Alteryx tools to BigQuery SQL

Follow the tools a model replaces in the order the data flows. Read each tool's settings in the workflow file;
the inventory only summarises them.

## Tools

| Today | In SQL |
|---|---|
| Input from a table, with or without a query | `FROM ${ref(...)}`. If the tool holds its own query, translate that query; it may already filter, join or rename. |
| Input from a file | The file is a table in BigQuery now (see `sources.json`). A file read as text gives text columns; see the note on types below. |
| Filter | The true output is `WHERE condition`. The false output is `WHERE NOT (condition) OR (condition) IS NULL`: a row whose condition is unknown goes out on the false side. Check which output is wired onward. |
| Formula | A new or replaced column. Apply the formulas in their order; a later one may use an earlier one. |
| Select | Renames, drops, reorders and retypes columns. The output's column list and order come from here. Fields that are unticked are gone. |
| Sort | An order. It matters only when a later step depends on it (first row per key, a sample, a row number, a file whose order is used). Carry it into that step. |
| Unique | The unique output is the first row per key in the incoming order: `QUALIFY ROW_NUMBER() OVER (PARTITION BY key ORDER BY <the incoming order>) = 1`. The duplicates output is every other row. |
| Join | J is the inner join. L is the left rows without a match, R the right rows without a match. See which outputs are wired onward: an exclusion is usually "L of a join". Fields ticked off in the join's own field list are dropped; a field name on both sides gets a prefix on the right side. |
| Union | `UNION ALL`, columns matched by name or by position as the tool is set. |
| Summarize | `GROUP BY` with the listed actions. |
| Sample, first N | Needs an order to be defined; take it from the sort before it. |
| Record ID | `ROW_NUMBER()` over the incoming order. |
| Output to a table or file | The model's `SELECT`. The file's column list and order are the model's column list and order. |
| In-database tools | The same meanings, already as SQL in the source database's dialect. |
| A container that is switched off | Nothing. The tools inside do not run. |

## An exclusion written as a join

"Remove the rows that have a match in another list" is clearest as `NOT EXISTS`:

```sql
WHERE NOT EXISTS (
  SELECT 1 FROM ${ref("the_list")} AS x
  WHERE x.key = t.key AND <the list's own conditions>
)
```

Put the list's own conditions inside the `NOT EXISTS`, not outside. Join on exactly the fields the tool joins on.

## Queries from another database

| There | BigQuery |
|---|---|
| `NVL(a, b)` | `IFNULL(a, b)` or `COALESCE(a, b)` |
| `TO_DATE('2020-01-31', 'YYYY-MM-DD')` | `DATE '2020-01-31'` or `PARSE_DATE('%Y-%m-%d', text)` |
| `ADD_MONTHS(d, n)` | `DATE_ADD(d, INTERVAL n MONTH)`; a negative `n` is `DATE_SUB` or a negative interval. Both clamp to the last day of a shorter month. |
| `SYSDATE`, `TRUNC(SYSDATE)` | `CURRENT_DATE()`; in a migration this is usually a run parameter instead |
| `DECODE(x, a, b, c)` | `CASE x WHEN a THEN b ELSE c END` |
| `a || b` | `CONCAT(a, b)` or `a || b`. In BigQuery a NULL part makes the whole result NULL. |
| `SUBSTR`, `INSTR`, `TRIM`, `UPPER`, `LOWER` | The same names; `INSTR` is also `STRPOS`. Positions start at 1. |
| `"Quoted Name"` | `` `quoted name` `` |
| `ROWNUM <= n` | `LIMIT n` after an explicit `ORDER BY` |
| `MINUS` | `EXCEPT DISTINCT` |
| `MOD(a, b)` | `MOD(a, b)` |
| An empty text treated as NULL | In BigQuery an empty text is not NULL. Decide per column; see `same-result-as-today`. |

## Types

- Use the column types in `sources.json`. Do not cast a column that already has the right type.
- A column that was text only because it travelled through a file can keep its real type inside the pipeline.
  What matters is that the output looks the same as today when written out as text.
- Compare text exactly unless the tool says otherwise: BigQuery text comparison is case-sensitive and does not
  trim. Alteryx string comparison in a Filter or Join is also case-sensitive.
- Write date values as dates. A date column prints as `YYYY-MM-DD`.
