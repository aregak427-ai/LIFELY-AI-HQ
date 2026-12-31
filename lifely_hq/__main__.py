"""Command-line entry point for the local controller."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

from .adapters import AGENTS, AgentResult
from .antigravity_adapter import AntigravityAdapter, DEFAULT_MODEL
from .codex_adapter import CodexAdapter
from .store import STATUSES, Store


def main(argv=None):
    parser = argparse.ArgumentParser(description="LIFELY AI HQ — lokalny kontroler")
    parser.add_argument("--db", default="lifely.sqlite3", help="Ścieżka do bazy SQLite")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="Utwórz nową bazę")
    sub.add_parser("agents", help="Lista agentów")
    sub.add_parser("register-agents", help="Uzupełnij rejestr agentów w istniejącej bazie")
    sub.add_parser("list", help="Lista zadań")
    add = sub.add_parser("add", help="Dodaj zadanie")
    add.add_argument("--name", required=True)
    add.add_argument("--description", default="")
    add.add_argument("--agent", choices=AGENTS, required=True)
    status = sub.add_parser("status", help="Zmień status ręcznie")
    status.add_argument("id")
    status.add_argument("value", choices=STATUSES)
    result = sub.add_parser("result", help="Zapisz wynik agenta ręcznie")
    result.add_argument("id")
    result.add_argument("--summary", required=True)
    outcome = result.add_mutually_exclusive_group(required=True)
    outcome.add_argument("--success", action="store_true")
    outcome.add_argument("--failure", action="store_true")
    history = sub.add_parser("history", help="Pokaż historię zadania")
    history.add_argument("id")
    run = sub.add_parser("run-codex", help="Uruchom zadanie Codex w trybie read-only")
    run.add_argument("id")
    run.add_argument("--timeout", type=int, default=300, help="Limit czasu w sekundach")
    agy = sub.add_parser("run-antigravity", help="Uruchom Antigravity w trybie plan i sandbox")
    agy.add_argument("id")
    agy.add_argument("--model", default=DEFAULT_MODEL)
    agy.add_argument("--timeout", type=int, default=300, help="Limit czasu w sekundach")
    args = parser.parse_args(argv)
    store = Store(args.db)
    try:
        if args.command == "init":
            store.initialize()
            print("Utworzono bazę:", store.path)
        elif args.command == "agents":
            print(json.dumps(store.agents(), ensure_ascii=False, indent=2))
        elif args.command == "register-agents":
            store.register_agents()
            print("Uzupełniono rejestr agentów.")
        elif args.command == "list":
            print(json.dumps(store.list_tasks(), ensure_ascii=False, indent=2))
        elif args.command == "add":
            print(store.add_task(args.name, args.description, args.agent))
        elif args.command == "status":
            store.set_status(args.id, args.value)
            print("Zapisano status.")
        elif args.command == "result":
            store.record_result(args.id, args.summary, args.success)
            print("Zapisano wynik.")
        elif args.command == "history":
            print(json.dumps(store.history(args.id), ensure_ascii=False, indent=2))
        elif args.command == "run-codex":
            adapter = CodexAdapter(Path(__file__).resolve().parent.parent, args.timeout)
            task = store.claim_task(args.id, "Codex")
            try:
                result = adapter.execute(task)
            except KeyboardInterrupt:
                result = AgentResult("Przerwano wykonanie.", False, {"reason": "interrupted"})
            except Exception:
                result = AgentResult("Nieoczekiwany błąd adaptera.", False,
                                     {"reason": "adapter_error"})
            store.finish_execution(args.id, result)
            print(result.summary)
            return 0 if result.successful else 1
        elif args.command == "run-antigravity":
            adapter = AntigravityAdapter(Path(__file__).resolve().parent.parent,
                                         model=args.model, timeout=args.timeout)
            task = store.claim_task(args.id, "Antigravity")
            try:
                result = adapter.execute(task)
            except KeyboardInterrupt:
                result = AgentResult("Przerwano wykonanie.", False, {"reason": "interrupted"})
            except Exception:
                result = AgentResult("Nieoczekiwany błąd adaptera.", False,
                                     {"reason": "adapter_error"})
            store.finish_execution(args.id, result, agent="Antigravity")
            print(result.summary)
            return 0 if result.successful else 1
    except (ValueError, OSError, sqlite3.Error) as exc:
        print("Błąd:", exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
