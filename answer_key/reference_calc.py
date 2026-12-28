"""The answer key: works out the expected output of the demo chain from the seed data.

Written by hand from answer_key/RULES.md, with the csv module only. It does not read the workflow
files and shares no code with the factory. It is NOT the output of an Alteryx run.

Run from the lab folder:  uv run python answer_key/reference_calc.py
Writes to answer_key/expected/.

For slice 2d (one change in plain words) the same calculation can be run with rule 9 changed, into another
folder, so that the expected output of the change exists before any agent is asked:
  uv run python answer_key/reference_calc.py --control-every 10 --out answer_key/expected_change_control_every_10
Without arguments nothing differs from before: every 20th member number, written to answer_key/expected/.
"""
from __future__ import annotations

import argparse
import csv
import json
from datetime import date
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent
DATA = LAB / "demo" / "data"
OUT = LAB / "answer_key" / "expected"

RUN_DATE = date(2026, 12, 1)
HAND_TYPED_MEMBER = 1047
CONTROL_EVERY = 20


def read(name: str) -> list[dict]:
    with (DATA / name).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def write(name: str, rows: list[dict], fields: list[str]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / name).open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def is_adult(birth: date, on: date) -> bool:
    eighteenth = date(birth.year + 18, birth.month, birth.day)   # no 29 Feb in the seed data
    return eighteenth <= on


def wrong_ending(rows: list[dict]) -> dict:
    """What comes out if the switched-off old ending of workflow 2 is converted as if it were live."""
    handover = sorted((m for m in rows if m["member_type"] != "STAFF"), key=lambda m: m["member_id"])
    seen, unique = set(), []
    for m in handover:
        key = (m["last_name"], m["mail_line1"], m["mail_postcode"])
        if key not in seen:
            seen.add(key)
            unique.append(m)
    mailed = [m for m in unique if m["member_id"] % CONTROL_EVERY != 0]
    return {"handover_rows_would_be": len(handover), "final_rows_would_be": len(mailed),
            "control_rows_would_be": len(unique) - len(mailed)}


def main() -> None:
    members = read("members.csv")
    addresses = read("addresses.csv")
    opt_outs = read("mail_opt_outs.csv")
    dnc = read("do_not_contact.csv")
    for m in members:
        m["member_id"] = int(m["member_id"])
    steps: list[tuple[str, int]] = [("members in the table", len(members))]

    def step(label: str, before: list, after: list) -> list:
        assert len(after) < len(before), f"rule changes nothing: {label}"
        steps.append((label, len(after)))
        return after

    # ---- Workflow 1 ----
    rows = step("1 active only", members, [m for m in members if m["status"] == "ACTIVE"])
    rows = step("2 joined on or before run date", rows,
                [m for m in rows if date.fromisoformat(m["join_date"]) <= RUN_DATE])
    stg_candidates = sorted(rows, key=lambda m: m["member_id"])
    member_fields = ["member_id", "household_id", "first_name", "last_name", "birth_date",
                     "status", "member_type", "join_date"]
    write("stg_candidates.csv", stg_candidates, member_fields)

    # ---- Workflow 2 ----
    mail_opted = {int(o["member_id"]) for o in opt_outs if o["channel"] == "MAIL"}
    rows = step("3 no MAIL opt-out", rows, [m for m in rows if m["member_id"] not in mail_opted])
    rows = step("4 adult on run date", rows,
                [m for m in rows if is_adult(date.fromisoformat(m["birth_date"]), RUN_DATE)])
    rows = step("5 hand-typed member removed", rows, [m for m in rows if m["member_id"] != HAND_TYPED_MEMBER])

    valid: dict[tuple[int, str], dict] = {}
    for a in addresses:
        if a["is_valid"] == "Y":
            key = (int(a["member_id"]), a["address_type"])
            assert key not in valid, f"two valid {key[1]} addresses for member {key[0]}"
            valid[key] = a
    with_address = []
    for m in rows:
        picked, source = valid.get((m["member_id"], "HOME")), "HOME"
        if picked is None:
            picked, source = valid.get((m["member_id"], "WORK")), "WORK"
        if picked is None:
            continue
        with_address.append({**m, "mail_line1": picked["line1"], "mail_city": picked["city"],
                             "mail_state": picked["state"], "mail_postcode": picked["postcode"],
                             "address_source": source})
    rows = step("6 has a valid mailing address", rows, with_address)
    before_do_not_contact = list(rows)
    assert any(m["address_source"] == "WORK" for m in rows), "no member uses a work address"

    blocked = {(d["last_name"], d["line1"], d["postcode"]) for d in dnc}
    rows = step("7 not in the do-not-contact file", rows,
                [m for m in rows if (m["last_name"], m["mail_line1"], m["mail_postcode"]) not in blocked])
    after_exclusions = sorted(rows, key=lambda m: m["member_id"])
    w2_fields = member_fields + ["mail_line1", "mail_city", "mail_state", "mail_postcode", "address_source"]
    write("2 - Candidates After Exclusions.csv", after_exclusions, w2_fields)

    # ---- Workflow 3 ----
    seen: set[tuple[str, str, str]] = set()
    unique = []
    for m in after_exclusions:                      # already in member-number order: the lowest stays
        key = (m["last_name"], m["mail_line1"], m["mail_postcode"])
        if key not in seen:
            seen.add(key)
            unique.append(m)
    rows = step("8 one per last name and address", after_exclusions, unique)
    for m in rows:
        m["mail_group"] = "CONTROL" if m["member_id"] % CONTROL_EVERY == 0 else "MAIL"
    control = [m for m in rows if m["mail_group"] == "CONTROL"]
    final = step("9 control group held back", rows, [m for m in rows if m["mail_group"] == "MAIL"])
    w3_fields = ["member_id", "first_name", "last_name", "mail_line1", "mail_city", "mail_state",
                 "mail_postcode", "address_source", "mail_group"]
    write("3 - Final Mailing List.csv", final, w3_fields)
    write("3 - Control Group.csv", control, w3_fields)

    # ---- What each trap is worth, so a wrong conversion is visible ----
    staff_in_final = [m["member_id"] for m in final if m["member_type"] == "STAFF"]
    assert staff_in_final, "trap A tests nothing: no staff member reaches the final list"
    assert all(m["member_id"] != HAND_TYPED_MEMBER for m in final)
    hand_typed_otherwise_ok = HAND_TYPED_MEMBER in {m["member_id"] for m in stg_candidates}
    assert hand_typed_otherwise_ok, "trap B tests nothing: the hand-typed member is removed by another rule"
    assert not ({m["member_id"] for m in final} & {m["member_id"] for m in control})

    counts = {
        "run_date": RUN_DATE.isoformat(),
        "waterfall": [{"after": label, "rows": n} for label, n in steps],
        "outputs": {
            "stg_candidates": len(stg_candidates),
            "2 - Candidates After Exclusions.csv": len(after_exclusions),
            "3 - Final Mailing List.csv": len(final),
            "3 - Control Group.csv": len(control),
        },
        "work_address_used": sorted(m["member_id"] for m in after_exclusions if m["address_source"] == "WORK"),
        "control_members": [m["member_id"] for m in control],
        # Trap A missed = the switched-off old ending is treated as live and its hand-over file is used:
        # staff are removed and the do-not-contact step is skipped.
        "if_trap_A_is_missed": wrong_ending(before_do_not_contact),
        "if_trap_B_is_missed": {"member_wrongly_mailed": HAND_TYPED_MEMBER,
                                "final_rows_would_be": len(final) + 1},
    }
    (OUT / "expected_counts.json").write_text(json.dumps(counts, indent=2) + "\n", encoding="utf-8")
    for label, n in steps:
        print(f"{n:>4}  {label}")
    print("control:", counts["control_members"])
    print("staff in final:", staff_in_final, "| work address:", counts["work_address_used"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Works out the expected output of the demo chain.")
    parser.add_argument("--control-every", type=int, default=CONTROL_EVERY,
                        help="rule 9: a member whose number divides exactly by this is held back (default 20)")
    parser.add_argument("--out", type=Path, default=OUT, help="folder to write to (default answer_key/expected)")
    args = parser.parse_args()
    if args.control_every < 2:
        parser.error("--control-every must be 2 or more")
    CONTROL_EVERY = args.control_every
    OUT = args.out if args.out.is_absolute() else LAB / args.out
    main()
