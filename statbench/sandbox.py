"""The python tool the model under test can call. Each call runs a fresh Python process in the task's
working directory, which holds only that case's attached files; files the model writes persist between calls."""
import os
import shutil
import subprocess
import sys
import tempfile
import uuid

TOOL_NAME = "python"
TOOL_DESCRIPTION = (
    "Run a Python 3 script and return its stdout and stderr. pandas, numpy, scipy and statsmodels are installed. "
    "The working directory contains the files the user attached (if any). Each call starts a fresh process, so "
    "print what you need; files you write stay available to later calls. No network access."
)
TOOL_SCHEMA = {
    "type": "object",
    "properties": {"code": {"type": "string", "description": "Python source code to run."}},
    "required": ["code"],
    "additionalProperties": False,
}
MAX_OUTPUT = 20000


def _clip(text: str) -> str:
    if len(text) <= MAX_OUTPUT:
        return text
    half = MAX_OUTPUT // 2
    return text[:half] + f"\n... [{len(text) - MAX_OUTPUT} characters truncated] ...\n" + text[-half:]


class Sandbox:
    def __init__(self, mode: str = "local", image: str = "statbench-sandbox", timeout: int = 120):
        if mode not in ("local", "docker"):
            raise ValueError("sandbox mode must be 'local' or 'docker'")
        self.mode, self.image, self.timeout = mode, image, timeout

    def run(self, code: str, workdir: str) -> tuple:
        """Returns (output_text, is_error)."""
        if not isinstance(code, str) or not code.strip():
            return "Error: the python tool needs a non-empty 'code' string.", True
        # The script lives outside the working directory so the model's file listing shows only its own files.
        celldir = tempfile.mkdtemp(prefix="statbench_cell_")
        script = os.path.join(celldir, "cell.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write(code)
        if self.mode == "local":
            cmd = [sys.executable, script]
            env = {"PATH": os.environ.get("PATH", ""), "HOME": workdir, "MPLBACKEND": "Agg",
                   "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
            name = None
        else:
            name = f"statbench-{uuid.uuid4().hex[:12]}"
            cmd = ["docker", "run", "--rm", "--name", name, "--network", "none", "--memory", "2g", "--cpus", "1",
                   "-v", f"{os.path.abspath(workdir)}:/work", "-v", f"{celldir}:/cell:ro", "-w", "/work",
                   self.image, "python", "/cell/cell.py"]
            env = None
        try:
            p = subprocess.run(cmd, cwd=workdir, env=env, capture_output=True, text=True, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            if name:
                subprocess.run(["docker", "kill", name], capture_output=True)
            return f"Error: the script did not finish within {self.timeout} seconds and was stopped.", True
        finally:
            shutil.rmtree(celldir, ignore_errors=True)
        out = p.stdout
        if p.stderr:
            out += ("\n" if out else "") + "[stderr]\n" + p.stderr
        if p.returncode != 0:
            out += f"\n[exit code {p.returncode}]"
        return _clip(out) or "(no output)", p.returncode != 0
