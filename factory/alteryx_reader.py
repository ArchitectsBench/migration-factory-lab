"""Reads Alteryx workflow files (.yxmd, .yxwz, .yxmc) into a plain inventory.

No AI here. This is the fixed first step of the factory: every tool is listed, switched-off steps are
marked, values typed in by hand are pulled out, and links between workflows are found from the tables
and files they share. The agents start from this inventory, so nothing in a file can be skipped silently.

Use:  uv run python -m factory.alteryx_reader demo/workflows            (readable summary)
      uv run python -m factory.alteryx_reader demo/workflows --json     (full inventory)
"""
from __future__ import annotations

import json
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path

IN_DATABASE_PREFIX = "LockInGui."
NOT_LOGIC = {"TextBox", "ToolContainer", "BrowseV2", "Tab"}


@dataclass
class Tool:
    tool_id: int
    plugin: str
    kind: str                       # short name, e.g. LockInFilter, Join, DbFileInput
    where: str                      # "database", "alteryx" or "none" (notes, containers, browse)
    disabled: bool
    container_id: int | None
    note: str
    settings: dict = field(default_factory=dict)


@dataclass
class Link:
    src: int
    src_anchor: str
    dst: int
    dst_anchor: str


@dataclass
class Workflow:
    name: str
    path: str
    tools: list[Tool]
    links: list[Link]

    def tool(self, tool_id: int) -> Tool:
        return next(t for t in self.tools if t.tool_id == tool_id)

    def active_tools(self) -> list[Tool]:
        return [t for t in self.tools if not t.disabled and t.kind not in NOT_LOGIC]


def _text(e: ET.Element | None, path: str) -> str:
    if e is None:
        return ""
    found = e.find(path)
    return (found.text or "").strip() if found is not None and found.text else ""


def _settings(kind: str, cfg: ET.Element | None) -> dict:
    """The settings that carry logic, per kind of tool. Unknown kinds keep their raw child tags."""
    if cfg is None:
        return {}
    s: dict = {}
    if kind == "LockInInput":
        s = {"connection": _text(cfg, "Connection"), "query": _text(cfg, "Query")}
    elif kind == "LockInFilter":
        s = {"mode": _text(cfg, "Mode")}
        if s["mode"] == "Simple":
            s.update(field=_text(cfg, "Simple/Field"), operator=_text(cfg, "Simple/Operator"),
                     operands=[(o.text or "") for o in cfg.findall("Simple/Operands/*")])
        else:
            s["expression"] = _text(cfg, "Expression")
    elif kind == "LockInJoin":
        s = {"mode": _text(cfg, "JoinMode"),
             "left": [f.get("field") for f in cfg.findall("JoinFields/JoinInfo[@connection='Left']/Field")],
             "right": [f.get("field") for f in cfg.findall("JoinFields/JoinInfo[@connection='Right']/Field")]}
    elif kind in ("LockInSelect", "AlteryxSelect"):
        fields = cfg.findall("SelectFields/SelectField")
        s = {"dropped": [f.get("field") for f in fields if f.get("selected") == "False"],
             "renamed": {f.get("field"): f.get("rename") for f in fields if f.get("rename")},
             "retyped": {f.get("field"): f.get("type") for f in fields if f.get("type")}}
    elif kind == "LockInOutput":
        s = {"table": _text(cfg, "Table"), "create_mode": _text(cfg, "CreateMode"),
             "append_mode": _text(cfg, "AppendMode")}
    elif kind == "LockInFormula" or kind == "Formula":
        s = {"fields": [{"field": f.get("field"), "expression": f.get("expression"), "type": f.get("type")}
                        for f in cfg.findall("FormulaFields/FormulaField")]}
    elif kind in ("DbFileInput", "DbFileOutput"):
        s = {"file": _text(cfg, "File")}
    elif kind == "Filter":
        s = {"mode": _text(cfg, "Mode"), "expression": _text(cfg, "Expression")}
    elif kind == "Join":
        s = {"left": [f.get("field") for f in cfg.findall("JoinInfo[@connection='Left']/Field")],
             "right": [f.get("field") for f in cfg.findall("JoinInfo[@connection='Right']/Field")]}
    elif kind == "Sort":
        s = {"by": [(f.get("field"), f.get("order")) for f in cfg.findall("SortInfo/Field")]}
    elif kind == "Unique":
        s = {"fields": [f.get("field") for f in cfg.findall("UniqueFields/Field")]}
    elif kind == "LockInStreamOut":
        s = {"sorted": cfg.find("Sort") is not None and cfg.find("Sort").get("value") == "True"}
    elif kind == "BrowseV2":
        s = {}
    elif kind == "ToolContainer":
        s = {"caption": _text(cfg, "Caption")}
    elif kind == "TextBox":
        s = {"text": _text(cfg, "Text")}
    else:
        s = {"unread_settings": sorted({c.tag for c in cfg})}
    return s


def read_workflow(path: str | Path) -> Workflow:
    path = Path(path)
    root = ET.parse(path).getroot()
    if root.tag != "AlteryxDocument":
        raise ValueError(f"{path.name}: not an Alteryx document")
    tools: list[Tool] = []

    def walk(parent: ET.Element, container_id: int | None, inherited_off: bool) -> None:
        for n in parent.findall("Node"):
            gui = n.find("GuiSettings")
            engine = n.find("EngineSettings")
            plugin = (gui.get("Plugin") if gui is not None else None) or ""
            if not plugin and engine is not None and engine.get("Macro"):
                plugin = "Macro:" + engine.get("Macro").replace("\\", "/").split("/")[-1]
            kind = plugin.split(".")[-1] if not plugin.startswith("Macro:") else plugin
            cfg = n.find("Properties/Configuration")
            own_off = cfg is not None and cfg.find("Disabled") is not None and cfg.find("Disabled").get("value") == "True"
            off = inherited_off or own_off
            where = ("none" if kind in NOT_LOGIC else
                     "database" if plugin.startswith(IN_DATABASE_PREFIX) else "alteryx")
            ann = n.find("Properties/Annotation")
            note = _text(ann, "AnnotationText") or _text(ann, "DefaultAnnotationText")
            tool_id = int(n.get("ToolID"))
            tools.append(Tool(tool_id, plugin, kind, where, off, container_id, note, _settings(kind, cfg)))
            children = n.find("ChildNodes")
            if children is not None:
                walk(children, tool_id, off)

    walk(root.find("Nodes"), None, False)
    links = [Link(int(c.find("Origin").get("ToolID")), c.find("Origin").get("Connection"),
                  int(c.find("Destination").get("ToolID")), c.find("Destination").get("Connection"))
             for c in root.find("Connections").findall("Connection")]
    return Workflow(path.stem, str(path), sorted(tools, key=lambda t: t.tool_id), links)


_TABLE = re.compile(r"\b(?:FROM|JOIN)\s+([A-Za-z_][\w.$]*)", re.IGNORECASE)
_NUMBER = re.compile(r"(?<![\w.'])(-?\d{2,})(?![\w'])")
_QUOTED = re.compile(r"'([^']*)'|\"([^\"\[\]]*)\"")
_DATE_PART = r"(?:YYYY|YY|MM|DD|HH24|HH|MI|SS)"
_DATE_MASK = re.compile(_DATE_PART + r"(?:[-/: ]?" + _DATE_PART + r")+")


def reads_and_writes(wf: Workflow) -> dict:
    """Tables and files a workflow reads and writes, from the steps that are switched on."""
    out = {"tables_read": set(), "tables_written": set(), "files_read": set(), "files_written": set()}
    for t in wf.active_tools():
        if t.kind == "LockInInput":
            out["tables_read"].update(m.lower() for m in _TABLE.findall(t.settings.get("query", "")))
        elif t.kind == "LockInOutput":
            out["tables_written"].add(t.settings.get("table", "").lower())
        elif t.kind == "DbFileInput":
            out["files_read"].add(t.settings.get("file", ""))
        elif t.kind == "DbFileOutput":
            out["files_written"].add(t.settings.get("file", ""))
    return {k: sorted(v) for k, v in out.items()}


def typed_values(wf: Workflow) -> list[dict]:
    """Literal values typed into expressions and queries. Switched-off steps are listed and marked."""
    found = []
    for t in wf.tools:
        texts = []
        for key in ("expression", "query"):
            if t.settings.get(key):
                texts.append(t.settings[key])
        for f in t.settings.get("fields", []) if isinstance(t.settings.get("fields"), list) else []:
            if isinstance(f, dict) and f.get("expression"):
                texts.append(f["expression"])
        for text in texts:
            # In database steps single quotes hold values and double quotes hold column names.
            # In Alteryx expressions both kinds of quotes hold values.
            quoted = [a if t.where == "database" else (a or b) for a, b in _QUOTED.findall(text)]
            numbers = _NUMBER.findall(_QUOTED.sub(" ", text))
            values = []
            for value in numbers + [q for q in quoted if q and not _DATE_MASK.fullmatch(q)]:
                if value not in values:
                    values.append(value)
            if values:
                found.append({"workflow": wf.name, "tool_id": t.tool_id, "kind": t.kind, "switched_off": t.disabled,
                              "note": t.note, "values": values})
    return found


def chain_links(workflows: list[Workflow]) -> list[dict]:
    """A workflow depends on another when it reads a table or file the other writes."""
    io = {wf.name: reads_and_writes(wf) for wf in workflows}
    links = []
    for writer in workflows:
        for reader in workflows:
            if writer.name == reader.name:
                continue
            for thing in sorted(set(io[writer.name]["tables_written"]) & set(io[reader.name]["tables_read"])):
                links.append({"from": writer.name, "to": reader.name, "through": "table", "name": thing})
            for thing in sorted(set(io[writer.name]["files_written"]) & set(io[reader.name]["files_read"])):
                links.append({"from": writer.name, "to": reader.name, "through": "file", "name": thing})
    return links


def inventory(folder: str | Path) -> dict:
    files = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in (".yxmd", ".yxwz", ".yxmc"))
    workflows = [read_workflow(p) for p in files]
    return {
        "workflows": [{
            "name": wf.name,
            "tool_count": len(wf.tools),
            "logic_tools_switched_on": len(wf.active_tools()),
            "in_database": sum(1 for t in wf.active_tools() if t.where == "database"),
            "in_alteryx": sum(1 for t in wf.active_tools() if t.where == "alteryx"),
            "switched_off": [{"tool_id": t.tool_id, "kind": t.kind, "note": t.note or t.settings.get("caption", "")}
                             for t in wf.tools if t.disabled],
            "unread_kinds": sorted({t.kind for t in wf.tools if "unread_settings" in t.settings}),
            **reads_and_writes(wf),
            "tools": [asdict(t) for t in wf.tools],
            "links": [asdict(l) for l in wf.links],
        } for wf in workflows],
        "chain": chain_links(workflows),
        "typed_values": [v for wf in workflows for v in typed_values(wf)],
    }


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    inv = inventory(argv[1])
    if "--json" in argv:
        print(json.dumps(inv, indent=2))
        return 0
    for wf in inv["workflows"]:
        print(f"\n{wf['name']}: {wf['tool_count']} tools, {wf['logic_tools_switched_on']} logic steps switched on "
              f"({wf['in_database']} in the database, {wf['in_alteryx']} in Alteryx)")
        for key in ("tables_read", "tables_written", "files_read", "files_written"):
            if wf[key]:
                print(f"  {key.replace('_', ' ')}: {', '.join(wf[key])}")
        for off in wf["switched_off"]:
            print(f"  SWITCHED OFF: tool {off['tool_id']} {off['kind']} {off['note']}")
        if wf["unread_kinds"]:
            print(f"  NOT UNDERSTOOD YET: {', '.join(wf['unread_kinds'])}")
    print("\nChain:")
    for c in inv["chain"]:
        print(f"  {c['from']}  ->  {c['to']}   through {c['through']} {c['name']}")
    print("\nValues typed in by hand:")
    for v in inv["typed_values"]:
        off = " (switched off)" if v["switched_off"] else ""
        print(f"  {v['workflow']} tool {v['tool_id']} {v['kind']}{off}: {', '.join(v['values'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
