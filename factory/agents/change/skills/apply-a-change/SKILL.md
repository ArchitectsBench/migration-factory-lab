---
name: apply-a-change
description: How to make one change, asked for in plain words, in a converted project that already passed its tests, without touching anything else. Use first, before editing any file.
---

# Applying a change

## What counts

1. `change.json` goes first, for the one thing it names.
2. Then the owner's earlier decisions, then the plan. They still hold for everything else.
3. The project as it stands is correct for the process before the change: it was tested, every output against
   the expected output. Treat every line you do not need to change as right.

An earlier decision to keep today's result was about the conversion. It does not forbid a change the owner now
asks for. It does mean: outside this change, today's result stays.

## Reading the other how-to files when making a change

They were written for building the project the first time. For a change, read them like this:

- Where they name the workflow files, the plan or a decision as the only sources for a value or a condition:
  the change request is a source too, for the one thing it names.
- Where they say your outputs are compared with today's outputs: for a change they are compared with the
  expected outputs of the change. For everything the change does not name, that is still today's result.
- Where they say that a value typed in more than one place becomes one run parameter: that was a choice for the
  first build. Do not introduce a run parameter for a change unless the request asks for one.
- Where they tell you to write every file: you edit what is there.

## Find every place

A rule usually lives in more than one place. Look for it in:

- the model that applies it, and any later model that repeats it or relies on it;
- the same value or condition written again somewhere else: in another model, or in a test;
- the tests that state the rule, and the tests that state what follows from it;
- comments on top of files and `description` texts in config blocks;
- `conversion.json`: the `does` of a model, the `checks` of a test, the `summary`.

Read each file before you edit it. Do not rely on its name.

## Make the change

- Change the value or the condition where it is defined. If the same value is typed in several files, change all
  of them, and say so. Do not turn it into a run parameter unless the request asks for that: a setting that
  changes how the project is run is a change of its own.
- Keep the names of models, columns and files. Keep the order of columns. An output keeps its shape unless the
  request is about its shape.
- Think about which outputs will move and which will not. An output that is produced before the changed step
  must come out exactly as before.
- Do not add a rule, a filter or a tie-break the request does not name.

## Tests

- A test that states the old behaviour must now state the new one. Edit it; do not delete it.
- Make sure at least one test would fail if the change were undone.
- Tests of rules the change does not touch stay as they are.

## conversion.json

Keep everything that is still true. Update what the change made untrue (`does`, `checks`, `summary`). Add, at the
top level, a `changes` list with one entry for this change:

```json
"changes": [
  {"id": "the id from change.json", "what": "What is different now, in one or two plain sentences. If the request could be read in two ways: which reading you took.",
   "files": ["definitions/the_model.sqlx", "definitions/tests/test_the_rule.sqlx"]}
]
```

`files` lists every definition file you changed, added or removed. If `changes` already holds entries of earlier
changes, keep them and add yours.

The `coverage` list keeps one entry for every rule and trap of the plan. A rule that the change alters is still
`built`: it is built in its new form. Say in the `changes` entry which rule of the plan it alters.
