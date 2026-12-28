"""Checks what the convert agent wrote, before anything is sent to BigQuery. Plain code, no AI.

The agent writes two things into its folder: the definitions of a Dataform project (files ending .sqlx under
dataform/definitions/) and conversion.json, which says what each file is for. This check looks at shape and
coverage only:

  - only definition files, and only the kinds this lab runs (table, view, declaration, assertion)
  - every rule and every trap of the approved plan is either built, in a named model, or left out with a reason
  - every rule and trap that is built has at least one test
  - every output the result will be compared with is named, with the model that stands for it
  - every run parameter a file uses is declared, so that plain code can set it

It does not judge whether the SQL is right. Dataform's own compiler and the comparison of rows do that.
The settings file of the project is written by plain code and is not the agent's to write.

The check of the files is done on text a model wrote, and a config block can be written in many ways. So
the rules that matter for safety are checked a second time, by check_compiled(), on what Dataform's own
compiler made of the files, before anything runs: which project and dataset each action writes to, that
there is nothing but tables, views, tests and declared source tables, that no statement is added before
or after a model, that each query is one statement, and that it reads no table except the declared
source tables and the models of this same attempt.

Everything here is text written by a model, so nothing about it is trusted: wrong types and odd characters
are reported as problems, never raised as errors.
"""
from __future__ import annotations

import json
import re

MAX_FILES = 60
MAX_FILE_BYTES = 100_000
MAX_JSON_BYTES = 300_000
MAX_PROBLEMS = 40
DEFINITION = re.compile(r"definitions/(?:[a-z0-9_]+/){0,3}[a-z][a-z0-9_]{0,60}\.sqlx")
NAME = re.compile(r"[a-z][a-z0-9_]{0,60}")
KINDS = ("table", "view", "declaration", "assertion")
VAR_USE = re.compile(r"dataform\s*\.\s*projectConfig\s*\.\s*vars\s*\.\s*([A-Za-z_][A-Za-z0-9_]*)")
STATUSES = ("built", "left_out")


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _names(value) -> list[str] | None:
    """A list of texts, or None when the value is not one."""
    if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
        return None
    return value


def _no_constants(name: str):
    raise ValueError(f"{name} is not allowed in conversion.json")


def config_block(text: str) -> str | None:
    """The first config { ... } block of a definition file, or None when the file does not start with one."""
    body = re.sub(r"^\s*(?:(?:--[^\n]*\n|/\*.*?\*/)\s*)*", "", text, flags=re.S)
    if not re.match(r"config\s*\{", body):
        return None
    depth, start = 0, body.index("{")
    for at in range(start, len(body)):
        if body[at] == "{":
            depth += 1
        elif body[at] == "}":
            depth -= 1
            if depth == 0:
                return body[start:at + 1]
    return None


def without_comments(text: str) -> str:
    """SQL text with -- and /* */ comments taken out. Rough: it does not know about text in quotes."""
    return re.sub(r"--[^\n]*", " ", re.sub(r"/\*.*?\*/", " ", text, flags=re.S))


def kind_of(text: str) -> str | None:
    block = config_block(text)
    found = re.search(r"\btype\s*:\s*[\"'](\w+)[\"']", block or "")
    return found.group(1) if found else None


def check_conversion(files: dict[str, bytes], plan: dict, expected_outputs: list[str], sources: dict,
                     change_id: str | None = None) -> dict:
    """files: what the agent wrote, by path under dataform/ plus "conversion.json".
    change_id: when the files are the result of a change, conversion.json must say what was changed for it.
    Returns {"ok": bool, "problems": [...], "counts": {...}}. Problems are plain sentences. Never raises."""
    try:
        result = _check(files, plan, expected_outputs, sources)
        if change_id and "conversion.json" in files:
            try:
                made = json.loads(files["conversion.json"].decode("utf-8")).get("changes")
            except (ValueError, UnicodeError, AttributeError):
                made = None
            entry = next((c for c in made if isinstance(c, dict) and c.get("id") == change_id), None) \
                if isinstance(made, list) else None
            if entry is None or not _text(entry.get("what")) or _names(entry.get("files")) is None:
                result["problems"].append(
                    f"conversion.json: `changes` needs an entry with `id` \"{change_id}\", `what` (what you changed, "
                    "in plain words) and `files` (the files you changed, added or removed).")
                result["ok"] = False
        return result
    except RecursionError:
        return {"ok": False, "problems": ["conversion.json is nested too deeply to read."], "counts": {}}
    except Exception as err:
        return {"ok": False, "counts": {}, "problems": [
            f"What you wrote could not be checked ({type(err).__name__}). Keep to the shape in the skill."]}


def _check(files: dict[str, bytes], plan: dict, expected_outputs: list[str], sources: dict) -> dict:
    problems: list[str] = []
    say = problems.append
    definitions = {name: data for name, data in files.items() if name != "conversion.json"}
    texts: dict[str, str] = {}
    if not definitions:
        say("There is no definition file under dataform/definitions/.")
    if len(definitions) > MAX_FILES:
        say(f"More than {MAX_FILES} definition files.")
    source_dataset = str(sources.get("source_dataset", ""))
    source_tables = {t["name"] for t in sources.get("tables", [])}
    kinds: dict[str, str] = {}
    used_vars: dict[str, str] = {}
    for name, data in sorted(definitions.items()):
        if not DEFINITION.fullmatch(name):
            say(f"`dataform/{name}` is not accepted. Only files like dataform/definitions/name.sqlx, in small "
                "letters, digits and underscores. The settings file is written by plain code, not by you.")
            continue
        if len(data) > MAX_FILE_BYTES or not data.strip():
            say(f"`dataform/{name}` is empty or larger than {MAX_FILE_BYTES // 1000} KB.")
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeError:
            say(f"`dataform/{name}` is not plain text.")
            continue
        texts[name] = text
        block = config_block(text)
        kind = kind_of(text)
        if block is None or kind is None:
            say(f"`dataform/{name}` must start with a config block that gives a type.")
            continue
        if kind not in KINDS:
            say(f"`dataform/{name}` has type {kind!r}. This lab runs only: {', '.join(KINDS)}.")
            continue
        kinds[name] = kind
        if re.search(r"\b(js|pre_operations|post_operations)\s*\{", without_comments(text)):
            say(f"`dataform/{name}` has a js, pre_operations or post_operations block. They are not accepted here.")
        if kind == "declaration":
            schema = re.search(r"\bschema\s*:\s*[\"']([^\"']*)[\"']", block)
            named = re.search(r"\bname\s*:\s*[\"']([^\"']*)[\"']", block)
            if not schema or schema.group(1) != source_dataset or not named or named.group(1) not in source_tables:
                say(f"`dataform/{name}` must declare a table of the source dataset `{source_dataset}` that is "
                    "listed in sources.json, with schema and name.")
        # Where a model writes to (project, dataset, name) is checked on the compiled project, not here.
        for var in VAR_USE.findall(text):
            used_vars.setdefault(var, name)

    raw = files.get("conversion.json")
    if raw is None:
        say("conversion.json is missing.")
        return _result(problems, {})
    if len(raw) > MAX_JSON_BYTES:
        say(f"conversion.json is larger than {MAX_JSON_BYTES // 1000} KB.")
        return _result(problems, {})
    try:
        data = json.loads(raw.decode("utf-8"), parse_constant=_no_constants)
    except (ValueError, UnicodeError) as err:
        say(f"conversion.json is not valid JSON ({str(err)[:120]}).")
        return _result(problems, {})
    if not isinstance(data, dict):
        say("conversion.json must be one JSON object.")
        return _result(problems, {})
    for key in ("summary",):
        if not _text(data.get(key)):
            say(f"conversion.json: `{key}` is missing or empty.")
    sections = {}
    for key in ("run_parameters", "models", "outputs", "tests", "coverage"):
        value = data.get(key)
        if not isinstance(value, list) or any(not isinstance(v, dict) for v in value):
            say(f"conversion.json: `{key}` must be a list of objects.")
            value = []
        sections[key] = value

    def file_name(entry: dict, where: str) -> str | None:
        """The entry's file as a path under dataform/, when it is one of the files that were written."""
        path = entry.get("file")
        if not _text(path):
            say(f"conversion.json: {where} has no `file`.")
            return None
        path = path.removeprefix("dataform/")
        if path not in texts:
            say(f"conversion.json: {where} names the file `{entry['file']}`, which you did not write (or which "
                "was not accepted).")
            return None
        return path

    # run parameters
    declared = {}
    for i, entry in enumerate(sections["run_parameters"], start=1):
        if not isinstance(entry.get("name"), str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,60}", entry["name"]):
            say(f"conversion.json: run parameter {i} needs a `name` of letters, digits and underscores.")
            continue
        if not isinstance(entry.get("value"), str) or len(entry["value"]) > 200 or not _text(entry.get("meaning")):
            say(f"conversion.json: run parameter `{entry['name']}` needs a `value` (as text, the value for this "
                "run) and a `meaning`.")
        if entry["name"] in declared:
            say(f"conversion.json: the run parameter `{entry['name']}` is declared twice.")
        declared[entry["name"]] = entry
    for var, where in sorted(used_vars.items()):
        if var not in declared:
            say(f"`dataform/{where}` uses the run parameter `{var}`, which conversion.json does not declare.")

    # models
    models: dict[str, dict] = {}
    rule_ids = {r["id"] for r in plan.get("rules", [])}
    trap_ids = {t["id"] for t in plan.get("traps", [])}
    for i, entry in enumerate(sections["models"], start=1):
        name = entry.get("name")
        if not isinstance(name, str) or not NAME.fullmatch(name) or name in models:
            say(f"conversion.json: model {i} needs a `name` in small letters, digits and underscores, used once.")
            continue
        where = f"model `{name}`"
        path = file_name(entry, where)
        if path is not None:
            if kinds.get(path) not in ("table", "view"):
                say(f"conversion.json: {where} must be a file of type table or view.")
            if path.rsplit("/", 1)[-1] != name + ".sqlx":
                say(f"conversion.json: {where} must be in a file named {name}.sqlx.")
        if not _text(entry.get("does")):
            say(f"conversion.json: {where} has no `does`.")
        for key, known in (("rules", rule_ids), ("traps", trap_ids)):
            ids = _names(entry.get(key, []))
            if ids is None or any(x not in known for x in ids):
                say(f"conversion.json: {where}: `{key}` must list ids of the plan's {key}.")
        models[name] = entry
    if not models:
        say("conversion.json: `models` is empty.")

    # outputs: every output the result is compared with must be claimed by a model
    claimed = {}
    for i, entry in enumerate(sections["outputs"], start=1):
        today = entry.get("today")
        if not _text(today) or today not in expected_outputs or today in claimed:
            say(f"conversion.json: output {i}: `today` must be one of the outputs to reproduce, each once: "
                + ", ".join(expected_outputs) + ".")
            continue
        if entry.get("model") not in models:
            say(f"conversion.json: output `{today}`: `model` must name one of your models.")
        elif kinds.get(str(models[entry["model"]].get("file", "")).removeprefix("dataform/")) == "view":
            say(f"conversion.json: output `{today}`: the model `{entry['model']}` must be of type table, not view. "
                "A model that stands for an output is read back and compared.")
        key = _names(entry.get("key", []))
        if key is None or any(not _text(k) for k in key):
            say(f"conversion.json: output `{today}`: `key` must be a list of column names (it may be empty).")
        claimed[today] = entry
    for name in expected_outputs:
        if name not in claimed:
            say(f"conversion.json: no model stands for today's output `{name}`. Every output listed in "
                "sources.json under outputs_to_reproduce needs one.")

    # coverage: every rule and trap of the plan, built or left out with a reason
    status: dict[str, str] = {}
    for i, entry in enumerate(sections["coverage"], start=1):
        an_id = entry.get("id")
        if not isinstance(an_id, str) or an_id not in rule_ids | trap_ids or an_id in status:
            say(f"conversion.json: coverage entry {i}: `id` must be a rule or trap id of the plan, each once.")
            continue
        if entry.get("status") not in STATUSES:
            say(f"conversion.json: coverage of {an_id}: `status` must be one of {', '.join(STATUSES)}.")
            continue
        where = _names(entry.get("where", []))
        if entry["status"] == "built" and (not where or any(m not in models for m in where)):
            say(f"conversion.json: coverage of {an_id}: a built rule or trap names the model(s) it is in, in `where`.")
        if entry["status"] == "left_out" and not _text(entry.get("why")):
            say(f"conversion.json: coverage of {an_id}: what is left out needs a `why`.")
        status[an_id] = entry["status"]
    for an_id in sorted(rule_ids | trap_ids, key=_id_order):
        if an_id not in status:
            say(f"conversion.json: `coverage` has no entry for {an_id} of the plan.")

    # tests
    tested: set[str] = set()
    seen_tests: set[str] = set()
    for i, entry in enumerate(sections["tests"], start=1):
        an_id = entry.get("id")
        if not _text(an_id) or an_id in seen_tests:
            say(f"conversion.json: test {i} needs an `id`, used once.")
            continue
        seen_tests.add(an_id)
        where = f"test `{an_id}`"
        path = file_name(entry, where)
        if path is not None and kinds.get(path) != "assertion":
            say(f"conversion.json: {where} must be a file of type assertion.")
        if not _text(entry.get("checks")):
            say(f"conversion.json: {where} has no `checks`.")
        covers = _names(entry.get("covers", []))
        if covers is None or any(c not in rule_ids | trap_ids for c in covers):
            say(f"conversion.json: {where}: `covers` must list rule and trap ids of the plan.")
        else:
            tested.update(covers)
    for an_id in sorted((x for x, s in status.items() if s == "built" and x not in tested), key=_id_order):
        say(f"conversion.json: {an_id} is built but no test covers it.")

    # every definition file is accounted for
    listed = {str(e.get("file", "")).removeprefix("dataform/") for e in sections["models"] + sections["tests"]}
    for name, kind in sorted(kinds.items()):
        if kind != "declaration" and name not in listed:
            say(f"`dataform/{name}` is not listed in conversion.json as a model or a test.")

    counts = {"files": len(texts), "models": len(models), "tests": len(seen_tests),
              "declarations": sum(1 for k in kinds.values() if k == "declaration"),
              "outputs": len(claimed), "run_parameters": len(declared),
              "built": sum(1 for s in status.values() if s == "built"),
              "left_out": sum(1 for s in status.values() if s == "left_out")}
    return _result(problems, counts)


def _id_order(an_id: str):
    found = re.fullmatch(r"([A-Za-z]*)(\d+)", an_id)
    return (found.group(1), int(found.group(2))) if found else (an_id, 0)


def _result(problems: list[str], counts: dict) -> dict:
    extra = len(problems) - MAX_PROBLEMS
    if extra > 0:
        problems = problems[:MAX_PROBLEMS] + [f"... and {extra} more of the same kind."]
    return {"ok": not problems, "problems": problems, "counts": counts}


def run_parameters(conversion_text: str) -> dict[str, str]:
    """The run parameters of a checked conversion, name to value, for the settings file plain code writes."""
    data = json.loads(conversion_text)
    return {e["name"]: e["value"] for e in data.get("run_parameters", [])}


def check_compiled(compiled: list[dict], conversion: dict, facts: dict) -> list[str]:
    """Checks what Dataform's compiler made of the agent's files, before anything runs. Returns problems as
    plain sentences; an empty list means the project may run.

    compiled: one entry per compiled action, as the runner gives them: canonical (the name without the
    attempt's prefix), name, database, schema, kind, relation_type, query, pre, post, disabled.
    facts: project, source_dataset, target_dataset, and tables (the source tables an agent may declare)."""
    problems: list[str] = []
    say = problems.append
    project, source, target = facts.get("project", ""), facts.get("source_dataset", ""), facts.get("target_dataset", "")
    source_tables = {t["name"] for t in facts.get("tables", [])}
    models = {m["name"] for m in conversion.get("models", [])}
    output_models = {o["model"] for o in conversion.get("outputs", [])}
    tests = {str(t.get("file", "")).rsplit("/", 1)[-1].removesuffix(".sqlx") for t in conversion.get("tests", [])}
    allowed = {f"`{a.get('database', '')}.{a.get('schema', '')}.{a.get('name', '')}`".lower() for a in compiled}
    seen: dict[str, str] = {}
    for action in compiled:
        name, kind = action.get("canonical", ""), action.get("kind", "other")
        where = f"`{name}`"
        if name in seen:
            say(f"Two compiled actions are both called {where}.")
        seen[name] = kind
        if kind not in ("table", "view", "assertion", "declaration"):
            say(f"{where} compiles to something this lab does not run (only tables, views, tests and declared "
                "source tables are accepted).")
            continue
        if action.get("database") != project:
            say(f"{where} points at another project. Leave the project to plain code.")
        if kind == "declaration":
            if action.get("schema") != source or action.get("name") not in source_tables:
                say(f"{where} declares a table that is not one of the source tables in sources.json.")
            continue
        if action.get("schema") != target:
            say(f"{where} would be written to another dataset. Do not set a schema; plain code sets the dataset.")
        if action.get("disabled"):
            say(f"{where} is disabled, so it would not run.")
        if action.get("pre") or action.get("post"):
            say(f"{where} has statements that run before or after it. They are not accepted here.")
        if kind in ("table", "view") and name not in models:
            say(f"{where} is a model that conversion.json does not list (a name set in a config block?).")
        if name in output_models and (kind != "table" or action.get("relation_type") not in ("TABLE", "")):
            say(f"{where} stands for an output and must be a plain table.")
        query = without_comments(str(action.get("query", "")))
        if ";" in query.strip().rstrip(";"):
            say(f"{where} holds more than one statement (a semicolon). One SELECT per file.")
        rest = query.lower()
        for ref in allowed:
            rest = rest.replace(ref, " ")
        named_directly = sorted(set(re.findall(r"`[^`\n]*\.[^`\n]*`", rest)))
        if named_directly or any(word and word.lower() in rest for word in (project, target, "information_schema")) \
                or re.search(r"(?<![a-z0-9_])" + re.escape(source.lower()) + r"\s*\.", rest):
            say(f"{where} names a table, dataset or project directly in its SQL"
                + (f" ({', '.join(named_directly)[:160]})" if named_directly else "")
                + ". Read source tables and other models only through ref(), and only the declared source tables "
                  "and the models of this project.")
    for name in sorted(models - {n for n, k in seen.items() if k in ("table", "view")}):
        say(f"The model `{name}` of conversion.json is not in the compiled project.")
    for name in sorted(tests - {n for n, k in seen.items() if k == "assertion"}):
        say(f"The test `{name}` of conversion.json is not in the compiled project as a test.")
    return problems[:MAX_PROBLEMS]

