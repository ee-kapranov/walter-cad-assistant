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

## FDM-сценарій: термо-вставки → перерізи STL/3MF → OrcaSlicer

1. Перевірте рекомендації через `search_engineering_knowledge` із фільтром
   `kind="golden_recipe"`.
2. Додайте кріплення нативно через `walter_tools/`:
   - `fdm_insert_boss` — бобышки під термо-вставки (M2–M6, профілі `ruthex` / `cnc_kitchen` / `voron` / `press_fit`);
   - `captive_nut_pocket` — кишені під гайки DIN 934 / DIN 562 з `sacrificial_bridge_mm`;
   - `parametric_helix_thread` — друкована різьба (для кроку ≥ 1.25 мм при соплі 0.4 мм).
3. Експортуйте STL/3MF і перевірте перерізи через `stl_slice_inspector` (мінімальна товщина стінок, замкненість контурів).
4. Запустіть `orca_slice_check` для реальної перевірки шарів і G-code у OrcaSlicer.

## Скелетна збірка (`00_master → 01_parts → 03_assemblies`)

1. Тримайте базові розміри й `Datum`/LCS у `00_master`, окремі деталі в `01_parts`, а збірку в `03_assemblies`.
2. Для безпечної заміни компонента використовуйте `add_assembly_component(..., replace_link_name="<Link>", strict_joints=True)`.
3. Після змін запустіть `assembly_skeleton_audit` і `assembly_clearance_matrix` для перевірки прив'язок і класів зазорів.

## Обмеження евристик

- **`stl_slice_inspector`:** міряє 2D-товщину в площині перерізу (похилі стінки під кутом θ до осі Z здаються товстішими у $1/\cos\theta$ разів); не замінює `BOPCheck`, `audit_dfm` та реальний G-code слайсер (OrcaSlicer).
- **`audit_dfm` (FDM):** перевірка тонких стінок працює на опозитних планарних гранях і не покриває довільні B-Spline/органічні поверхні (для них обов'язкова комбінація `stl_slice_inspector` + OrcaSlicer).
- **Друковані різьби (`parametric_helix_thread`):** надійні для FDM при кроці ≥ 1.25 мм (сопло 0.4 мм); для M2–M5 у функціональних деталях рекомендовано термо-вставки (`fdm_insert_boss`) або гайкові кишені (`captive_nut_pocket`).
- **Заміна компонентів збірки (`replace_link_name`):** гарантовано зберігає `Joint` лише за збереження топології/імен опорних граней (або при прив'язці до `Datum`/LCS зі скелета); при радикальній зміні форми деталі `strict_joints=True` чесно відкотить транзакцію і покаже список зламаних шарнірів.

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
