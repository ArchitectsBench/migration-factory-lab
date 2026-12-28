# Catalogue mailing

Checked in by a migration factory: a small tool that has AI agents turn a set of Alteryx workflows into SQL for BigQuery, organised as a Dataform project, and that tests the result itself.

## What is here

| Folder or file | What it is | Who made it |
|---|---|---|
| `plan/plan.md`, `plan/plan.json` | One plan across all the workflows | An AI agent. Approved by a person |
| `plan/decisions.json` | The person's decisions on what the plan left open | A person |
| `dataform/definitions/` | The converted code and its tests | An AI agent. Not edited by hand |
| `dataform/workflow_settings.yaml` | The settings of the Dataform project | Plain code |
| `conversion.json` | What each file is for, by the agent's own account | An AI agent |
| `test_report.md`, `test_report.json` | What was compiled, run and compared, as counts | Plain code |
| `changes/` | One note per change asked for after the plan was approved | Plain code |

## Where it came from

- Plan approved by Nara on 2026-12-18T14:10:15Z.
- Last changed in `convert-02`, 1 of 3 allowed attempts, model `gemini-4-hydrogen`, 398,640 tokens.
- 24 files under `dataform/definitions/`.

## Changes made after the plan was approved

The code departs from the approved plan in `plan/` for exactly these. The plan files are left as approved.

- `changes/change-01.md`: `Hold back every 10th member number instead of every 20th.`

## Honest labels

- The test compares with expected outputs that are kept outside this repository. See the test report for what they are and how many rows matched.
- A pass means the outputs matched on the data that was tested. It says nothing about other data.
- The code was written by an AI agent and was not fixed by hand.
- This is the tool's own demo. Everything in it is made up: the business, the workflows, the tables and the people. The expected outputs were calculated by a hand-written script from the rules in plain words; they are not the output of an Alteryx run.
