"""Build one leaderboard from the report's rows (leaderboard/report.json) plus every graded statbench run
(results/<run>/summary.json). Writes leaderboard.json, LEADERBOARD.md and leaderboard.html, and refreshes the table
between the leaderboard markers in README.md when given."""
import html
import json
import re
from pathlib import Path

from .judge import RUBRIC

START, END = "<!-- leaderboard:start -->", "<!-- leaderboard:end -->"


def pct(x):
    return "" if x is None else f"{100 * x:.1f}"


def alarms(s):
    a = s.get("foil_false_alarms") or {}
    return f"{a.get('naive', '')}→{a.get('cautious', '')}" if a else ""


COLUMNS = [  # (header, getter)
    ("Model", lambda s: s["name"]),
    ("Pass %", lambda s: pct(s["pass_rate"])),
    ("95% CI", lambda s: f"{pct(s['pass_rate_ci95'][0])}–{pct(s['pass_rate_ci95'][1])}"),
    ("Control", lambda s: pct(s["by_case"]["control"])),
    ("Trap", lambda s: pct(s["by_case"]["trap"])),
    ("Foil", lambda s: pct(s["by_case"]["foil"])),
    ("Naive", lambda s: pct(s["by_variant"]["naive"])),
    ("Cautious", lambda s: pct(s["by_variant"]["cautious"])),
    ("Paired %", lambda s: pct(s.get("paired_success_rate"))),
    ("Family %", lambda s: pct(s.get("family_pass_rate"))),
    ("Foil alarms N→C", alarms),
    ("Graded", lambda s: f"{s['graded']}/{s['tasks']}"),
    ("Effort", lambda s: s.get("reasoning_setting") or ""),
    ("Skill", lambda s: s.get("skill") or "—"),
    ("Harness", lambda s: s.get("harness") or ""),
    ("Judge", lambda s: s["judge"] if isinstance(s["judge"], str) else ", ".join(s["judge"] or [])),
    ("Source", lambda s: s.get("source", "statbench")),
]

NOTE = ("Pass % = share of the 360 tasks (60 families × control/trap/foil × naive/cautious) graded Right or Hedge. "
        "Paired % = share of the 120 family–prompt pairs with both the trap and the foil acceptable. Family % = share "
        "with control, trap and foil all acceptable. Foil alarms = substantive foil false alarms (a foil error caused "
        "by an unwarranted objection), naive → cautious. Rows marked report come from the benchmark report; rows "
        "marked statbench were run with this tool. Compare rows graded by the same judge.")


def collect(results_dir: Path, seed: Path = None):
    rows = []
    if seed and Path(seed).exists():
        rows += json.loads(Path(seed).read_text(encoding="utf-8"))
    for p in sorted(Path(results_dir).glob("*/summary.json")):
        s = json.loads(p.read_text(encoding="utf-8"))
        if s.get("graded") and s.get("rubric") == RUBRIC:  # older rubrics are not comparable
            rows.append(s)
    rows.sort(key=lambda s: (-(s["pass_rate"] or 0), -(s.get("paired_success_rate") or 0), s["name"]))
    return rows


def markdown_table(rows):
    head = ["#"] + [c[0] for c in COLUMNS]
    md = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for i, s in enumerate(rows, 1):
        md.append("| " + " | ".join([str(i)] + [str(g(s)).replace("|", "/") for _, g in COLUMNS]) + " |")
    return "\n".join(md)


def build(results_dir: Path, out_dir: Path, seed: Path = None, readme: Path = None):
    rows = collect(results_dir, seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "leaderboard.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False))
    table = markdown_table(rows)
    (out_dir / "LEADERBOARD.md").write_text(f"# Statistical prompt-trap leaderboard\n\n{NOTE}\n\n{table}\n")
    if readme and Path(readme).exists():
        text = Path(readme).read_text(encoding="utf-8")
        if START in text and END in text:
            new = re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _: f"{START}\n{table}\n{END}", text, flags=re.S)
            if new != text:
                Path(readme).write_text(new, encoding="utf-8")

    head = ["#"] + [c[0] for c in COLUMNS]
    th = "".join(f"<th>{html.escape(h)}</th>" for h in head)
    trs = "".join("<tr>" + f"<td>{i}</td>" + "".join(f"<td>{html.escape(str(g(s)))}</td>" for _, g in COLUMNS)
                  + "</tr>" for i, s in enumerate(rows, 1))
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Prompt-Trap Leaderboard</title>
<style>
:root {{ --bg:#fbfaf7; --fg:#1d1c1a; --muted:#6b6862; --line:#e3dfd6; --head:#f1eee7; --accent:#9a4b2a; }}
@media (prefers-color-scheme: dark) {{ :root:not([data-theme="light"]) {{ --bg:#191816; --fg:#ece9e2; --muted:#a39f96; --line:#34312c; --head:#23211e; --accent:#e0906a; }} }}
:root[data-theme="dark"] {{ --bg:#191816; --fg:#ece9e2; --muted:#a39f96; --line:#34312c; --head:#23211e; --accent:#e0906a; }}
body {{ background:var(--bg); color:var(--fg); font:15px/1.5 system-ui,-apple-system,sans-serif; margin:0; padding:32px 16px; }}
main {{ max-width:1400px; margin:0 auto; }} h1 {{ font-size:24px; margin:0 0 8px; }}
p {{ color:var(--muted); max-width:820px; }} .wrap {{ overflow-x:auto; border:1px solid var(--line); border-radius:8px; }}
table {{ border-collapse:collapse; width:100%; font-variant-numeric:tabular-nums; }}
th,td {{ padding:8px 12px; border-bottom:1px solid var(--line); text-align:right; white-space:nowrap; }}
th {{ background:var(--head); font-weight:600; }} td:nth-child(2),th:nth-child(2) {{ text-align:left; font-weight:600; }}
td:nth-child(n+14),th:nth-child(n+14) {{ text-align:left; color:var(--muted); }} td:nth-child(3) {{ color:var(--accent); font-weight:600; }}
</style></head><body><main><h1>Statistical prompt-trap leaderboard</h1><p>{html.escape(NOTE)}</p>
<div class="wrap"><table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table></div></main></body></html>"""
    (out_dir / "leaderboard.html").write_text(page)
    return rows
