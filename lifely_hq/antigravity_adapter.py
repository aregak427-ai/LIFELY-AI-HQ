"""Run Antigravity CLI in sandboxed plan mode and parse its JSON envelope."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from .adapters import AgentResult

DEFAULT_MODEL = "gemini-helium-high"


def find_antigravity():
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidate = Path(local) / "agy" / "bin" / "agy.exe"
        if candidate.is_file():
            return str(candidate)
    return shutil.which("agy.exe")


def parse_response(output, returncode):
    metadata = {"exit_code": returncode}
    if returncode != 0:
        metadata["reason"] = "execution_failed"
        return AgentResult(f"Antigravity zakończył się kodem {returncode}.", False, metadata)
    try:
        envelope = json.loads(output.lstrip("\ufeff"))
    except (ValueError, TypeError):
        envelope = None
    if not isinstance(envelope, dict):
        metadata["reason"] = "invalid_json"
        return AgentResult("Niepoprawny JSON Antigravity.", False, metadata)
    if (envelope.get("status") != "SUCCESS" or envelope.get("error")
            or not isinstance(envelope.get("response"), str) or not envelope["response"].strip()):
        metadata["reason"] = "execution_failed"
        return AgentResult("Antigravity nie zwrócił poprawnego wyniku.", False, metadata)
    if isinstance(envelope.get("conversation_id"), str):
        metadata["conversation_id"] = envelope["conversation_id"][:100]
    return AgentResult(envelope["response"], True, metadata)


class AntigravityAdapter:
    def __init__(self, cwd, model=DEFAULT_MODEL, timeout=300):
        if timeout <= 0:
            raise ValueError("Timeout musi być większy od zera.")
        if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}", model):
            raise ValueError("Niepoprawna nazwa modelu.")
        self.cwd = Path(cwd).resolve()
        self.model = model
        self.timeout = timeout

    def execute(self, task):
        executable = find_antigravity()
        if not executable:
            return AgentResult("Nie znaleziono agy.exe.", False, {"reason": "missing_cli"})
        prompt = f"Zadanie: {task['name']}\nOpis:\n{task['description']}"
        command = [executable, "--model", self.model, "--output-format", "json",
                   "--sandbox", "--mode", "plan", "--print=" + prompt]
        try:
            process = subprocess.run(
                command, cwd=self.cwd, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=self.timeout, shell=False,
                stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            return AgentResult("Przekroczono czas wykonania.", False, {"reason": "timeout"})
        except KeyboardInterrupt:
            return AgentResult("Przerwano wykonanie.", False, {"reason": "interrupted"})
        except (OSError, ValueError):
            return AgentResult("Nie można uruchomić Antigravity.", False, {"reason": "startup_error"})
        result = parse_response(process.stdout, process.returncode)
        result.metadata["model"] = self.model
        return result
