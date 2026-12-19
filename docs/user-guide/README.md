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
- зберігає підтверджені інженерні рішення у project-local
  `.walter/project_memory.json` та generated `.walter/MEMORY.md`, які можна
  переносити разом із CAD-проєктом
  між різними AI-агентами, моделями та інженерами.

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
7. На початку продовженої або багатокрокової задачі AI має викликати
   `get_project_memory`. У цей файл записуються лише підтверджені durable
   рішення через `append_project_memory`.
8. Перед записом AI має показати exact `project_memory_path`, запитати, чи цей
   шлях правильний, і повторити `append_project_memory` з `confirmation_token`
   лише після явного підтвердження.

Project memory не є копією моделі та не замінює live FreeCAD DAG. Не записуйте
туди secrets, credentials, transient chat history або geometry. За явної
потреби шлях до проєкту можна задати змінною середовища
`WALTER_PROJECT_ROOT`. Якщо файл ще не існує в існуючому проєкті, перший
виклик `get_project_memory` не створює файл: він повертає `exists=false`.
Файл створюється лише після другого виклику `append_project_memory` із
підтвердженим шляхом та durable рішенням.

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
