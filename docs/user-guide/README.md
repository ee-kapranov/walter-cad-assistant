# Посібник користувача W.A.L.T.E.R.

Цей посібник призначений для повсякденної роботи у FreeCAD. Він не вимагає
писати Python-код: ви керуєте W.A.L.T.E.R. звичайними промптами, а модель
залишається в активному документі FreeCAD.

## Швидкий маршрут

1. [Встановлення, перший запуск і підключення AI](./01-install-and-connect.md)
2. [Створити кубик лише промптом](./02-create-a-cube-with-a-prompt.md)
3. [Редагувати, перевіряти й скасовувати зміни](./03-live-edit-workflows.md)
4. [Типові проблеми та їх усунення](./04-troubleshooting.md)

## Що робить W.A.L.T.E.R.

- бачить активний FreeCAD-документ, об’єкти, параметри та виділення;
- створює нативні `PartDesign::Body`, параметри, ескізи, отвори, фаски,
  скруглення та інші parametric features;
- змінює реальну модель у пам’яті без перезапуску FreeCAD;
- кожну зміну виконує як окрему транзакцію, яку можна повернути одним `Ctrl+Z`;
- перевіряє geometry/DFM/FEM та виконує перевірені експорти.

## Головні правила

1. Завжди починайте сеанс із перевірки активного документа.
2. Для незбереженого документа скажіть AI, з яким об’єктом працювати.
3. Не тримайте Sketch або Task Panel у режимі редагування під час AI-зміни.
4. Перед зміною модель має бути повторно проінспектована, щоб AI використав
   актуальний `state_revision`.
5. Якщо AI повертає `REVISION_MISMATCH`, не повторюйте стару команду: спочатку
   попросіть повторну інспекцію.
6. Використовуйте звичайний FreeCAD Undo, а не закриття та повторне відкриття
   файлу.

## Хороший шаблон промпту

```text
Спочатку inspect active FreeCAD document and current selection.
Preserve all existing user edits.
Create/change only the requested native parametric geometry.
Use the latest state_revision for the mutation.
After the operation recompute, verify one valid solid and report:
- created/changed object names,
- state_revision before and after,
- geometry audit result.
```

Промпт може бути англійською або іншою мовою, але чіткі технічні умови вище
допомагають AI виконати безпечну live-операцію.
