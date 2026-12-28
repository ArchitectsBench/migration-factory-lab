---
name: plan-tests
description: Which tests a migration plan must ask for, so that a wrong conversion cannot pass. Use when writing the test section of the plan.
---

# Plan the tests

The tests are run later by plain code, against expected output the agents never see. Your plan says what must
be compared and which cases must exist. It does not contain expected rows.

## The comparison

- Compare the new output with the expected output **row by row and column by column**, on the key. Report rows
  missing, rows extra and values that differ.
- **A matching count proves little.** Two mistakes can cancel out: one rule lets a few rows in, another takes
  the same number out. Counts are a first signal, never the test.
- Compare at **every hand-over point** of today's chain as well as at the final results. A difference found in
  the middle points at the step that caused it.
- Give the count after each rule as a funnel. It helps a person see where rows leave.

## One test per rule

For each business rule in the plan name the case that proves it: a row the rule removes and a row that is close
to the edge but stays. For limits on dates and ages test the exact day.

## One test per trap

For each trap say which rows would be different if the trap were handled wrongly, and ask for a test aimed at
exactly those rows. Name the rows by what marks them out (their key, or the condition they meet), so that the
test can find them.

## Checks that need no expected output

- The key is unique in every result.
- No required column is empty.
- Results that split a set do not overlap, and together they make up the set they were split from.
- Every row of a result traces back to a row of the source.
- Running twice gives the same result.

## Test data

Say which cases the test data must contain for the tests to mean anything: at least one row for every rule,
every edge, and every trap. If you cannot tell from the files whether such rows exist, say so.

## What to write in the plan

A list of tests, each with: what it checks, how, and which rules and traps it covers. Every rule and every trap
must be covered by at least one test.
