# Типові проблеми

## `Bridge: Stopped`

1. Виберіть W.A.L.T.E.R. workbench.
2. Натисніть **Start** у док-панелі.
3. Для перевірки Port відкрийте **W.A.L.T.E.R. → AI Connection Settings...**.

Якщо port зайнятий другим FreeCAD:

1. відкрийте **W.A.L.T.E.R. → AI Connection Settings...**;
2. змініть Port і натисніть
   **Save and Connect AI**;
3. використовуйте свіжий AI CLI terminal, який відкрила кнопка.

## `BUSY_IN_EDIT_MODE`

FreeCAD відкрив Sketch або Task Panel у modal edit mode (пасивне редагування
`AssemblyGui::ViewProviderAssembly` без відкритого Task Dialog НЕ блокує мутації).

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

1. Відкрийте **W.A.L.T.E.R. → AI Connection Settings...**.
2. Виберіть `copilot` або `agy`.
3. Або введіть повну command name/custom path.
4. Натисніть Enter.
5. Натисніть **Save and Connect AI**.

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

1. Закрийте стару AI CLI-сесію.
2. Натисніть **Connect AI** у док-панелі.
3. Зачекайте запуск нового terminal.
4. Продовжуйте роботу лише у свіжій AI CLI-сесії.
5. Якщо панель показує unsupported command, виберіть `copilot`, `agy`,
   `claude`, `gemini` або `codex`.
6. Якщо ви щойно підключили `oscar`, але tools не видно в старому чаті,
   перезапустіть AI CLI-сесію: нові MCP tools зазвичай підхоплюються на старті.

Не запускайте `walter-mcp` вручну під час звичайної роботи: AI client має
запускати його як stdio process.

## Перевірка того, що саме викликав AI

Попросіть AI викликати `get_mcp_audit_summary`. Перевірте:

- `event_counts["mcp_tool_call"]` — скільки tool calls прийшов MCP-сервер;
- `event_counts["bridge_call"]` — скільки frames дійшло до FreeCAD Bridge;
- `status`, `method`, `duration_ms`, `error_code`;
- `observability.external_ai_file_reads`, який має значення
  `not_observable_by_mcp_server`.

Локальний JSONL-файл:

```bash
tail -n 50 ~/.local/state/walter-cad/mcp-audit.jsonl
```

Якщо tool call є в log, а bridge call немає, проблема до socket boundary:
найчастіше schema validation або недоступний Bridge. Якщо bridge call має
`error`, перевірте `error_code` замість повторювати mutation.

Пряме читання `.FCStd` або repository file через окремий AI CLI/IDE file tool не
потрапляє до цього log. Для повного desktop/process audit потрібні hooks самого
AI client або OS-level tracing.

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

## У дереві залишилися reference/temporary objects

Не просіть AI обходити sandbox через `execute_freecad_python` для `removeObject`
або `ViewObject.Visibility`. Ці прямі атрибути навмисно заблоковані.

Натомість попросіть AI:

1. повторно виконати `inspect_document`;
2. визначити точні внутрішні `Name`;
3. викликати `cleanup_model_tree` з актуальним `expected_revision`;
4. передати reference/DatumPlane objects у `hide_object_names`, а підтверджені
   одноразові helper objects — у `delete_object_names`.

Операція виконується як одна undoable FreeCAD transaction. Вона відхилиться до
зміни, якщо будь-яка назва відсутня або один object вказаний одночасно для hide
і delete.

## `PartialDoc` (частково завантажений документ)

Коли збірка відкриває пов'язаний `.FCStd` у режимі `PartialDoc`, його об'єкти не
мають повної редагованої геометрії. W.A.L.T.E.R. автоматично виявляє такі
документи й виконує промоцію in-place (`openDocument`) під час безпечної заміни
компонента (`replace_link_name`) або блокує запис із чітким повідомленням до
повного відкриття документа.

## `Helix` BOP / OCCT seam-ребро

`PartDesign::AdditiveHelix` і `SubtractiveHelix` можуть падати на `BOPCheck`,
якщо витки стикаються без зазору (`turn_gap_mm = 0`) або стартовий фазовий кут
лежить на `0°/180°` (seam-ребро OCCT). Використовуйте `parametric_helix_thread`:
він автоматично забезпечує `turn_gap_mm >= 0.04 mm` і зсуває фазу старту від
`0°/180°` (за замовчуванням `15°`).

## Застарілий `.walter/project_memory.json`

У `v0.6.0` канонічна пам'ять проєкту зберігається в
`walter_docs/project_memory.json` поруч із `.FCStd`. Якщо `walter doctor` або
`walter update --check` виводить `WARN: Legacy project memory`, перенесіть
потрібні записи до `walter_docs/project_memory.json` і видаліть старий
`.walter/project_memory.json`.

## Швидка локальна перевірка

```bash
walter doctor
walter update --check
python3 scripts/install_addon.py --status
.venv/bin/pytest -q tests/unit/
./scripts/verify_local.sh --summary
```

Якщо остання команда не проходить, не вважайте launch конфігурацію production-ready.
