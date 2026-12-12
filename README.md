# Yggdrasil

## Purpose

Yggdrasil aims to build open, evidence-based scientific knowledge infrastructure: a versioned map of existing scientific knowledge, justified prerequisites, source references and reviewed materials. The map is independent of any learner, teacher, educational client or AI provider. Individual learning paths, assessment records, retention and teaching belong to separate consuming systems, not to the canonical graph.

Core principles:

- Traceable claims and mappings with stable identifiers, source versions, precise references and documented limitations.
- Extensibility across scientific and engineering disciplines through shared foundations and justified dependencies; prerequisite edges remain distinct from other semantic relationships.
- Reproducible, source-grounded research and review; provisional model outputs do not become canonical knowledge automatically.
- Independent, offline-first access to lawfully distributable resources, with explicit gaps where sources cannot be distributed.

This is the intended direction, not a claim that the complete map or supporting systems have already been implemented. The current repository contains the Atlas prototype and separate research pipeline and auditor.

## Atlas prototype

Академический атлас отображает одну карту как интерактивный граф и таблицу. Первый набор данных содержит 125 демонстрационных узлов по математике, физике, химии, информатике и инженерным наукам. Исследовательский конвейер и аудитор существуют отдельно от демонстрационной карты; интеграция их результатов в канонический граф пока не реализована. Контракт карты предварительный. Содержание и внешние коды в демо синтетические.

## Локальный запуск

Нужны Python 3.10 или новее, Node.js 20.19+ в ветке 20 либо 22.12+ и npm.

Выполните команды из корня репозитория.

```bash
python3 scripts/build_graph.py --input map/mock_academic_map.csv --output knowledge/graph.json
cd web
npm ci
npm run dev
```

Откройте адрес из вывода Vite. Граф размещает области знаний по колонкам, а академические уровни по горизонтальным полосам. Перетаскивание фона перемещает граф. Кнопки «−», «+» и «Вся выборка» управляют масштабом. Нажатие на узел выделяет его предков, потомков и прямые предпосылки в текущей выборке. Нажатие на фон снимает выделение.

В таблице заголовки столбцов меняют сортировку. Поиск по названию или ID и фильтры применяются к обоим представлениям. Карточка выбранного узла сохраняется при переключении вида и показывает его связи по всей карте.

## Проверки и production-сборка

```bash
# Из корня репозитория
python3 -m unittest discover -s tests -v
python3 scripts/build_graph.py --input map/mock_academic_map.csv --output knowledge/graph.json
cd web
npm ci
npm run typecheck
npm run build
npm run preview
```

Перед сборкой после изменения CSV пересоберите JSON. Vite берёт `knowledge/graph.json` напрямую и включает его в `web/dist/` как статический ресурс. Тот же файл доступен агентам в `knowledge/`. JSON генерируется конвертером.

Для pull request в `dev` workflow **MVP CI** запускает Python-тесты, проверяет побайтовое совпадение сохранённого JSON с результатом конвертации демо-CSV, проверяет типы TypeScript, собирает приложение и запускает Playwright.

Браузерные тесты используют отдельный набор данных и проверяют граф, таблицу, сохранение состояния при переключении, поиск и пустую выборку. Из каталога `web` установите Chromium и запустите тесты. Команда предварительно собирает приложение, а Playwright запускает локальный preview-сервер.

```bash
npx playwright install chromium
npm run test:e2e
```

С установленным Google Chrome можно запустить `PLAYWRIGHT_BROWSER_CHANNEL=chrome npm run test:e2e`.

## GitHub Pages

После первого пуша в `dev` выберите **Settings → Pages → Build and deployment → Source → GitHub Actions**. Workflow **Publish atlas to GitHub Pages** пересобирает демо-карту и публикует `web/dist/` при обновлении `dev`. Если первый запуск произошёл до включения Pages, запустите workflow вручную во вкладке **Actions** для ветки `dev`. В результате запуска указан адрес сайта.

Перед загрузкой workflow проверяет состав `web/dist/`. В артефакт входят `index.html`, собранные JS, CSS и шрифты, а также один JSON с демонстрационной картой. Ту же проверку выполняет CI. Локально её можно запустить из корня командой `python3 scripts/check_pages_artifact.py` после сборки с демонстрационными данными.

## Временный контракт

CSV записывается в UTF-8 с разделителем-запятой и стандартным экранированием полей в двойных кавычках. Порядок колонок произвольный. Заголовок содержит следующие поля.

| Поле | Значение |
| --- | --- |
| `id` | Непустой, стабильный, уникальный ID без `;`. У синтетических узлов префикс `MOCK-`. |
| `parent_id` | ID родителя. Для корня поле пустое. |
| `name` | Непустое название узла. |
| `level` | `Foundation`, `Bachelor`, `Master` или пустое поле. |
| `type` | `domain`, `discipline` или `topic`. |
| `domain` | Непустое название области знания. |
| `prerequisite_ids` | ID необходимых знаний через `;`. Для узлов без таких связей поле пустое. |
| `external_codes` | Необязательные внешние коды через `;`. В демо используется синтетический префикс `DEMO-`. |
| `description` | Краткое описание. Поле может быть пустым. |

JSON версии 1 состоит из `metadata`, `nodes` и `edges`. Связь `contains` идёт от родителя к дочернему узлу, `prerequisite` — от необходимого знания к зависимому. Дополнительные колонки сохраняются в `node.attributes` как строки. Интерфейс использует основные поля контракта.

Конвертер сохраняет порядок строк и элементов списков. Он отклоняет дубли ID и связей, отсутствующие концы рёбер, самоссылки и циклы каждого из двух типов связей. При ошибке команда возвращает ненулевой код, а предыдущий JSON остаётся доступным.

## Подключение результата аудита

Когда появится экспорт с тем же CSV-контрактом, сохраните его по согласованному пути и передайте конвертеру в режиме `audit`. Для будущего файла `map/academic_map.csv` команда выглядит так.

```bash
python3 scripts/build_graph.py --input map/academic_map.csv --output knowledge/graph.json --mode audit
```

Режим `mock` используется по умолчанию и включает метку Demo / Mock data. Режим `audit` убирает её. После замены данных соберите приложение заново. Если у аудитора другая схема или отдельные файлы узлов и связей, адаптируйте конвертер к формату экспорта с сохранением JSON-контракта.

## Ограничения MVP

- Полная карта открывается общим планом. На узких экранах для чтения подписей удобно приблизить граф или переключиться на таблицу.
- Раскладка группирует узлы по областям и упорядочивает их по иерархии. Много предпосылок на общем плане могут пересекаться.

Интерфейс использует UIKit 8, Graph 1.13 и отдельный пакет Gravity UI Table 2 для сортируемой таблицы. React 18 входит в поддерживаемый диапазон всех трёх пакетов. [Документация UIKit](https://gravity-ui.com/libraries/uikit), [документация Graph](https://gravity-ui.com/libraries/graph), [документация Table](https://gravity-ui.com/libraries/table).

## Исследовательский конвейер знаний

Knowledge Pipeline импортирует академические стандарты, формирует кандидатов на соответствия и передаёт их аудитору. Пилот на математике Washington и Virginia использует закреплённые данные Learning Commons v1.17.0. Аудитор сравнивает требования несколькими моделями; решения остаются предварительными и не изменяют канонический граф.

- [Knowledge Pipeline](pipeline/README.md) — компоненты, проверка и воспроизведение данных.
- [Auditor](pipeline/src/auditor/README.md) — архитектура, профили, исполнение и тесты.
- [Манифест данных](data/manifest.json) — источники, версии и контрольные суммы.

Реальные эксперименты требуют отдельного разрешения владельца. Текущих активных запусков нет.

## История Atlas MVP

Первоначальное [ТЗ Atlas MVP](https://github.com/getDimaMal/yggdrasil/blob/deff42c86fe7a963f1e82e6d7ccbc08034def5a7fbeb6e6cac6febd789523fce/YGGDRASIL_TASK.md) сохранено в неизменяемой версии до очистки документации (YGG-058). Реализация принята в [PR #1](https://github.com/getDimaMal/yggdrasil/pull/1); исходное ТЗ — историческое, а не актуальная инструкция. Текущие команды, контракт, ограничения и тесты описаны выше. Архитектурные решения при переходе от mock к реальному экспорту принимаются после академического аудита; сервер, авторизация, база данных и редактор карты не входят в MVP.

## Разработка и релизы

Один технический тикет в проектном бэклоге (YGG-NNN) — один feature PR в `dev` — один squash-коммит. Это правило применяется также к самостоятельным рефакторингам, очистке и удалению устаревших компонентов. Новые GitHub Issues для таких тикетов не требуются; старые связи сохраняются как история.

Указывать ID тикета в заголовке PR и описании, перечислять изменения, критерии приёмки, фактические проверки и ограничения. Тикет считается завершённым только после подтверждённого merge в `dev` и выполнения критериев приёмки. Не сливать PR без согласования владельца.

`main` предназначена только для согласованных релизов из `dev`. Релизный PR `dev → main` — отдельный этап; не удалять постоянную ветку `dev`. Для продвижения релиза предпочтителен обычный merge с сохранением истории интеграционных squash-коммитов; способ релизного merge согласуется отдельно. Публикация Pages из `dev` остаётся демонстрационным окружением.

Не публиковать секреты, закрытые проектные данные и ссылки на внутренние документы. Академический аудит первичен и независим; не менять каноническую карту по результатам предварительных сопоставлений.
