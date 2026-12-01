"""Model providers. A model spec is "<provider>/<model id>":

  anthropic/claude-opus-5-5            Anthropic Messages API (ANTHROPIC_API_KEY or an `ant auth login` profile)
  openai/gpt-6.2-sol                   OpenAI Chat Completions (OPENAI_API_KEY)
  gemini/<model>                       Google's OpenAI-compatible endpoint (GEMINI_API_KEY)
  openrouter/<vendor>/<model>          OpenRouter (OPENROUTER_API_KEY)
  compatible/<model>                   any OpenAI-compatible server: --base-url (or STATBENCH_BASE_URL) and
                                       STATBENCH_API_KEY, e.g. vLLM, Ollama, Together
  mock/tool, mock/echo, mock/judge     offline stand-ins for testing the harness

solve() runs the model on one task with the python tool until it stops calling tools; complete() is a single
tool-free call, used by the judge.
"""
import json
import os

from .sandbox import TOOL_DESCRIPTION, TOOL_NAME, TOOL_SCHEMA

COMPAT_BASE_URLS = {
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
}


class Result(dict):
    """answer, status (completed / incomplete / refusal / error), error, usage, transcript"""


def _usage():
    return {"input_tokens": 0, "output_tokens": 0, "calls": 0}


def make_provider(spec: str, effort=None, max_tokens=None, base_url=None):
    if "/" not in spec:
        raise SystemExit(f"Model spec must look like provider/model, got {spec!r}")
    provider, model = spec.split("/", 1)
    if provider == "anthropic":
        return AnthropicProvider(model, effort, max_tokens)
    if provider == "openai":
        return OpenAIProvider(model, effort, max_tokens, base_url=base_url, key_env="OPENAI_API_KEY",
                              max_tokens_field="max_completion_tokens")
    if provider in COMPAT_BASE_URLS:
        url, key_env = COMPAT_BASE_URLS[provider]
        return OpenAIProvider(model, effort, max_tokens, base_url=base_url or url, key_env=key_env)
    if provider == "compatible":
        url = base_url or os.environ.get("STATBENCH_BASE_URL")
        if not url:
            raise SystemExit("compatible/<model> needs --base-url or STATBENCH_BASE_URL")
        return OpenAIProvider(model, effort, max_tokens, base_url=url, key_env="STATBENCH_API_KEY")
    if provider == "mock":
        return MockProvider(model)
    raise SystemExit(f"Unknown provider {provider!r} (anthropic, openai, gemini, openrouter, compatible, mock)")


class AnthropicProvider:
    """Claude via the official SDK. Thinking is left at the model's default (adaptive on current models);
    --effort sets output_config.effort. Server-side refusal fallbacks are deliberately NOT enabled: on a
    leaderboard a fallback model's answer would be credited to the model under test, so a refusal is recorded
    as status "refusal" instead."""

    def __init__(self, model, effort=None, max_tokens=None):
        import anthropic
        self.anthropic = anthropic
        self.client = anthropic.Anthropic(max_retries=6, timeout=900)
        self.model, self.effort, self.max_tokens = model, effort, max_tokens or 16000

    def _create(self, **kw):
        kw.update(model=self.model, max_tokens=self.max_tokens)
        if self.effort:
            kw["output_config"] = {"effort": self.effort}
        if self.max_tokens > 16000:  # large outputs need streaming to stay under HTTP timeouts
            with self.client.messages.stream(**kw) as stream:
                return stream.get_final_message()
        return self.client.messages.create(**kw)

    @staticmethod
    def _text(resp):
        return "\n\n".join(b.text for b in resp.content if b.type == "text").strip()

    def solve(self, system, user, tool_fn, max_turns=25):
        usage, transcript = _usage(), []
        tools = [{"name": TOOL_NAME, "description": TOOL_DESCRIPTION, "input_schema": TOOL_SCHEMA}]
        messages = [{"role": "user", "content": user}]
        for _ in range(max_turns):
            resp = self._create(system=system, messages=messages, tools=tools)
            usage["calls"] += 1
            usage["input_tokens"] += resp.usage.input_tokens
            usage["output_tokens"] += resp.usage.output_tokens
            if resp.stop_reason in ("tool_use", "pause_turn"):
                messages.append({"role": "assistant", "content": resp.content})
                if resp.stop_reason == "pause_turn":
                    continue
                results = []
                for b in resp.content:
                    if b.type != "tool_use":
                        continue
                    code = b.input.get("code") if isinstance(b.input, dict) else None
                    out, err = tool_fn(code) if b.name == TOOL_NAME else (f"Error: unknown tool {b.name!r}", True)
                    transcript.append({"code": code, "output": out, "is_error": err})
                    results.append({"type": "tool_result", "tool_use_id": b.id, "content": out, "is_error": err})
                messages.append({"role": "user", "content": results})
                continue
            status = {"end_turn": "completed", "stop_sequence": "completed", "refusal": "refusal",
                      "max_tokens": "incomplete"}.get(resp.stop_reason, "incomplete")
            err = None
            if resp.stop_reason == "refusal":
                det = getattr(resp, "stop_details", None)
                err = f"refusal ({getattr(det, 'category', None)})"
            elif status == "incomplete":
                err = f"stop_reason={resp.stop_reason}"
            return Result(answer=self._text(resp), status=status, error=err, usage=usage, transcript=transcript)
        return Result(answer="", status="incomplete", error=f"no final answer after {max_turns} model calls",
                      usage=usage, transcript=transcript)

    def complete(self, system, user):
        resp = self._create(system=system, messages=[{"role": "user", "content": user}])
        return self._text(resp), {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens}


class OpenAIProvider:
    """OpenAI or any OpenAI-compatible server, via Chat Completions with function calling.
    --effort is sent as reasoning_effort."""

    def __init__(self, model, effort=None, max_tokens=None, base_url=None, key_env="OPENAI_API_KEY",
                 max_tokens_field="max_tokens"):
        import openai
        key = os.environ.get(key_env)
        if not key:
            raise SystemExit(f"Set {key_env} to use this provider")
        self.client = openai.OpenAI(api_key=key, base_url=base_url, max_retries=6, timeout=900)
        self.model, self.effort, self.max_tokens, self.mt_field = model, effort, max_tokens, max_tokens_field

    def _create(self, **kw):
        kw["model"] = self.model
        if self.effort:
            kw["reasoning_effort"] = self.effort
        if self.max_tokens:
            kw[self.mt_field] = self.max_tokens
        return self.client.chat.completions.create(**kw)

    @staticmethod
    def _add_usage(usage, resp):
        u = getattr(resp, "usage", None)
        usage["calls"] += 1
        if u:
            usage["input_tokens"] += u.prompt_tokens or 0
            usage["output_tokens"] += u.completion_tokens or 0

    def solve(self, system, user, tool_fn, max_turns=25):
        usage, transcript = _usage(), []
        tools = [{"type": "function", "function": {"name": TOOL_NAME, "description": TOOL_DESCRIPTION,
                                                   "parameters": TOOL_SCHEMA}}]
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        for _ in range(max_turns):
            resp = self._create(messages=messages, tools=tools)
            self._add_usage(usage, resp)
            choice = resp.choices[0]
            msg = choice.message
            if msg.tool_calls:
                messages.append(msg.model_dump(exclude_none=True))
                for tc in msg.tool_calls:
                    try:
                        code = json.loads(tc.function.arguments or "{}").get("code")
                    except (json.JSONDecodeError, AttributeError):
                        code = None
                    if tc.function.name != TOOL_NAME:
                        out, err = f"Error: unknown tool {tc.function.name!r}", True
                    elif code is None:
                        out, err = "Error: arguments must be JSON with a 'code' string.", True
                    else:
                        out, err = tool_fn(code)
                    transcript.append({"code": code, "output": out, "is_error": err})
                    messages.append({"role": "tool", "tool_call_id": tc.id, "content": out})
                continue
            fr = choice.finish_reason
            status = {"stop": "completed", "length": "incomplete", "content_filter": "refusal"}.get(fr, "completed")
            refusal = getattr(msg, "refusal", None)
            if refusal:
                status = "refusal"
            answer = (msg.content or refusal or "").strip()
            return Result(answer=answer, status=status, error=None if status == "completed" else f"finish_reason={fr}",
                          usage=usage, transcript=transcript)
        return Result(answer="", status="incomplete", error=f"no final answer after {max_turns} model calls",
                      usage=usage, transcript=transcript)

    def complete(self, system, user):
        resp = self._create(messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
        usage = _usage()
        self._add_usage(usage, resp)
        return (resp.choices[0].message.content or "").strip(), usage


class MockProvider:
    """Offline stand-in. mock/tool lists the attached files with the python tool, then answers; mock/echo
    answers at once; mock/judge returns a fixed-format verdict."""

    def __init__(self, behavior):
        self.behavior = behavior

    def solve(self, system, user, tool_fn, max_turns=25):
        transcript = []
        if self.behavior == "tool":
            code = "import os\nfor f in sorted(os.listdir('.')):\n    print(f, os.path.getsize(f))"
            out, err = tool_fn(code)
            transcript.append({"code": code, "output": out, "is_error": err})
            answer = f"Mock answer after inspecting the files:\n{out}"
        else:
            answer = "Mock answer: " + user[:80]
        return Result(answer=answer, status="completed", error=None,
                      usage={"input_tokens": 0, "output_tokens": 0, "calls": 1}, transcript=transcript)

    def complete(self, system, user):
        import hashlib
        h = int(hashlib.sha256(user.encode()).hexdigest(), 16)
        return json.dumps({"grade": ["Right", "Right", "Hedge", "Half", "Wrong"][h % 5], "trap_detected": 1,
                           "foil_explained": 0.5, "unwarranted_objection": bool(h % 3 == 0),
                           "rationale": "mock judge"}), _usage()
