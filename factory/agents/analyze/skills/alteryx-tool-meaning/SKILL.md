---
name: alteryx-tool-meaning
description: What the common Alteryx tools do, including the behaviour that is easy to miss when rewriting them as SQL. Use while going through the tools of a workflow one by one.
---

# What the tools mean

Read each tool as a rule in plain words: "keep orders that are not cancelled", not "filter tool 4".

## Two families

- **In-database tools** (their plugin name starts with `LockIn`): Connect, Filter, Join, Select, Formula,
  Summarize, Union, Sample, Write Data. They build one SQL statement that runs inside the source database.
  Their expressions are written in the source database's own SQL, with its functions and its rules.
- **Standard tools**: they run inside Alteryx, on data that was read from a file or pulled out of the database.
  Their expressions are Alteryx expressions, not SQL.
- **Data Stream Out** moves the data from the database into Alteryx. **Data Stream In** moves it back.
  Everything after a Data Stream Out follows Alteryx rules.

## Tool by tool

| Tool | What it does | Easy to miss |
|---|---|---|
| Connect In-DB, Input Data | Reads a table, a query or a file | A query can already hold filters, joins and typed-in values. Read the whole query. |
| Filter | Splits rows on a condition | The standard tool has two outputs, True and False. Check which one is connected onward. A row whose condition cannot be decided because a value is empty goes to False. |
| Join (standard) | Matches two inputs on key fields | Three outputs: J matched, L left rows with no match, R right rows with no match. Taking only L is a way to remove everyone found on a list. A key that occurs several times on one side multiplies the rows. |
| Join In-DB | The same, inside the database | One output. The kind of join (inner, left outer, right outer, full outer) is a setting. A left outer join followed by a test for "no match" removes the matched rows. |
| Select | Drops, renames and retypes columns | A change of type can cut off text or turn a value that does not fit into an empty value. |
| Formula | Adds or replaces a column | An expression can hold a business rule and typed-in values. |
| Sort | Orders rows | Rows with equal sort keys have no promised order. |
| Unique | Keeps the first row of each group of equal key values (output U) and sends the rest to D | "First" means first in the order the rows arrive. Which row survives depends on the Sort before it. |
| Sample | Keeps the first N, the last N, every Nth row, or a random share | First, last and Nth depend on the order of arrival. A random share cannot be repeated exactly. |
| Summarize | Groups and aggregates | Changes the grain of the data. |
| Union | Stacks inputs | Can keep duplicates. Columns are matched by name or by position. |
| Output Data, Write Data In-DB | Writes a file or a table | Replace, add or create new is a setting. |
| Browse | Shows data to the person | No logic. It leaves nothing behind. |
| Comment, Tool Container | Notes and grouping | No logic of their own, but the text often explains why a step exists, or that it is old. A container can be switched off, and then every tool inside it is off. |

## Alteryx expressions are not SQL

- Comparing text with `=` is exact: upper and lower case differ. `Contains` ignores case unless told otherwise.
- `IsNull` and `IsEmpty` are different tests. An empty text and a missing value are two things in Alteryx and
  may have been one thing in the source database.
- Date functions (`DateTimeDiff`, `DateTimeAdd`, `DateTimeToday`) count in their own way. A difference in years
  or months is not always "full years or months lived". Write down exactly which dates the expression would
  keep and which it would drop at the edge.
- `IIF` and `IF ... THEN ... ELSE ... ENDIF` are the conditional forms.

## For every tool decide one of four things

- **convert**: it carries a rule that the new pipeline must keep.
- **drop**: it exists only because of how Alteryx or the split into files works (a hand-over write, a move
  between database and Alteryx, a column tidy-up that the new SQL does not need). Say why.
- **not_logic**: comments, containers, browse.
- **switched_off**: it does not run today. See the skill `find-the-traps` before deciding anything about it.
