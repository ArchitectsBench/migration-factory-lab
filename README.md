# Migration factory lab

**An agentic migration factory: three AI agents, running on Google Antigravity with Gemini, turn a chain of
Alteryx workflows into tested SQL on BigQuery, inside a harness that proves the result instead of trusting it.**

Three chained Alteryx workflows went in. A five-model Dataform pipeline came out that reproduces today's four
outputs exactly: **523 rows, every row and every column, zero differences**, with no hand edit to the SQL. Then
one sentence in plain words changed a business rule: the change was made and re-tested in under two minutes,
then checked in.

> Proof of concept, December 2026. Made-up data only: an invented book club that mails a monthly catalogue.
> Every number on this page comes from a recorded run, and the limits are stated as plainly as the results.
> The demo workflow files were generated in Alteryx's file format and read by this lab's own reader; they were
> never opened in Alteryx Designer. The "expected output" is a hand-written calculation, not an Alteryx run.
> The library that runs the agent loop is labelled Alpha by its maker.

![Three AI agents inside a harness of plain code and human approval: the eight steps](docs/eight-steps.svg)

The three agents are steps 3, 5 and 8. Everything around them is the harness: a person who approves, and plain
code that orchestrates, tests and records.

## What it achieved

| What | Result on the demo |
|---|---|
| **A plan across the whole chain**, not file by file | One agent run read 3 workflows (34 tools) and proposed one 5-model pipeline. It found both planted traps: a switched-off branch and a record removed by a hand-typed value. Two AI graders scored it 16 of 17 against a checklist it never saw |
| **Conversion that reproduces today's output** | 24 Dataform files with 15 tests. All four outputs matched the expected output at the first attempt: 189, 170, 154 and 10 rows |
| **A test the agent cannot pass by itself** | Plain code compiles, runs and compares. The agent is told counts and column names only. It never sees an expected row |
| **A change in plain words** | "Hold back every 10th member number instead of every 20th." Three definition files edited, all four outputs re-tested, passed at the first attempt in 107 seconds |
| **An audit trail** | Plan, decisions, code and test report pushed to a private repository, each commit verified file by file against the lab's own record |
| **Checked by attack, before the agents ran for real** | Before the plan, the conversion and the change, a separate reviewer was told to break the new code. The three reviews found 6 serious faults and a list of smaller ones. Every serious one was fixed and covered by a test before the real run; what was left is listed in the evidence. 147 unit tests pass without any AI |
| **Cost** | About 2 million tokens for the whole of stage 2, probes included. The conversion took 5 minutes, the change under 2 |

## Why this matters

Moving analytics workflows off a desktop tool is usually slow manual work: someone reads each workflow, rewrites
it, and hopes the numbers still match. The risky parts are the ones nobody wrote down, such as a step that was
switched off years ago or a value somebody typed in by hand.

This lab tests a different way of working, and shows that it holds on a small but realistic case:

- **The plan comes first, and a person approves it.** The agent reads the whole chain and says what it found,
  what it would combine and what it could not decide. Nothing is converted until someone has read that.
- **The proof is objective.** Passing means the converted code produced the same rows as today, checked by code
  that has nothing to do with the agent.
- **The agent cannot grade itself, and cannot see the answers.** That is a property of how the factory is
  built, not a request in a prompt.
- **Everything leaves a trail.** Who approved what and when, every attempt, every file fingerprint, and a
  commit that can be checked against the record.

## The agents

| Agent | Its job | Skills it can look up | On the demo |
|---|---|---|---|
| **Analyze agent** | Read the whole chain and write one plan: rules, traps, what to combine, open questions | 6: read the chain, what each Alteryx tool means, find the traps, the BigQuery target, plan the tests, write the plan | 1 run, 5 model steps, 235,260 tokens. Plan graded 16 of 17 |
| **Convert agent** | Build the approved plan as a Dataform project with tests, and fix it from test feedback | 7: build from the plan, Dataform definitions, Alteryx to BigQuery SQL, same result as today, write the tests, describe the conversion, fix from feedback | 2 attempts, 11 model steps, 908,625 tokens. All four outputs matched at the first attempt |
| **Change agent** | Make one change, asked for in plain words, in code that already passed its tests, and nothing else | 7: one of its own (apply a change) and 6 shared with the convert agent | 1 attempt, 9 model steps, 398,640 tokens. Passed first time |

What an agent is here:

- **Instructions:** who it is, what it may and may not do.
- **Skills:** how-to files it looks up when it needs them. The change agent reuses six of the convert agent's, so there is one copy of each.
- **Tools:** read a file, write a file, edit a file. No shell, no web, no query tool.
- **A budget:** a cap on model calls and on tokens.

All four are plain files under `factory/agents/<name>/`. One adapter file, `factory/loop_antigravity.py`, runs
them on the agent loop (Google's Antigravity library with Gemini). The harness that gives each agent its task
and judges its work is `factory/analyze_stage.py` and `factory/convert_stage.py`. An agent's files are
fingerprinted, and every run records which fingerprint it ran with.

### Where Google Antigravity comes in

The agents do not call a model directly. They run on **Google Antigravity's agent loop**, used through its
Python library (`google-antigravity` 0.1.24, labelled Alpha by its maker), with **Gemini** on Google Cloud as
the model.

| The loop provides | This lab adds on top |
|---|---|
| The agent turn: model call, tool call, repeat until done | The task for each turn, and the feedback after a failed test |
| Built-in file tools (view, create, edit) | The choice of tools per agent: file tools only, no shell, no web |
| Looking up skills on demand | The skills themselves, as files we own |
| A policy that keeps file tools inside given folders | One folder per process, a folder per run for the loop's own data, and a probe that tries to break out |
| A budget on model calls and tokens | The budget per agent, and a limit on attempts |
| Saved transcripts of each conversation | Reading them afterwards as evidence: which model answered, which files were asked for |

The connection is one file, `factory/loop_antigravity.py`. It turns an agent's files into the library's own
settings (`LocalAgentConfig`, `CapabilitiesConfig`, `InlineSkill`, `policy.workspace_only`, `BudgetConfig`) and
sends each turn. Model calls go to Gemini through Google Cloud under a cloud sign-in; no API key is read or
accepted. Stage 1 of the lab ran the same loop behind the page on Cloud Run under a service account.

The patterns this puts to work:

- **Agents inside a deterministic harness.** The agents get real freedom to read, think and write. The order of
  the steps and the verdict belong to plain code.
- **Human in the loop where it counts.** A person approves the plan and answers what the agent could not decide,
  before anything is built.
- **An evaluation the agent cannot influence.** The test compares real outputs with expected ones that sit
  outside the agent's reach.
- **A self-correction loop with limited feedback.** A failed test goes back to the agent as counts and column
  names. It can fix its work, but it cannot copy the answer.
- **A fence, not a request.** File tools in one folder. The fence was probed on the analyze agent with the
  "stay inside" instruction removed, and it held.
- **Agents as portable files.** Swapping the loop underneath means rewriting one adapter, not the agents.

## The eight steps

Each step is done by a person, by an AI agent or by plain code. The split is the point: **the agents think,
plain code keeps the order and decides what passes.**

### 1. Upload · person

A developer creates a named process and uploads the workflow files and any hand-over note.

- **Guardrail:** only workflow files and notes are accepted. Each file is fingerprinted, and a run refuses to
  start if a file was changed or added behind the page's back.
- **On the demo:** three workflows that run in a chain, and a hand-over note that is short and incomplete on
  purpose.

### 2. Read · plain code

A reader written for this lab parses every workflow and builds an inventory: every tool, every step that is
switched off, every value typed in by hand, and how the workflows hand over to each other.

- **Why it matters:** the agent starts from this list, and its plan is checked against it. A tool cannot be
  skipped silently, because every one of them must appear in the plan exactly once.
- **On the demo:** 34 tools, 4 switched-off steps, 9 hand-typed values, 2 hand-overs.

### 3. Analyze · the analyze agent

The analyze agent reads the whole set and writes one plan, as a document for people and as data for the next step:
the business rules in plain words, the traps, what to combine, what changes on BigQuery, the tests, and the
questions it could not answer from the files.

- **Guardrail:** the agent can read and write files in one folder and nothing else. No shell, no web. Plain
  code checks the plan's coverage and judges the run; the agent's own claim of success counts for nothing.
- **On the demo:** one run, no repair, 225 seconds. 10 rules, 10 traps, a five-model pipeline, 8 open
  questions. Two AI graders scored it 16 of 17 against a checklist kept out of its reach.

### 4. Approve · person

A person reads the plan and approves it. The approval records who, when, and the fingerprints of the plan. From
then on the plan is fixed. The person also answers the open questions, and those answers outrank the plan.

- **Why it matters:** the plan proposed two tidy-ups that could have changed the result. The decision "same
  rows as today" outranked them. The convert agent kept today's exact logic for the first, and for the second
  added only tie-breakers that cannot change today's rows, and said so in its summary.

### 5. Convert · the convert agent

The convert agent builds the approved plan as a Dataform project: one model per step of the pipeline, a test for
every rule and trap, and a data file saying what each file is for.

- **Guardrail:** it writes definition files only. The project's settings (which cloud project, which dataset)
  are written by plain code. What it wrote is checked twice: the files themselves, then what Dataform's own
  compiler made of them, before anything runs.
- **On the demo:** 24 files. The hand-typed exclusion sits in a named, commented step. The switched-off branch
  was left out, with the reason written down.

### 6. Test · plain code

Plain code has the project compiled by Dataform and run in BigQuery, reads the result tables back and compares
them with the expected output: every row, every column.

- **Guardrail:** if something fails, the agent is told what failed in counts and column names only, and tries
  again. After three attempts a person takes over. The SQL runs as a service account that can read one dataset
  and write one.
- **On the demo:** all four outputs matched at the first attempt. One of the agent's own 15 tests had a SQL
  error; the agent was told exactly that, fixed that one file, and the second attempt passed.

### 7. Check in · plain code

Plain code pushes the plan, the decisions, the code exactly as it was tested and the test report to one private
repository.

- **Guardrail:** one repository only, asked "are you private?" before every push, with a token limited to that
  repository and read from the keychain at the moment of the push. The commit carries the person's name and
  nothing else.
- **On the demo:** 32 files in one commit. Every file on GitHub was compared with the lab's record by
  fingerprint.

### 8. Change · the change agent, asked by a person

Someone describes one change in plain words. The change agent starts from the code that was tested and checked
in, and makes that change and nothing else. Then step 6 runs again, on all outputs, including the ones that
should not move.

- **Guardrail:** the change has its own expected output. The earlier result stays what it was. An agent that
  only claims to have changed something fails the check.
- **On the demo:** the divisor changed in one model and two tests. Two outputs moved (145 and 19 rows), two did
  not, exactly as worked out beforehand. Second commit: 8 files touched, the plan untouched.

## The agentic design

![The agentic design: three agents inside a harness of plain code, with BigQuery and GitHub each behind their own limit](docs/how-it-is-built.svg)

The design choices that carry the value:

- **Plain code owns the order and the verdict.** An agent cannot skip a step, cannot reach the next one by
  saying it is done, and cannot mark its own work as passed.
- **The answer key is somewhere the agent cannot go.** Expected outputs live in the lab's own record, outside
  the one folder an agent may touch. A test runs a failing comparison and searches the feedback for every value
  in the expected files: none is found.
- **An agent is files we own.** Instructions, skills, a tool list and a budget, in a folder. One adapter file
  connects them to Google Antigravity's agent loop, so the loop could be swapped without rewriting the agents.
- **Least privilege at every edge.** The model runs under a cloud sign-in with no API key. The SQL runs as a
  service account with rights on two datasets. The push uses a token for one repository.
- **Nothing is trusted because it looks right.** Each real result was checked a second way: the result tables
  were exported with a different tool and compared by a separate script, and each commit was read back from
  GitHub.

## The evidence

[docs/EVIDENCE.md](docs/EVIDENCE.md) holds the record: the 17-point grading with the plan's own words, the
comparison tables, the fence probes, what each independent review broke and how it was fixed, and what was not
checked.

To see what the agents actually wrote, look in [examples/catalogue-mailing](examples/catalogue-mailing):

- [the plan](examples/catalogue-mailing/plan/plan.md), as approved
- [the main converted model](examples/catalogue-mailing/dataform/definitions/int_candidates_after_exclusions.sqlx)
- [a test the agent wrote](examples/catalogue-mailing/dataform/definitions/tests/test_r5_manual_exclusion_1047.sqlx)
- [the test report](examples/catalogue-mailing/test_report.md), counts only
- [the note for the change](examples/catalogue-mailing/changes/change-01.md)

None of these files was edited by hand. Identifiers of the cloud project have been replaced.

## Honest limits

- **Each real step ran once.** Nothing here says how much the results vary from run to run.
- **The agents' how-to files were written by someone who knew this demo and its answers.** They hold no name
  or value from the demo, and a test enforces that, but their general advice fits this case. Two independent
  reviewers said the same. The result shows the method works with good guidance; it does not show how the
  agents do on a kind of logic nobody wrote guidance for.
- **The feedback loop never had to correct wrong data for real.** The data was right first time, twice. That
  path is tested with stand-ins only.
- **The expected output is a hand-written calculation** from the rules in plain words. No Alteryx Designer was
  available, so it is not the output of an Alteryx run, and whether Designer opens the demo files was not tested.
- **The demo is small:** 200 members, three workflows, text, whole numbers and dates.
- **The grading of the plan was done by AI graders,** not by a person.
- **One user, one machine.** Stage 2 ran on a laptop.

## What I would do next

1. Run each real step several times and report the spread.
2. Try a process the how-to files were not written around, and a change that needs judgment.
3. Feed the test loop a conversion that is wrong on purpose, to exercise the feedback path for real.
4. Compare against the output of a real Alteryx run.

## Run it yourself

The tests and the practice mode need no cloud and no AI.

```bash
uv sync
uv run python -m unittest discover -s checks     # 147 tests
./run_chat.sh practice                           # then open http://127.0.0.1:8850
```

Practice mode walks through all the screens with stand-ins that are labelled as such. Nothing is converted or
tested in practice mode, and a practice run never counts as a result.

With a Google Cloud project of your own:

| What | Command |
|---|---|
| Read the demo workflows into an inventory | `uv run python -m factory.alteryx_reader demo/workflows` |
| Start the page with the real loop | `GOOGLE_CLOUD_PROJECT=<project> GOOGLE_CLOUD_QUOTA_PROJECT=<project> ./run_chat.sh` |
| Set up the datasets, the service account and the Dataform repository, one action at a time | `LAB_PROJECT=<project> maker/cloud_setup_2b.sh 1` to `6` (`show` lists what exists) |
| Smoke-test the runner against Dataform and BigQuery, no AI | `GOOGLE_CLOUD_PROJECT=<project> uv run python -m checks.runner_smoke members` |
| Probe the fence with real model calls | `GOOGLE_CLOUD_PROJECT=<project> uv run python -m checks.fence_probe analyze` |
| Name the one repository check-ins go to | put `LAB_CHECKIN_REMOTE=https://github.com/<account>/<repository>.git` in front of the start command |
| Put the token for that repository in the macOS Keychain | `security add-generic-password -s migration-factory-lab-checkin -a <account> -w` |
| Work out the expected output of the demo change | `uv run python answer_key/reference_calc.py --control-every 10 --out answer_key/expected_change_control_every_10` |

## What is where

| Folder | What it holds |
|---|---|
| `app/` | The web page and its small server |
| `factory/` | The reader, the three agents' files, the steps in order, the comparison, the runner, the check-in |
| `factory/agents/` | Each agent as plain files: instructions, how-to files, tools, budget |
| `checks/` | 147 unit tests, the fence probe, the runner smoke test, the keyword scan |
| `demo/` | What a developer would upload: three workflow files, a hand-over note, seed data |
| `answer_key/` | The rules in plain words, the hand-written calculation and the expected outputs. Never placed where an agent can read it |
| `maker/` | The scripts that generated the demo and the cloud set-up commands |
| `examples/` | What the agents wrote on the demo, as checked in |
| `docs/` | The diagrams and the evidence |

## How this was built

Designed and directed by Narasimha Meruva, as a personal lab on made-up data.

Most of the code was written by an AI coding agent working under written rules: made-up content only, no cloud
action and no commit without my approval for that action, the agent loop fenced into one folder, and honest
labels on every result. Before the plan, the conversion and the change were run for real, a separate AI session
was asked to break the new code and to edit nothing; the serious faults it found were fixed and covered by a
test first. The check-in step had no such review. The decisions that shape the
result were mine: same rows as today, how the do-not-contact file reaches BigQuery, what may run in the cloud
and under which identity, and every approval and check-in.

Nothing here comes from any employer or client: no names, systems, tables, columns or data.
