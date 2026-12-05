# Створити кубик лише промптом

Цей приклад створює нативний FreeCAD solid без ручного написання Python.

## Передумови

- Bridge має стан `Running`;
- AI client підключений до MCP `walter`;
- у FreeCAD створено пустий document;
- Sketch або Task Panel не перебуває у edit mode.

## Крок 1 — створіть пустий документ

У FreeCAD:

1. натисніть **File → New**;
2. залиште документ активним;
3. за бажанням одразу збережіть його як `.FCStd`.

## Крок 2 — надішліть промпт

Скопіюйте:

```text
Inspect the active FreeCAD document before writing.
Create one native parametric cube with:
- length: 20 mm,
- width: 20 mm,
- height: 20 mm,
- body name: Body,
- feature name: Cube.

Preserve all existing user edits.
Use the latest state_revision.
Do not use execute_freecad_python and do not create a dumb solid.
After creation, recompute, audit the geometry, and report:
- body and feature Name/Label,
- state_revision before and after,
- solid_count,
- bounding dimensions,
- BOP validity.
```

Цей промпт достатній для створення кубика. User не має вказувати внутрішній
виклик MCP — AI визначить, що потрібні інспекція, `create_box` та аудит.

## Крок 3 — що має статися

AI виконає послідовність:

1. `bridge_hello` — перевірка bridge і protocol;
2. `inspect_document` — отримання активного документа та revision;
3. `create_box` — створення `PartDesign::Body` і
   `PartDesign::AdditiveBox`;
4. `doc.recompute()` на Qt main thread;
5. `audit_geometry` — перевірка valid solid та розмірів;
6. `inspect_document` — перевірка результату.

У FreeCAD з’являться:

- Body;
- Cube;
- живий solid 20 × 20 × 20 mm.

## Крок 4 — перевірте результат

У viewport:

1. натисніть кнопку fit-all, якщо кубик не видно;
2. перевірте `Body` та `Cube` у document tree;
3. відкрийте properties `Cube`;
4. переконайтесь, що `Length`, `Width`, `Height` дорівнюють 20 mm.

Відповідь AI має містити:

```text
body: Body
feature: Cube
dimensions: 20 × 20 × 20 mm
solid_count: 1
geometry_valid: true
```

## Крок 5 — скасуйте або залиште зміни

Один раз натисніть `Ctrl+Z`:

- видалиться весь cube operation як одна transaction;
- модель повернеться до попереднього стану.

Натисніть `Ctrl+Y`, щоб відновити кубик.

## Варіанти промпту

Прямокутний блок:

```text
Inspect the active document, then create a native PartDesign box named Block
inside Body. Dimensions: 40 mm x 25 mm x 12 mm. Audit one valid solid.
```

Іменований кубик:

```text
Create a 30 mm cube with label "Calibration Cube".
Use internal object name CalibrationCube and do not touch existing objects.
```

Змінити наявний кубик:

```text
Inspect the document. Resize Cube to 50 x 30 x 15 mm using native properties.
Use the latest revision, preserve all other objects, audit the solid, and report
the before/after dimensions.
```

## Важливо

Не перезапускайте FreeCAD після AI-зміни. Активний документ у пам’яті є source
of truth. Новий launch, перезапуск або повторне відкриття `.FCStd` не потрібні.
