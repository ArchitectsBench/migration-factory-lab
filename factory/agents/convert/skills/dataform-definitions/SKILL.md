---
name: dataform-definitions
description: The files of a Dataform project that are accepted here, and how each kind looks. Use when writing any file under dataform/definitions/.
---

# Dataform definition files

## What you write and what you do not

You write files ending `.sqlx` under `dataform/definitions/`, in small letters, digits and underscores. Suggested
layout:

```
dataform/definitions/sources/<table>.sqlx      one per source table you read
dataform/definitions/<model>.sqlx              one per model; the file name is the model's name
dataform/definitions/tests/<test>.sqlx         one per test
```

You do not write `workflow_settings.yaml`, `package.json` or anything outside `definitions/`. Plain code writes
the settings: the project, the location, the dataset the models go into, and the run parameters.

Four kinds of file are accepted. Each starts with a `config` block that gives its type.

## A source table (declaration)

```sqlx
config {
  type: "declaration",
  schema: "<source dataset from sources.json>",
  name: "<table name from sources.json>"
}
```

Nothing after the config block. Declare only tables listed in `sources.json`, with exactly that dataset and name.

## A model (table or view)

```sqlx
-- Which rule(s) and trap(s) of the plan this model carries, in one or two lines.
config {
  type: "table",
  description: "What this model holds, in one sentence."
}

SELECT
  ...
FROM ${ref("<another model or a declared source table>")}
```

- Read every source table and every other model through `${ref("name")}`. Never write a project or dataset name
  in the SQL. `ref` also tells Dataform the order in which to run things.
- Use `type: "table"` for every model that stands for an output and for every model another model reads.
- Do not set `schema`, `database` or `name` in the config of a model or a test. The file name is the name.
- One `SELECT` statement per file. Use `WITH` steps inside it to keep it readable, one step per rule.
- No semicolon at the end.
- No `js` block, no `pre_operations`, no `post_operations`, no `type: "operations"`, no `type: "incremental"`.

## A run parameter

A value that changes from run to run is a project variable. You use it like this:

```sqlx
WHERE some_date <= DATE '${dataform.projectConfig.vars.run_date}'
```

The variable is put into the SQL as plain text, so write the quotes and the type yourself. Declare every variable
you use in `conversion.json` under `run_parameters`, with its value for this run. Plain code sets it from there.
A value typed in two places today becomes one variable used in both places.

## A test (assertion)

```sqlx
-- What this test proves, and which rule or trap it covers.
config {
  type: "assertion",
  description: "One sentence."
}

SELECT ...
FROM ${ref("<model>")}
WHERE <the condition that must never be true>
```

A test passes when its query returns no rows, and fails when it returns any row. See `write-the-tests`.

## Names

- A model is named exactly as in the plan.
- A test file name starts with `test_`. No two files anywhere under `definitions/` share a file name.
