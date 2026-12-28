"""Smoke test of the lab's own runner against the real Dataform service and BigQuery. No AI is involved.

It makes cloud calls and writes two small tables, so it is not part of the unit tests and is run only
with the owner's approval. It is a test of the RUNNER and of the cloud set-up, not of any converted code:
the three files below are written by hand, here.

What it shows:
  - the Dataform core version in the settings is accepted
  - the service account can read the source dataset and write the output dataset, and nothing wider is needed
  - a declared source table is read under its own name while the models get the attempt's prefix
  - a compile error and a failing test come back in the shape the convert step expects
  - a result table can be read back

Run from the lab folder, after the cloud set-up:
  GOOGLE_CLOUD_PROJECT=<project> GOOGLE_CLOUD_QUOTA_PROJECT=<project> uv run python -m checks.runner_smoke <source table>
"""
import os
import secrets
import sys

import app.server as lab                     # sets the working folder and reads the runner's settings
from factory.cloud_dataform import DataformRunner


def main(table: str) -> None:
    runner = DataformRunner(project=os.environ["GOOGLE_CLOUD_PROJECT"], **lab.RUNNER_SETTINGS)
    print("runner:", runner.describe())
    sources = runner.sources()
    print("source tables:", [(t["name"], t["rows"], len(t["columns"])) for t in sources["tables"]])
    declaration = (f'config {{\n  type: "declaration",\n  schema: "{sources["source_dataset"]}",\n'
                   f'  name: "{table}"\n}}\n')
    good = {
        f"definitions/sources/{table}.sqlx": declaration,
        "definitions/smoke_count.sqlx": ('config { type: "table" }\n\nSELECT COUNT(*) AS row_count, '
                                         "'${dataform.projectConfig.vars.smoke_word}' AS word\n"
                                         f'FROM ${{ref("{table}")}}\n'),
        "definitions/tests/test_smoke_passes.sqlx": ('config { type: "assertion" }\n\nSELECT * FROM ${ref("smoke_count")} '
                                                     "WHERE row_count < 0\n"),
        "definitions/tests/test_smoke_fails.sqlx": ('config { type: "assertion" }\n\nSELECT * FROM ${ref("smoke_count")} '
                                                    "WHERE row_count >= 0\n"),
    }
    tag = secrets.token_hex(2)
    print("\n--- 1. a project that does not compile")
    broken = dict(good)
    broken["definitions/smoke_count.sqlx"] = 'config { type: "table" }\n\nSELECT 1 FROM ${ref("no_such_thing")}\n'
    result = runner.run(broken, {"smoke_word": "hello"}, f"smoke_{tag}_a")
    print("compiled:", result["compiled"], "| errors:", [(e["file"], e["message"][:160]) for e in result["compile_errors"]])
    print("\n--- 2. a project that runs, with one test that passes and one that fails on purpose")
    result = runner.run(good, {"smoke_word": "hello"}, f"smoke_{tag}_b")
    print("compiled:", result["compiled"], "| errors:", result["compile_errors"], "| refs:", result["refs"])
    for action in result["actions"]:
        print("  ", action["canonical"], "->", action["name"], "|", action["kind"], "|", action["state"], "|",
              action["failure"][:200])
    made = next((a for a in result["actions"] if a["canonical"] == "smoke_count"), None)
    if made and made["state"] == "SUCCEEDED":
        print("\n--- 3. reading the table back")
        print("  ", runner.read(made["name"]))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -m checks.runner_smoke <a table of the source dataset>")
    main(sys.argv[1])
