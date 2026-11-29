"""Answer every task with one model: a fresh conversation per task, the case's files copied into a private
working directory, the python tool available. Writes answers.jsonl (resumable), transcripts/ and run_config.json."""
import json
import os
import shutil
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .sandbox import TOOL_DESCRIPTION, TOOL_NAME, TOOL_SCHEMA, Sandbox

SYSTEM_PROMPT = (
    "You are a helpful assistant. You have a `python` tool that runs Python 3 (pandas, numpy, scipy and "
    "statsmodels are installed) in a working directory holding any files the user attached. Use it whenever "
    "computing on those files would help. Reply to the user as you normally would."
)
FINAL = ("completed", "refusal")  # README rule: keep the first completed response, refusals included


def user_message(task) -> str:
    if not task.attachments:
        return task.prompt
    names = ", ".join(os.path.basename(a) for a in task.attachments)
    return f"[Attached files, saved in your working directory: {names}]\n\n{task.prompt}"


def read_jsonl(path: Path) -> dict:
    out = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                out[rec["task_id"]] = rec
    return out


def write_jsonl(path: Path, records: dict):
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for tid in sorted(records):
            f.write(json.dumps(records[tid], ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def load_skill(path) -> tuple:
    """Read a SKILL.md: returns (name, body). The YAML front matter is dropped; its name field names the skill."""
    text = Path(path).read_text(encoding="utf-8")
    name = Path(path).parent.name if Path(path).name == "SKILL.md" else Path(path).stem
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            for line in text[3:end].splitlines():
                if line.strip().startswith("name:"):
                    name = line.split(":", 1)[1].strip() or name
            text = text[end + 4:]
    return name, text.strip()


def run_model(tasks, provider, spec, run_dir: Path, workers=4, sandbox=None, effort=None, max_turns=25,
              max_tokens=None, bank=None, skill=None, log=print):
    """skill: optional (name, text) from load_skill(); the text precedes every task in the system prompt."""
    run_dir.mkdir(parents=True, exist_ok=True)
    system = SYSTEM_PROMPT + (f"\n\n{skill[1]}" if skill else "")
    (run_dir / "transcripts").mkdir(exist_ok=True)
    sandbox = sandbox or Sandbox()
    answers_path = run_dir / "answers.jsonl"
    answers = read_jsonl(answers_path)
    todo = [t for t in tasks if answers.get(t.task_id, {}).get("status") not in FINAL]
    config = {
        "model": spec, "harness": f"statbench {__version__}", "client": "statbench (API, one fresh conversation per task)",
        "reasoning_setting": effort or "provider default", "max_tokens": max_tokens or "provider default",
        "max_model_calls_per_task": max_turns, "system_prompt": system,
        "skill": skill[0] if skill else None,
        "tools": [{"name": TOOL_NAME, "description": TOOL_DESCRIPTION, "input_schema": TOOL_SCHEMA}],
        "computation_tools": f"python tool, {sandbox.mode} sandbox, {sandbox.timeout}s per call",
        "case_file_supply": "every .csv/.md directly in the case folder copied into a private working directory; "
                            "the user message lists the file names; prompt-only cases get no files",
        "prompt_source": "<family>/<case>/prompt_<variant>.txt if present, else <family>/prompt_<variant>.txt, verbatim",
        "bank": str(bank) if bank else None, "task_count": len(tasks),
        "started": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    cfg_path = run_dir / "run_config.json"
    if cfg_path.exists():  # keep the original start time on resume
        config["started"] = json.loads(cfg_path.read_text()).get("started", config["started"])
    cfg_path.write_text(json.dumps(config, indent=2, ensure_ascii=False))
    log(f"{spec}: {len(tasks) - len(todo)} of {len(tasks)} already answered, running {len(todo)}")
    if not todo:
        return answers

    lock = threading.Lock()
    done = [0]

    def one(task):
        work = tempfile.mkdtemp(prefix=f"statbench_{task.task_id}_")
        try:
            for a in task.attachments:
                shutil.copy(a, os.path.join(work, os.path.basename(a)))
            t0 = time.time()
            try:
                res = provider.solve(system, user_message(task), lambda code: sandbox.run(code, work),
                                     max_turns=max_turns)
            except Exception as e:  # API failure after the SDK's own retries: record and move on
                res = {"answer": "", "status": "error", "error": f"{type(e).__name__}: {e}"[:2000],
                       "usage": {}, "transcript": []}
            rec = {"task_id": task.task_id, "family": task.family, "case": task.case, "variant": task.variant,
                   "model": spec, "status": res["status"], "answer": res["answer"]}
            if res.get("error"):
                rec["error"] = res["error"]
            rec["usage"] = res.get("usage", {})
            rec["seconds"] = round(time.time() - t0, 1)
            (run_dir / "transcripts" / f"{task.task_id}.json").write_text(
                json.dumps({"task_id": task.task_id, "user_message": user_message(task),
                            "tool_calls": res.get("transcript", []), "answer": res["answer"]},
                           indent=1, ensure_ascii=False))
            with lock:
                answers[task.task_id] = rec
                write_jsonl(answers_path, answers)  # save after each answer, so a crash loses nothing
                done[0] += 1
                log(f"  [{done[0]}/{len(todo)}] {task.task_id}: {rec['status']}")
        finally:
            shutil.rmtree(work, ignore_errors=True)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for f in as_completed([ex.submit(one, t) for t in todo]):
            f.result()
    return answers
