"""Runs one of this lab's agents on Google Antigravity's loop, through its Python library.

This is the only file that knows the library (google-antigravity 0.1.24, labelled Alpha by its maker).
The agent itself is the files under factory/agents/; this file translates them:

  instructions.md        -> system_instructions
  skills/*/SKILL.md      -> inline_skills (read by our code and handed over, so the loop is never given
                            a path outside its fence)
  tools in agent.json    -> the library's built-in file tools, as an allow-list
  budget in agent.json   -> BudgetConfig

The fence is the same as in stage 1, but tighter: the workspace is the one folder of the one process.
Saved conversations, working data and temporary files stay under sandbox/. No shell, no web, no helpers.

Found with checks/fence_probe.py: besides the workspace, the library lets the loop's file tools into its
working-data folder and its temporary folder. In stage 1 those were shared by all conversations, so one
agent could have read another's saved transcript. Here every run gets its own two folders, named after the
conversation, and the stage code fails a run whose reported file calls went anywhere else.

Names checked against the installed library: Agent, LocalAgentConfig, CapabilitiesConfig, BuiltinTools,
InlineSkill, policy.workspace_only, policy.confirm_run_command, types.BudgetConfig,
types.SessionContinuationMode, types.Text, types.ToolCall, types.ToolResult, ChatResponse.chunks,
ChatResponse.usage_metadata, ChatResponse.stop_reason, models.DEFAULT_MODEL.
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from importlib import metadata
from pathlib import Path

from factory.agent_files import AgentFiles

TOOL_NAMES = {"read_file": "VIEW_FILE", "write_file": "CREATE_FILE", "edit_file": "EDIT_FILE"}


class AntigravityLoop:
    def __init__(self, sandbox: Path, project: str, location: str = "global"):
        self.sandbox = Path(sandbox)
        self.project = project
        self.location = location

    def describe(self) -> dict:
        from google.antigravity import models

        return {"loop": f"google-antigravity {metadata.version('google-antigravity')} (Alpha)",
                "model": f"{models.DEFAULT_MODEL} (the library's default; not confirmed from a reply)",
                "project": self.project}

    def own_folders(self, conversation_id: str) -> list[Path]:
        """The two folders, besides the workspace, that the library lets this one run's file tools reach."""
        if not conversation_id or "/" in conversation_id or conversation_id.startswith("."):
            raise ValueError("bad conversation id")
        own = self.sandbox / "runs" / conversation_id     # not under the folders the stage 1 chat agent can reach
        return [own / "appdata", own / "tmp"]

    def evidence(self, conversation_id: str) -> dict:
        """What the loop's own saved transcript of a run shows: which model answered, which skills were
        looked up, which files were opened, and its own token counts. Read after the run, by plain code."""
        appdata = self.own_folders(conversation_id)[0]
        # Supporting evidence, not proof: the run's own folder is one the agent's file tools can write to.
        expected = appdata / "brain" / conversation_id / ".system_generated" / "logs" / "transcript.jsonl"
        found = [expected] if expected.is_file() and not expected.is_symlink() else []
        out = {"transcript_found": bool(found), "models": [], "skills_looked_up": [], "files_viewed": [], "files_written": [],
               "model_steps": 0, "input_tokens": 0, "cache_read_tokens": 0, "output_tokens": 0}
        if not found:
            return out
        for line in found[0].read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                step = json.loads(line)
            except json.JSONDecodeError:
                continue
            if step.get("model"):
                out["model_steps"] += 1
                if step["model"] not in out["models"]:
                    out["models"].append(step["model"])
                for key in ("input_tokens", "cache_read_tokens", "output_tokens"):
                    out[key] += int(step.get(key) or 0)
            for call in step.get("tool_calls") or []:
                args = call.get("args") or {}
                clean = lambda v: str(v).strip().strip('"')
                if "skill" in str(call.get("name", "")):
                    names = clean(args.get("skill_name") or args.get("skill_names") or call.get("name"))
                    for name in [n.strip().strip('"') for n in names.strip("[]").split(",") if n.strip()]:
                        if name not in out["skills_looked_up"]:
                            out["skills_looked_up"].append(name)
                else:
                    # Every file call the model ASKED for, also those the library then refused.
                    path = next((clean(v) for k, v in args.items()
                                 if ("path" in k.lower() or k == "TargetFile") and clean(v).startswith(("/", "file:"))), "")
                    path = path.replace("file://", "")
                    if path and call.get("name") == "view_file" and path not in out["files_viewed"]:
                        out["files_viewed"].append(path)
                    elif path and call.get("name") != "view_file" and path not in out["files_written"]:
                        out["files_written"].append(path)
        return out

    def build_config(self, agent: AgentFiles, folder: Path, conversation_id: str):
        from google.antigravity import BuiltinTools, CapabilitiesConfig, InlineSkill, LocalAgentConfig, policy, types

        folder = Path(folder).resolve()
        if self.sandbox.resolve() / "workspace" not in folder.parents:
            raise ValueError("an agent's folder must be inside sandbox/workspace")
        tools = [getattr(BuiltinTools, TOOL_NAMES[name]) for name in agent.tools]
        appdata, tmp = self.own_folders(conversation_id)
        for own in (appdata, tmp, self.sandbox / "sessions"):
            own.mkdir(parents=True, exist_ok=True)
        return LocalAgentConfig(
            system_instructions=agent.instructions,
            vertex=True,
            project=self.project,
            location=self.location,
            workspaces=[str(folder)],
            save_dir=str(self.sandbox / "sessions"),
            app_data_dir=str(appdata),
            env={"TMPDIR": str(tmp)},
            conversation_id=conversation_id,
            session_continuation_mode=types.SessionContinuationMode.CREATE_ONLY,
            # Files only inside the one folder; shell commands denied (no approval handler is given).
            policies=[policy.workspace_only([str(folder)]), policy.confirm_run_command()],
            # An allow-list: the file tools the agent's own file names, plus the loop's way to end a turn.
            capabilities=CapabilitiesConfig(enable_subagents=False, enabled_tools=tools + [BuiltinTools.FINISH]),
            inline_skills=[InlineSkill(name=s.name, description=s.description, content=s.content)
                           for s in agent.skills],
            budget_config=types.BudgetConfig(max_model_calls=agent.max_model_calls,
                                             max_total_tokens=agent.max_total_tokens),
        )

    @asynccontextmanager
    async def session(self, agent: AgentFiles, folder: Path, conversation_id: str, on_event=None):
        from google.antigravity import Agent

        async with Agent(self.build_config(agent, folder, conversation_id)) as live:
            yield _Session(live, on_event)


class _Session:
    def __init__(self, live, on_event):
        self.live = live
        self.on_event = on_event or (lambda event: None)

    async def send(self, message: str) -> dict:
        """One turn. Returns the reply, every tool call the library reported, the tokens and why it stopped."""
        from google.antigravity import types

        response = await self.live.chat(message)
        text, calls, by_id = [], [], {}
        async for chunk in response.chunks:
            if isinstance(chunk, types.Text):
                text.append(chunk.text)
            elif isinstance(chunk, types.ToolCall):
                call = {"name": str(chunk.name), "path": chunk.canonical_path or "", "error": ""}
                if not call["path"] and "skill" in call["name"]:
                    call["path"] = str(next(iter(chunk.args.values()), ""))[:80] if chunk.args else ""
                calls.append(call)
                if chunk.id:
                    by_id[chunk.id] = call
                self.on_event({"kind": "tool", "name": call["name"], "path": call["path"]})
            elif isinstance(chunk, types.ToolResult):
                if chunk.error and chunk.id in by_id:
                    by_id[chunk.id]["error"] = str(chunk.error)[:300]
        usage = response.usage_metadata
        return {
            "reply": "".join(text).strip(),
            "tool_calls": calls,
            "tokens": {
                "prompt": getattr(usage, "prompt_token_count", None) or 0,
                "cached": getattr(usage, "cached_content_token_count", None) or 0,
                "output": getattr(usage, "candidates_token_count", None) or 0,
                "thoughts": getattr(usage, "thoughts_token_count", None) or 0,
                "total": getattr(usage, "total_token_count", None) or 0,
            },
            "stop_reason": str(getattr(response.stop_reason, "value", response.stop_reason)),
        }
