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
- окремий live-статус агента: `AI agent: Working — ...`, поки W.A.L.T.E.R.
  виконує queued/running MCP-запит, або `AI agent: Ready` після завершення;
- останні AI-зміни та те, чи можна повернути кожну одним `Ctrl+Z`;
- кнопку **Connect AI**.

Bridge, AI CLI і реєстрація MCP налаштовуються однією кнопкою. Розширені
параметри Port та command залишаються в **W.A.L.T.E.R. → AI Connection
Settings...**.

Якщо Bridge має стан `Stopped`, натисніть **Start**.

## 5. Підключіть AI

У док-панелі натисніть **Connect AI** один раз. W.A.L.T.E.R. автоматично:

1. запускає Bridge;
2. визначає встановлений `copilot`, `agy`, `claude`, `gemini` або `codex`;
3. додає або оновлює MCP-сервер `walter` і, якщо знайдено `oscar-mcp`,
   сервер `oscar`;
4. відкриває свіжу AI CLI-сесію.

Повторне натискання безпечно оновлює реєстрацію. Користувач не копіює і не
редагує JSON та не виконує MCP-команди вручну. Якщо CLI не знайдено, панель
показує явну помилку і не відкриває порожній terminal.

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

Для photo-to-part workflow доступний повний handoff з `oscar` MCP:

1. OSCAR виконує `ingest_photo_set`, `calibrate_plane`,
   `extract_part_features`, за потреби `inspect_feature_crop`, та
   `update_part_context`;
2. W.A.L.T.E.R. створює calibrated reference через `attach_reference_image`;
3. модель будується тільки native parametric tools;
4. `capture_viewport` викликається з `output_dir`, `views=["top"]`,
   `display_mode="wireframe"`, `frame_object_name` повернутого reference object
   та відповідною resolution;
5. повернутий `output_path` передається OSCAR у `compare_cad_to_photo`.

Workflow завершений лише коли OSCAR повертає `passed=true`.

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

Для точних read-only запитів використовуйте MCP tools замість локальних
Python/shell парсерів:

- `query_document` — object/property/expression/shape query з pagination;
- `query_sub_elements` — `FaceN`/`EdgeN`/`VertexN`, geometry, normals, area,
  length та bounds для FEM/DFM/modeling references;
- `query_mcp_audit` — відфільтровані MCP/Bridge events;
- `get_mcp_result` — bounded structured result попереднього Bridge call за
  `result_id`, `trace_id` або `bridge_request_id`;
- `query_project_memory` — підтверджені durable project decisions за category,
  timestamp і текстом.

Export, save, project-memory append та mutating CAD tools мають MCP approval
metadata. Агент не повинен генерувати Python для обходу відсутнього typed query:
він має повідомити про відсутню capability.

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

### Локальна діагностика та оновлення

```bash
walter doctor              # або: walter mcp doctor
walter update --check      # перевірка без змін (skills, registry sha256, FTS5, --toolsets local <= 16)
walter update              # оновити editable MCP, скіли, addon links і конфіги клієнтів
```

Для LM Studio 0.4+ (100% локально) налаштуйте компактний профіль із 16
інструментів:

```bash
walter mcp configure lmstudio --toolsets local
# або через uvx:
walter mcp configure lmstudio --use-uvx --toolsets local
```

`walter update` автоматично зберігає параметри `uvx` і `--toolsets`, якщо вони
вже записані в `~/.lmstudio/mcp.json`.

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
