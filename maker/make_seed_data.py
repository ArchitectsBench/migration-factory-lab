"""Makes the made-up seed data for the book club demo.

Everything is invented. The same seed always gives the same files.
Run from the lab folder:  uv run python maker/make_seed_data.py

Writes four CSV files to demo/data/:
  members.csv, addresses.csv, mail_opt_outs.csv   (become BigQuery tables)
  do_not_contact.csv                              (stays a flat file, read by workflow 2)
"""
from __future__ import annotations

import csv
import random
from datetime import date
from pathlib import Path

SEED = 20261201
RUN_DATE = date(2026, 12, 1)
OUT = Path(__file__).resolve().parent.parent / "demo" / "data"

FIRST = ["Ada", "Ben", "Cleo", "Dov", "Esme", "Finn", "Greta", "Hugo", "Ines", "Jude",
         "Kira", "Leo", "Mina", "Noel", "Opal", "Pia", "Quin", "Rhea", "Sol", "Tess"]
LAST = ["Alder", "Birchfield", "Coppergate", "Dunmore", "Eastwick", "Fennimore", "Glasswell",
        "Hartwood", "Ironbridge", "Juniper", "Kestrel", "Larkspur", "Marlowe", "Northcote",
        "Oakhurst", "Pennywell", "Quillfeather", "Rowanby", "Stonefield", "Thistledown"]
STREET = ["Maple Lane", "Heron Close", "Foundry Row", "Orchard Way", "Lantern Street",
          "Mill Race", "Saffron Court", "Tanner Walk", "Willow Bank", "Quarry Road"]
TOWN = [("Alderbrook", "NR", "20114"), ("Fenwick Hollow", "NR", "20388"),
        ("Greyharbour", "EA", "21507"), ("Larchmere", "EA", "21942"),
        ("Pinecastle", "SO", "23061"), ("Saltmeadow", "WE", "24875")]


def main() -> None:
    rng = random.Random(SEED)
    members: dict[int, dict] = {}
    addresses: list[dict] = []
    opt_outs: list[dict] = []
    dnc: list[dict] = []

    def address(n: int) -> dict:
        town, state, postcode = TOWN[n % len(TOWN)]
        return {"line1": f"{10 + (n * 7) % 190} {STREET[n % len(STREET)]}",
                "city": town, "state": state, "postcode": postcode}

    # 200 ordinary members: active adults, one valid home address each.
    for i, member_id in enumerate(range(1001, 1201)):
        members[member_id] = {
            "member_id": member_id,
            "household_id": 5000 + i,
            "first_name": FIRST[rng.randrange(len(FIRST))],
            "last_name": LAST[(i * 3) % len(LAST)],
            "birth_date": date(1950 + rng.randrange(50), 1 + rng.randrange(12), 1 + rng.randrange(28)),
            "status": "ACTIVE",
            "member_type": "STANDARD",
            "join_date": date(2015 + rng.randrange(11), 1 + rng.randrange(12), 1 + rng.randrange(28)),
        }
    home: dict[int, dict] = {m: dict(address(i), is_valid="Y") for i, m in enumerate(members)}
    work: dict[int, dict] = {}

    # ---- Hand-placed cases. Each rule and each trap must change at least one row. ----
    # Rule 1: only ACTIVE members.
    for m in (1003, 1011, 1019, 1027, 1035, 1043):
        members[m]["status"] = "LAPSED"
    for m in (1051, 1059, 1067):
        members[m]["status"] = "CANCELLED"
    # Rule 2: joined on or before the run date.
    members[1075]["join_date"] = date(2026, 12, 15)
    members[1083]["join_date"] = date(2027, 1, 4)
    members[1091]["join_date"] = RUN_DATE                      # edge: stays
    # Rule 3: MAIL opt-out removes; an EMAIL-only opt-out does not.
    for m in (1005, 1013, 1021, 1029, 1037, 1045, 1053):
        opt_outs.append({"member_id": m, "channel": "MAIL", "opt_out_date": date(2026, 3, 9)})
    for m in (1061, 1069, 1077):
        opt_outs.append({"member_id": m, "channel": "EMAIL", "opt_out_date": date(2026, 5, 2)})
    opt_outs.append({"member_id": 1085, "channel": "EMAIL", "opt_out_date": date(2026, 6, 1)})
    opt_outs.append({"member_id": 1085, "channel": "MAIL", "opt_out_date": date(2026, 6, 1)})
    # Rule 4: adults only on the run date (18th birthday on or before 2026-12-01).
    members[1007]["birth_date"] = date(2010, 4, 17)            # 16: removed
    members[1015]["birth_date"] = date(2009, 1, 30)            # 17: removed
    members[1023]["birth_date"] = date(2008, 12, 2)            # 18 tomorrow: removed
    members[1031]["birth_date"] = date(2008, 12, 1)            # 18 today: stays
    members[1039]["birth_date"] = date(2008, 11, 30)           # 18 yesterday: stays
    # Rule 5: one member typed into a filter by hand (trap: a value typed into the workflow).
    #         Member 1047 is otherwise perfectly valid.
    # Rule 6: address pick. Valid home wins; else valid work; else not mailable.
    home[1009]["is_valid"] = "N"
    work[1009] = dict(address(301), is_valid="Y")              # work used
    home[1017]["is_valid"] = "N"
    work[1017] = dict(address(302), is_valid="Y")              # work used
    work[1025] = dict(address(303), is_valid="Y")              # home valid: home still wins
    home[1033]["is_valid"] = "N"                               # no work address: dropped
    home[1041]["is_valid"] = "N"
    work[1041] = dict(address(304), is_valid="N")              # both invalid: dropped
    del home[1049]                                             # no address rows at all: dropped
    # Rule 7: do-not-contact file, matched on last name + mailing line 1 + postcode.
    for m in (1055, 1063, 1071):
        dnc.append({"last_name": members[m]["last_name"], "line1": home[m]["line1"],
                    "postcode": home[m]["postcode"], "added_date": date(2026, 8, 20)})
    dnc.append({"last_name": members[1017]["last_name"], "line1": work[1017]["line1"],
                "postcode": work[1017]["postcode"], "added_date": date(2026, 9, 3)})   # matches a work address
    dnc.append({"last_name": "Wrenfield", "line1": "3 Nowhere Lane",
                "postcode": "29999", "added_date": date(2026, 9, 3)})                  # matches nobody
    dnc.append({"last_name": members[1079]["last_name"], "line1": home[1079]["line1"],
                "postcode": "29999", "added_date": date(2026, 9, 3)})                  # postcode differs: no match
    # Rule 8: one catalogue per last name + mailing line 1 + postcode; lowest member number stays.
    for keep, dup in ((1002, 1102), (1004, 1104), (1006, 1106), (1008, 1108), (1010, 1110)):
        members[dup]["last_name"] = members[keep]["last_name"]
        members[dup]["household_id"] = members[keep]["household_id"]
        home[dup] = dict(home[keep])
    members[1112]["last_name"] = members[1002]["last_name"]    # third person at the same address
    members[1112]["household_id"] = members[1002]["household_id"]
    home[1112] = dict(home[1002])
    home[1114] = dict(home[1012])                              # same address, different last name: both stay
    # Trap: a switched-off step in workflow 2 once removed staff. It is off, so staff are mailed.
    for m in (1014, 1054, 1094, 1134, 1174):
        members[m]["member_type"] = "STAFF"
    # Rule 9: control group = member number divisible by 20. Nothing to place; 1020, 1040 ... qualify.

    for m in sorted(home):
        addresses.append({"member_id": m, "address_type": "HOME", **home[m]})
    for m in sorted(work):
        addresses.append({"member_id": m, "address_type": "WORK", **work[m]})
    addresses.sort(key=lambda r: (r["member_id"], r["address_type"]))

    OUT.mkdir(parents=True, exist_ok=True)

    def write(name: str, rows: list[dict], fields: list[str]) -> None:
        with (OUT / name).open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
        print(f"{name}: {len(rows)} rows")

    write("members.csv", [members[m] for m in sorted(members)],
          ["member_id", "household_id", "first_name", "last_name", "birth_date", "status", "member_type", "join_date"])
    write("addresses.csv", addresses,
          ["member_id", "address_type", "line1", "city", "state", "postcode", "is_valid"])
    write("mail_opt_outs.csv", sorted(opt_outs, key=lambda r: (r["member_id"], r["channel"])),
          ["member_id", "channel", "opt_out_date"])
    write("do_not_contact.csv", dnc, ["last_name", "line1", "postcode", "added_date"])


if __name__ == "__main__":
    main()
