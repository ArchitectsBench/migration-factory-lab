---
name: write-the-plan
description: The sections of the plan document and the exact shape of the plan data file. Use last, when writing plan.md and plan.json.
---

# Write the plan

Two files, saying the same thing: `plan.md` for people and `plan.json` for code.

## plan.md

Plain words. Short sentences. Tables where they help. These sections, in this order:

1. **Summary**: what the process does, in five lines at most. What the plan proposes, in three.
2. **The chain**: the order of the workflows and what each hands to the next. Sources, hand-overs, results.
   What a person does by hand today.
3. **The rules**: every business rule, in the order the data meets it, numbered R1, R2 and so on. For each one:
   the rule in plain words, the exact values it uses, and where it is (workflow and tool numbers).
4. **Traps**: numbered T1, T2 and so on. For each one: where it is, what would go wrong, what the plan proposes,
   how a test would show it.
5. **What to combine**: the proposed models, what each one does, which workflows and tools it replaces. What
   disappears and why.
6. **What changes on BigQuery**: every difference between today and the target that could change a result.
7. **Values that change per run, and reference data**: every typed-in value and what becomes of it.
8. **Tests**: numbered Q1, Q2 and so on, with what each one covers.
9. **Open questions for the owner**: what the files cannot tell, and why it matters.
10. **Every tool accounted for**: one table per workflow: tool number, kind, what happens to it.

## plan.json

One JSON object. No comments, no text around it. These keys, all required:

```json
{
  "process": "name of the process",
  "summary": "a few sentences",
  "chain": [
    {"order": 1, "workflow": "workflow name as in the inventory", "reads": ["..."], "writes": ["..."],
     "hands_over_to": "next workflow name, or empty", "through": "table, file or none", "name": "what is handed over"}
  ],
  "done_by_hand": ["each thing a person does by hand today"],
  "rules": [
    {"id": "R1", "rule": "plain words", "values": ["exact values used"],
     "workflow": "workflow name", "tool_ids": [1, 2]}
  ],
  "traps": [
    {"id": "T1", "what": "what was found", "workflow": "workflow name", "tool_ids": [3],
     "risk": "what would go wrong", "proposal": "what the plan does about it", "test": "how a test would show it"}
  ],
  "combine": {
    "proposal": "the target shape in a few sentences",
    "models": [
      {"name": "model_name", "does": "one job in plain words",
       "replaces": [{"workflow": "workflow name", "tool_ids": [1, 2]}]}
    ],
    "disappears": [{"what": "what is no longer needed", "why": "reason"}]
  },
  "bigquery_changes": [
    {"topic": "short name", "today": "what happens today", "on_bigquery": "what happens in the target",
     "could_change_result": true}
  ],
  "typed_values": [
    {"workflow": "workflow name", "tool_id": 4, "values": ["as in the inventory"],
     "meaning": "what the value is for", "treatment": "run_parameter, constant, reference_data, one_off_patch or not_carried_over",
     "note": "anything the owner should know"}
  ],
  "tests": [
    {"id": "Q1", "checks": "what it checks", "how": "how it is done", "covers": ["R1", "T1"]}
  ],
  "open_questions": [
    {"question": "the question", "why_it_matters": "what depends on the answer"}
  ],
  "tool_coverage": [
    {"workflow": "workflow name", "tool_id": 1, "decision": "convert, drop, not_logic or switched_off",
     "goes_to": "model name for convert; otherwise the reason in a few words"}
  ]
}
```

## Rules for the data file

- `tool_coverage` has exactly one entry for every tool of every workflow in the inventory. Use the workflow
  names and tool numbers exactly as the inventory gives them.
- `typed_values` has an entry for every entry of `typed_values` in the inventory, with the same workflow name
  and tool number. Steps that are switched off are included: say what becomes of the value.
- `decision` is one of `convert`, `drop`, `not_logic`, `switched_off`.
- `treatment` is one of `run_parameter`, `constant`, `reference_data`, `one_off_patch`, `not_carried_over`.
- Every id in a test's `covers` is the id of a rule or a trap in the same file. Every rule and every trap is
  covered by at least one test.
- Tool numbers are numbers, not text.

## Before you finish

Read both files once more against the inventory. Count the tools per workflow in `tool_coverage` and compare
with `tool_count` in the inventory. Check that the document and the data name the same rules, traps and models.
