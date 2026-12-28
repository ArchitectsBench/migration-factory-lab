"""The runner for step 6: Dataform as Google's own service, and BigQuery, called by plain code over REST.

Why the service and not Dataform's command-line tool on this machine: a Dataform project may hold
JavaScript, and compiling it runs that JavaScript. The files are written by an agent. With the service the
compiling happens at Google, and the SQL runs as a service account that can read one dataset and write
one dataset, not as the person's own sign-in.

What this file does in the cloud, and nothing else:
  - reads the tables and columns of the source dataset
  - for each test attempt: makes a workspace in the one Dataform repository, writes the agent's definition
    files and a settings file made here, asks for a compilation and a run, and waits for it. Every table
    of an attempt carries the attempt's own prefix, so attempts never overwrite each other.
  - reads the result tables with SELECT *
It deletes nothing. It creates no dataset, no repository and no account: those are set up once, by hand,
with the owner's approval (see README.md).

Names checked against Google's REST reference for Dataform v1 and BigQuery v2 (2026-12-18):
workspaces.create, workspaces.makeDirectory, workspaces.writeFile, compilationResults.create (with
codeCompilationConfig.tablePrefix) and .query, workflowInvocations.create, .get and .query, jobs.query,
jobs.getQueryResults, tables.list, tables.get.

The sign-in is Application Default Credentials through google-auth, which is installed as part of the
loop's library. No key or token is written anywhere or shown.
"""
from __future__ import annotations

import base64
import json
import re
import time

DATAFORM = "https://dataform.googleapis.com/v1"
BIGQUERY = "https://bigquery.googleapis.com/bigquery/v2"
SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]
NAME = re.compile(r"[A-Za-z0-9_]{1,200}")
TERMINAL = ("SUCCEEDED", "FAILED", "CANCELLED")
RUN_TIMEOUT_SECONDS = 15 * 60
MAX_ROWS = 200_000
TYPE_NAMES = {"INTEGER": "INT64", "FLOAT": "FLOAT64", "BOOLEAN": "BOOL", "RECORD": "STRUCT"}


class CloudError(Exception):
    """A cloud call that did not succeed. The message holds the service's own words and no credential."""


def settings_yaml(project: str, location: str, dataset: str, core_version: str, variables: dict[str, str]) -> str:
    """The settings file of the Dataform project. Written here, never by an agent."""
    lines = [f"defaultProject: {json.dumps(project)}", f"defaultLocation: {json.dumps(location)}",
             f"defaultDataset: {json.dumps(dataset)}", f"defaultAssertionDataset: {json.dumps(dataset)}",
             f"dataformCoreVersion: {json.dumps(core_version)}"]
    if variables:
        lines.append("vars:")
        for name, value in sorted(variables.items()):
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,60}", name):
                raise ValueError(f"bad run parameter name {name!r}")
            lines.append(f"  {name}: {json.dumps(str(value))}")
    return "\n".join(lines) + "\n"


class DataformRunner:
    def __init__(self, project: str, repository: str, region: str, location: str, source_dataset: str,
                 target_dataset: str, core_version: str):
        for value in (repository.replace("-", "_"), source_dataset, target_dataset):
            if not NAME.fullmatch(value):
                raise ValueError(f"bad name {value!r}")
        self.project, self.repository, self.region, self.location = project, repository, region, location
        self.source_dataset, self.target_dataset, self.core_version = source_dataset, target_dataset, core_version
        self._http = None

    def describe(self) -> dict:
        return {"runner": "Dataform in Google Cloud and BigQuery, by REST", "project": self.project,
                "repository": f"{self.repository} ({self.region})", "location": self.location,
                "source_dataset": self.source_dataset, "target_dataset": self.target_dataset,
                "dataform_core_version": self.core_version,
                "sql_runs_as": "the service account set on the Dataform repository",
                "results_read_as": "the Google Cloud sign-in on this machine"}

    # ---- plumbing ---------------------------------------------------------------------------------
    def _session(self):
        if self._http is None:
            import google.auth
            from google.auth.transport.requests import AuthorizedSession

            credentials, _ = google.auth.default(scopes=SCOPES, quota_project_id=self.project)
            self._http = AuthorizedSession(credentials)
        return self._http

    def _call(self, method: str, url: str, body: dict | None = None, params: dict | None = None) -> dict:
        # A read is tried again after a busy or failed answer. A call that creates something is not repeated.
        for wait in (2, 6, None):
            response = self._session().request(method, url, json=body, params=params, timeout=120)
            if method != "GET" or wait is None or response.status_code not in (429, 500, 502, 503, 504):
                break
            time.sleep(wait)
        if response.status_code >= 400:
            try:
                words = response.json().get("error", {}).get("message", "")
            except ValueError:
                words = response.text
            raise CloudError(f"{method} {url.split('/v1/')[-1].split('/v2/')[-1][:120]}: "
                             f"HTTP {response.status_code}. {str(words)[:600]}")
        return response.json() if response.content else {}

    @property
    def _repo(self) -> str:
        return f"projects/{self.project}/locations/{self.region}/repositories/{self.repository}"

    # ---- the source tables ------------------------------------------------------------------------
    def sources(self) -> dict:
        base = f"{BIGQUERY}/projects/{self.project}/datasets/{self.source_dataset}/tables"
        listed = self._call("GET", base, params={"maxResults": 1000})
        tables = []
        for entry in listed.get("tables", []):
            name = entry["tableReference"]["tableId"]
            table = self._call("GET", f"{base}/{name}")
            tables.append({"name": name, "rows": int(table.get("numRows", 0)), "columns": [
                {"name": f["name"], "type": TYPE_NAMES.get(f["type"], f["type"]), "mode": f.get("mode", "NULLABLE")}
                for f in table.get("schema", {}).get("fields", [])]})
        return {"project": self.project, "location": self.location, "source_dataset": self.source_dataset,
                "target_dataset": self.target_dataset, "tables": sorted(tables, key=lambda t: t["name"])}

    # ---- one test attempt --------------------------------------------------------------------------
    def run(self, definitions: dict[str, str], variables: dict[str, str], prefix: str, accept=None) -> dict:
        """Compiles and runs one attempt. Returns what happened; raises CloudError only when the service
        could not be used at all. accept(compiled actions) -> problems: plain code's own check of what
        the compiler made. With any problem nothing is run."""
        if not NAME.fullmatch(prefix):
            raise ValueError("bad prefix")
        workspace_id = prefix.replace("_", "-")
        self._call("POST", f"{DATAFORM}/{self._repo}/workspaces", body={}, params={"workspaceId": workspace_id})
        workspace = f"{self._repo}/workspaces/{workspace_id}"
        files = {"workflow_settings.yaml": settings_yaml(self.project, self.location, self.target_dataset,
                                                         self.core_version, variables), **definitions}
        made: set[str] = set()
        for path in sorted(files):
            parts = path.split("/")[:-1]
            for depth in range(1, len(parts) + 1):
                folder = "/".join(parts[:depth])
                if folder not in made:
                    made.add(folder)
                    try:
                        self._call("POST", f"{DATAFORM}/{workspace}:makeDirectory", body={"path": folder})
                    except CloudError as err:                 # already there is fine; anything else shows on write
                        if "HTTP 409" not in str(err) and "already exists" not in str(err).lower():
                            raise
            self._call("POST", f"{DATAFORM}/{workspace}:writeFile",
                       body={"path": path, "contents": base64.b64encode(files[path].encode("utf-8")).decode("ascii")})
        compilation = self._call("POST", f"{DATAFORM}/{self._repo}/compilationResults",
                                 body={"workspace": workspace, "codeCompilationConfig": {"tablePrefix": prefix}})
        refs = {"workspace": workspace_id, "compilation": compilation.get("name", "").rsplit("/", 1)[-1]}
        errors = [{"file": e.get("path", ""), "message": e.get("message", "")}
                  for e in compilation.get("compilationErrors", [])]
        if errors:
            return {"compiled": False, "compile_errors": errors, "actions": [], "refs": refs}
        kinds, compiled = {}, []
        for action in self._pages(f"{DATAFORM}/{compilation['name']}:query", "compilationResultActions"):
            entry = compiled_action(action)
            compiled.append(entry)
            kinds[entry["canonical"]] = "table" if entry["kind"] == "view" else entry["kind"]
        problems = accept(compiled) if accept else []
        if problems:
            return {"compiled": False, "actions": [], "refs": refs, "not_accepted": True,
                    "compile_errors": [{"file": "", "message": p} for p in problems]}
        invocation = self._call("POST", f"{DATAFORM}/{self._repo}/workflowInvocations",
                                body={"compilationResult": compilation["name"]})
        refs["invocation"] = invocation["name"].rsplit("/", 1)[-1]
        deadline = time.monotonic() + RUN_TIMEOUT_SECONDS
        state = invocation.get("state", "RUNNING")
        while state not in TERMINAL:
            if time.monotonic() > deadline:
                raise CloudError(f"The run did not end within {RUN_TIMEOUT_SECONDS // 60} minutes.")
            time.sleep(3)
            state = self._call("GET", f"{DATAFORM}/{invocation['name']}").get("state", "RUNNING")
        actions = []
        for action in self._pages(f"{DATAFORM}/{invocation['name']}:query", "workflowInvocationActions"):
            canonical = action.get("canonicalTarget", action.get("target", {})).get("name", "")
            actions.append({"canonical": canonical, "name": action.get("target", {}).get("name", ""),
                            "kind": kinds.get(canonical, "other"), "state": action.get("state", ""),
                            "failure": action.get("failureReason", "")})
        refs["state"] = state
        return {"compiled": True, "compile_errors": [], "actions": actions, "refs": refs}

    def _pages(self, url: str, key: str):
        token = None
        while True:
            page = self._call("GET", url, params={"pageSize": 1000, **({"pageToken": token} if token else {})})
            yield from page.get(key, [])
            token = page.get("nextPageToken")
            if not token:
                return

    # ---- reading a result table --------------------------------------------------------------------
    def read(self, table: str) -> tuple[list[str], list[list]]:
        if not NAME.fullmatch(table):
            raise ValueError("bad table name")
        base = f"{BIGQUERY}/projects/{self.project}/queries"
        page = self._call("POST", base, body={
            "query": f"SELECT * FROM `{self.project}.{self.target_dataset}.{table}`", "useLegacySql": False,
            "location": self.location, "timeoutMs": 60000, "maxResults": 10000})
        job = page.get("jobReference", {})
        deadline = time.monotonic() + 300
        while not page.get("jobComplete"):
            if time.monotonic() > deadline:
                raise CloudError("Reading the table took longer than 5 minutes.")
            page = self._call("GET", f"{base}/{job['jobId']}", params={"location": job.get("location", self.location),
                                                                       "timeoutMs": 60000, "maxResults": 10000})
        columns = [f["name"] for f in page.get("schema", {}).get("fields", [])]
        rows: list[list] = []
        while True:
            for row in page.get("rows", []):
                rows.append([_cell(c.get("v")) for c in row.get("f", [])])
            if len(rows) > MAX_ROWS:
                raise CloudError(f"The table holds more than {MAX_ROWS} rows.")
            token = page.get("pageToken")
            if not token:
                return columns, rows
            page = self._call("GET", f"{base}/{job['jobId']}", params={
                "location": job.get("location", self.location), "pageToken": token, "maxResults": 10000})


def compiled_action(action: dict) -> dict:
    """One compiled action in the small shape plain code checks before anything runs."""
    target = action.get("target", {})
    relation, assertion = action.get("relation"), action.get("assertion")
    if relation is not None:
        relation_type = relation.get("relationType", "")
        kind = "view" if relation_type == "VIEW" else "table" if relation_type in ("TABLE", "") else "other"
        body = relation
    elif assertion is not None:
        kind, relation_type, body = "assertion", "", assertion
    elif "declaration" in action:
        kind, relation_type, body = "declaration", "", {}
    else:
        kind, relation_type, body = "other", "", {}
    return {"canonical": action.get("canonicalTarget", target).get("name", ""), "name": target.get("name", ""),
            "database": target.get("database", ""), "schema": target.get("schema", ""), "kind": kind,
            "relation_type": relation_type, "query": body.get("selectQuery", ""),
            "pre": len(body.get("preOperations", [])), "post": len(body.get("postOperations", [])),
            "disabled": bool(body.get("disabled")), "file": action.get("filePath", "")}


def _cell(value):
    """One cell as BigQuery's REST interface gives it: text for every simple type, None for NULL."""
    if value is None or isinstance(value, str):
        return value
    return json.dumps(value, sort_keys=True)
