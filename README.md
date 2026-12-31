# LIFELY AI HQ

Lokalny fundament kontrolera zadań dla Codex, FreeBuff, Claude, Gemini i OpenHands. Wymaga Pythona 3.11 lub nowszego. Korzysta wyłącznie z biblioteki standardowej. Git służy do wersjonowania projektu. Opcjonalne polecenie run-codex uruchamia Codex CLI.

## Windows PowerShell

Przejdź do katalogu projektu.

```powershell
Set-Location 'C:\Users\arega\Desktop\Projects\LIFELY AI HQ'
python -B -m lifely_hq init
python -B -m lifely_hq agents
python -B -m lifely_hq add --name "Projekt widoku" --description "Przygotuj specyfikację" --agent Codex
python -B -m lifely_hq list
```

Polecenie `init` tworzy nową bazę `lifely.sqlite3` w bieżącym katalogu. Odmawia nadpisania istniejącej bazy. Pozostałe polecenia wymagają istniejącej bazy. Inną ścieżkę można wskazać przez `--db` przed nazwą polecenia.

Identyfikator zadania zwrócony przez `add` można wykorzystać w kolejnych poleceniach. Zastąp `ID_ZADANIA` rzeczywistym identyfikatorem.

```powershell
python -B -m lifely_hq status ID_ZADANIA RUNNING
python -B -m lifely_hq result ID_ZADANIA --summary "Specyfikacja gotowa" --success
python -B -m lifely_hq status ID_ZADANIA REVIEW
python -B -m lifely_hq history ID_ZADANIA
```

Statusy zmienia się ręcznie. Dostępne wartości to READY, RUNNING, REVIEW, DONE, BLOCKED i FAILED. Wynik nie zmienia automatycznie statusu. Każda zmiana statusu i każdy zapis wyniku trafiają do historii zadania.

## Codex CLI na Windows

Po świadomej decyzji o uruchomieniu zadania przypisanego do Codex ze statusem READY użyj poniższego polecenia. Zastąp ID_ZADANIA identyfikatorem istniejącego zadania.

```powershell
python -B -m lifely_hq run-codex ID_ZADANIA --timeout 300
python -B -m lifely_hq history ID_ZADANIA
```

Wymagany jest codex.cmd w PATH oraz logowanie ChatGPT rozpoznane w pliku auth.json. Adapter sprawdza konfigurację globalną i pliki .codex/config.toml w katalogu projektu oraz jego katalogach nadrzędnych. Odrzuca niestandardowych dostawców, adres openai_base_url, profile i konfigurację hooków. MCP i powiadomienia pozostają skonfigurowane. Sprawdź zaufanie do tych narzędzi przed uruchomieniem, ponieważ mogą wykonywać zewnętrzne polecenia. Nie zmieniaj ustawień bezpieczeństwa w celu obejścia odmowy adaptera.

Adapter uruchamia codex exec z --ephemeral, --sandbox read-only i --json. Treść zadania przekazuje przez stdin. Wyłącza podagentów i wybiera politykę on-request z recenzentem user. Tryb nieinteraktywny nie zapewnia dialogu zatwierdzania. Operacje wymagające zgody mogą się nie powieść. Kontroler nie podnosi uprawnień.

Wynik końcowy i metadane trafiają do historii. Sukces przenosi zadanie do REVIEW, błąd lub przerwanie do FAILED. Limit czasu wynosi domyślnie 300 sekund. Przy timeout lub Ctrl+C kontroler podejmuje próbę zakończenia procesu i jego potomków. Awaria kontrolera może pozostawić RUNNING, co wymaga ręcznej weryfikacji. Odpowiedź modelu może zawierać dane poufne, więc sprawdź treść zadania przed wysłaniem do Codex. Wywołanie może zużywać limit planu ChatGPT.

## Antigravity CLI na Windows

Zainstaluj CLI zgodnie z [dokumentacją Google](https://antigravity.google/docs/), a następnie zaloguj się interaktywnie poleceniem `agy` lub `agy login`. Kontroler szuka `%LOCALAPPDATA%\agy\bin\agy.exe`, a potem `agy.exe` w PATH. Domyślny model to `gemini-helium-high`. Dostępność modelu zależy od konta.

W istniejącej bazie można uzupełnić rejestr agentów bez usuwania zadań. Dodanie zadania dla Antigravity również dopisuje brakujący wpis.

```powershell
python -B -m lifely_hq register-agents
python -B -m lifely_hq add --name "Analiza projektu" --description "Przygotuj plan przeglądu kodu" --agent Antigravity
```

Po świadomej decyzji o uruchomieniu zastąp ID_ZADANIA identyfikatorem zadania w stanie READY.

```powershell
python -B -m lifely_hq run-antigravity ID_ZADANIA --model gemini-helium-high --timeout 300
python -B -m lifely_hq history ID_ZADANIA
```

Adapter używa `--sandbox --mode plan --output-format json`. Sukces przenosi zadanie do REVIEW, błędy do FAILED. Nie zatwierdza uprawnień automatycznie. Kontroler nie zmienia konfiguracji globalnej. Tryb plan i sandbox podlegają ograniczeniom CLI oraz jego konfiguracji. Przed uruchomieniem sprawdź zaufanie do narzędzi i ustawień agenta. Treść zadania jest przekazywana jako argument `--print` i może być widoczna na liście procesów systemu Windows. Nie umieszczaj w niej sekretów.

Format odpowiedzi opisuje [dokumentacja trybu headless](https://antigravity.google/docs/cli/headless/). Testy kontrolera symulują proces i nie uruchamiają Antigravity.

## Testy

```powershell
python -B -m unittest discover -s tests -v
```

Testy tworzą osobne bazy w katalogach tymczasowych i nie używają bazy projektu.

## Struktura

- `lifely_hq/store.py` obsługuje SQLite, zadania, agentów i zdarzenia.
- `lifely_hq/adapters.py` definiuje kontrakt przyszłego adaptera i wyniku.
- `lifely_hq/codex_adapter.py` obsługuje proces Codex i odpowiedź JSONL.
- `lifely_hq/antigravity_adapter.py` obsługuje proces Antigravity i odpowiedź JSON.
- `lifely_hq/__main__.py` udostępnia polecenia lokalne.
- `tests/` zawiera testy operacji podstawowych.

Daty są zapisywane w UTC. Baza i jej pliki pomocnicze są wyłączone z Git. Nie wpisuj sekretów do opisów ani wyników. Przyszłe adaptery powinny otrzymywać ograniczony kontekst zadania i zwracać wynik do kontrolera. Obecny kontrakt nie uruchamia procesów ani nie nadaje uprawnień.
