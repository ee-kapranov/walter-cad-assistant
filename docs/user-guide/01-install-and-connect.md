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
- адресу `127.0.0.1:<port>`;
- активний document та `state_revision`;
- стан edit mode;
- останні `WALTER:` транзакції;
- вибір AI CLI;
- **Copy MCP Config**;
- **Launch AI CLI**.

Якщо Bridge має стан `Stopped`, натисніть **Start**.

## 5. Виберіть AI CLI

У полі **AI CLI**:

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

Натисніть **Copy MCP Config** і вставте JSON у MCP-конфігурацію вашого AI
client. Це надійніше за ручне формування шляхів.

Приклад конфігурації:

```json
{
  "mcpServers": {
    "walter": {
      "command": "/absolute/path/to/walter-cad-assistant/.venv/bin/walter-mcp",
      "env": {
        "WALTER_BRIDGE_PORT": "43871"
      }
    }
  }
}
```

Після зміни MCP-конфігурації перезапустіть або reconnect AI client.
MCP-сервер одразу передає агенту обов'язкове правило: працювати лише через
live W.A.L.T.E.R. tools. Агент не повинен розпаковувати `.FCStd`, запускати
shell/Python/`freecadcmd` або відкривати файл повторно для inspection чи зміни.
Якщо bridge недоступний, правильна поведінка — попросити запустити
W.A.L.T.E.R. у FreeCAD, а не обходити bridge.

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
