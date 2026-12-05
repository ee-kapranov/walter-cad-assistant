# Типові проблеми

## `Bridge: Stopped`

1. Виберіть W.A.L.T.E.R. workbench.
2. Натисніть **Start** у док-панелі.
3. Перевірте, чи показано адресу `127.0.0.1:43871`.

Якщо port зайнятий другим FreeCAD:

1. змініть Port у панелі;
2. натисніть **Copy MCP Config**;
3. оновіть `WALTER_BRIDGE_PORT` у AI MCP config;
4. reconnect AI client.

## `BUSY_IN_EDIT_MODE`

FreeCAD відкрив Sketch або Task Panel у modal edit mode.

1. Завершіть або скасуйте поточне редагування у FreeCAD.
2. Поверніться до normal model view.
3. Попросіть AI повторно inspect document.
4. Повторіть mutation із новим `state_revision`.

W.A.L.T.E.R. не закриває ваш Task Panel примусово.

## `REVISION_MISMATCH`

Документ змінився після останнього inspect.

Введіть:

```text
Re-inspect the live document. I made a manual edit.
Use the new state_revision and confirm the target before retrying.
```

Не повторюйте стару операцію з попереднім `expected_revision`.

## AI CLI не запускається

1. Відкрийте поле **AI CLI** у W.A.L.T.E.R. панелі.
2. Виберіть `copilot` або `agy`.
3. Або введіть повну command name/custom path.
4. Натисніть Enter.
5. Повторіть **Launch AI CLI**.

Якщо executable відсутній, W.A.L.T.E.R. показує explicit error і не відкриває
порожній terminal.

Швидка перевірка в host terminal:

```bash
command -v copilot
command -v agy
copilot --version
agy --version
```

## MCP config не працює

1. Натисніть **Copy MCP Config** у FreeCAD-панелі.
2. Замініть/вставте конфігурацію у ваш AI client.
3. Перевірте absolute path до `.venv/bin/walter-mcp`.
4. Переконайтесь, що port у config збігається з панеллю.
5. Повністю reconnect/restart AI client.

Не запускайте `walter-mcp` вручну під час звичайної роботи: AI client має
запускати його як stdio process.

## `NO_ACTIVE_DOCUMENT`

У FreeCAD немає активного документа. Створіть або відкрийте `.FCStd`, а потім:

```text
Inspect the newly active document and report its state_revision.
```

## `RECOMPUTE_FAILED`

Операція не повинна бути прийнята як успішна.

1. Перевірте diagnostics failing objects.
2. Перевірте console warnings та sketch conflict indices.
3. Натисніть `Ctrl+Z`, якщо зміна залишилась після зовнішньої помилки.
4. Скажіть AI виправити input, не обходячи native solver.

## Кубик не видно

1. Виконайте **View → Fit All**.
2. Переконайтесь, що `Cube.Visibility = true`.
3. Перевірте, чи `Length`, `Width`, `Height` додатні.
4. Попросіть AI inspect document і geometry audit.

## Швидка локальна перевірка

```bash
python3 scripts/install_addon.py --status
.venv/bin/pytest -q tests/unit/
./scripts/verify_local.sh
```

Якщо остання команда не проходить, не вважайте launch конфігурацію production-ready.
