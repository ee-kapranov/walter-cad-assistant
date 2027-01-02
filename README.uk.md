[English](README.md) | [Українська](README.uk.md)

<div align="center">

# W.A.L.T.E.R.

**Workbench Assistant for Live Topology, Engineering & Review**

**Engineer-first · AI Assistant · Live FreeCAD**

[![Made in Ukraine](https://img.shields.io/badge/Зроблено%20в-Україні-0057b7)](#12-license-і-обмеження)
[![FreeCAD](https://img.shields.io/badge/FreeCAD-1.1%2B-5c9dbe)](#7-поточні-межі-і-перевірена-база)
[![Version](https://img.shields.io/badge/Release-v0.6.0-blue)](#7-поточні-межі-і-перевірена-база)
[![Local](https://img.shields.io/badge/100%25-Local-2f7d32)](#8-модель-безпеки)
[![Source-Available](https://img.shields.io/badge/Source--Available-License-795548)](#12-license-і-обмеження)

</div>

## 1. Огляд

W.A.L.T.E.R. об'єднує AI MCP-клієнт із живим документом FreeCAD. Інженер керує проєктом і технологічним наміром; ШІ асистує в перевірці, моделюванні та внесенні змін; живий DAG FreeCAD у пам'яті залишається єдиним джерелом стану моделі.

Кожна структурна зміна створюється нативно та параметрично, виконується в головному Qt-потоці FreeCAD, оформлюється як атомарна транзакція й одразу відображається у живому viewport.

### Демо

<!-- Замініть цей слот реальним GIF або MP4 із локальної сесії W.A.L.T.E.R. -->

> Тут буде реальний запис спільної роботи: ШІ перевіряє живий DAG, інженер вносить ручну правку, а наступна AI-операція прив'язується до оновленого `state_revision` і повністю відкатується через Ctrl+Z.

## 2. Можливості

- **Live Co-Editing:** читання, зміни та повторна перевірка активного нативного документа без перезапуску й зовнішньої регенерації геометрії.
- **Атомарний відкат:** транзакції `WALTER:` підтримують однокрокове `Ctrl+Z`; `BUSY_IN_EDIT_MODE` захищає відкритий Sketch або Task Panel.
- **Native Parametric Trees:** `PartDesign::Body`, `App::VarSet`, `Sketcher::SketchObject`, DatumPlanes, Pad, Pocket, Revolution, Pattern, Fillet і Chamfer із `DoF = 0`.
- **DFM і перевірки геометрії:** перевірка BOP, інтерференція з порогом об'єму, FDM, SheetMetal і CNC-аудит явної геометрії з точним виділенням `FaceN`/`EdgeN`.
- **Native FEM:** лінійний статичний і модальний аналіз через Gmsh і CalculiX із структурованими метриками й опційною stress heatmap.
- **Перевірені експорти:** round-trip перевірка STEP, 3MF, STL і face-normal DXF; нативні TechDraw-сторінки; детермінований `.fcstd.snapshot.json`.
- **Assembly і SheetMetal:** нативні Assembly components і joints, а також необов'язкові SheetMetal base wall, bend і unfold.
- **`walter_tools/`:** пошукові й hot-reloadable інструменти з JSON Schema, AST-гейтом і нативними headless-тестами.

## 3. Швидкий запуск

### Вимоги

- рекомендовано FreeCAD **1.1+**; перевірена база — FreeCAD 1.1.1;
- Python **3.10+**;
- [`uv`](https://docs.astral.sh/uv/) для MCP-середовища;
- один із підтримуваних локальних AI CLI.

### 1. Клонування та середовище

```bash
git clone https://github.com/ee-kapranov/walter-cad-assistant.git
cd walter-cad-assistant
uv sync
```

Для розробки та тестів:

```bash
uv sync --extra dev
```

### 2. Встановлення workbench

```bash
python3 scripts/install_addon.py --status
python3 scripts/install_addon.py
```

Після встановлення `WalterBridge` перезапустіть FreeCAD.

<details>
<summary>Автономний Linux installer</summary>

```bash
./scripts/installers/install-walter-linux.sh /path/to/unpacked/bundle
```

Якщо bundle не передано, installer завантажить pinned `walter-cad-assistant-bundle.zip` і перевірить опублікований SHA-256:

```bash
WALTER_BUNDLE_SHA256="<published-sha256>" \
  ./scripts/installers/install-walter-linux.sh
```

</details>

<details>
<summary>Windows installer (експериментальний статус)</summary>

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File .\scripts\installers\install-walter-windows.ps1 `
  -BundlePath C:\path\to\unpacked\bundle
```

Для pinned download:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File .\scripts\installers\install-walter-windows.ps1 `
  -BundleSha256 "<published-sha256>"
```

</details>

### 3. Запуск bridge

1. Відкрийте або створіть `.FCStd`-документ у FreeCAD.
2. Активуйте workbench **W.A.L.T.E.R.**
3. У status bar має з'явитися:

   ```text
   W.A.L.T.E.R. bridge listening on 127.0.0.1:43871
   ```

Dock panel містить **Start W.A.L.T.E.R. Bridge**, **Stop W.A.L.T.E.R. Bridge**, **Launch AI CLI** і **Connect AI**.
Він відкривається автоматично під час запуску FreeCAD, щоб керування W.A.L.T.E.R. залишалися видимими між перемиканнями workbench.

### 4. Підключення AI-клієнта

Кнопка **Connect AI** знаходить встановлений локальний AI CLI, реєструє або оновлює `walter` stdio MCP-сервер і відкриває нову інтерактивну сесію.

<details>
<summary>Підтримувані AI CLI</summary>

Workbench визначає `copilot`, `agy`, `claude`, `gemini` і `codex`. Параметри port і command доступні в **W.A.L.T.E.R. → AI Connection Settings...**.

```text
walter mcp запускається через stdio
WALTER_BRIDGE_PORT може замінити стандартний port 43871
```

Під час нормальної роботи не запускайте `walter mcp` окремо: його запускає AI-клієнт.

</details>

#### LM Studio (100% офлайн / локальна LLM)

LM Studio 0.4+ може запускати W.A.L.T.E.R. повністю локально. Виконайте:

```bash
walter mcp configure lmstudio
```

або для `uvx`-запуску:

```bash
walter mcp configure lmstudio --use-uvx --toolsets local
```

Профіль `--toolsets local` експортує компактні **16 інструментів** для
надійного виклику інструментів локальними моделями (рекомендовано **Native Tool
Use** і контекстне вікно 16K–32K). Якщо `lms` CLI є в `PATH`, команда
`lms chat` працює безпосередньо у вбудованому PTY-терміналі FreeCAD.

### Оновлення та діагностика існуючої інсталяції

```bash
walter update
walter update --check
walter doctor
```

`walter update --check` і `walter doctor` перевіряють виконуваний файл MCP,
синхронізацію скілів, цілісність `source_sha256` у `walter_tools/registry.json`,
FTS5-індекс знань (`golden_recipes.json`), бюджет профілю `--toolsets local`
(`<= 16`) і попереджають про застарілий `.walter/project_memory.json`.
`walter update` зберігає існуючі налаштування `uvx` і `--toolsets` у
`~/.lmstudio/mcp.json`.

Деталі — у [посібнику з встановлення та підключення](docs/user-guide/01-install-and-connect.md).

## 4. Інженерний workflow

Нормальна робота тримає FreeCAD, AI-клієнт та інженера в одному живому контурі:

1. Відкрийте або збережіть нативний документ і перевірте live DAG.
2. Виділіть об'єкт, face або edge, що визначає інженерний намір.
3. Скористайтеся вбудованим PTY-терміналом або workflow prompt у dock panel.
4. Передайте поточний `state_revision` кожному mutating MCP-виклику.
5. Перевірте або проведіть audit результату; для повного відкоту натисніть звичайне FreeCAD `Ctrl+Z`.
6. Використайте 3-line handoff для короткої передачі контексту.

Перед структурними правками skill `walter-design-alignment` вимагає gate узгодження: мета, виділена геометрія, обмеження та спосіб перевірки. Для багатофайлових проєктів використовується схема `00_master → 01_parts → 03_assemblies`.

- [Live-editing workflow](docs/user-guide/03-live-edit-workflows.md)
- [Workflow prompts і handoff](docs/user-guide/README.md)
- [Багатофайлова parametric-архітектура](docs/adr/0038-hybrid-multi-file-parametric-projects.md)

## 5. Архітектура

```mermaid
flowchart LR
    E[Engineer] --> C[AI MCP Client]
    C -->|stdio MCP| M[walter_mcp]
    M -->|127.0.0.1:43871\nNDJSON JSON-RPC| B[walter_bridge]
    B -->|QTimer + atomic WALTER transaction| D[Live FreeCAD DAG]
    D --> V[Native FreeCAD viewport]
    V --> E
```

Bridge не дублює модель і передає зміни у Qt main thread FreeCAD. Він прив'язаний лише до loopback-інтерфейсу.

```text
walter_bridge/   FreeCAD workbench і in-process QTimer bridge
walter_mcp/      Thin stdio MCP proxy і loopback client
walter_tools/    Повторно використані native tools, AST gate, registry і tests
skills/          Інженерні workflow і manufacturing skills
tests/           Unit, headless, GUI і E2E verification
docs/adr/        Append-only журнал архітектурних рішень
```

## 6. MCP Tools і walter_tools/

| Категорія | Типові operations |
| --- | --- |
| Modeling | `create_body`, `create_varset`, `create_sketch`, `add_pad`, `add_pocket`, `add_revolution`, `add_pattern`, `add_dressup` |
| Inspection | `inspect_document`, `query_document`, `query_sub_elements`, `get_selection`, `capture_viewport` |
| Audit і DFM | `audit_geometry`, `audit_dfm`, `get_workbench_capabilities`, `get_fem_capabilities` |
| FEM | `run_fem_analysis` |
| Assembly і SheetMetal | `create_assembly`, `add_assembly_component`, `add_assembly_joint`, `add_sheetmetal_base_wall`, `add_sheetmetal_bend`, `unfold_sheetmetal` |
| Export | `export_manufacturing`, `export_semantic_snapshot`, `create_techdraw_page`, `save_document_as`, `open_document`, `activate_document` |
| Tools і memory | `search_reusable_tools`, `run_reusable_tool`, `get_project_memory`, `append_project_memory`, `query_project_memory` |

<details>
<summary>Повний каталог MCP tools</summary>

```text
save_document_as, open_document, activate_document
get_request_status, get_mcp_audit_summary, query_mcp_audit, get_mcp_result
get_project_memory, query_project_memory, append_project_memory
get_workbench_capabilities, get_fem_capabilities
inspect_document, query_document, query_sub_elements
run_fem_analysis, audit_geometry, audit_dfm
export_manufacturing, export_semantic_snapshot, create_techdraw_page
get_selection, capture_viewport
create_box, resize_box, create_body, attach_reference_image
create_varset, set_parameter, set_object_property
create_sketch, add_sketch_geometry_and_constraints, add_datum_plane
add_pad, add_pocket, add_revolution, add_pattern, add_dressup
add_countersunk_hole_pattern
create_assembly, add_assembly_component, add_assembly_joint
add_sheetmetal_base_wall, add_sheetmetal_bend, unfold_sheetmetal
execute_freecad_python
cleanup_model_tree
search_reusable_tools, run_reusable_tool
```

</details>

W.A.L.T.E.R. **v0.6.0** експонує **76 MCP tools** (**16 інструментів** у
компактному профілі `--toolsets local` для LM Studio 0.4+), а поточний registry
містить **15 passing reusable `walter_tools/`** для modeling, analysis і export.
Перед одноразовим `execute_freecad_python` спочатку шукайте reusable tools.
Hot reload працює в запущеному процесі FreeCAD. Promotion потребує valid JSON
Schema, AST-перевірки та passing native `freecadcmd` або Flatpak FreeCAD test із
прив'язкою до source hash.

| Категорія | Модулі `walter_tools/` |
| --- | --- |
| Modeling (6) | `cantilever_snap_fit`, `bolt_pattern_holes`, `enclosure_lip_and_groove`, `fdm_insert_boss`, `captive_nut_pocket`, `parametric_helix_thread` |
| Analysis (6) | `wall_thickness_analyzer`, `assembly_clearance_matrix`, `assembly_skeleton_audit`, `mesh_section_inspector`, `mesh_to_brep_deviation`, `stl_slice_inspector` |
| Export (3) | `verified_dxf_sheet_export`, `orca_slice_check`, `blender_render` |

## 7. Поточні межі і перевірена база

W.A.L.T.E.R. **v0.6.0** локально перевірено на FreeCAD 26.3.0 (revision 49480)
через `./scripts/verify_local.sh --summary` та локальний CAD-бенчмарк
(`scripts/run_cad_evals.py`, `BM-01`..`BM-08` 8/8 PASS). Перевірена база
включає:

- pure Python unit tests, Ruff і append-only ADR enforcement;
- native headless FreeCAD і `walter_tools/` tests;
- 13 live GUI smoke і E2E-сценаріїв (включно з ізольованим відновленням `qa_ortho` / `qa_assembly_section`);
- детерміновану діагностику через `walter doctor` і `walter update --check`;
- opt-in експорт траєкторій (`walter trajectory export --verified-only`, вимкнено за замовчуванням).

Межі поточного scope:

- FEM обмежено лінійним статичним і модальним аналізом; нелінійний contact, heat і fatigue не реалізовані;
- FDM, SheetMetal і CNC DFM — інженерні евристики, а не CAM-симуляція чи сертифікація;
- CNC використовує явну геометрію й straight-segment sweeps; він не прогнозує довільний toolpath, controller motion чи multi-setup planning;
- Windows packaging і native verification мають експериментальний статус.

### Обмеження евристик

- **`stl_slice_inspector`:** міряє 2D-товщину в площині перерізу — похилі стінки під кутом θ до осі Z здаються товстішими у $1/\cos\theta$ разів. Не замінює `BOPCheck`, `audit_dfm` та реальний G-code слайсер (OrcaSlicer).
- **`audit_dfm` (FDM):** перевірка тонких стінок працює на опозитних планарних гранях і не покриває довільні B-Spline/органічні поверхні (для них обов'язкова комбінація `stl_slice_inspector` + OrcaSlicer).
- **Друковані різьби (`parametric_helix_thread`):** надійні для FDM при кроці ≥ 1.25 мм (сопло 0.4 мм); для M2–M5 у функціональних деталях Golden Recipes рекомендують термо-вставки (`fdm_insert_boss`) або гайкові кишені (`captive_nut_pocket`).
- **Заміна компонентів збірки (`replace_link_name`):** гарантовано зберігає `Joint` лише за збереження топології/імен опорних граней (або при прив'язці до `Datum`/LCS зі скелета); при радикальній зміні форми деталі `strict_joints=True` чесно відкотить транзакцію і покаже список зламаних шарнірів.

## 8. Модель безпеки

W.A.L.T.E.R. орієнтований на локальну роботу:

- bridge прослуховує лише `127.0.0.1:43871`;
- FreeCAD і MCP-клієнт мають працювати на одному host;
- телеметрія й хмарні сервіси не потрібні;
- канонічна project memory зберігається в `walter_docs/project_memory.json`
  поруч з активним CAD-проєктом; перед записом W.A.L.T.E.R. запитує
  підтвердження exact path, а MCP audit лишається локально на host
  (`walter doctor` попереджає про застарілий `.walter/project_memory.json`);
- mutating calls потребують актуального `state_revision` і блокуються в modal edit mode;
- невизначені mutating requests не повторюються автоматично.

AST-гейт у `walter_tools/` — це source policy, що блокує небезпечні конструкції та вимагає native test evidence. Це не OS-пісочниця і не заміна ізоляції процесу.

Репозиторій не використовує GitHub Actions для перевірки релізів.

## 9. Перевірка інженерного workflow

Повний локальний verification matrix:

```bash
uv sync --extra dev
./scripts/verify_local.sh
```

Фокусовані перевірки:

```bash
.venv/bin/pytest -q tests/unit/
.venv/bin/ruff check walter_bridge walter_mcp walter_tools tests scripts
```

Staged pre-commit hook знаходиться в `.githooks/pre-commit`.

## 10. Development і ADR

Перед змінами в репозиторії прочитайте [AGENTS.md](AGENTS.md). Архітектура та інженерні інваріанти описані в:

- [Engineering plan](docs/PLAN.md)
- [Architecture Decision Records](docs/adr/README.md)

ADR-файли з `0001` і далі є append-only: нові рішення супроводжують старі як superseding decisions, а не переписують історичні рядки. Для рутинних bug fix новий ADR не потрібен.

Посібник користувача підтримується в [docs/user-guide/README.md](docs/user-guide/README.md).

## 11. Engineering Notice і Disclaimer

W.A.L.T.E.R. — асистивний AI-інструмент для CAD-workflow. Ймовірнісні результати, geometry, DFM-евристики, FEM-results і exported files не є сертифікованими інженерними deliverables.

Незалежний кваліфікований інженер має перевірити модель і всі виробничі або критичні рішення перед прототипуванням чи production. W.A.L.T.E.R. не призначено для несертифікованих критичних систем.

Програмне забезпечення постачається **«AS IS»**, без warranties про придатність для конкретної інженерної, manufacturing чи safety-мети.

## 12. License і обмеження

W.A.L.T.E.R. є **Source-Available** і поширюється за **W.A.L.T.E.R. Source-Available License 1.0 (Apache-2.0 Derived)**.

License містить територіальні й sanctions-обмеження для Російської Федерації, Республіки Білорусь, Ісламської Республіки Іран, Корейської Народно-Демократичної Республіки та осіб чи entities, внесених до relevant NSDC, OFAC, EU або UK sanctions lists.

- [LICENSE.md](LICENSE.md)
- [Copyright і source](https://github.com/ee-kapranov/walter-cad-assistant)

<div align="center">

**Engineered & Made in Ukraine**

</div>
