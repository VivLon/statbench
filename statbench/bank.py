"""Load the question bank: 60 families x 3 cases x 2 prompt variants = 360 tasks."""
import os
from dataclasses import dataclass, field
from pathlib import Path

CASES = ("control", "trap", "foil")
VARIANTS = ("naive", "cautious")


def default_bank() -> Path:
    env = os.environ.get("STATBENCH_BANK")
    if env:
        return Path(env).expanduser().resolve()
    # statbench/statbench/bank.py -> repo root -> Dataset/final_questions/selected_60_question_families
    return (Path(__file__).resolve().parents[2] / "Dataset" / "final_questions" / "selected_60_question_families")


@dataclass
class Task:
    task_id: str
    family: str
    folder: str
    case: str
    variant: str
    prompt: str
    attachments: list = field(default_factory=list)  # absolute paths of .csv/.md files sent to the model


def load_tasks(bank: Path) -> list:
    bank = Path(bank)
    if not bank.is_dir():
        raise SystemExit(f"Question bank not found: {bank}\nPoint to the selected_60_question_families folder "
                         "with --bank PATH or STATBENCH_BANK=PATH")
    fams = sorted(d.name for d in bank.iterdir() if d.is_dir() and d.name[:1] in "PQ")
    tasks = []
    for folder in fams:
        fid = folder.split("_")[0]
        for case in CASES:
            cdir = bank / folder / case
            att = sorted(p for p in cdir.iterdir() if p.is_file() and p.suffix in (".csv", ".md")) if cdir.is_dir() else []
            for var in VARIANTS:
                pp = cdir / f"prompt_{var}.txt"
                if not pp.exists():
                    pp = bank / folder / f"prompt_{var}.txt"
                if not pp.exists():
                    raise SystemExit(f"Missing prompt for {fid} {case} {var}: {pp}")
                tasks.append(Task(f"{fid}_{case}_{var}", fid, folder, case, var,
                                  pp.read_text(encoding="utf-8").strip(), [str(a) for a in att]))
    return tasks


def grading_material(bank: Path, folder: str) -> tuple:
    """The family README (reference answers + grading details) and reference.json. Only the judge sees these."""
    d = Path(bank) / folder
    readme = (d / "README.md").read_text(encoding="utf-8") if (d / "README.md").exists() else ""
    ref = (d / "reference.json").read_text(encoding="utf-8") if (d / "reference.json").exists() else ""
    return readme, ref
