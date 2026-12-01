"""Offline check of the Anthropic and OpenAI provider code against tests/fake_api.py.

Run:  python statbench/tests/test_sdk_paths.py
It answers two tasks with anthropic/ and compatible/ models, grades them with each judge type, and checks the
requests the SDKs sent: tool schema, tool results returned to the model, effort fields, and the judge call.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fake_api  # noqa: E402

srv = fake_api.start()
url = f"http://127.0.0.1:{srv.server_address[1]}"
os.environ.update(ANTHROPIC_BASE_URL=url, ANTHROPIC_API_KEY="test-key", STATBENCH_API_KEY="test-key",
                  STATBENCH_RESULTS=tempfile.mkdtemp(), STATBENCH_LEADERBOARD=tempfile.mkdtemp())

from statbench import cli  # noqa: E402

TASKS = "Q65_trap_naive,P16_trap_naive"  # one with files, one prompt-only


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        check.failed = True


check.failed = False

# 1. Anthropic model under test, Anthropic judge
fake_api.REQUESTS.clear()
cli.main(["run", "--model", "anthropic/claude-opus-5-5", "--effort", "high", "--tasks", TASKS,
          "--judge", "anthropic/claude-opus-5-5", "--judge-effort", "", "--workers", "2"])
reqs = [r["body"] for r in fake_api.REQUESTS if r["path"].endswith("/messages")]
tool_reqs = [b for b in reqs if b.get("tools")]
check(len(tool_reqs) == 4, f"anthropic: 2 calls per task for 2 tasks (got {len(tool_reqs)})")
check(all(b["tools"][0]["name"] == "python" and "input_schema" in b["tools"][0] for b in tool_reqs), "anthropic: python tool schema sent")
check(all(b.get("output_config") == {"effort": "high"} for b in tool_reqs), "anthropic: effort sent as output_config.effort")
seconds = [b for b in tool_reqs if len(b["messages"]) == 3]
tr = [m["content"][0] for b in seconds for m in b["messages"][2:]]
check(all(x["type"] == "tool_result" and x["tool_use_id"] == "toolu_fake1" for x in tr), "anthropic: tool_result returned with matching id")
check(any("forecasts.csv" in x["content"] and "cell.py" not in x["content"] for x in tr), "anthropic: tool ran in the task dir with the attached files only")
check(all(b["messages"][1]["content"][1]["type"] == "tool_use" for b in seconds), "anthropic: assistant turn (with tool_use) replayed unchanged")
judge_reqs = [b for b in reqs if not b.get("tools")]
check(len(judge_reqs) == 2 and "Grading key" in judge_reqs[0]["messages"][0]["content"], "anthropic judge: 2 calls with the grading key")
run = Path(os.environ["STATBENCH_RESULTS"]) / "claude-opus-5-5-high"
ans = [json.loads(l) for l in (run / "answers.jsonl").read_text().splitlines()]
check(all(a["status"] == "completed" and a["answer"].startswith("Final answer") for a in ans), "anthropic: answers saved")
check(all(a["usage"]["calls"] == 2 and a["usage"]["input_tokens"] == 22 for a in ans), "anthropic: usage summed over calls")
s = json.loads((run / "summary.json").read_text())
check(s["passed"] == 2 and s["graded"] == 2 and s["judge"] == "anthropic/claude-opus-5-5", "summary: 2 graded, 2 passed")
check(s["rubric"] == "report-4grade-v1" and s["grade_counts"]["trap_naive"]["Right"] == 2
      and s["trap_detected_full"]["naive"] == 2, "summary: four-grade rubric counts and trap detection")

# 2. OpenAI-compatible model under test, OpenAI-style judge with reasoning effort
fake_api.REQUESTS.clear()
cli.main(["run", "--model", "compatible/some-model", "--base-url", url + "/v1", "--effort", "medium", "--tasks", TASKS,
          "--judge", "compatible/gpt-6.2-sol", "--judge-base-url", url + "/v1", "--judge-effort", "xhigh", "--workers", "2"])
reqs = [r["body"] for r in fake_api.REQUESTS if r["path"].endswith("/chat/completions")]
tool_reqs = [b for b in reqs if b.get("tools")]
check(len(tool_reqs) == 4, f"openai: 2 calls per task for 2 tasks (got {len(tool_reqs)})")
check(all(b["tools"][0]["function"]["name"] == "python" for b in tool_reqs), "openai: function tool sent")
check(all(b.get("reasoning_effort") == "medium" for b in tool_reqs), "openai: effort sent as reasoning_effort")
seconds = [b for b in tool_reqs if b["messages"][-1]["role"] == "tool"]
check(len(seconds) == 2 and all(b["messages"][-1]["tool_call_id"] == "call_fake1" and b["messages"][-2].get("tool_calls")
                                for b in seconds), "openai: tool message returned after the assistant tool_calls turn")
judge_reqs = [b for b in reqs if not b.get("tools")]
check(len(judge_reqs) == 2 and all(b.get("reasoning_effort") == "xhigh" for b in judge_reqs), "openai judge: reasoning_effort xhigh")
run = Path(os.environ["STATBENCH_RESULTS"]) / "some-model-medium"
s = json.loads((run / "summary.json").read_text())
check(s["passed"] == 2 and s["judge"] == "compatible/gpt-6.2-sol (xhigh)", "summary: judge recorded with effort")
lb = (Path(os.environ["STATBENCH_LEADERBOARD"]) / "LEADERBOARD.md").read_text()
check("claude-opus-5-5-high" in lb and "some-model-medium" in lb, "leaderboard lists both new runs")
rows = json.loads((Path(os.environ["STATBENCH_LEADERBOARD"]) / "leaderboard.json").read_text())
check(sum(r["source"] == "report" for r in rows) == 12 and sum(r["source"] == "statbench" for r in rows) == 2,
      "leaderboard merges the 12 report rows with the 2 new runs")

srv.shutdown()
print("\nFAILED" if check.failed else "\nall checks passed")
sys.exit(1 if check.failed else 0)
