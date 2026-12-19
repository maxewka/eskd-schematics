# ЕСКД · Электроника для Codex · 4.0

Вызов — `$eskd-schematics`. Можно попросить обычным языком, например «Оформи Э3 и ПЭ3 платы по ЕСКД, проверь соединения и приложи PDF» или «Построй АЧХ по ГОСТ для пояснительной записки по электронике». Навык рассчитан на автоматическое подключение только на пересечении электроники и требований ЕСКД или ГОСТ. В MagDisser это также закреплено в корневом AGENTS.md.

## Установка из GitHub

Из корня своего проекта выполните команду, если каталог навыка ещё не занят.

```sh
git clone https://github.com/maxewka/eskd-schematics.git .agents/skills/eskd-schematics
```

Для установки из ZIP распакуйте содержимое так, чтобы файл `SKILL.md` лежал непосредственно в `.agents/skills/eskd-schematics/`. Откройте новую сессию Codex в проекте.

## Быстрый старт

Из каталога навыка выбери нужную команду. В Bash команда mktemp ниже создаёт новую папку для вывода.

```bash
OUT="$(mktemp -d)"
echo "$OUT"
python -B scripts/lookup.py --standard 2.702 --clause 5.3.28 --links
python -B scripts/lookup.py "график" --limit 3
python -B scripts/codes.py транзистор C4I DA1.2
python -B scripts/structure.py examples/structure.json "$OUT/E1.svg" --pdf "$OUT/E1.pdf"
python -B scripts/functional.py examples/functional/protection.json "$OUT/E2.svg" --pdf "$OUT/E2.pdf"
python -B scripts/multisheet.py examples/multisheet "$OUT/multi"
python -B scripts/release.py examples/rlc "$OUT/rlc" --visual --strict
python -B scripts/release.py --verify "$OUT/rlc"
python -B scripts/connectorcheck.py examples/rlc/E3.svg --pdf "$OUT/rlc/E3.pdf"
python -B scripts/drawing_set.py examples/pcb/board.kicad_pcb examples/pcba/assembly.json "$OUT/module" --code "ПРИМЕР.001" --version 1 --bom examples/mounting/bom.csv --fit examples/mounting/fit.json
python -B scripts/device.py examples/device/controller.json "$OUT/device"
python -B scripts/electromount.py examples/electromount/panel.json "$OUT/panel"
python -B scripts/e4.py examples/wiring.csv "$OUT/wiring" --reference examples/wiring-pins.csv --name "Блок связи" --code "ПРИМЕР Э4" --version 1 --organization "Учебный пример" --te4
python -B scripts/wiring.py examples/wiring.csv "$OUT/TE4.pdf" --name "Блок связи" --code "ПРИМЕР ТЭ4" --version 1 --reference examples/wiring-pins.csv
python -B scripts/plot.py examples/plot.csv "$OUT/RC" --x f_Hz --xlabel "Частота, Гц" --log-x --y C100_dB "C = 100 нФ" --ylabel "Коэффициент передачи, дБ" --a4
```

- [Рабочая инструкция и навигация](SKILL.md) объясняет, когда и в каком порядке применять проверки.
- [Электрические схемы](references/electrical.md), [карта источников](references/catalog.md), [формы и основные надписи](references/forms.md), [диаграммы](references/graphs.md), [профиль](references/profile.md).
- [Символы](references/symbols.md) включают 84 редактируемых примера и атлас. [Э3 и таблицы](references/connections.md) показывают связь исходных контактов с SVG и перечнем. Для ПЭ3 смотри [правила переноса и записи](references/pe3-print.md).
- [Проект KiCad 9](examples/kicad-rc/rc.kicad_pro) открывай из копии всего каталога kicad-rc. Внутри находится библиотека учебных символов и шаблон оформления. Посадочные места не назначены. [Размеченный SVG](examples/rc-checked.svg) представляет те же электрические связи в собственной компоновке. [Комплект RLC](examples/rlc/) содержит отдельный пример с 33 позициями.
- [Графики](references/plot-tools.md) включают построение по CSV, TSV, экспорту LTspice и режим ступенчатых сигналов.

## Что добавлено в 4.0

| Задание | Открой |
|---|---|
| Оформить контакты клеммника или разъёма | [Какие размеры следуют из норм](references/connector-standards.md) и [как проверить SVG и PDF](references/connectors.md). Стартовые 25 × 24 мм — профиль для двух коротких строк. |
| Выбрать документы для электроники | [Карта стандартов](references/drawing-standards.md) с вариантами электромонтажа А–Г и проверками перед выпуском |
| Построить по одной плате два чертежа и сверить их между собой | [Чертёж платы и СБ узла](references/drawing-set.md), включая сравнение с Excellon и выгрузкой координат KiCad |
| Проверить плату отдельно | [Эскиз контура и сверления](references/pcb-drawing.md) с таблицами групп и координат |
| Показать установленные детали | [СБ печатного узла](references/pcba.md) с видами, маркировкой и таблицей установки |
| Проверить исполнение и монтаж | [SMD, SMT, THT, THR, DNP, BOM, зазоры выводов](references/mounting.md) и [сверка заказа CPL с платой](references/placement-audit.md) |
| Собрать и установить прибор | [СБ и МЧ индикатора](references/device.md) с вырезом в панели, крепежом и местным видом разъёма |
| Показать прокладку проводов внутри прибора | [МЭ панели](references/electromount.md) с проверкой адресов и паек |

В примерах использованы разные изделия. Не объединяй их в единую спецификацию. На учебном модуле оставлено предупреждение о трафарете R2. У шаблонов ограниченная область применения. Не утверждай полноту нормоконтроля на основании одного успешного запуска.

## Схемы и комплекты

| Задача | Инструмент и пример |
|---|---|
| Проверить исходное исполнение | [projectaudit.py](references/projectaudit.md) сверяет иерархию KiCad, позиции, корпуса, выводы, ревизии, признаки DNP и строки BOM. |
| Сделать схему управления по сценарию | [functional.py](references/functional.md) строит Э2 с компаратором, вентилем, таблицей истинности и временной диаграммой. |
| Оформить несколько листов | [multisheet.py](references/multisheet.md) проверяет сквозные соединения, формирует переходы в PDF Э3 и общий перечень. |
| Подготовить комплект | [release.py](references/release.md) объединяет проверку цепей и номиналов, выпуск Э3, ПЭ3, [XLSX](references/pe3xlsx.md), обзор макета и контроль целостности. Для одних PDF достаточно `bundle.py`. |
| Получить отдельную электрическую копию | [native_e3.py](references/native.md) работает с ограниченным набором примитивов Circuit SVG, запускает KiCad CLI, проверяет экспорт XML и ERC. |
| Выпустить Э4 и ТЭ4 | [e4.py](references/e4.md) строит оба документа по одной таблице попарных монтажных соединений. |
| Показать возможные дефекты на PDF | [visualaudit.py](references/visualaudit.md) даёт обзор с фрагментами и ссылками на места замечаний, а также отчёт JSON. |

Для отдельного комплекта с KiCad 9 добавь `--kicad`. Передавай оригинальную схему через `--schematic`, плату через `--reference` и полный закупочный CSV через `--bom`. Пути к рабочему примеру есть в [инструкции](references/release.md).

```bash
python -B scripts/release.py examples/rlc "$OUT/with-cad" --visual --kicad --strict
python -B scripts/projectaudit.py examples/kicad-rc/rc.kicad_sch "$OUT/audit-rc"
python -B scripts/visualaudit.py "$OUT/rlc/E3.pdf" "$OUT/layout" --positions
```

## Установка в другом окружении

1. Распакуй архив. Каталог `eskd-schematics` с файлом SKILL.md внутри помещают в `~/.agents/skills` на Linux, macOS и в WSL либо в `%USERPROFILE%\.agents\skills` на Windows. Для одного репозитория используй `.agents/skills` в его корне. Сохрани локальные правки старой версии. Избегай двойного вложения папки.
2. Открой новую сессию Codex и найди `$eskd-schematics`. Проверь, что навык разрешён в клиенте. Автоматический выбор зависит от формулировки задачи и клиента. Установка в одном окружении не синхронизирует другие компьютеры. В новом клоне проектная копия доступна в ветке, где сохранены эти файлы.
3. Для поиска, чтения состава, проверки связности, подготовки CSV и генерации простого SVG достаточно Python 3.10+. Для полной сборки в выбранном окружении выполни `python -m pip install -r requirements.txt`. Для Э1–Э4, чертежей и экспорта атласа нужен Inkscape CLI. Для редактируемого ПЭ3 установи openpyxl из requirements.txt. Для электрического оригинала используй совместимую версию KiCad CLI. Для сборки без установки из сети подойдут заранее подготовленные зависимости.
4. Для воспроизведения образцов установи OSIFont Regular и Italic в системе. На Linux проверь `fc-match osifont` и `fc-match "osifont:style=Italic"`. В примерах SVG высота прописной Н рассчитана по метрике 1511/2048. Для другой гарнитуры адаптируй метрику. Для печатных таблиц и графиков можно передать TTF через --font. Проверь наличие кириллицы и разрешение на встраивание.

## Проверки

```bash
python -B scripts/test_skill.py
python -B -m unittest discover -s scripts -p 'test_*.py'
python -B scripts/test_symbols.py --clearance
```

Первая команда выполняет базовые тесты без внешних модулей. Полный набор использует зависимости из requirements.txt и системные шрифты. Дополнительная проверка просветов УГО требует Inkscape, NumPy и SciPy. Команды для KiCad и проверки PDF приведены в [практикуме](references/tools.md).

Встроенный указатель охватывает 150 документов и редакций, в том числе смежные и исторические. В нём есть 105 ссылок на копии с SHA-256 и индекс 1 520 страниц. Автоматический поиск по тексту и OCR даёт кандидатов для проверки. Оригинальные сканы и шрифты не включены. Перед официальным выпуском проверь применимость, поправки, шрифт, геометрию УГО, дополнительные графы и подписи. Учебные документы не утверждены.

## Полная проверка установки

Для сборки примеров одной командой укажи новый каталог. Запускай из папки навыка.

```bash
python -B scripts/selfcheck.py "$OUT/verification" --kicad --clearance
```

Команда сохраняет журнал commands.log и отчёт summary.json. Флаг --kicad включает проверку двух учебных схем, повторный ERC после переноса, сверку XML, экспорт Excellon и координат установки. Флаг --clearance добавляет растровый контроль УГО. Если в PATH есть soffice, можешь добавить --office для проверки пробной печати XLSX через LibreOffice. Все три флага необязательны. Просмотри предупреждения по PDF даже при успешной сборке. Подробности контрольного прогона см. в [отчёте 4.0](references/validation-v4.md), [отчёте 3.0](references/validation-v3.md) и [архиве испытаний 2.0](references/validation.md).

## Работа без агента


Понадобятся Python 3.10+ и KiCad с kicad-cli. Создайте виртуальное окружение и из каталога навыка выполните `python -m pip install -r requirements.txt`. Ниже использованы условные имена файлов. Подставьте пути к своим документам.

```sh
python scripts/compare_xml.py before.xml after.xml
python scripts/check_clearances.py project.kicad_sch --min 3
python scripts/audit_pdf.py E3.pdf A3 2 --font GOST
```

* Для сравнения электрических связей экспортируйте две версии схемы в KiCad XML. При переименовании позиций передайте третьим аргументом CSV с колонками `old,new`.
* Для поиска тесно расположенных линий задайте порог в миллиметрах. Значение 3 в примере условное. Скрипт проверяет часть геометрии, результат требует проверки на листе.
* Для PDF укажите формат, число страниц и фрагмент названия шрифта. Проверка не распознаёт буквы, переведённые в кривые.

## Материалы

- [Порядок работы и проверки](SKILL.md)
- [Пустая рамка и основная надпись A3](assets/ESKD-A3.kicad_wks) для KiCad. Шрифт GOST 2.304-81 устанавливается отдельно.
- [Размещение и трассировка](references/pcb-review.md)
- [Практика WorldSkills и ссылки на источники](references/worldskills.md)

Согласуйте применимые редакции стандартов и требования заказчика. Памятки и автоматические проверки не подтверждают соответствие ЕСКД. Перед изменениями сохраните исходники и сравните электрические связи после редактирования.
