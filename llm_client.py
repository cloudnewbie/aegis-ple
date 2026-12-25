# Copyright 2026 AEGIS-PLE Contributors
# SPDX-License-Identifier: Apache-2.0

"""Resilient streaming LLM client with Phase-Adaptive Reasoning Effort, Multimodal Vision fallback, Prefix-Cache preservation, and Dual Chat/Responses API support."""

from __future__ import annotations

import asyncio
import json
import os
import re
import types
from typing import Any

import openai
import taskbridge

MODEL = os.environ.get("MODEL_NAME", "")
ADAPTIVE_EFFORT = os.environ.get("ADAPTIVE_EFFORT", "1") not in ("0", "false", "False")

# Model-family peak and routine effort mapping (docs/models.md):
# - Gemini 4 Neon / Hydrogen / Helium -> xhigh (peak), high (routine)
# - Gemini 4 Carbon / Argon & other Gemini -> high (peak), medium (routine)
# - Claude / GLM / GPT-6 / DeepSeek-V4 -> max (peak), high (routine)
# - Other reasoning models (gpt-5*, gpt-oss, o3, o4) -> high (peak), medium (routine)
XHIGH_MODELS = ("gemini-4-neon", "gemini-4-hydrogen", "gemini-helium")
MAX_MODELS = ("claude", "glm", "gpt-6", "deepseek-v4")
NO_EFFORT_MODELS = ("llama-4", "gemma-4", "gemma4", "qwen2.5", "llama3", "mistral")


def default_peak_effort(model: str) -> str | None:
  m = model.lower()
  if any(n in m for n in NO_EFFORT_MODELS):
    return None
  override = os.environ.get("REASONING_EFFORT", "").strip().lower()
  if override:
    if override == "xhigh":
      if any(x in m for x in XHIGH_MODELS):
        return "xhigh"
      if any(x in m for x in MAX_MODELS):
        return "max"
      return "high"
    if override == "max" and not any(x in m for x in MAX_MODELS):
      return "xhigh" if any(x in m for x in XHIGH_MODELS) else "high"
    return override
  if any(x in m for x in XHIGH_MODELS):
    return "xhigh"
  if any(x in m for x in MAX_MODELS):
    return "max"
  return "high"


def routine_effort_for(peak: str | None, model: str) -> str | None:
  if not peak or not ADAPTIVE_EFFORT:
    return peak
  m = model.lower()
  if "claude" in m:
    # Keep max or high consistently on Claude
    return peak
  if peak == "xhigh":
    return "high"
  if peak in ("max", "high"):
    return "medium"
  return peak


PEAK_EFFORT = default_peak_effort(MODEL)
ROUTINE_EFFORT = routine_effort_for(PEAK_EFFORT, MODEL)

RESPONSES_MODELS = ("gpt-5.", "gpt-5-", "gpt-6")
RESPONSES_ONLY = re.compile(
    r"/v1/responses|not supported.{0,80} in /v1/chat/completions", re.I
)
CACHE_MARK = "claude" in MODEL.lower()
RETRY_WAITS = (4, 12, 25, 50, 90)
MIN_OUTPUT = 1024
CONTEXT_MARGIN = 1024
UNREAD_KEEP = 800

CONTEXT_FULL = re.compile(
    r"context.?(length|window|size|limit)|maximum context|too many"
    r" tokens|prompt is too long|maximum prompt length"
    r"|(input|prompt|request|messages?)\b[^.]{0,40}(too long|exceed)"
    r"|exceed[^.]{0,40}(token|context)",
    re.I,
)
WINDOW_RE = re.compile(
    r"maximum context length (?:is |of )?(\d+)"
    r"|context (?:window|length|size)(?: limit)?(?: is| of)? (\d+)"
    r"|tokens? > (\d+) maximum|maximum number of tokens allowed \((\d+)\)"
    r"|maximum prompt length is (\d+)",
    re.I,
)
PROMPT_RE = re.compile(
    r"(\d+) input tokens|(\d+) in the messages|prompt is too long: (\d+)"
    r"|input token count \((\d+)\)|request contains (\d+) tokens",
    re.I,
)
UNSUPPORTED = re.compile(
    r"unsupported|unrecogni[sz]ed|unknown|not supported|does not support|not"
    r" (allowed|permitted)|extra (inputs|fields)|unexpected",
    re.I,
)
VISION_REJECT = re.compile(
    r"image_url|input_image|vision|multimodal|image.{0,40}not supported"
    r"|cannot read image|does not support image",
    re.I,
)

CALL_FIELDS = {"index", "id", "type", "function"}
FUNCTION_FIELDS = {"name", "arguments"}
DELTA_FIELDS = {
    "role",
    "content",
    "tool_calls",
    "function_call",
    "refusal",
    "audio",
    "annotations",
    "reasoning_content",
    "reasoning",
}

BAD_REQUEST = frozenset({
    "invalid_request_error",
    "context_length_exceeded",
    "invalid_value",
    "invalid_prompt",
})


class OutOfTime(Exception):
  """Raised when retrying a failed model call would exceed the time budget."""


class CutOff(asyncio.TimeoutError):
  """Raised when a streamed reply is cut off by its step/task deadline."""


class StreamBadRequest(openai.OpenAIError):
  """Raised when an SSE stream reports a non-retryable bad request error."""


class StreamCut(openai.OpenAIError):
  """Raised when an SSE stream ends before reporting a finish reason."""


def visible(text: str) -> str:
  """Strips inline `<think>...</think>` blocks from text."""
  return re.sub(r"<think>.*?(</think>|$)", "", text or "", flags=re.S).strip()


def clip_text(text: str, limit: int = 32_000) -> str:
  """Truncates `text` in the middle if it exceeds `limit` characters."""
  if len(text) <= limit:
    return text
  head = limit * 2 // 3
  return (
      f"{text[:head]}\n[... {len(text) - limit} characters omitted ...]\n"
      f"{text[-(limit - head):]}"
  )


def parse_arguments(call: dict[str, Any]) -> dict[str, Any] | str:
  """Parses tool-call JSON arguments and rewrites `call['arguments']` canonically."""

  def reject(constant: str) -> Any:
    raise ValueError(f"{constant} is not valid JSON")

  try:
    args = json.loads(call["arguments"] or "{}", parse_constant=reject)
    if not isinstance(args, dict):
      raise ValueError("tool arguments must be a JSON object")
    call["arguments"] = (
        json.dumps(args, ensure_ascii=False)
        .encode("utf-8", "replace")
        .decode("utf-8")
    )
    return args
  except ValueError as exc:
    call["arguments"] = "{}"
    return f"error: invalid JSON arguments ({exc}); resend the tool call"


def extra_fields(part: Any, known: set[str]) -> dict[str, Any]:
  fields = getattr(part, "model_extra", None) or {}
  return {k: v for k, v in fields.items() if k not in known and v is not None}


def thinking_blocks(
    blocks: list[dict[str, Any]], new: list[Any]
) -> list[dict[str, Any]]:
  out = [dict(b) for b in blocks]
  for b in new:
    if not isinstance(b, dict):
      continue
    last = out[-1] if out else None
    if (
        last is None
        or last.get("signature")
        or last.get("data")
        or b.get("data")
        or last.get("type") != b.get("type")
    ):
      out.append(dict(b))
      continue
    last["thinking"] = (last.get("thinking") or "") + (b.get("thinking") or "")
    if b.get("signature"):
      last["signature"] = b["signature"]
  return out


def merged(old: Any, new: Any, key: str = "") -> Any:
  if key == "thinking_blocks" and isinstance(new, list):
    return thinking_blocks(old if isinstance(old, list) else [], new)
  if isinstance(old, dict) and isinstance(new, dict):
    return {**old, **{k: merged(old.get(k), v, k) for k, v in new.items()}}
  if isinstance(old, list) and isinstance(new, list):
    return old + new
  return new


def signed(block: Any) -> bool:
  return isinstance(block, dict) and bool(
      block.get("signature") or block.get("data")
  )


def drop_thinking(
    message: dict[str, Any], unless: Any = lambda block: False
) -> dict[str, Any]:
  if isinstance(message.get("thinking_blocks"), list):
    message["thinking_blocks"] = [
        b for b in message["thinking_blocks"] if unless(b)
    ]
  fields = message.get("provider_specific_fields")
  if isinstance(fields, dict) and isinstance(
      fields.get("thinking_blocks"), list
  ):
    message["provider_specific_fields"] = {
        **fields,
        "thinking_blocks": [b for b in fields["thinking_blocks"] if unless(b)],
    }
  return message


def marked_for_cache(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
  """Adds ephemeral `cache_control` breakpoints on system + newest message for Claude."""
  if not CACHE_MARK or not messages:
    return messages
  out = list(messages)
  for i in {0, len(out) - 1}:
    m = out[i]
    content = m.get("content")
    if isinstance(content, str) and content:
      out[i] = {
          **m,
          "content": [{
              "type": "text",
              "text": content,
              "cache_control": {"type": "ephemeral"},
          }],
      }
    elif isinstance(content, list) and content:
      blocks = [dict(b) for b in content]
      blocks[-1] = {**blocks[-1], "cache_control": {"type": "ephemeral"}}
      out[i] = {**m, "content": blocks}
    else:
      out[i] = {**m, "cache_control": {"type": "ephemeral"}}
  return out


def response_input(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
  """Converts Chat Completions history (including multimodal user blocks) to Responses API items."""
  items: list[dict[str, Any]] = []
  for m in messages:
    role = m["role"]
    if role == "tool":
      items.append({
          "type": "function_call_output",
          "call_id": m["tool_call_id"],
          "output": m["content"] if isinstance(m["content"], str) else json.dumps(m["content"]),
      })
    elif role != "assistant":
      content = m.get("content")
      if isinstance(content, list):
        conv = []
        for part in content:
          if part.get("type") == "text":
            conv.append({"type": "input_text", "text": part.get("text", "")})
          elif part.get("type") == "image_url":
            url = (part.get("image_url") or {}).get("url", "")
            if url:
              conv.append({"type": "input_image", "image_url": url})
        items.append({"role": role, "content": conv})
      else:
        items.append({"role": role, "content": content or ""})
    elif "output_items" in m:
      calls = iter(m.get("tool_calls") or [])
      for item in m["output_items"]:
        call = next(calls, None) if item.get("type") == "function_call" else None
        if call:
          item = {
              **item,
              "call_id": call["id"],
              "name": call["function"]["name"],
              "arguments": call["function"]["arguments"],
          }
        items.append(item)
    else:
      if m.get("content"):
        items.append({"role": "assistant", "content": m["content"]})
      for c in m.get("tool_calls") or []:
        items.append({
            "type": "function_call",
            "call_id": c["id"],
            "name": c["function"]["name"],
            "arguments": c["function"]["arguments"],
        })
  return items


def chat_usage(usage: Any) -> Any:
  if usage is None:
    return None
  details = getattr(usage, "input_tokens_details", None)
  return types.SimpleNamespace(
      prompt_tokens=usage.input_tokens or 0,
      completion_tokens=usage.output_tokens or 0,
      prompt_tokens_details=types.SimpleNamespace(
          cached_tokens=getattr(details, "cached_tokens", 0) or 0
      ),
  )


def stream_error(error: Any) -> openai.OpenAIError:
  def field(name: str) -> Any:
    return error.get(name) if isinstance(error, dict) else getattr(error, name, None)

  message = str(field("message") or "")
  named = {field("type"), field("code")} & BAD_REQUEST
  if named or CONTEXT_FULL.search(message):
    return StreamBadRequest(message)
  return StreamCut(f"stream error: {message}")


class Reply:
  """Accumulates one streamed model completion and its tool calls."""

  def __init__(self) -> None:
    self.text = ""
    self.reasoning = ""
    self.calls: dict[int, dict[str, Any]] = {}
    self.usage: Any = None
    self.finish: str | None = None
    self.extra: dict[str, Any] = {}
    self._by_index: dict[int, int] = {}
    self._by_id: dict[str, int] = {}
    self._last: int | None = None

  def add_call(self, part: Any) -> None:
    index = getattr(part, "index", None)
    call_id = getattr(part, "id", None) or ""
    function = getattr(part, "function", None)
    name = (getattr(function, "name", None) or "") if function else ""
    key = self._by_index.get(index) if index is not None else None
    if key is not None and call_id and self.calls[key]["id"] not in ("", call_id):
      key = None
    if key is not None and not call_id and name and self._another_call(self.calls[key], name):
      key = None
    if key is None and call_id:
      key = self._by_id.get(call_id)
    if (
        key is None
        and index is None
        and not call_id
        and self._last is not None
        and not (name and self._another_call(self.calls[self._last], name))
    ):
      key = self._last
    if key is None:
      key = len(self.calls)
      self.calls[key] = {
          "id": "",
          "name": "",
          "arguments": "",
          "extra": {},
          "function_extra": {},
      }
    if index is not None:
      self._by_index[index] = key
    if call_id:
      self._by_id[call_id] = key
    call = self.calls[key]
    call["id"] = call["id"] or call_id
    call["name"] = call["name"] or name
    call["arguments"] += (getattr(function, "arguments", None) or "") if function else ""
    call["extra"] = merged(call["extra"], extra_fields(part, CALL_FIELDS))
    if function:
      call["function_extra"] = merged(
          call["function_extra"], extra_fields(function, FUNCTION_FIELDS)
      )
    self._last = key

  @staticmethod
  def _another_call(call: dict[str, Any], name: str) -> bool:
    if not call["name"]:
      return False
    if name != call["name"]:
      return True
    try:
      return isinstance(json.loads(call["arguments"]), dict)
    except ValueError:
      return False

  def message(self) -> dict[str, Any]:
    msg: dict[str, Any] = {
        **self.extra,
        "role": "assistant",
        "content": self.text or None,
    }
    if self.calls:
      msg["tool_calls"] = [
          {
              **c["extra"],
              "id": c["id"],
              "type": "function",
              "function": {
                  **c["function_extra"],
                  "name": c["name"],
                  "arguments": c["arguments"],
              },
          }
          for c in self.calls.values()
      ]
    if self.reasoning:
      msg["reasoning_content"] = self.reasoning
    return drop_thinking(msg, unless=signed)


class ModelEngine:
  """Shared streaming client managing adaptive effort, retries, vision fallback, and token accounting."""

  def __init__(self, session: taskbridge.Session) -> None:
    self.session = session
    self.client = openai.AsyncOpenAI(
        base_url=os.environ.get("MODEL_BASE_URL"),
        api_key=os.environ.get("MODEL_API_KEY") or "none",
        max_retries=0,
        timeout=900,
    )
    self.output_ceiling = int(os.environ.get("MAX_OUTPUT_TOKENS", "32768"))
    self.compact_threshold = int(os.environ.get("COMPACT_AT_TOKENS", "160000"))
    self.context_window: int | None = None
    self.token_limit = "max_completion_tokens"
    self.peak_effort = PEAK_EFFORT
    self.routine_effort = ROUTINE_EFFORT
    self.effort_supported = self.peak_effort is not None
    self.vision_supported = True
    self.responses = MODEL.lower().startswith(RESPONSES_MODELS)
    self.total_input_tokens = 0
    self.total_output_tokens = 0
    self.total_cached_tokens = 0

  def effort_kwargs(self, peak: bool = True) -> dict[str, str]:
    if not self.effort_supported:
      return {}
    lvl = self.peak_effort if peak else self.routine_effort
    return {"reasoning_effort": lvl} if lvl else {}

  def estimate_tokens(self, messages: list[dict[str, Any]]) -> int:
    total_chars = 0
    for m in messages:
      c = m.get("content")
      if isinstance(c, list):
        for part in c:
          if part.get("type") == "text":
            total_chars += len(part.get("text", ""))
          elif part.get("type") == "image_url":
            # Vision encoders bill ~1,200 tokens per image regardless of base64 byte length
            total_chars += 4800
      else:
        total_chars += len(json.dumps({k: v for k, v in m.items() if k != "output_items"}))
    return total_chars // 4

  def output_limit(self, prompt_tokens: int) -> int:
    if not self.context_window:
      return self.output_ceiling
    room = self.context_window - prompt_tokens - CONTEXT_MARGIN
    return max(MIN_OUTPUT, min(self.output_ceiling, room))

  def compact_at(self) -> int:
    if not self.context_window:
      return self.compact_threshold
    room = min(self.output_ceiling, self.context_window // 2)
    return max(
        self.context_window // 4,
        min(self.compact_threshold, self.context_window - room - CONTEXT_MARGIN),
    )

  @staticmethod
  def strip_images_in_place(
      messages: list[dict[str, Any]], keep_newest: int = 0
  ) -> int:
    """Replaces multimodal `image_url` blocks with compact text markers."""
    img_indices = [
        idx
        for idx, m in enumerate(messages)
        if isinstance(m.get("content"), list)
        and any(p.get("type") == "image_url" for p in m["content"])
    ]
    to_strip = img_indices[:-keep_newest] if keep_newest > 0 else img_indices
    stripped = 0
    for idx in to_strip:
      parts = messages[idx]["content"]
      texts = [
          p.get("text", "")
          for p in parts
          if isinstance(p, dict) and p.get("type") == "text"
      ]
      texts.append("[visual sheet image archived from context; call `view_image` again if needed]")
      messages[idx] = {**messages[idx], "content": "\n".join(t for t in texts if t)}
      stripped += 1
    return stripped

  async def complete(
      self,
      messages: list[dict[str, Any]],
      tools: list[dict[str, Any]],
      *,
      tool_choice: str = "auto",
      reserve_sec: float = 180.0,
      peak_effort: bool = True,
      head: str | None = None,
      on_context_full: Any = None,
  ) -> tuple[Reply, int]:
    """Streams a single completion with adaptive error recovery and retries.

    Returns:
      `(reply, last_prompt_tokens)`
    """
    waits = iter(RETRY_WAITS)
    prompt_est = self.estimate_tokens(messages)
    while True:
      max_out = self.output_limit(prompt_est)
      try:
        reply = await self._stream_once(
            messages,
            tools,
            tool_choice=tool_choice,
            reserve_sec=reserve_sec,
            peak_effort=peak_effort,
            max_out=max_out,
            head=head,
        )
        if reply.finish is None:
          raise StreamCut("stream ended without finish_reason")
        ptoks = await self._record_usage(reply, messages)
        return reply, ptoks
      except openai.APIStatusError as exc:
        if exc.status_code == 400:
          fixed, prompt_est = await self._remedy_400(
              str(exc), messages, max_out, prompt_est, on_context_full
          )
          if fixed:
            continue
        if not (exc.status_code in (408, 409, 429) or exc.status_code >= 500):
          raise
        failure: BaseException = exc
      except StreamBadRequest as exc:
        fixed, prompt_est = await self._remedy_400(
            str(exc), messages, max_out, prompt_est, on_context_full
        )
        if fixed:
          continue
        raise
      except (openai.APIError, StreamCut) as exc:
        failure = exc

      wait = next(waits, None)
      if wait is None:
        raise failure
      left = self.session.time_left()
      if left is not None and left - wait < reserve_sec:
        await self.session.log(
            f"model call failed ({str(failure)[:260]}); insufficient time left to wait {wait}s"
        )
        raise OutOfTime(str(failure)[:260]) from failure
      await self.session.log(
          f"model call transient error ({str(failure)[:260]}); retrying in {wait}s"
      )
      await asyncio.sleep(wait)

  async def _remedy_400(
      self,
      error: str,
      messages: list[dict[str, Any]],
      sent_max_out: int,
      prompt_est: int,
      on_context_full: Any,
  ) -> tuple[bool, int]:
    # 1. Vision unsupported on a text-only endpoint
    if self.vision_supported and VISION_REJECT.search(error):
      stripped = self.strip_images_in_place(messages, keep_newest=0)
      self.vision_supported = False
      if stripped:
        await self.session.log("endpoint rejected image_url; switched to text-only fallback")
        return True, self.estimate_tokens(messages)

    # 2. Context window exceeded
    if CONTEXT_FULL.search(error):
      w_m, p_m = WINDOW_RE.search(error), PROMPT_RE.search(error)
      if w_m:
        self.context_window = int(next(g for g in w_m.groups() if g))
      if p_m:
        prompt_est = int(next(g for g in p_m.groups() if g))
      if (
          w_m
          and p_m
          and (self.context_window - prompt_est - CONTEXT_MARGIN) >= MIN_OUTPUT
          and self.output_limit(prompt_est) < sent_max_out
      ):
        return True, prompt_est
      if on_context_full is not None and await on_context_full(force=True):
        return True, self.estimate_tokens(messages)
      if not (w_m and p_m) and self.output_ceiling > MIN_OUTPUT * 2:
        self.output_ceiling = max(MIN_OUTPUT, self.output_ceiling // 2)
        return True, prompt_est
      return False, prompt_est

    # 3. Responses API required
    if not self.responses and RESPONSES_ONLY.search(error):
      self.responses = True
      return True, prompt_est

    # 4. max_completion_tokens vs max_tokens
    if (
        self.token_limit == "max_completion_tokens"
        and "max_completion_tokens" in error
        and UNSUPPORTED.search(error)
    ):
      self.token_limit = "max_tokens"
      return True, prompt_est

    # 5. reasoning_effort rejected (step down xhigh/max -> high before dropping)
    if self.effort_supported and re.search(
        r"reasoning[._]effort|thinking_level|thinkingLevel", error, re.I
    ):
      if self.peak_effort in ("xhigh", "max"):
        self.peak_effort = "high"
        self.routine_effort = "medium" if ADAPTIVE_EFFORT else "high"
        await self.session.log("stepped peak reasoning_effort down to 'high'")
        return True, prompt_est
      self.effort_supported = False
      await self.session.log("endpoint rejected reasoning_effort; continuing with provider default")
      return True, prompt_est

    # 6. Smaller max_output_tokens limit
    if not UNSUPPORTED.search(error):
      limit_m = re.search(r"(\d+)\s*\(exclusive\)", error)
      stated_m = re.search(
          r"at most (\d+)|(\d+), which is the maximum|maximum (?:allowed"
          r" )?(?:number of )?(?:output|completion) tokens (?:is |of )?(\d+)",
          error,
          re.I,
      )
      new_lim = None
      if limit_m:
        new_lim = int(limit_m.group(1)) - 1
      elif stated_m:
        new_lim = int(next(g for g in stated_m.groups() if g))
      elif re.search(r"max_?(completion_)?tokens|maxOutputTokens|output tokens", error, re.I):
        new_lim = sent_max_out // 2
      if new_lim is not None and MIN_OUTPUT <= new_lim < sent_max_out:
        self.output_ceiling = new_lim
        return True, prompt_est

    return False, prompt_est

  async def _stream_once(
      self,
      messages: list[dict[str, Any]],
      tools: list[dict[str, Any]],
      *,
      tool_choice: str,
      reserve_sec: float,
      peak_effort: bool,
      max_out: int,
      head: str | None,
  ) -> Reply:
    left = self.session.time_left()
    timeout = None if left is None else max(1.0, left - reserve_sec)
    if left is not None and left <= reserve_sec:
      raise CutOff()
    reply = Reply()
    effort_kw = self.effort_kwargs(peak=peak_effort)

    async def _read() -> None:
      if self.responses:
        await self._respond_stream(reply, messages, tools, tool_choice, max_out, effort_kw)
        return
      req_kwargs: dict[str, Any] = {
          "model": MODEL,
          "messages": marked_for_cache(messages),
          "stream": True,
          "stream_options": {"include_usage": True},
          **effort_kw,
          self.token_limit: max_out,
      }
      if tools:
        req_kwargs["tools"] = tools
        req_kwargs["tool_choice"] = tool_choice
      stream = await self.client.chat.completions.create(**req_kwargs)
      async for chunk in stream:
        reply.usage = chunk.usage or reply.usage
        if not chunk.choices:
          continue
        delta = chunk.choices[0].delta
        reply.finish = chunk.choices[0].finish_reason or reply.finish
        reply.text += delta.content or ""
        reply.reasoning += (
            getattr(delta, "reasoning_content", None)
            or getattr(delta, "reasoning", None)
            or ""
        )
        reply.extra = merged(reply.extra, extra_fields(delta, DELTA_FIELDS))
        for part in delta.tool_calls or []:
          reply.add_call(part)

    try:
      await asyncio.wait_for(_read(), timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
      if head is not None:
        cand = visible(head + reply.text)
        if cand:
          self.session.final_message = cand
      if isinstance(exc, asyncio.CancelledError):
        raise
      raise CutOff() from None
    except openai.APIError as exc:
      said = {
          "message": getattr(exc, "message", None) or str(exc),
          "type": getattr(exc, "type", None),
          "code": getattr(exc, "code", None),
      }
      if isinstance(exc, openai.APIStatusError) or isinstance(
          stream_error(said), StreamCut
      ):
        raise
      raise StreamBadRequest(said["message"]) from exc

    for n, call in reply.calls.items():
      call["id"] = call["id"] or f"call_{n}_{len(messages)}"
      call["name"] = call["name"].split("<|")[0].strip()
    return reply

  async def _respond_stream(
      self,
      reply: Reply,
      messages: list[dict[str, Any]],
      tools: list[dict[str, Any]],
      tool_choice: str,
      max_out: int,
      effort_kw: dict[str, str],
  ) -> None:
    eff = effort_kw.get("reasoning_effort")
    req: dict[str, Any] = {
        "model": MODEL,
        "input": response_input(messages),
        "stream": True,
        "store": False,
        "include": ["reasoning.encrypted_content"],
        "max_output_tokens": max_out,
    }
    if tools:
      req["tools"] = [
          {"type": "function", **t["function"], "strict": False} for t in tools
      ]
      req["tool_choice"] = tool_choice
    if eff:
      req["reasoning"] = {"effort": eff}
    stream = await self.client.responses.create(**req)
    async for event in stream:
      kind = getattr(event, "type", "")
      if kind == "response.output_text.delta":
        reply.text += event.delta or ""
      elif kind in ("error", "response.failed"):
        raise stream_error(
            getattr(getattr(event, "response", None), "error", None) or event
        )
      elif kind in ("response.completed", "response.incomplete"):
        done = event.response
        items = [i.model_dump(exclude_none=True) for i in done.output or []]
        reply.extra = {"output_items": items}
        reply.text = "".join(
            part.get("text", "")
            for item in items
            if item.get("type") == "message"
            for part in item.get("content") or []
            if part.get("type") == "output_text"
        )
        for item in items:
          if item.get("type") == "function_call":
            reply.calls[len(reply.calls)] = {
                "id": item.get("call_id") or "",
                "name": item.get("name") or "",
                "arguments": item.get("arguments") or "",
                "extra": {},
                "function_extra": {},
            }
        reply.usage = chat_usage(done.usage)
        reason = getattr(done.incomplete_details, "reason", None)
        if kind == "response.completed":
          reply.finish = "tool_calls" if reply.calls else "stop"
        else:
          reply.finish = reason if reason == "content_filter" else "length"

  async def _record_usage(
      self, reply: Reply, messages: list[dict[str, Any]]
  ) -> int:
    usage = reply.usage
    if usage is None:
      return self.estimate_tokens(messages)
    ptoks = usage.prompt_tokens or 0
    ctoks = usage.completion_tokens or 0
    cached = (
        getattr(
            getattr(usage, "prompt_tokens_details", None), "cached_tokens", 0
        )
        or 0
    )
    self.total_input_tokens += ptoks
    self.total_output_tokens += ctoks
    self.total_cached_tokens += cached
    await self.session.usage(MODEL, ptoks, ctoks, cached)
    return ptoks
