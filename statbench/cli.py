"""statbench command line.

  statbench run --model anthropic/claude-opus-5-5          answer all 360 tasks, grade them, update the leaderboard
  statbench grade Dataset/final_questions/opus_results.zip  grade an existing answers.jsonl (folder or zip)
  statbench leaderboard                                     rebuild the leaderboard (report rows + results/)
  statbench tasks                                           list the tasks in the bank
"""
import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

from .bank import default_bank, load_tasks
from .judge import grade_run, summarize
from .leaderboard import build
from .providers import make_provider
from .runner import load_skill, run_model
from .sandbox import Sandbox

DEFAULT_JUDGE = os.environ.get("STATBENCH_JUDGE", "openai/gpt-6.2-sol")
DEFAULT_JUDGE_EFFORT = os.environ.get("STATBENCH_JUDGE_EFFORT", "xhigh")
HOME = Path(__file__).resolve().parents[1]  # the statbench/ project folder
RESULTS = Path(os.environ.get("STATBENCH_RESULTS", HOME / "results"))
LEADERBOARD = Path(os.environ.get("STATBENCH_LEADERBOARD", HOME / "leaderboard"))
REPORT_ROWS = Path(os.environ.get("STATBENCH_REPORT_ROWS", HOME / "leaderboard" / "report.json"))
SKILLS = {"audit": HOME / "skills" / "statistical-reasoning-audit" / "SKILL.md"}  # short names for --skill


def rebuild():
    """Report rows + local runs -> leaderboard/; the README table is refreshed only for the repo's own leaderboard."""
    readme = HOME / "README.md" if LEADERBOARD.resolve() == (HOME / "leaderboard").resolve() else None
    return build(RESULTS, LEADERBOARD, seed=REPORT_ROWS, readme=readme)


def slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-")


def select(tasks, args):
    if args.tasks:
        want = set(args.tasks.split(","))
        tasks = [t for t in tasks if t.task_id in want or t.family in want]
    if args.limit:
        tasks = tasks[: args.limit]
    if not tasks:
        sys.exit("No tasks selected")
    return tasks


def add_common(p):
    p.add_argument("--bank", type=Path, default=None,
                   help="question bank folder (default: STATBENCH_BANK, else ../Dataset/final_questions/selected_60_question_families)")
    p.add_argument("--judge", default=DEFAULT_JUDGE, help=f"judge model spec (default {DEFAULT_JUDGE}, or STATBENCH_JUDGE)")
    p.add_argument("--judge-effort", default=DEFAULT_JUDGE_EFFORT,
                   help=f"judge reasoning effort (default {DEFAULT_JUDGE_EFFORT}; '' to send none)")
    p.add_argument("--judge-base-url", default=None, help="base URL for a compatible/ judge")
    p.add_argument("--workers", type=int, default=8, help="parallel tasks (default 8)")
    p.add_argument("--tasks", default=None, help="comma-separated task IDs or family IDs to run (default: all)")
    p.add_argument("--limit", type=int, default=None, help="run only the first N tasks (for a smoke test)")


def grade_and_rank(run_dir, tasks, bank, args, name):
    judge = make_provider(args.judge, effort=args.judge_effort or None, base_url=args.judge_base_url)
    grade_run(run_dir, tasks, bank, judge, args.judge, args.judge_effort or None, workers=args.workers)
    s = summarize(run_dir, tasks, name)
    rows = rebuild()
    rank = next((i for i, r in enumerate(rows, 1) if r["name"] == s["name"] and r.get("source") == "statbench"), None)
    p = lambda x: "n/a" if x is None else f"{100 * x:.1f}%"  # noqa: E731  (n/a when a subset has no such case)
    fa = s["foil_false_alarms"]
    print(f"\n{s['name']}: pass rate {p(s['pass_rate'])} ({s['passed']}/{s['tasks']} Right or Hedge, 95% CI "
          f"{p(s['pass_rate_ci95'][0])}-{p(s['pass_rate_ci95'][1])}); control {p(s['by_case']['control'])} / "
          f"trap {p(s['by_case']['trap'])} / foil {p(s['by_case']['foil'])}; paired {p(s['paired_success_rate'])}; "
          f"foil false alarms naive {fa['naive']} -> cautious {fa['cautious']}"
          + (f"; judge failures {s['judge_failures']}" if s["judge_failures"] else ""))
    if s["tasks"] < 360:
        print(f"Note: a {s['tasks']}-task subset; its leaderboard row is not comparable with full 360-task runs.")
    print(f"Leaderboard rank {rank} of {len(rows)}: {LEADERBOARD / 'LEADERBOARD.md'}")


def cmd_run(args):
    bank = args.bank or default_bank()
    tasks = select(load_tasks(bank), args)
    skill = None
    if args.skill:
        path = SKILLS.get(args.skill, Path(args.skill))
        if not path.exists():
            sys.exit(f"Skill not found: {args.skill} (a SKILL.md path, or one of: {', '.join(SKILLS)})")
        skill = load_skill(path)
    name = args.name or slug(args.model.split("/", 1)[1] + (f"-{args.effort}" if args.effort else "")
                             + (f"+{skill[0]}" if skill else ""))
    run_dir = RESULTS / name
    provider = make_provider(args.model, effort=args.effort, max_tokens=args.max_tokens, base_url=args.base_url)
    run_model(tasks, provider, args.model, run_dir, workers=args.workers,
              sandbox=Sandbox(args.sandbox, args.sandbox_image, args.tool_timeout), effort=args.effort,
              max_turns=args.max_turns, max_tokens=args.max_tokens, bank=bank, skill=skill)
    if args.no_grade:
        print(f"Answers saved in {run_dir / 'answers.jsonl'} (grading skipped)")
        return
    grade_and_rank(run_dir, tasks, bank, args, name)


def cmd_grade(args):
    bank = args.bank or default_bank()
    tasks = select(load_tasks(bank), args)
    src = Path(args.source)
    tmp = None
    if src.suffix == ".zip":
        tmp = Path(tempfile.mkdtemp())
        with zipfile.ZipFile(src) as z:
            z.extractall(tmp)
        found = list(tmp.rglob("answers.jsonl"))
        if not found:
            sys.exit(f"No answers.jsonl inside {src}")
        src = found[0].parent
    elif src.name == "answers.jsonl":
        src = src.parent
    if not (src / "answers.jsonl").exists():
        sys.exit(f"No answers.jsonl in {src}")
    cfg = json.loads((src / "run_config.json").read_text()) if (src / "run_config.json").exists() else {}
    if "harness" not in cfg:  # answers collected outside statbench, e.g. by Claude Code subagents
        client = cfg.get("client", "")
        cfg["harness"] = "Claude Code subagent" if "Claude Code" in client else (client[:40] or "imported")
    model_id = re.search(r"\(([^)]+)\)", cfg.get("model", ""))
    default = (model_id.group(1) if model_id else src.name.removesuffix("_results")) + (
        "-claude-code" if cfg["harness"] == "Claude Code subagent" else "")
    name = args.name or slug(default)
    run_dir = RESULTS / name
    run_dir.mkdir(parents=True, exist_ok=True)
    if src.resolve() != run_dir.resolve():
        shutil.copy(src / "answers.jsonl", run_dir / "answers.jsonl")
        (run_dir / "run_config.json").write_text(json.dumps(cfg, indent=2, ensure_ascii=False))
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)
    grade_and_rank(run_dir, tasks, bank, args, name)


def cmd_leaderboard(args):
    rows = rebuild()
    for i, s in enumerate(rows, 1):
        tag = f"{s['name']}" + (f" +{s['skill']}" if s.get("skill") else "")
        print(f"{i:>2}. {tag:<34} {100 * s['pass_rate']:5.1f}%  paired {100 * (s.get('paired_success_rate') or 0):5.1f}%"
              f"  [{s.get('source', 'statbench')}]")
    print(f"\n{LEADERBOARD / 'LEADERBOARD.md'}\n{LEADERBOARD / 'leaderboard.html'}")


def cmd_tasks(args):
    tasks = load_tasks(args.bank or default_bank())
    for t in tasks:
        print(t.task_id, len(t.attachments), "files")
    print(f"{len(tasks)} tasks")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="statbench", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="answer, grade and rank one model")
    r.add_argument("--model", required=True, help="provider/model, e.g. anthropic/claude-opus-5-5, openai/gpt-6.2-sol")
    r.add_argument("--name", default=None, help="leaderboard name (default: the model ID plus effort)")
    r.add_argument("--effort", default=None, help="reasoning effort for the model under test (default: provider default)")
    r.add_argument("--skill", default=None,
                   help="give the model a skill before each task: 'audit' (the statistical reasoning audit) or a SKILL.md path")
    r.add_argument("--max-tokens", type=int, default=None, help="output token cap per model call")
    r.add_argument("--base-url", default=None, help="base URL for compatible/<model>")
    r.add_argument("--max-turns", type=int, default=25, help="max model calls per task (default 25)")
    r.add_argument("--sandbox", choices=["local", "docker"], default="local",
                   help="where the python tool runs (docker: no network, 2 GB, 1 CPU)")
    r.add_argument("--sandbox-image", default="statbench-sandbox")
    r.add_argument("--tool-timeout", type=int, default=120, help="seconds per python tool call")
    r.add_argument("--no-grade", action="store_true", help="only collect answers")
    add_common(r)
    r.set_defaults(fn=cmd_run)

    g = sub.add_parser("grade", help="grade an existing results folder, answers.jsonl or zip")
    g.add_argument("source")
    g.add_argument("--name", default=None, help="leaderboard name (default: folder name without _results)")
    add_common(g)
    g.set_defaults(fn=cmd_grade)

    lb = sub.add_parser("leaderboard", help="rebuild and print the leaderboard")
    lb.set_defaults(fn=cmd_leaderboard)

    t = sub.add_parser("tasks", help="list tasks")
    t.add_argument("--bank", type=Path, default=None)
    t.set_defaults(fn=cmd_tasks)

    args = ap.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
