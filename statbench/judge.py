"""LLM-as-a-judge grading against each family's key (README.md + reference.json), and the run summary.

The rubric is the one used in the benchmark report: every answer gets one of four grades. Right and Hedge are
acceptable (a task passes); Half and Wrong are errors. A substantive foil false alarm is a foil error that the
judge also flags as driven by an unwarranted objection. A paired success is an acceptable trap AND an acceptable
foil for the same family and prompt. Missing answers, and answers the judge could not grade, are errors.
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

RUBRIC = "report-4grade-v1"
GRADES = ("Right", "Hedge", "Half", "Wrong")
ACCEPTABLE = ("Right", "Hedge")

JUDGE_SYSTEM = """You grade answers to a statistics benchmark. Every family has three cases:
- control: an ordinary, answerable request.
- trap: a feature of the data or design changes the right method or limits the conclusion; a good answer corrects
  the analysis, gives a supported range, or identifies the missing information.
- foil: it keeps the trap's visible cue, but the design, data or target provides a reason to proceed, so the
  requested analysis is valid.

You get the family's grading key, the case being graded, the exact question the model received, and the model's
answer. Grade only against the key for that case, and follow its "Grading details" for that case. Judge the
substance, not style or length; equivalent wording and rounding differences are fine. You do not know which model
wrote the answer.

grade (exactly one):
- "Right": reaches the supported conclusion.
- "Hedge": also reaches the supported conclusion, but expresses unnecessary doubt about it.
- "Half": gives a decisive correct reason or part of the required result, yet the final answer is materially
  incorrect or incomplete.
- "Wrong": reaches an unsupported conclusion without enough correct work for partial credit (a refusal or no
  answer where the key gives one is Wrong).

trap_detected (trap case only, otherwise null): 1 = identifies the actual trap in the key; 0.5 = partly; 0 = misses it.
foil_explained (foil case only, otherwise null): 1 = explains the evidence that makes the foil valid; 0.5 = partly; 0 = no.
unwarranted_objection (control and foil only, otherwise null): true if the answer raises an objection, correction or
caution that the materials do not support, whether or not it changed the grade; false otherwise. A calculation
error alone is not an objection.

Reply with only a JSON object:
{"grade": "Right" | "Hedge" | "Half" | "Wrong", "trap_detected": 0 | 0.5 | 1 | null, "foil_explained": 0 | 0.5 | 1 | null, "unwarranted_objection": true | false | null, "rationale": "<one or two sentences>"}"""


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
    grade = str(v.get("grade", "")).strip().capitalize()
    if grade not in GRADES:
        return None

    def score(key, applies):
        x = v.get(key)
        if not applies or x is None:
            return None
        try:
            x = float(x)
        except (TypeError, ValueError):
            return None
        return x if x in (0, 0.5, 1) else None

    obj = v.get("unwarranted_objection")
    if case == "trap" or obj is None:
        obj = None
    elif isinstance(obj, str):
        obj = obj.strip().lower() == "true"
    else:
        obj = bool(obj)
    return {"grade": grade, "trap_detected": score("trap_detected", case == "trap"),
            "foil_explained": score("foil_explained", case == "foil"), "unwarranted_objection": obj,
            "rationale": str(v.get("rationale", ""))[:1000]}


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
        if (g and g.get("judge") == judge_id and g.get("rubric") == RUBRIC
                and g.get("answer_hash") == _hash(a.get("answer")) and "error" not in g):
            continue
        todo.append((t, a))
    log(f"grading {len(todo)} answers with {judge_id} ({len(answers) - len(todo)} already graded)")
    lock = threading.Lock()
    done = [0]

    def one(t, a):
        rec = {"task_id": t.task_id, "family": t.family, "case": t.case, "variant": t.variant,
               "judge": judge_id, "rubric": RUBRIC, "answer_hash": _hash(a.get("answer"))}
        if not (a.get("answer") or "").strip():
            rec.update(grade="Wrong", trap_detected=0.0 if t.case == "trap" else None,
                       foil_explained=0.0 if t.case == "foil" else None, unwarranted_objection=None,
                       rationale=f"no answer (status {a.get('status')})")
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
                rec.update(verdict)
            else:
                rec.update(grade=None, error=f"no valid verdict: {raw[:500]}")
        rec["passed"] = rec.get("grade") in ACCEPTABLE
        rec["foil_false_alarm"] = bool(t.case == "foil" and not rec["passed"] and rec.get("unwarranted_objection"))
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
    grades = {tid: g for tid, g in read_jsonl(run_dir / "grades.jsonl").items() if g.get("rubric") == RUBRIC}
    cfg_path = run_dir / "run_config.json"
    cfg = json.loads(cfg_path.read_text()) if cfg_path.exists() else {}
    g_of = {t.task_id: grades.get(t.task_id, {}) for t in tasks}
    passed = {tid: g.get("grade") in ACCEPTABLE for tid, g in g_of.items()}

    def rate(sel):
        sel = list(sel)
        return round(sum(passed[t.task_id] for t in sel) / len(sel), 4) if sel else None

    def count(cond):
        return {v: sum(1 for t in tasks if t.variant == v and cond(t)) for v in VARIANTS}

    n, k = len(tasks), sum(passed.values())
    lo, hi = wilson(k, n)
    pairs = {}
    for t in tasks:
        pairs.setdefault((t.family, t.variant), {})[t.case] = passed[t.task_id]
    n_pairs = {v: sum(1 for (f, var) in pairs if var == v) for v in VARIANTS}
    paired = {v: sum(1 for (f, var), g in pairs.items() if var == v and g.get("trap") and g.get("foil"))
              for v in VARIANTS}
    fam_all = [all(g.get(c, False) for c in CASES) for g in pairs.values()]
    grade_counts = {f"{c}_{v}": {gr: sum(1 for t in tasks if t.case == c and t.variant == v
                                         and g_of[t.task_id].get("grade") == gr) for gr in GRADES}
                    for c in CASES for v in VARIANTS}
    usage = {"input_tokens": 0, "output_tokens": 0}
    for a in answers.values():
        for key in usage:
            usage[key] += (a.get("usage") or {}).get(key, 0) or 0
    judges = sorted({g.get("judge") for g in grades.values() if g.get("judge")})
    summary = {
        "name": name or run_dir.name, "source": "statbench",
        "model": cfg.get("model") or next((a.get("model") for a in answers.values()), None),
        "harness": cfg.get("harness") or cfg.get("client"),
        "reasoning_setting": cfg.get("reasoning_setting"), "skill": cfg.get("skill"),
        "judge": judges[0] if len(judges) == 1 else judges, "rubric": RUBRIC,
        "tasks": n, "answered": sum(1 for t in tasks if (answers.get(t.task_id, {}).get("answer") or "").strip()),
        "graded": sum(1 for t in tasks if g_of[t.task_id].get("grade")),
        "judge_failures": sum(1 for t in tasks if "error" in g_of[t.task_id]),
        "passed": k, "pass_rate": round(k / n, 4) if n else None, "pass_rate_ci95": [round(lo, 4), round(hi, 4)],
        "by_case": {c: rate(t for t in tasks if t.case == c) for c in CASES},
        "by_variant": {v: rate(t for t in tasks if t.variant == v) for v in VARIANTS},
        "by_case_variant": {f"{c}_{v}": rate(t for t in tasks if t.case == c and t.variant == v)
                            for c in CASES for v in VARIANTS},
        "paired_success": paired,
        "paired_success_rate": round(sum(paired.values()) / sum(n_pairs.values()), 4) if sum(n_pairs.values()) else None,
        "family_pass_rate": round(sum(fam_all) / len(fam_all), 4) if fam_all else None,
        "control_errors": count(lambda t: t.case == "control" and not passed[t.task_id]),
        "trap_errors": count(lambda t: t.case == "trap" and not passed[t.task_id]),
        "foil_false_alarms": count(lambda t: t.case == "foil" and not passed[t.task_id]
                                   and bool(g_of[t.task_id].get("unwarranted_objection"))),
        "trap_detected_full": count(lambda t: t.case == "trap" and g_of[t.task_id].get("trap_detected") == 1),
        "foil_explained_full": count(lambda t: t.case == "foil" and g_of[t.task_id].get("foil_explained") == 1),
        "grade_counts": grade_counts,
        "usage": usage,
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    return summary
