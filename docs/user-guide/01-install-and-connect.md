# Встановлення та перший запуск

## 1. Підготуйте середовище

Потрібні:

- FreeCAD 1.0 або новіший;
- Python 3.10 або новіший;
- `uv`;
- один з AI CLI: `copilot`, `agy`, `claude`, `gemini` або `codex`;
- Linux terminal, доступний W.A.L.T.E.R. панелі.

## 2. Встановіть Python-залежності

У корені репозиторію:

```bash
cd /path/to/walter-cad-assistant
uv sync
```

Для розробки:

```bash
uv sync --extra dev
```

## 3. Встановіть addon у FreeCAD

Спочатку перевірте стан:

```bash
python3 scripts/install_addon.py --status
```

Встановіть symlink у знайдені AppImage і Flatpak каталоги:

```bash
python3 scripts/install_addon.py
```

На поточному Linux-комп’ютері типовий результат:

```text
~/.local/share/FreeCAD/v1-1/Mod/WalterBridge
~/.var/app/org.freecad.FreeCAD/data/FreeCAD/v1-1/Mod/WalterBridge
```

Якщо destination вже містить інший файл або symlink, інсталятор не замінює
його без явного:

```bash
python3 scripts/install_addon.py --force
```

Видалення встановленого symlink:

```bash
python3 scripts/install_addon.py --uninstall
```

## 4. Запустіть FreeCAD

1. Повністю закрийте попередню FreeCAD-сесію.
2. Відкрийте FreeCAD повторно.
3. У selector Workbench виберіть **W.A.L.T.E.R.**
4. Дочекайтесь док-панелі **W.A.L.T.E.R.**

Панель показує:

- стан Bridge;
- останні AI-зміни та те, чи можна повернути кожну одним `Ctrl+Z`;
- кнопку **Launch AI CLI**.

IP, Port, AI CLI і первинне налаштування MCP винесені в **W.A.L.T.E.R. → AI
Connection Settings...**.

Якщо Bridge має стан `Stopped`, натисніть **Start**.

## 5. Виберіть AI CLI

Відкрийте меню **W.A.L.T.E.R. → AI Connection Settings...**. У полі **AI
CLI**:

- виберіть встановлений `copilot`, `agy`, `claude`, `gemini` або `codex`;
- або вручну введіть власну команду, наприклад:

```text
copilot
agy
```

Завершіть введення клавішею `Enter`. Значення зберігається у FreeCAD.

W.A.L.T.E.R. перевіряє наявність executable до запуску. Якщо CLI не знайдено,
не відкривається порожній термінал: панель показує, яку команду слід встановити
або змінити.

## 6. Підключіть MCP

У діалозі **AI Connection Settings** натисніть **Set Up AI Connection** один
раз. W.A.L.T.E.R.:

1. за потреби запускає Bridge на вибраному Port;
2. виконує MCP-команду реєстрації для вибраного AI CLI;
3. запускає короткий prompt перевірки live-з’єднання;
4. завершує цю перевірну сесію та відкриває свіжу інтерактивну AI CLI-сесію.

Стара AI CLI-сесія не оновлює MCP-конфігурацію сама. Використовуйте новий
terminal, який W.A.L.T.E.R. відкрив після перевірки. Копіювати або редагувати
JSON вручну не потрібно.
Надалі запускайте вибраний AI CLI кнопкою **Launch AI CLI** у док-панелі.

MCP-сервер одразу передає агенту обов'язкове правило: працювати лише через
live W.A.L.T.E.R. tools. Агент не повинен розпаковувати `.FCStd`, запускати
shell/Python/`freecadcmd` або відкривати файл повторно для inspection чи зміни.
Якщо bridge недоступний, правильна поведінка — попросити запустити
W.A.L.T.E.R. у FreeCAD, а не обходити bridge.

Для lifecycle-операцій документів доступні окремі MCP tools:

- `save_document_as` зберігає поточний live DAG у новий `.FCStd` з
  `expected_revision`; перезапис цільового файлу вимагає явного
  `overwrite=true`;
- `open_document` відкриває існуючий `.FCStd` у тому самому процесі FreeCAD і
  робить його активним; якщо файл із таким canonical path уже відкритий,
  виконується лише активація. Relative filename розв’язується поруч із файлом
  поточного активного документа;
- `activate_document` перемикається на вже відкритий документ за internal
  `Name` без reload/close.

Обидві дії проходять Qt main-thread queue, request journal та MCP audit log.
Пряме копіювання або відкриття `.FCStd` через shell/Python залишається
забороненим. Якщо bridge healthy, AI має викликати ці tools, а не просити
користувача вручну натискати File → Open або перемикати вкладку.

### Як AI використовує MCP

Виклик має такий шлях:

1. AI CLI надсилає `tools/call` до stdio-процесу `walter-mcp`;
2. `walter-mcp` перевіряє arguments за strict Pydantic/JSON Schema;
3. `WalterClient` надсилає JSON-RPC запит лише на
   loopback Bridge `127.0.0.1:<port>`;
4. `BridgeDispatcher` переносить дію на Qt main thread через `QTimer`;
5. mutation виконується як одна atomic transaction, з `expected_revision`,
   `request_id` і `deadline_ms`;
6. структурований результат повертається назад AI CLI.

Це два різні рівні діагностики: MCP tool call показує, що запросив AI, а Bridge
call — що фактично надійшло до FreeCAD і з яким status завершилось. Події одного
tool call мають однаковий `trace_id`, включно з handshake/retry Bridge calls.

## 6.1 MCP debug/audit log

За замовчуванням `walter-mcp` додає події у:

```text
~/.local/state/walter-cad/mcp-audit.jsonl
```

У журналі є окремі типи:

- `mcp_request` — initialize, list та інші protocol requests;
- `mcp_tool_call` — назва tool, arguments, duration і outcome;
- `mcp_resource_read` — читання MCP resource/URI, якщо клієнт їх використовує;
- `bridge_call` — фактичний JSON-RPC frame до live FreeCAD bridge.

Файл локальний, append-only, має permission `0600` і ротується після 5 MiB у
`mcp-audit.jsonl.1`. Sensitive fields редагуються. Текст
`execute_freecad_python(code=...)` не записується цілком: зберігаються його
довжина та SHA-256. Великі image/data payloads також не копіюються у log.

Для короткого огляду попросіть AI:

```text
Call get_mcp_audit_summary with limit 50. Report which MCP tools and Bridge
methods were used, their status, duration, and any direct file-read limitation.
```

Інші корисні змінні середовища:

```bash
WALTER_AUDIT_LOG=/absolute/path/to/custom-audit.jsonl
WALTER_AUDIT_LOG=0
WALTER_AUDIT_MAX_BYTES=10485760
```

### Межа трекінгу прямих читань файлів

`walter-mcp` може спостерігати лише те, що проходить через MCP. Якщо AI CLI
окремо використовує власний `cat`, IDE file tool, shell/Python або читає `.FCStd`
напряму, цей action не проходить через `walter-mcp` і не з'явиться в його
журналі. Лог записує `resources/read`, але не імітує coverage для дій поза MCP.

Тому правильний спосіб аудиту live-моделі — вимагати роботу тільки через
W.A.L.T.E.R. MCP tools. Повне спостереження за зовнішніми file/shell tools
клієнта має налаштовуватись у самому AI CLI або його sandbox/hook/audit system.

## 7. Перевірте підключення

У AI client введіть:

```text
Connect to W.A.L.T.E.R. and inspect the active FreeCAD document.
Report bridge version, active document, object count, and state_revision.
```

Очікуваний результат:

- AI викликав `bridge_hello`;
- AI викликав `inspect_document`;
- повернуто версію protocol/bridge;
- показано активний документ;
- показано поточний `state_revision`.

Якщо результат відповідає цим пунктам, перший запуск завершено.
