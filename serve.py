# Copyright 2026 AEGIS-PLE Contributors
# SPDX-License-Identifier: Apache-2.0

"""AEGIS-PLE: Autonomous Engineering Gate & Independent Solver for Physical-Engineering's Last Exam.

Implements a 4-phase closed-loop physical engineering harness over the PLE WebSocket protocol:
  1. Zero-token workspace, library & MCP catalog reconnaissance;
  2. Checkpoint-first multimodal Worker with Deliverable Watchdog & Phase-Adaptive Effort;
  3. Clean-room Zero-Shared-Code Independent Hard-Constraint & World-App Auditor;
  4. Targeted defect remediation and rubric-optimized Engineering Deliverable Summary.
"""

from __future__ import annotations

import json
import os
import re
import sys
from typing import Any

import openai
import taskbridge

import container_tools
import llm_client
import prompts

TOOL_RESULT_CHARS = 32_000
DIRECT_MCP_CHARS = 36_000
MAX_TOOLS = 128
KEEP_RECENT_RESULTS = 10
KEEP_RECENT_IMAGES = 3
FINISH_MARGIN_SEC = 180
AUDIT_SHARE = 0.26
MIN_AUDIT_SEC = 150
MAX_AUDIT_ROUNDS = int(os.environ.get("MAX_AUDIT_ROUNDS", "2"))
MAX_WORKER_TURNS = int(os.environ.get("MAX_WORKER_TURNS", "50"))
MAX_AUDITOR_TURNS = int(os.environ.get("MAX_AUDITOR_TURNS", "16"))
MICRO_MAX_SEC = int(os.environ.get("MICRO_MAX_SEC", "660"))

READONLY_MCP_PREFIX_RE = re.compile(
    r"^(?:[A-Za-z0-9_-]+__)?(get|list|read|search|find|fetch|view|show|check|inspect|count|query|download|export)(?:$|[_-])",
    re.I,
)
MUTATING_MCP_RE = re.compile(
    r"(?:^|[_-])(create|update|delete|remove|send|reply|forward|post|put|patch|"
    r"close|reopen|archive|move|upload|write|edit|add|assign|set)(?:$|[_-])",
    re.I,
)

def is_mutating_mcp(tool_name: str) -> bool:
  if READONLY_MCP_PREFIX_RE.search(tool_name):
    return False
  return bool(MUTATING_MCP_RE.search(tool_name))
EXPLORATORY_BASH_RE = re.compile(
    r"^\s*(ls|find|tree|pwd|head|tail|cat|wc|file|stat|which|unzip\s+-l)\b"
)


def make_tool(
    name: str, description: str, required: list[str], **properties: Any
) -> dict[str, Any]:
  return {
      "type": "function",
      "function": {
          "name": name,
          "description": description,
          "parameters": {
              "type": "object",
              "properties": properties,
              "required": required,
          },
      },
  }


BASE_TOOLS = [
    make_tool(
        "bash",
        "Execute a bash command inside the task container and return its exit code and output. "
        "Each call starts a fresh subshell in workdir (only filesystem changes persist).",
        ["command"],
        command={"type": "string", "description": "Bash command or inline python3 script."},
        timeout_sec={
            "type": "integer",
            "description": "Command timeout in seconds (default 120, max 600).",
        },
    ),
    make_tool(
        "read_file",
        "Read a text file with line numbers (supports offset/limit pagination), or inspect a structured "
        "summary of binary files (.xlsx, .docx, .zip, .pdf).",
        ["path"],
        path={"type": "string", "description": "Absolute or workdir-relative container path."},
        offset={"type": "integer", "description": "1-based starting line number (default 1)."},
        limit={"type": "integer", "description": "Maximum lines to read (default 1600)."},
    ),
    make_tool(
        "write_file",
        "Create or overwrite a UTF-8 file in the task container (automatically creates parent directories).",
        ["path", "content"],
        path={"type": "string"},
        content={"type": "string"},
        append={"type": "boolean", "description": "Append to existing file instead of overwriting."},
    ),
    make_tool(
        "edit_file",
        "Replace exact text in a UTF-8 file inside the task container. old_text must match uniquely unless replace_all is true.",
        ["path", "old_text", "new_text"],
        path={"type": "string"},
        old_text={"type": "string"},
        new_text={"type": "string"},
        replace_all={"type": "boolean"},
    ),
    make_tool(
        "view_image",
        "Visually inspect an engineering drawing, image (.png/.jpg/.webp), PDF sheet page (.pdf), or CAD drawing (.dxf). "
        "Supports optional percentage crop=[x0, y0, x1, y1] (0..100) to zoom into title blocks, legends, schedules, or detail callouts at high resolution.",
        ["path"],
        path={"type": "string", "description": "Path to .png, .jpg, .webp, .pdf, or .dxf file."},
        page={"type": "integer", "description": "1-based page number for PDF documents (default 1)."},
        crop={
            "type": "array",
            "items": {"type": "number"},
            "description": "Optional [x0_pct, y0_pct, x1_pct, y1_pct] zoom box in 0..100 percentage coordinates.",
        },
    ),
]

AUDIT_BASE_TOOLS = [
    t for t in BASE_TOOLS if t["function"]["name"] in ("bash", "read_file", "view_image")
]

MCP_META_TOOLS = [
    make_tool(
        "mcp_find",
        "Search the task's MCP application tools by name or keyword and inspect full JSON parameter schemas.",
        ["query"],
        query={"type": "string", "description": "Tool name or functional keywords (e.g., 'mail', 'work_package', 'file')."},
    ),
    make_tool(
        "mcp_call",
        "Invoke one of the task's MCP application tools.",
        ["tool", "arguments"],
        tool={"type": "string", "description": "Exact MCP tool name from the catalog."},
        arguments={"type": "object", "description": "JSON object of tool arguments."},
    ),
]

MCP_DIRECT_NOTE = (
    "\n\nConnected Task MCP Tools: exposed directly as function tools named `<server>__<tool>`."
)
MCP_CATALOG_NOTE = (
    "\n\nConnected Task MCP Applications (use `mcp_find` to view schemas, then `mcp_call` to invoke):\n{catalog}"
)


def unique_name(name: str, taken: Any) -> str:
  cand, n = name[:64], 1
  while cand in taken:
    n += 1
    cand = f"{name[:63 - len(str(n))]}_{n}"
  return cand


class MCPHub:
  """Manages all task MCP server connections, tool search, and mutation tracking."""

  def __init__(self, session: taskbridge.Session) -> None:
    self.session = session
    self.tools: dict[str, tuple[taskbridge.MCPClient, str, dict[str, Any]]] = {}
    self.direct_functions: list[dict[str, Any]] = []
    self.use_direct = False
    self.prompt_section = ""
    self.mutations_executed: list[str] = []

  async def connect(self) -> str:
    for spec in self.session.mcp_servers:
      srv_name = str(spec.get("name") or "mcp")
      client = taskbridge.MCPClient(
          self.session, spec["url"], client="aegis-ple", timeout_sec=300
      )
      try:
        await client.initialize()
        srv_tools = await client.list_tools()
      except (taskbridge.TaskError, taskbridge.MCPError, RuntimeError, ValueError) as exc:
        await self.session.log(f"MCP server {srv_name} unavailable: {exc}")
        continue
      for t in srv_tools:
        clean = re.sub(r"[^A-Za-z0-9_-]", "_", f"{srv_name}__{t['name']}")
        uname = unique_name(clean, self.tools)
        self.tools[uname] = (client, srv_name, t)
      await self.session.log(f"MCP server {srv_name}: {len(srv_tools)} tools ready")

    if not self.tools:
      return ""

    funcs = [
        {
            "type": "function",
            "function": {
                "name": uname,
                "description": (t.get("description") or t["name"])[:1024],
                "parameters": (
                    {
                        k: v
                        for k, v in (t.get("inputSchema") or {}).items()
                        if k != "$schema"
                    }
                    or {"type": "object", "properties": {}}
                ),
            },
        }
        for uname, (_, _, t) in self.tools.items()
    ]
    if (
        len(json.dumps(funcs)) <= DIRECT_MCP_CHARS
        and len(BASE_TOOLS) + len(funcs) <= MAX_TOOLS
    ):
      self.use_direct = True
      self.direct_functions = funcs
      self.prompt_section = MCP_DIRECT_NOTE
    else:
      by_server: dict[str, list[str]] = {}
      for uname, (_, sname, _) in self.tools.items():
        by_server.setdefault(sname, []).append(uname)
      cat_lines = [
          f"- {sname} ({len(names)} tools): {', '.join(names)}"
          for sname, names in by_server.items()
      ]
      self.prompt_section = MCP_CATALOG_NOTE.format(catalog="\n".join(cat_lines))
    return self.prompt_section

  def tool_specs(self, read_only: bool = False) -> list[dict[str, Any]]:
    if not self.tools:
      return []
    if self.use_direct:
      if not read_only:
        return list(self.direct_functions)
      return [
          f
          for f in self.direct_functions
          if not is_mutating_mcp(f["function"]["name"])
      ]
    return list(MCP_META_TOOLS)

  def find(self, query: str) -> str:
    words = [w for w in re.split(r"[^a-z0-9]+", query.lower()) if w]

    def score(item: tuple[str, tuple[Any, str, dict[str, Any]]]) -> int:
      uname, (_, _, t) = item
      hay = f"{uname} {t.get('description') or ''}".lower()
      return (
          (query.strip() == uname) * 100
          + sum(w in uname.lower() for w in words) * 4
          + sum(w in hay for w in words)
      )

    ranked = [
        it for it in sorted(self.tools.items(), key=score, reverse=True)[:10] if score(it) > 0
    ]
    if not ranked:
      return f"no MCP tool matched {query!r}; check the tool names listed in the system prompt"
    out = [
        f"{uname}: {(t.get('description') or '')[:450]}\nparameters: {json.dumps(t.get('inputSchema') or {})}"
        for uname, (_, _, t) in ranked
    ]
    while len(out) > 1 and len("\n\n".join(out)) > TOOL_RESULT_CHARS:
      out.pop()
    return "\n\n".join(out)

  async def call(
      self, uname: str, arguments: dict[str, Any], *, read_only: bool = False
  ) -> str:
    if uname not in self.tools:
      return f"error: unknown MCP tool {uname!r}; call `mcp_find` first"
    if read_only and is_mutating_mcp(uname):
      return (
          f"error: auditor is read-only and may not call mutating MCP tool {uname!r}; "
          "report any missing state change in your audit verdict instead"
      )
    client, _, t = self.tools[uname]
    res = await client.call_tool(t["name"], arguments)
    parts: list[str] = []
    content = res.get("content") if isinstance(res.get("content"), list) else []
    for item in content:
      kind = item.get("type") if isinstance(item, dict) else None
      if kind == "text":
        parts.append(str(item.get("text", "")))
      elif kind in ("resource", "resource_link"):
        parts.append(json.dumps(item)[:TOOL_RESULT_CHARS])
      else:
        parts.append(f"[{kind or 'binary'} MCP content]")
    if not parts and res.get("structuredContent") is not None:
      parts.append(json.dumps(res["structuredContent"]))
    txt = "\n".join(parts) or "(empty MCP result)"
    if res.get("isError"):
      return f"error: {txt}"
    if not read_only and is_mutating_mcp(uname):
      self.mutations_executed.append(f"{uname}({json.dumps(arguments)[:140]})")
    return txt


class RoleRunner:
  """Executes a tool-calling loop for either the Worker or the Clean-Room Auditor."""

  def __init__(
      self,
      session: taskbridge.Session,
      engine: llm_client.ModelEngine,
      mcp: MCPHub,
      *,
      role_name: str,
      tools: list[dict[str, Any]],
      messages: list[dict[str, Any]],
      read_only_mcp: bool = False,
      track_final: bool = False,
      baseline_snap: dict[str, list[Any]] | None = None,
      enable_watchdog: bool = False,
      max_turns: int = 0,
  ) -> None:
    self.session = session
    self.engine = engine
    self.mcp = mcp
    self.role_name = role_name
    self.tools = tools
    self.messages = messages
    self.read_only_mcp = read_only_mcp
    self.track_final = track_final
    self.baseline_snap = baseline_snap or {}
    self.enable_watchdog = enable_watchdog
    self.max_turns = max_turns
    self.watchdog_fired = False
    self.checkpoint_reminded = False
    self.prompt_tokens = 0
    self.turn_index = 0
    self.last_turn_had_error = False
    self.last_turn_exploratory = False
    self.pending_images: list[tuple[str, str]] = []

  def _use_peak_effort(self) -> bool:
    if self.role_name == "auditor":
      return True
    if self.turn_index <= 1 or self.last_turn_had_error:
      return True
    if self.last_turn_exploratory:
      return False
    return True

  async def run_until(self, reserve_sec: float) -> str:
    nudges, head = 0, ""
    phase_turns = 0
    while True:
      left = self.session.time_left()
      if left is not None and left <= reserve_sec + 5:
        return await self._wrap_up(
            "Step time budget reached.", reserve_sec=max(5.0, reserve_sec * 0.5)
        )
      if self.max_turns > 0 and phase_turns >= self.max_turns:
        await self.session.log(f"[{self.role_name}] reached phase turn cap ({self.max_turns})")
        return await self._wrap_up(
            f"Phase call budget ({self.max_turns} turns) reached.",
            reserve_sec=max(5.0, min(reserve_sec, 60.0)),
        )
      peak = self._use_peak_effort()
      try:
        reply, self.prompt_tokens = await self.engine.complete(
            self.messages,
            self.tools,
            tool_choice="auto",
            reserve_sec=reserve_sec,
            peak_effort=peak,
            head=head,
            on_context_full=self.compact,
        )
      except (llm_client.OutOfTime, llm_client.CutOff):
        return await self._wrap_up(
            "Step time budget reached.", reserve_sec=max(5.0, min(reserve_sec, 60.0))
        )

      self.turn_index += 1
      phase_turns += 1
      parsed_args = [llm_client.parse_arguments(c) for c in reply.calls.values()]
      if reply.text or reply.calls:
        self.messages.append(reply.message())
      text = llm_client.visible(head + reply.text)
      if self.track_final and text:
        self.session.final_message = text

      if not reply.calls:
        if llm_client.visible(reply.text) and reply.finish == "length":
          nudges, head = 0, head + reply.text
          self.messages.append({
              "role": "user",
              "content": (
                  "Your response hit the output token limit. Continue from where it stopped, "
                  "and write large deliverables directly to disk with `write_file` or `bash`."
              ),
          })
          continue

        # Deliverable Watchdog: prevent premature exit with 0 files & 0 MCP mutations
        if (
            self.enable_watchdog
            and not self.watchdog_fired
            and (self.session.time_left() or 9999) > reserve_sec + 180
        ):
          cur_snap = await container_tools.capture_workspace_snapshot(self.session)
          changed_files = container_tools.diff_snapshots(self.baseline_snap, cur_snap)
          if not changed_files and not self.mcp.mutations_executed:
            self.watchdog_fired = True
            await self.session.log("watchdog: intercepted premature finish with 0 deliverables")
            self.messages.append({"role": "user", "content": prompts.WATCHDOG_PROMPT})
            head = ""
            continue

        if text or nudges >= 2:
          return text or self.session.final_message
        nudges += 1
        self.messages.append({
            "role": "user",
            "content": "Continue working; once complete, provide your structured summary.",
        })
        continue

      nudges, head = 0, ""
      self.pending_images.clear()
      had_err = False
      all_exploratory = True

      for call, args in zip(reply.calls.values(), parsed_args):
        cname = call["name"]
        if isinstance(args, dict):
          if cname == "bash":
            cmd_s = str(args.get("command") or "")
            if not EXPLORATORY_BASH_RE.match(cmd_s):
              all_exploratory = False
          elif cname in ("write_file", "edit_file", "mcp_call") or cname in self.mcp.tools:
            all_exploratory = False
          out = await self._dispatch_tool(cname, args)
        else:
          out = args
          had_err = True
          all_exploratory = False

        if out.startswith("error:") or out.startswith("exit code 1") or out.startswith("exit code 2"):
          had_err = True
        if reply.finish == "length" and isinstance(args, str):
          out += " (Tool call hit output token limit; write large content in smaller chunks.)"
        self.messages.append({
            "role": "tool",
            "tool_call_id": call["id"],
            "content": out,
        })

      self.last_turn_had_error = had_err
      self.last_turn_exploratory = all_exploratory

      left_now = self.session.time_left()
      if left_now is not None:
        step_rem = max(0, int((left_now - reserve_sec) // 60))
        total_rem = max(0, int(left_now // 60))
        turn_note = (
            f" | turn {phase_turns}/{self.max_turns}" if self.max_turns > 0 else ""
        )
        self.messages[-1]["content"] += (
            f"\n[{step_rem} min left in current phase | {total_rem} min total task time left{turn_note}]"
        )
      if (
          self.enable_watchdog
          and not self.checkpoint_reminded
          and self.max_turns > 0
          and phase_turns == max(8, int(self.max_turns * 0.55))
      ):
        self.checkpoint_reminded = True
        cur_snap = await container_tools.capture_workspace_snapshot(self.session)
        if not container_tools.diff_snapshots(self.baseline_snap, cur_snap) and not self.mcp.mutations_executed:
          self.messages[-1]["content"] += (
              "\n[CHECKPOINT REMINDER: Over half of the phase call budget is used and no deliverable file "
              "or MCP update has been persisted yet. Write a complete v1 baseline deliverable to the exact "
              "target path now, then refine/optimize it.]"
          )

      # Attach any rendered engineering drawing views as a multimodal user block
      if self.pending_images and self.engine.vision_supported:
        content_blocks: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": "Attached visual sheet/drawing render(s) from `view_image`:",
            }
        ]
        for desc, data_url in self.pending_images:
          content_blocks.append({"type": "text", "text": desc})
          content_blocks.append({
              "type": "image_url",
              "image_url": {"url": data_url},
          })
        self.messages.append({"role": "user", "content": content_blocks})
        self.pending_images.clear()

      # Trigger discrete prefix-preserving compaction only when threshold exceeded
      img_turns = sum(
          1
          for m in self.messages
          if isinstance(m.get("content"), list)
          and any(p.get("type") == "image_url" for p in m["content"])
      )
      if self.prompt_tokens > self.engine.compact_at() or img_turns > 7:
        await self.compact(force=False)

  async def _wrap_up(self, reason: str, reserve_sec: float) -> str:
    prompt_body = (
        f"{reason} Stop calling tools now and reply with your complete "
        "Engineering Deliverable Summary: exact file paths created/updated, "
        "MCP actions performed, methodology, and key verified numerical results."
        if self.track_final
        else f"{reason} Stop calling tools now and output your final audit verdict (`VERDICT: PASS` or `VERDICT: NEEDS_FIX` with prioritized defects) based on your checks so far."
    )
    self.messages.append({"role": "user", "content": prompt_body})
    try:
      reply, _ = await self.engine.complete(
          self.messages,
          self.tools,
          tool_choice="none",
          reserve_sec=max(5.0, reserve_sec),
          peak_effort=False,
          head="",
          on_context_full=self.compact,
      )
      txt = llm_client.visible(reply.text)
      if txt:
        if self.track_final:
          self.session.final_message = txt
        return txt
    except (llm_client.CutOff, llm_client.OutOfTime, openai.OpenAIError):
      pass
    return self.session.final_message if self.track_final else ""

  async def _dispatch_tool(self, name: str, args: dict[str, Any]) -> str:
    await self.session.log(f"[{self.role_name}] {name} {json.dumps(args)[:360]}")
    try:
      if name == "mcp_call":
        tname = str(args.get("tool") or "")
        targs = args.get("arguments") or {}
        if isinstance(targs, str):
          targs = json.loads(targs)
        return llm_client.clip_text(
            await self.mcp.call(tname, targs, read_only=self.read_only_mcp),
            TOOL_RESULT_CHARS,
        )
      if name in self.mcp.tools:
        return llm_client.clip_text(
            await self.mcp.call(name, args, read_only=self.read_only_mcp),
            TOOL_RESULT_CHARS,
        )
      if name == "mcp_find":
        return self.mcp.find(str(args.get("query") or ""))
      if name == "bash":
        return llm_client.clip_text(await self._tool_bash(**args), TOOL_RESULT_CHARS)
      if name == "read_file":
        return llm_client.clip_text(await self._tool_read_file(**args), TOOL_RESULT_CHARS)
      if name == "write_file" and not self.read_only_mcp:
        return await self._tool_write_file(**args)
      if name == "edit_file" and not self.read_only_mcp:
        return await self._tool_edit_file(**args)
      if name == "view_image":
        return await self._tool_view_image(**args)
      return f"error: tool {name!r} is not available in role {self.role_name}"
    except taskbridge.TaskError as exc:
      return f"error: {exc}"
    except (AttributeError, KeyError, TypeError, ValueError, RuntimeError) as exc:
      return f"error: {type(exc).__name__}: {exc}"

  async def _tool_bash(self, command: str, timeout_sec: int = 120) -> str:
    cap = int(self.session.limits.get("exec_timeout_sec") or 600)
    left = self.session.time_left()
    if left is not None:
      cap = min(cap, max(1, int(left - 30)))
    res = await self.session.exec(
        command, taskbridge.positive_int(timeout_sec, 120, cap)
    )
    note = " (timed out)" if res.get("timed_out") else ""
    return f"exit code {res['exit_code']}{note}\n{res['output'] or '(no output)'}"

  async def _tool_read_file(
      self, path: str, offset: int = 1, limit: int = 1600
  ) -> str:
    full = container_tools.resolve_container_path(self.session.workdir, path)
    ext = os.path.splitext(full)[1].lower()
    if ext in (".xlsx", ".docx", ".zip", ".pdf"):
      return await container_tools.summarize_binary_file(self.session, full)
    data = await self.session.read_file(full)
    mime = container_tools.detect_image_mime(data)
    if mime:
      return (
          f"{full} is an image ({mime}, {len(data)} bytes); call `view_image` "
          f"with path={full!r} to inspect it visually."
      )
    if b"\x00" in data[:8192]:
      return await container_tools.summarize_binary_file(self.session, full)
    lines = data.decode("utf-8", "replace").splitlines()
    if not lines:
      return f"{full} is empty (0 bytes)"
    start = taskbridge.positive_int(offset, 1)
    count = taskbridge.positive_int(limit, 1600, 4000)
    if start > len(lines):
      return f"{full} has {len(lines)} lines; offset {start} is past EOF"
    chunk = lines[start - 1 : start - 1 + count]
    numbered = "\n".join(f"{idx:6d} | {ln}" for idx, ln in enumerate(chunk, start))
    footer = (
        f"\n[showing lines {start}-{start + len(chunk) - 1} of {len(lines)}]"
        if len(chunk) < len(lines)
        else f"\n[total lines: {len(lines)}]"
    )
    return numbered + footer

  async def _tool_write_file(
      self, path: str, content: str, append: bool = False
  ) -> str:
    full = container_tools.resolve_container_path(self.session.workdir, path)
    sz = await self.session.write_file(full, content, append=bool(append))
    if self.track_final and not self.session.final_message:
      self.session.final_message = f"Deliverable work in progress; updated {full} ({sz} bytes)."
    return f"wrote {sz} bytes to {full}"

  async def _tool_edit_file(
      self, path: str, old_text: str, new_text: str, replace_all: bool = False
  ) -> str:
    full = container_tools.resolve_container_path(self.session.workdir, path)
    text = (await self.session.read_file(full)).decode("utf-8")
    count = text.count(old_text) if old_text else 0
    if count == 0:
      return f"error: old_text not found in {full}"
    if count > 1 and not replace_all:
      return f"error: old_text appears {count} times in {full}; add surrounding context or set replace_all=true"
    updated = text.replace(old_text, new_text, -1 if replace_all else 1)
    sz = await self.session.write_file(full, updated)
    return f"replaced {count if replace_all else 1} occurrence(s) in {full} ({sz} bytes)"

  async def _tool_view_image(
      self,
      path: str,
      page: int = 1,
      crop: list[float] | None = None,
  ) -> str:
    full = container_tools.resolve_container_path(self.session.workdir, path)
    if not self.engine.vision_supported:
      return (
          f"vision is not supported by the active model endpoint; inspect {full} "
          "programmatically via `bash` (python3 pdfplumber/pypdf/PIL/tesseract)."
      )
    data_url, desc = await container_tools.render_visual_view(
        self.session, full, page=page, crop=crop
    )
    if data_url is None:
      return desc
    self.pending_images.append((desc, data_url))
    return f"{desc} — attached in the next visual block."

  def _unread_ids(self) -> set[int]:
    last_asst = max(
        (idx for idx, m in enumerate(self.messages) if m["role"] == "assistant"),
        default=0,
    )
    return {id(m) for m in self.messages[last_asst:] if m["role"] == "tool"}

  async def compact(self, force: bool = False) -> bool:
    """Discrete compaction checkpoint preserving prefix cache between compactions."""
    changed = False
    # 1. Strip older base64 image blocks first
    stripped_imgs = self.engine.strip_images_in_place(
        self.messages, keep_newest=0 if force else KEEP_RECENT_IMAGES
    )
    if stripped_imgs:
      changed = True
      await self.session.log(f"[{self.role_name}] context: archived {stripped_imgs} older image view(s)")

    # 2. Prune older read tool outputs
    unread = self._unread_ids()
    tool_msgs = [(i, m) for i, m in enumerate(self.messages) if m["role"] == "tool"]
    candidates = tool_msgs if force else tool_msgs[:-KEEP_RECENT_RESULTS]
    pruned = 0
    for _, m in candidates:
      c = m.get("content")
      if isinstance(c, str) and len(c) > 700 and id(m) not in unread:
        m["content"] = c[:450] + "\n[... archived at compaction checkpoint; re-run tool if needed ...]"
        pruned += 1
    if pruned:
      changed = True
      await self.session.log(f"[{self.role_name}] context: pruned {pruned} older tool outputs")

    est = self.engine.estimate_tokens(self.messages)
    self.prompt_tokens = est
    if changed and est <= self.engine.compact_at() and not force:
      return True

    # 3. Summarize older turns into an Engineering Continuity Ledger
    cut = len(self.messages) - 8
    while cut > 3 and (
        self.messages[cut]["role"] == "tool"
        or (
            self.messages[cut]["role"] == "user"
            and isinstance(self.messages[cut].get("content"), list)
        )
    ):
      cut -= 1
    if cut >= 10:
      try:
        ledger_reply, _ = await self.engine.complete(
            self.messages[:cut]
            + [{"role": "user", "content": prompts.COMPACT_NOTES_PROMPT}],
            [],
            tool_choice="none",
            reserve_sec=60.0,
            peak_effort=False,
        )
        notes_txt = llm_client.visible(ledger_reply.text)
        if notes_txt:
          self.messages[:] = (
              self.messages[:2]
              + [{
                  "role": "user",
                  "content": (
                      "## Engineering Continuity Ledger (archived from earlier turns)\n"
                      + notes_txt
                  ),
              }]
              + self.messages[cut:]
          )
          self.prompt_tokens = self.engine.estimate_tokens(self.messages)
          await self.session.log(
              f"[{self.role_name}] context: compacted {cut - 2} messages into continuity ledger"
          )
          return True
      except (openai.OpenAIError, llm_client.CutOff, llm_client.OutOfTime) as exc:
        await self.session.log(f"[{self.role_name}] ledger compaction skipped: {str(exc)[:180]}")

    # 4. Last-resort unread output clipping on hard overflow
    if force:
      unread_msgs = [
          m
          for m in self.messages
          if id(m) in unread and isinstance(m.get("content"), str) and len(m["content"]) > 1600
      ]
      for m in unread_msgs:
        m["content"] = llm_client.clip_text(
            m["content"], max(800, len(m["content"]) // 2)
        )
      if unread_msgs:
        self.prompt_tokens = self.engine.estimate_tokens(self.messages)
        return True
    return changed


def is_micro_task(session: taskbridge.Session) -> bool:
  """Detects short smoke/MCP check tasks (`kit check`) vs full engineering tasks."""
  left = session.time_left()
  if left is not None and left <= MICRO_MAX_SEC:
    return True
  instr = session.instruction.strip()
  if len(instr) < 340 and any(
      kw in instr.lower() for kw in ("hello.txt", "secret_word", "mcp.txt")
  ):
    return True
  return False


def auditor_passed(verdict: str) -> bool:
  """Checks whether the Clean-Room Auditor returned `VERDICT: PASS`."""
  cleaned = verdict.strip()
  if not cleaned:
    return True
  first_lines = "\n".join(cleaned.splitlines()[:4]).upper()
  if "VERDICT: PASS" in first_lines and "NEEDS_FIX" not in first_lines:
    return True
  if cleaned.strip("*_. \r\n\t").upper() == "PASS":
    return True
  return False


async def solve(session: taskbridge.Session) -> str:
  """Main task entrypoint invoked by `taskbridge.run(solve)`."""
  print(
      f"aegis-ple: workdir={session.workdir} model={llm_client.MODEL} "
      f"mcp_servers={len(session.mcp_servers)}",
      file=sys.stderr,
      flush=True,
  )
  engine = llm_client.ModelEngine(session)
  mcp = MCPHub(session)
  mcp_section = await mcp.connect()
  total_sec = session.time_left()

  # Fast-path for short smoke / MCP connectivity checks (`kit check`)
  if is_micro_task(session):
    margin = 15.0 if total_sec is None else min(30.0, max(5.0, total_sec * 0.15))
    fast_tools = BASE_TOOLS + mcp.tool_specs(read_only=False)
    fast_msgs = [
        {
            "role": "system",
            "content": prompts.FAST_SYSTEM.format(
                workdir=session.workdir, mcp_section=mcp_section
            ),
        },
        {"role": "user", "content": session.instruction},
    ]
    runner = RoleRunner(
        session,
        engine,
        mcp,
        role_name="fast",
        tools=fast_tools,
        messages=fast_msgs,
        track_final=True,
    )
    return await runner.run_until(reserve_sec=margin)

  # Full 4-Phase AEGIS Physical Engineering Protocol
  finish_margin = (
      float(FINISH_MARGIN_SEC)
      if total_sec is None
      else min(float(FINISH_MARGIN_SEC), max(45.0, total_sec * 0.08))
  )
  audit_reserve = (
      0.0
      if total_sec is None
      else max(finish_margin + MIN_AUDIT_SEC, total_sec * AUDIT_SHARE)
  )

  # Phase 1: Zero-token workspace, tooling & baseline snapshot reconnaissance
  baseline_snap = await container_tools.capture_workspace_snapshot(session)
  recon_report = await container_tools.run_preflight_recon(session)
  await session.log(f"preflight recon complete ({len(baseline_snap)} baseline files)")

  initial_user_prompt = session.instruction
  if recon_report:
    initial_user_prompt += (
        "\n\n---\n### Automated Container & Tooling Reconnaissance\n"
        f"```\n{recon_report}\n```"
    )

  # Phase 2: Checkpoint-First Worker Execution
  worker_tools = BASE_TOOLS + mcp.tool_specs(read_only=False)
  minutes_str = str(int(total_sec // 60)) if total_sec else "unlimited"
  worker_msgs = [
      {
          "role": "system",
          "content": prompts.WORKER_SYSTEM.format(
              workdir=session.workdir,
              mcp_section=mcp_section,
              minutes=minutes_str,
          ),
      },
      {"role": "user", "content": initial_user_prompt},
  ]
  worker = RoleRunner(
      session,
      engine,
      mcp,
      role_name="worker",
      tools=worker_tools,
      messages=worker_msgs,
      track_final=True,
      baseline_snap=baseline_snap,
      enable_watchdog=True,
      max_turns=MAX_WORKER_TURNS,
  )
  summary = await worker.run_until(reserve_sec=audit_reserve)

  # Phase 3 & 4: Clean-Room Zero-Shared-Code Independent Audit & Targeted Fix Loop
  audit_tools = AUDIT_BASE_TOOLS + mcp.tool_specs(read_only=True)
  for audit_round in range(1, MAX_AUDIT_ROUNDS + 1):
    left = session.time_left()
    if left is not None and left < finish_margin + 2 * MIN_AUDIT_SEC:
      break

    cur_snap = await container_tools.capture_workspace_snapshot(session)
    changed_files = container_tools.diff_snapshots(baseline_snap, cur_snap)
    files_listing = (
        "\n".join(f"- `{p}` ({cur_snap[p][1]} bytes)" for p in changed_files[:60])
        if changed_files
        else "(WARNING: No new or modified files detected outside /tmp!)"
    )
    mcp_listing = (
        "\n".join(f"- `{m}`" for m in mcp.mutations_executed[:30])
        if mcp.mutations_executed
        else "(None recorded by harness)"
    )

    audit_prompt = (
        f"## Original Verbatim Task Prompt\n{session.instruction}\n\n"
        f"## Created / Modified Files Detected in Container\n{files_listing}\n\n"
        f"## Recorded MCP Mutations\n{mcp_listing}\n\n"
        f"## Engineer #1's Deliverable Summary\n{summary or '(empty)'}\n\n"
        "Execute the Mandatory 5-Gate Independent Audit now. Remember: do NOT modify any "
        "deliverable or mutate MCP state; write any independent check scripts strictly under `/tmp/_aegis_audit/`."
    )
    auditor_msgs = [
        {
            "role": "system",
            "content": prompts.AUDITOR_SYSTEM.format(
                workdir=session.workdir, mcp_section=mcp_section
            ),
        },
        {"role": "user", "content": audit_prompt},
    ]

    # Give auditor roughly half of remaining pre-finish time
    auditor_reserve = (
        finish_margin
        if left is None
        else finish_margin + max(MIN_AUDIT_SEC, (left - finish_margin) * 0.52)
    )
    auditor = RoleRunner(
        session,
        engine,
        mcp,
        role_name="auditor",
        tools=audit_tools,
        messages=auditor_msgs,
        read_only_mcp=True,
        track_final=False,
        max_turns=MAX_AUDITOR_TURNS,
    )
    verdict = await auditor.run_until(reserve_sec=auditor_reserve)
    await session.log(f"auditor round {audit_round} verdict: {verdict[:1200]}")

    # Clean up scratch audit directory so it never pollutes wide deliverable folders
    try:
      await session.exec("rm -rf /tmp/_aegis_audit", timeout_sec=15)
    except Exception:
      pass

    if auditor_passed(verdict):
      await session.log(f"auditor round {audit_round}: PASS")
      break

    left_after_audit = session.time_left()
    if left_after_audit is not None and left_after_audit < finish_margin + 90:
      break

    fix_reserve = (
        finish_margin
        if audit_round == MAX_AUDIT_ROUNDS or left_after_audit is None
        else max(finish_margin, left_after_audit * 0.30)
    )
    worker.messages.append({
        "role": "user",
        "content": (
            f"## Independent QA/QC Audit Report (Round {audit_round})\n"
            f"{verdict}\n\n"
            "Address every `[CRITICAL-HARD-CONSTRAINT]`, `[MISSING-DELIVERABLE]`, `[SCHEMA-FORMAT]`, "
            "and `[MCP-STATE]` defect above immediately. Update the final deliverable file(s) "
            "at their exact target paths, re-verify them on disk, and reply with your updated, "
            "complete Engineering Deliverable Summary."
        ),
    })
    worker.max_turns = max(12, MAX_WORKER_TURNS // 2) if MAX_WORKER_TURNS > 0 else 0
    updated = await worker.run_until(reserve_sec=fix_reserve)
    if updated:
      summary = updated

  return summary or session.final_message


if __name__ == "__main__":
  taskbridge.run(solve)
