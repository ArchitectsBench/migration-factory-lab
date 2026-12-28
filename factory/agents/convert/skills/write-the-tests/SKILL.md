---
name: write-the-tests
description: How to write the tests of a converted pipeline as Dataform assertions, one or more per rule and per trap. Use after the models are written.
---

# Tests

Two kinds of test exist in this factory. You write the first kind.

1. Your tests: assertions. Each is a query that must return no rows. They run in BigQuery with the pipeline.
2. The comparison with the expected output, every row and every column. Plain code does this. You never see the
   expected rows, so do not try to write this test.

Where the plan lists a test that compares an output with today's output, plain code already does it. Say so in
your summary. Write assertions for everything else.

## What a good assertion does

It states a rule against the data, from the other side. The model applies the rule; the test looks for a row
that breaks it, using the source tables again, in different words than the model where you can.

| The rule | The assertion returns rows when |
|---|---|
| Only rows with a property pass | a row in the model does not have the property (look the property up again in the source) |
| Rows on a list are removed | a row in the model matches the list |
| Rows are removed by a date or age limit | a row in the model is on the wrong side of the limit |
| One row per key | a key appears more than once |
| A value is chosen by priority | a row has the lower-priority choice although the higher one exists in the source |
| A label is set by a condition | a row's label does not fit the condition |
| Two outputs split one set | a key is in both, or a key of the set is in neither |
| Nothing is lost between two models | a row of the first model that no rule removes is missing in the second |
| A column must be filled | the column is NULL or empty |

## Tests for traps

- Steps that were switched off and are left out: a test that the result still holds a row the switched-off step
  would have removed proves it was left out on purpose. Write it only if such rows exist in the source; a test
  that returns rows on correct data is a wrong test.
- A value typed in by hand that removes or changes named records: test that those records are absent or changed.
- A run parameter: test that no row in the output is on the wrong side of it.

## Rules for tests

- Every rule and every trap you build needs at least one test that covers it. List it in `conversion.json`.
- A test must be able to fail. `SELECT ... WHERE FALSE` is not a test.
- A test must pass on correct output. Do not assert a count, a total or a value you cannot derive from the
  workflow files and the plan.
- Use the run parameters in tests exactly as in the models.
- Keep each test to one rule, so that a failed test names the rule that broke.
