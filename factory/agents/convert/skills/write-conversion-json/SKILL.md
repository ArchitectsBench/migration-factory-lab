---
name: write-conversion-json
description: The exact shape of conversion.json, the data file that says what each definition file is for. Use last, after the files are written.
---

# conversion.json

Plain code reads this file. It decides which table is compared with which expected output, sets the run
parameters, and checks that nothing of the plan was skipped silently. Write it from what you actually wrote.

```json
{
  "process": "the process name",
  "summary": "Three to eight sentences: what was built, what was left out and why, which proposals of the plan were not built because of a decision, anything a reviewer should look at first.",
  "run_parameters": [
    {"name": "run_date", "value": "2020-01-31", "meaning": "what it is", "replaces": "where the value was typed in today"}
  ],
  "models": [
    {"name": "model_name", "file": "definitions/model_name.sqlx", "does": "one sentence",
     "rules": ["R1", "R2"], "traps": ["T1"]}
  ],
  "outputs": [
    {"today": "the output's name exactly as in sources.json under outputs_to_reproduce",
     "model": "model_name", "key": ["column that identifies a row"]}
  ],
  "tests": [
    {"id": "A1", "file": "definitions/tests/test_something.sqlx", "checks": "one sentence", "covers": ["R1"]}
  ],
  "coverage": [
    {"id": "R1", "status": "built", "where": ["model_name"], "why": ""},
    {"id": "T3", "status": "left_out", "where": [], "why": "the reason, for example: switched off today, and the owner decided to keep today's result"}
  ]
}
```

## Rules the check applies

- `run_parameters`: one entry for every `dataform.projectConfig.vars.<name>` used in any file. `value` is text.
  An empty list when there are none.
- `models`: every model file, once. `name` equals the file name without the ending. `rules` and `traps` hold ids
  from the plan.
- `outputs`: one entry for every output in `sources.json` under `outputs_to_reproduce`, with `today` spelled
  exactly as there. `key` lists the columns that identify one row of that output; leave it empty if no column
  does, and whole rows are compared.
- `tests`: every test file, once. `covers` holds rule and trap ids from the plan.
- `coverage`: one entry for every rule id and every trap id of the plan. `status` is `built` (then `where` names
  the model or models) or `left_out` (then `why` gives the reason).
- Every id with status `built` appears in the `covers` of at least one test.
- Every definition file that is not a source declaration is listed as a model or as a test.
