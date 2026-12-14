# Работа с проектом помпы

Нужны Python 3.11–3.12, зависимости scripts/requirements.txt и Sculta 0.4.7. Установка в отдельное окружение через python -m pip install -r scripts/requirements.txt. Пакет cadquery-ocp-novtk нужен только для аудита STEP, его можно пропустить. CLI Sculta ищется по переменной SCULTA, затем в ~/.cache/sculta-loop/0.4.7/sculta.exe и PATH. В Windows вместо python scripts/loop.py можно вызывать & ./scripts/loop.ps1. Он выбирает SCULTA_PYTHON, встроенный Python рядом с Node либо python. Вне venv доступен локальный кэш %LOCALAPPDATA%/sculta-loop/deps-py312 для 3.12.

```sh
python scripts/loop.py init ../pump SC1000 series
python scripts/loop.py ref ../pump /path/photo.jpg
python scripts/loop.py build ../pump
python scripts/loop.py set ../pump pitch 72 design "Проверка межосевого расстояния"
python scripts/loop.py option ../pump rotation CW
python scripts/loop.py option ../pump settings.fluid.lpm 3
python scripts/loop.py build ../pump
python scripts/loop.py diff ../pump REV_A REV_B
```

init создаёт новый каталог. Режимы single, series, parallel и distro. Для варианта с тем же устройством скопируй assets/SC1000.json, замени name, размеры, допущения и формулы, передай путь вместо SC1000. Для новой кинематики отдельно адаптируй scripts/geometry.py и контрольные точки scripts/checks.py на копии. Команда profile DIR NEW.json сохраняет профиль без фотографий. library выводит каталог. envelope D5 DIR и envelope DDC DIR создают габаритные параллелепипеды по [VPP655](https://shop.alphacool.com/en/detail/index/sArticle/22717) и [DDC](https://www.ekwb.com/shop/EK-IM/EK-IM-3830046995513.pdf#page=6). Сверяй модификацию, крепление, разъёмы и зону кабеля отдельно.

Для фитинга сохрани fitting.json с `{"thread":"G1/4","depth":7,"insertion":5,"od":19}` и выполни `python scripts/loop.py option ../pump settings.fitting '@fitting.json'`, затем build. [Примеры уплотнений и резьб](fit.md).

## Возобновление

- project.json содержит настройки, базу, формулы, ссылки на снимки. measurements.json хранит user и cad. assumptions.json хранит photo, assumed и design. В set указывай имя, значение, источник и пояснение. Допустимы точка и запятая. Формулы с именами, скобками, + - * / пересчитываются при записи и сборке в resolved.json.
- ref копирует файл в references и записывает SHA-256. В components находится копия каталога. Профиль проекта определяет геометрию. Нестандартную резьбу задавай через fitting.custom.
- revisions/ID/snapshot.json фиксирует входы и результаты формул. Для возврата используй снимок как исходник нового проекта после удаления полей resolved и change. latest.json указывает на последнюю попытку сборки. После set или option повтори build. Для визуального сравнения в diff бери ID двух сборок из exports. Для других ревизий доступна таблица изменений.
- Результаты лежат в exports/ID, схемы в drawings, отчёты в validation. Передавай папку проекта целиком вместе с OBJ. Входные JSON редактируют геометрию, файлы Sculta задают сцены. Изменения в OBJ не переносятся при пересборке.
- В option объект или массив можно передать как @путь_к_JSON. В PowerShell заключи такой аргумент в одинарные кавычки. Для тестов запусти selftest. Код завершения 0 означает успех, 1 — отклонение проверкой, 2 — ошибку входа или выполнения.
