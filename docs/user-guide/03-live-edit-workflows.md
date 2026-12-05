# Робота з live-документом

## Зміна розміру кубика

```text
Inspect Body/Cube in the active document.
Resize Cube to 45 x 30 x 18 mm.
Use the latest state_revision, audit the result, and preserve every other object.
```

Після відповіді:

- перевірте properties `Cube`;
- натисніть `Ctrl+Z`, якщо результат не потрібен;
- попросіть повторну інспекцію перед наступною зміною.

## Створення параметричного блоку

```text
Inspect the active document.
Create an App::VarSet named Parameters with Length=60 mm, Width=40 mm,
Height=10 mm.
Create a native PartDesign body and pad whose dimensions are driven by these
parameters. Report all expression bindings and verify one valid solid.
```

## Робота з виділеною геометрією

1. Виберіть об’єкт, face або edge у FreeCAD.
2. Надішліть:

```text
Inspect my current selection and identify its internal Name, Label, sub-element,
and provenance. Then explain what operation is safe on this selection.
```

Для зміни:

```text
Use the selected top face as support. Add a native fully constrained sketch
and create four M4 through-holes at the specified centers.
Do not attach to a generated Face unless necessary.
```

## Безпечне додавання feature

```text
Inspect the document and feature order.
Add the requested feature before existing fillets/chamfers when required.
Preserve the dress-up chain, recompute, verify one valid solid and BOPCheck,
and report dress-up sub-element mappings.
```

## Перевірка geometry

```text
Audit the selected objects for invalid BOP geometry, bounds, volume, and
interference. Do not mutate the document or change state_revision.
```

Audit є read-only: він не має змінювати geometry, camera, selection або Undo
history.

## Export

```text
Export Body to STEP at /absolute/output/path/body.step.
Perform round-trip verification and report bounding box and file hash.
```

Для DXF вкажіть конкретну planar face:

```text
Export Face6 of Plate to DXF in the exact face normal at 1:1 scale.
Verify 2D hole diameters and fail if verification exceeds 0.01 mm.
```

## Спільне редагування людини та AI

1. AI завершує операцію і показує `state_revision`.
2. Ви вручну змінюєте параметр, sketch або geometry.
3. Перед наступним AI-промптом попросіть повторно inspect document.
4. Якщо revision змінився, AI повинен використати нове значення.

Коректний наступний промпт:

```text
Re-inspect the live document because I changed it manually.
Do not assume the previous state_revision.
Then continue only if the requested target still has the same internal Name
and intended provenance.
```

## Як завершувати операцію

Після кожної помітної зміни просіть AI:

- report `state_revision`;
- inspect updated object;
- check valid solid / BOPCheck;
- keep the operation as one Undo transaction;
- state any warning instead of hiding it.
