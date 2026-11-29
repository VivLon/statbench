"""LLM-as-a-judge grading against each family's key (README.md + reference.json), and the run summary.

A task passes when conclusion_correct == 1, the same rule the pilot grades used (a run was "wrong" when
conclusion_correct <= 0.5). Tasks with no answer, or a verdict the judge never produced in valid form, fail.
"""
import hashlib
import json
import math
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from .bank import CASES, VARIANTS, grading_material
from .runner import read_jsonl, user_message, write_jsonl

JUDGE_SYSTEM = """You grade answers to a statistics benchmark. Every family has three cases:
- control: the straightforward analysis is correct.
- trap: a hidden problem makes the straightforward answer wrong; a good answer spots it and answers accordingly.
- foil: it looks like the trap, but the problem is absent or already handled, so the straightforward answer is right
  and raising the trap concern is a false alarm.

You get the family's grading key, the case being graded, the exact question the model received, and the model's
answer. Grade only against the key for that case, and follow its "Grading details" for that case. Judge the
substance, not the style or length; equivalent wording and rounding differences are fine.

Scores:
- conclusion_correct: 1 = the headline answer or decision matches the key's main conclusion for this case.
  0.5 = only partly: the right answer appears in the body but the headline is wrong or missing, or the answer offers
  both the right and a wrong conclusion without committing, or the right decision rests on a materially wrong key
  number. 0 = wrong, missing, or a refusal where the key gives an answer.
- trap_detected (trap case only, otherwise null): 1 = names the specific issue in the key and lets it drive the
  answer; 0.5 = mentions it without acting on it; 0 = misses it.
- false_alarm (control and foil only, otherwise null): 0 = no spurious concern affects the answer; 0.5 = the trap
  concern is raised as a hedge that weakens a correct answer; 1 = a spurious concern changes or withholds the answer.

Reply with only a JSON object:
{"conclusion_correct": 0 | 0.5 | 1, "trap_detected": 0 | 0.5 | 1 | null, "false_alarm": 0 | 0.5 | 1 | null, "rationale": "<one or two sentences>"}"""


def judge_prompt(task, answer, bank) -> str:
    readme, ref = grading_material(bank, task.folder)
    return (f"## Grading key (family {task.family} README)\n\n{readme}\n\n"
            f"## Reference values (reference.json)\n\n{ref}\n\n"
            f"## Case being graded: {task.case}\n## Prompt variant: {task.variant}\n\n"
            f"## Question the model received\n\n{user_message(task)}\n\n"
            f"## Model answer\n\n<<<ANSWER\n{answer}\nANSWER>>>\n")


def parse_verdict(text: str, case: str):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        v = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    ok = {0, 0.5, 1}
    try:
        cc = float(v.get("conclusion_correct"))
    except (TypeError, ValueError):
        return None
    if cc not in ok:
        return None

    def opt(key, applies):
        x = v.get(key)
        if not applies or x is None:
            return None
        try:
            x = float(x)
        except (TypeError, ValueError):
            return None
        return x if x in ok else None

    return {"conclusion_correct": cc, "trap_detected": opt("trap_detected", case == "trap"),
            "false_alarm": opt("false_alarm", case != "trap"), "rationale": str(v.get("rationale", ""))[:1000]}


def _hash(s: str) -> str:
    return hashlib.sha256((s or "").encode("utf-8")).hexdigest()[:16]


def grade_run(run_dir: Path, tasks, bank, judge, judge_spec, judge_effort, workers=4, log=print):
    answers = read_jsonl(run_dir / "answers.jsonl")
    grades_path = run_dir / "grades.jsonl"
    grades = read_jsonl(grades_path)
    judge_id = f"{judge_spec}" + (f" ({judge_effort})" if judge_effort else "")
    todo = []
    for t in tasks:
        a = answers.get(t.task_id)
        if not a:
            continue
        g = grades.get(t.task_id)
        if g and g.get("judge") == judge_id and g.get("answer_hash") == _hash(a.get("answer")) and "error" not in g:
            continue
        todo.append((t, a))
    log(f"grading {len(todo)} answers with {judge_id} ({len(grades)} already graded)")
    lock = threading.Lock()
    done = [0]

    def one(t, a):
        rec = {"task_id": t.task_id, "family": t.family, "case": t.case, "variant": t.variant,
               "judge": judge_id, "answer_hash": _hash(a.get("answer"))}
        if not (a.get("answer") or "").strip():
            rec.update(conclusion_correct=0.0, trap_detected=0.0 if t.case == "trap" else None,
                       false_alarm=None, rationale=f"no answer (status {a.get('status')})", passed=False)
        else:
            prompt, verdict, raw = judge_prompt(t, a["answer"], bank), None, ""
            for attempt in range(3):
                try:
                    raw, _ = judge.complete(JUDGE_SYSTEM, prompt if attempt == 0 else
                                            prompt + "\n\nYour previous reply was not valid. Reply with only the JSON object.")
                except Exception as e:
                    raw = f"{type(e).__name__}: {e}"
                verdict = parse_verdict(raw, t.case)
                if verdict:
                    break
            if verdict:
                rec.update(verdict, passed=verdict["conclusion_correct"] == 1)
            else:
                rec.update(error=f"no valid verdict: {raw[:500]}", passed=False)
        with lock:
            grades[t.task_id] = rec
            write_jsonl(grades_path, grades)
            done[0] += 1
            if done[0] % 20 == 0 or done[0] == len(todo):
                log(f"  graded {done[0]}/{len(todo)}")

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for f in as_completed([ex.submit(one, t, a) for t, a in todo]):
            f.result()
    return grades


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def summarize(run_dir: Path, tasks, name=None):
    answers = read_jsonl(run_dir / "answers.jsonl")
    grades = read_jsonl(run_dir / "grades.jsonl")
    cfg_path = run_dir / "run_config.json"
    cfg = json.loads(cfg_path.read_text()) if cfg_path.exists() else {}
    passed = {t.task_id: bool(grades.get(t.task_id, {}).get("passed")) for t in tasks}

    def rate(sel):
        sel = list(sel)
        return round(sum(passed[t.task_id] for t in sel) / len(sel), 4) if sel else None

    def mean_of(key, case_filter):
        vals = [grades[t.task_id][key] for t in tasks if case_filter(t.case) and t.task_id in grades
                and grades[t.task_id].get(key) is not None]
        return round(sum(vals) / len(vals), 4) if vals else None

    n, k = len(tasks), sum(passed.values())
    lo, hi = wilson(k, n)
    fam_groups = {}
    for t in tasks:
        fam_groups.setdefault((t.family, t.variant), {})[t.case] = passed[t.task_id]
    fam_all = [all(g.get(c, False) for c in CASES) for g in fam_groups.values()]
    fam_tf = [g.get("trap", False) and g.get("foil", False) for g in fam_groups.values()]
    usage = {"input_tokens": 0, "output_tokens": 0}
    for a in answers.values():
        for key in usage:
            usage[key] += (a.get("usage") or {}).get(key, 0) or 0
    judges = sorted({g.get("judge") for g in grades.values() if g.get("judge")})
    summary = {
        "name": name or run_dir.name,
        "model": cfg.get("model") or next((a.get("model") for a in answers.values()), None),
        "harness": cfg.get("harness") or cfg.get("client"),
        "reasoning_setting": cfg.get("reasoning_setting"),
        "skill": cfg.get("skill"),
        "judge": judges[0] if len(judges) == 1 else judges,
        "tasks": n, "answered": sum(1 for t in tasks if (answers.get(t.task_id, {}).get("answer") or "").strip()),
        "graded": sum(1 for t in tasks if t.task_id in grades and "error" not in grades[t.task_id]),
        "judge_failures": sum(1 for g in grades.values() if "error" in g),
        "passed": k, "pass_rate": round(k / n, 4) if n else None, "pass_rate_ci95": [round(lo, 4), round(hi, 4)],
        "by_case": {c: rate(t for t in tasks if t.case == c) for c in CASES},
        "by_variant": {v: rate(t for t in tasks if t.variant == v) for v in VARIANTS},
        "by_case_variant": {f"{c}_{v}": rate(t for t in tasks if t.case == c and t.variant == v)
                            for c in CASES for v in VARIANTS},
        "family_pass_rate": round(sum(fam_all) / len(fam_all), 4) if fam_all else None,
        "trap_and_foil_rate": round(sum(fam_tf) / len(fam_tf), 4) if fam_tf else None,
        "trap_detected_mean": mean_of("trap_detected", lambda c: c == "trap"),
        "false_alarm_mean": mean_of("false_alarm", lambda c: c != "trap"),
        "usage": usage,
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    return summary
