---
name: build-from-the-plan
description: How to read an approved plan and the owner's decisions and turn them into a list of what to build. Use first, before writing any file.
---

# Build from the plan

## What counts

1. `decisions.json` goes first. A decision is the owner's answer to something the plan left open, or the owner
   overruling a proposal of the plan.
2. Then `plan.json`. It is the plan that was approved. Its `combine.models` are the models to build, by name.
   Its `rules` and `traps` are what the models must carry. Its `typed_values` say which values become run
   parameters, which stay constants and which become reference data.
3. `plan.md` says the same with more words. Read it for detail. If the two differ, the data counts; mention the
   difference in your `summary`.
4. The workflow files say how each step behaves today. The plan is a description; the files are the behaviour.

## Proposals are not orders

A plan often proposes improvements: a stricter rule, a tidier tie-break, a filter switched back on. A proposal is
built only when a decision says so. Look in every trap's `proposal`, in `bigquery_changes` and in
`open_questions` for sentences that would change which rows or values come out. For each one:

- a decision says "do it": build it;
- a decision says "keep today's result", or no decision speaks of it: build today's behaviour and record the
  proposal as not built, with the reason, in your `summary`.

When the owner decided "the same rows as today", every such proposal is off. Today's behaviour is what the
workflow files do when they are run as they stand: steps that are switched off do not run, values typed in by
hand apply, and a one-off patch that is in the files today is part of today's result.

## From plan to build list

Before writing, make this list for yourself:

- each model of the plan: which workflow tools it replaces, which rules and traps it carries, what it reads;
- each run parameter: its name, the value for this run (the value typed into the workflows today), every place it
  was typed;
- each constant and each piece of reference data, and where it will live;
- each output in `sources.json` under `outputs_to_reproduce`, and the model that will stand for it. An output
  that is a hand-over between two workflows today still needs a model, because it is compared too;
- each rule and each trap, with the model that will carry it or the reason it is left out.

A trap whose treatment is "not carried over" (for example steps that are switched off) is left out on purpose.
Record it as left out with the reason. A test that proves it was left out is welcome.

## Do not

- Do not add a rule the plan does not have.
- Do not rename the plan's models.
- Do not drop a column or a row because it looks unneeded.
- Do not merge two outputs into one or split one into two.
