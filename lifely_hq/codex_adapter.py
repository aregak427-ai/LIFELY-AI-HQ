"""Windows Codex integration. Task text travels through stdin only."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from .adapters import AgentResult


def cli_diagnostic(stderr):
    """Keep only recognized argument-parser errors, excluding arbitrary stderr."""
    for line in stderr.splitlines():
        line = line.strip()
        if re.fullmatch(r"error: unexpected argument '--[a-z][a-z-]{0,60}' found", line):
            return line
    return None


def parse_jsonl(output, returncode, stderr=""):
    if returncode != 0:
        metadata = {"exit_code": returncode, "reason": "execution_failed"}
        diagnostic = cli_diagnostic(stderr)
        if diagnostic:
            metadata["stderr"] = diagnostic
            summary = f"Codex zakończył się kodem {returncode}. {diagnostic}"
        else:
            summary = f"Codex zakończył się kodem {returncode}. Brak bezpiecznej diagnostyki CLI."
        return AgentResult(summary, False, metadata)
    final = None
    completed = False
    thread_id = None
    failed = False
    for line in output.splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except (ValueError, TypeError):
            return AgentResult("Niepoprawny JSONL.", False, {"reason": "invalid_jsonl"})
        if not isinstance(event, dict):
            return AgentResult("Niepoprawny JSONL.", False, {"reason": "invalid_jsonl"})
        kind = event.get("type")
        if kind == "thread.started" and isinstance(event.get("thread_id"), str):
            thread_id = event["thread_id"][:100]
        elif kind == "item.completed":
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") == "agent_message":
                if isinstance(item.get("text"), str):
                    final = item["text"]
        elif kind == "turn.completed":
            completed = True
        elif kind in ("turn.failed", "error"):
            failed = True
    metadata = {"exit_code": returncode}
    if thread_id:
        metadata["thread_id"] = thread_id
    if returncode != 0 or failed or not completed or not final or not final.strip():
        metadata["reason"] = "execution_failed"
        return AgentResult("Codex nie zwrócił poprawnego wyniku końcowego.", False, metadata)
    return AgentResult(final, True, metadata)


def validate_codex_config(config):
    """Validate provider selection without changing or logging configuration."""
    import tomllib

    try:
        with config.open("rb") as file:
            settings = tomllib.load(file)
    except (OSError, ValueError):
        raise ValueError("Nie można zweryfikować konfiguracji Codex.") from None
    if settings.get("model_provider", "openai") != "openai":
        raise ValueError("Nieznany dostawca Codex wymaga ręcznej weryfikacji.")
    if any(key in settings for key in ("openai_base_url", "model_providers", "profile", "profiles")):
        raise ValueError("Niestandardowy dostawca lub profil wymaga ręcznej weryfikacji.")
    features = settings.get("features", {})
    if not isinstance(features, dict) or features.get("multi_agent_v2", False):
        raise ValueError("Konfiguracja podagentów wymaga ręcznej weryfikacji.")
    if "hooks" in settings:
        raise ValueError("Konfiguracja hooków wymaga ręcznej weryfikacji.")
    # MCP servers and notifications are independent of model provider selection.


def require_chatgpt_auth(cwd):
    # Fail closed for API-key or unknown authentication. Never log credential contents.
    home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    try:
        with (home / "auth.json").open(encoding="utf-8") as file:
            mode = json.load(file).get("auth_mode")
    except (OSError, ValueError, AttributeError):
        raise ValueError("Nie można potwierdzić logowania ChatGPT w Codex.") from None
    if mode != "chatgpt":
        raise ValueError("Wymagane potwierdzone logowanie Codex przez ChatGPT.")
    try:
        import tomllib
    except ImportError:
        raise ValueError("Integracja Codex wymaga Pythona 3.11 lub nowszego.") from None
    config = home / "config.toml"
    configs = [config]
    cwd = Path(cwd).resolve()
    for parent in (cwd, *cwd.parents):
        candidate = parent / ".codex" / "config.toml"
        if candidate.resolve() != config.resolve():
            configs.append(candidate)
    for candidate in configs:
        if candidate.exists():
            validate_codex_config(candidate)


def stop_process(process):
    if os.name == "nt":
        # Terminate the cmd wrapper and descendants on timeout or interruption.
        try:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
    if process.poll() is None:
        process.kill()
    try:
        process.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        pass


class CodexAdapter:
    def __init__(self, cwd, timeout=300):
        if timeout <= 0:
            raise ValueError("Timeout musi być większy od zera.")
        self.cwd = Path(cwd).resolve()
        self.timeout = timeout

    def execute(self, task):
        try:
            require_chatgpt_auth(self.cwd)
            executable = shutil.which("codex.cmd")
            if not executable:
                return AgentResult("Nie znaleziono codex.cmd.", False, {"reason": "missing_cli"})
            # Batch files may be interpreted by cmd.exe. Reject shell metacharacters.
            if not all(c.isalnum() or c in " :\\/_-." for c in executable):
                raise ValueError("Nieobsługiwana ścieżka codex.cmd.")
            env = os.environ.copy()
            for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL"):
                env.pop(key, None)
            prompt = f"Zadanie: {task['name']}\nOpis:\n{task['description']}"
            command = [executable, "--ask-for-approval", "on-request",
                       "exec", "--no-subagents", "--ephemeral", "--sandbox", "read-only",
                       "--json", "--approvals-reviewer", "user", "-"]
            process = subprocess.Popen(
                command, cwd=self.cwd, env=env, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace",
            )
            try:
                output, stderr = process.communicate(prompt, timeout=self.timeout)
            except subprocess.TimeoutExpired:
                stop_process(process)
                return AgentResult("Przekroczono czas wykonania.", False, {"reason": "timeout"})
            except KeyboardInterrupt:
                stop_process(process)
                return AgentResult("Przerwano wykonanie.", False, {"reason": "interrupted"})
            except BaseException:
                stop_process(process)
                raise
            return parse_jsonl(output, process.returncode, stderr)
        except (OSError, ValueError) as exc:
            return AgentResult("Nie można uruchomić Codex: " + str(exc), False,
                               {"reason": "startup_error"})
