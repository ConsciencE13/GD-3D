# GD-3D 0.32: контекст для любого Claude

Прочти этот файл целиком, затем [PLAN.md](PLAN.md). Ниже первого раздела описана база 0.22: команды и контракты действуют, но пункты из «Что изменилось» её перекрывают.

## Что изменилось в 0.32
| Было | Стало |
|---|---|
| Порядок работы со сложным движением жил в чатах | подскил [action](subskills/action/SKILL.md), команда `/gd-3d:action`, [находки](subskills/action/references/lessons.md) |
| Сцену движения собирали своим `go.sh` | `scripts/action.py`: герой, разметка, площадка → проверка, кадры, MP4, пары |
| Одно тело на всех | `studio.py --proportions longlegs` или JSON |
| Голова и доска мимо | `pose_fit`: края опоры `rail*`, `head_yaw`, `head_pitch`, `head_roll` |
| Вода условная | площадка `assets/surf`, [справка](references/surf.md) |
| Один навык в пакете | `release.py --plugin DIR`: плагин с навыком и подскилами |

## Что изменилось в 0.31
| Было | Стало |
|---|---|
| Поза по референсу ставилась на глаз | `pose_fit.py`: точки суставов на ключах → каналы позы, [справка](references/pose_fit.md) |
| IK только у рук, стопы скользили | каналы `ACTOR.step.L/R`, опора `step.on`: мир или движущийся предмет |
| Телефон в кулаке | `rig_grasp.py`, формы `phone`, `flip`, `flip_open`, `hand_object()` учитывает наклон |
| Купальника не было, платье с полосами | `studio.py --outfit surf --fabric hibiscus\|lagoon`, `studio_swim.py`; ключ `weld` в части сетки |
| Лицо без макияжа | `studio.py --look natural\|island\|classic`, `studio_makeup.py` |
| Окна и консоли Godot всплывали | служебные запуски скрыты (`gd.hidden`), окно съёмки не берёт фокус |

Проверено на Windows, Godot 4.6.3: план серфа из рилса (75 кадров) собран только данными, пары просмотрены на 13 ключах. Остатки и порядок работ: [PLAN.md](PLAN.md).

## Что изменилось в 0.30
| Было в 0.22 | Стало |
|---|---|
| Разбор MP4 вручную | `ingest.py SOURCE OUT --link URL --cuts ...`: папка задания, карточки планов, `check` |
| Координаты на глаз | `track.py points / camera / people`. Точки и камера проверены; люди: нужны модели MediaPipe через `--models` |
| `audit` давал matched чужой картинке | статус `timing_matched` значит только время; картинку меряет `likeness.py` по каналам |
| На каждый ролик свой обработчик поз | `take.py init / check / render` читает blocking.json: камера, поза, IK рук, предмет в кисти, текст |
| 32 кости, одна на палец | `--rig core / hands / full`: 32 / 52 / 77 и больше; новые герои получают full |
| Нет субтитров и стилей | `captions.py`, `looks.py`: ps2_hd, lowpoly_night, soft_plastic, warm_island, слои, толпа, лампы по времени |
| Нативный герой заперт в проекте | `gd.py cast STAGE --native PROJECT ID` |
| «Kate drift» на Linux, GODOT4 | исправлено; движок ищется в GODOT4, затем GODOT |
| Рендер рисовал кадр дважды | один раз, примерно вдвое меньше процессорного времени |
| Экспорт без меток цвета | BT.709 с метками |

Не сделано: `likeness` не калиброван на рендере Godot; стили проверены только на Релее; семейство toon (`toon.py`, глина и пластик) экспериментальное, на 32 костях, с отдельным управлением лицом; Windows, GPU и загрузка пакета в claude.ai не проверены.

Важно для шейдеров: в `gl_compatibility` свои ALBEDO и EMISSION считаются экранным цветом. Линейный цвет без кодирования даёт кислотный оранжевый. Проверяй плашкой известного тона.

Референсы автора: island (pinkypixelle), ramen (akubi), supply и tanner2 (вид PS2), toska (ночь, lowpoly), moe (пластилин), cartoon (мягкий пластик), cornfake (Испания, слои). Чужих героев, принты и логотипы не копируем.

---

# База 0.22

Срез: коммит cedf5fd, 01.01.2027. Пометка **[запускал]** значит, что команда выполнена на Linux (Godot 4.6.3, Python 3.13, без GPU). **[argparse]**: флаги сверены с `-h`, сама команда не запускалась.

## Назначение
Навык ведёт агента от замысла или видеореференса до MP4. Python измеряет и готовит данные, Godot 4 собирает сцену и рисует кадры, автономный HTML даёт 12 ползунков формы. Цель автора: повтор видеореференса по MP4 максимально близко к оригиналу. Текущий референс: «how island life feels», 9:16, стилизованная 3D-девушка, спальня на острове, тёплый свет, розовая раскладушка, крупные планы рук, пиксельная надпись.

Порядок входа: `AGENTS.md` / `CLAUDE.md` → `SKILL.md` (производство) либо `HANDOFF.md` (развитие) → только нужный файл из `references/`. Все команды идут из корня навыка, результаты пишутся в новые каталоги вне него. Почти каждый скрипт отказывается писать в существующий путь.

## Что где лежит
15 модулей описаны в `modules/ID.json`: version, requires (мажор), owns (файлы), match (регулярки маршрута). Каждый файл обязан иметь ровно одного владельца: проверяет `release.py`.

| Модуль | Главные файлы | Роль |
|---|---|---|
| core | `route.py`, `doctor.py`, `release.py`, `SKILL.md` | выбор модулей, диагностика, контроль версий |
| video | `reel.py`, `shotmap.py`, `reel_export.py`, `assets/reference/shot_clock.gd`, `performance_mouth.gd` | PTS, склейки, карта каналов, точный экспорт, сверка |
| character | `native_refs.py`, `studio*.py`, `relay*.py`, `design*.py`, `native.py`, `web_profile.py`, `expression*.py`, `pair*.py`, `atelier*.py`, `assets/native`, `assets/web` | люди, форма, мимика |
| portrait | `scripts/portrait/` | отдельный независимый генератор женской фигуры в GLB |
| rig | `rig_schema.py`, `rig.py`, `cast.py`, `pair_rig.py`, `assets/pair/rig.npz`, `template/rig.gd`, `keys.gd` | RIG-32, реестр актёров, клипы |
| animation | `timeline.py`, `contacts.py`, `motion_fit.py` | валидация дубля, измерение опоры и хвата |
| godot | `gd.py`, `transfer.py`, `template/film.gd`, `assets/studio5` | проект, плеер, съёмка, архив |
| render | `movie.py`, `voice.py` | H.264/AAC, реплика и губы |
| shorts | `cut.py`, `review.py`, `demo.py` | монтаж с целым fps, листы готового MP4 |
| environment | `assets/empty`, `marea`, `examples/headland`, `fir_bay`, `prop_edit.py` | площадки, перенос одного предмета |
| lighting | `template/skin.gd(shader)`, `grade.gdshader`, `assets/reference/focus`, `night_finish`, `practical_lights` | материал, свет, пост |
| directing / quality / memory / catalog | `board.py` / `validate.py`, `schemas/` / `checkpoint.py` / `assets/cast/*.glb` | раскадровка / схемы / журнал решений / пять старых GLB |

## Среда
- Python 3.11+ и `requirements.txt` (av, numpy, Pillow, jsonschema). Godot 4.5+, проверена 4.6.3.
- Код читает только переменную **GODOT4** (`scripts/gd.py:119`). `GODOT` не подхватывается: нужно `export GODOT4="$GODOT"`.
- Без экрана `check` работает в headless. Для `stills` и `render` нужен дисплей: `xvfb-run -a python -B scripts/gd.py ...`. Драйвер меняется через `GDPSX_DRIVER` (на Linux `opengl3`, на Windows `opengl3_angle`).
- В документах примеры PowerShell. На Linux заменяй `$env:X=`, `Copy-Item` и `& "GODOT"` на обычные формы shell.

```bash
export GODOT4=/путь/к/Godot_v4.6.3-stable_linux.x86_64
python -B scripts/doctor.py --all                        # [запускал]; без движка: --no-engine
python -B scripts/route.py --task "фраза"                # эвристика, не всегда находит модуль
python -B scripts/route.py video character lighting      # надёжнее назвать ID
python -B scripts/checkpoint.py PROJECT                  # прочитать журнал решений
```

## Путь 1. Персонаж
Действующий стандарт: **нативная сцена Godot** (`ref: "native"`), образец качества: Кейт, собранная через `native_refs.py`. GLB-каталог и «ателье» оставлены для старых проектов.

```bash
# два листа → сцена + HTML с ползунками
python -B scripts/native_refs.py NEW ID --body BODY.png --head HEAD.png [--photo P.png]... [--marks MARKS.json]   # [запускал]
# готовая фигура: woman woman_slim woman_athletic woman_full man man_muscular man_broad man_full
python -B scripts/studio.py NEW --figure woman --id lina                       # [запускал]
python -B scripts/relay.py NEW [--id relay]                                    # [запускал]; 30 деталей одежды
python -B scripts/design.py NEW iva --native --brief "спортивная девушка, рыжее каре"   # [запускал]; грубее
# 12 значений формы
python -B scripts/web_profile.py PROJECT ID --apply ID.gd3d.json               # [запускал]
python -B scripts/web_profile.py PROJECT ID --out NEW.html                     # [запускал]
```
Фото из `--photo` сохраняется только для сравнения глазами, на геометрию не влияет. Разметка листов: `source/ID/design.json`, поля рамок описаны в `references/pair.md`.

Старые пути, которые дают GLB:
- `design.py` без `--native`, `three_views.py` (анфас, профиль, лицо), `gd.py pair|kate|studio`, `collection.py`.
- `atelier.py`: правка пяти каталожных GLB.
- `portrait/calibrate.py` + `portrait/build.py`: свой скелетный экспорт и свои клипы.
- `lineup.py` и `unpack_actor.py` работают только с GLB. На нативном актёре падают с «No such file».

## Путь 2. Сцена и дубль
```bash
python -B scripts/gd.py init PROJECT --set empty        # ещё: fir_bay headland marea studio studio5; --ref mira|beach_girl|patrol|relay|vibeman
python -B scripts/gd.py cast PROJECT friend --ref mira  # или --model own.glb (RIG-32 с пятью клипами)   [запускал с --ref]
python -B scripts/prop_edit.py PROJECT Props/Cup --support Desk/Top --to X Y Z [--apply]                 # [запускал тестом]
python -B scripts/cut.py PROJECT plan.json NEW [--board B.json | --timing LEDGER/timing.json]            # [запускал с --timing]
python -B scripts/cut.py PROJECT NEW --recast lead lead_v2                                                # [запускал]
python -B scripts/validate.py PROJECT --all-cast                                                          # [запускал]
```
`gd.py cast` принимает только GLB (отказ на `actor.tscn` проверен). Готовой команды, чтобы добавить нативного актёра в существующую площадку или второго нативного героя в проект, нет. Окружение приходится добавлять в проект самого актёра. Плеер при этом умеет читать несколько записей `ref: "native"`.

Плеер `film.gd` умеет: путь ног (X, Y, Z, yaw), пять клипов с плавным переходом, **добавочные** повороты костей поверх клипа, рот, камеру с двумя точками на план, цвет и дизеринг. Он НЕ умеет: предмет в руке, IK, покадровую камеру, глубину резкости, надписи, дробный fps, чтение `blocking.json`.

## Путь 3. Дубль по видеореференсу
```bash
python -B scripts/reel.py scan SOURCE.mp4 DRAFT --sheets                     # склейки по порогу
python -B scripts/reel.py scan SOURCE.mp4 LEDGER --cuts 38 89 --sheets       # утверждённые; один план: --cuts без чисел, последним
                                                                             # отрывок: --start 24 --stop 144 (или --seconds 5/2)
python -B scripts/shotmap.py bake LEDGER staging.json PROJECT/blocking.json
cp assets/reference/shot_clock.gd PROJECT/
# свой обработчик в Godot: sample(i) ставит камеру и позу, clock.observe пишет проекцию,
# await clock.capture(viewport, sample, "film.rgb"), clock.save_report("projected.json")
python -B scripts/shotmap.py check PROJECT/blocking.json projected.json QA.json --px 5      # код 2 = есть отклонения
python -B scripts/reel_export.py sound LEDGER SOURCE.mp4 PROJECT/mix.wav [--pad]
python -B scripts/reel_export.py encode LEDGER film.rgb take.mp4 [--wav mix.wav] [--pair SOURCE.mp4]
python -B scripts/reel.py audit SOURCE.mp4 LEDGER take.mp4 QA --sheets --strict-dark
```
Вся цепочка **[запускал]** на синтетическом ролике 29,97 с простой сценой-шаром: координаты кадров совпали, сдвига на кадр нет. На настоящем референсе её здесь не проверяли.

Что делается руками: кадры склеек, все ключи `_xy`, подбор объектива, поза, контакты. Автотрекинга нет. `audit` сверяет размер, поворот, число кадров, PTS, длительность и склейки. **Похожесть картинки он не меряет**: полностью чужое изображение получает `matched` и код 0.

Формат карты (`schemas/shotmap.schema.json`): `{"version":1,"tracks":{"имя":[{"mode":"linear|smooth|hold","keys":[[кадр,v1..v4],...]}]},"events":[[кадр,"имя"]]}`. Сегмент не пересекает склейку. Имена на `_xy` содержат долю ширины и высоты от левого верхнего угла и проверяются в пикселях.

Черновик вместо точного времени: `cut.py --timing` пересчитывает монтаж на целый fps, поэтому часть кадров повторяется или пропадает.

## Путь 4. Мимика
```bash
python -B scripts/expression.py PROJECT score.json NEW_COPY --copy                     # [запускал] стандартный плеер, целый fps
python -B scripts/expression.py PROJECT score.json PROJECT/expression --ledger LEDGER  # [argparse] свой плеер, VFR
python -B scripts/expression_review.py PROJECT film.mp4 QA --table marks.json          # [запускал] или --role R --frames 8 9 10
```
- Пример: `assets/expression/score.json`. Позы: rest, listen, notice, doubt, warm, concern, resolve. Поля такта: frame, pose, gaze[x,y], ms, set.
- Глаза и веки рисует шейдер поверх атласа. Профиль привязан к точному размеру атласа (`profiles.json`): kate 1171×1835, woman 1171×2227, man 1406×2287, relay 3136×1344, mira, vibeman. Восемь фигур `studio.py` совпадают с woman и man (проверено). Для `design --native` и новых листов профиль измеряют вручную.
- После правки монтажа слой пересобирают: предупреждения об устаревании нет.
- Объёмный рот `performance_mouth.gd` подключают вручную и калибруют по шву губ.

## Путь 5. Речь
```bash
python -B scripts/expression_audio.py line.wav QA/line --language en --exe PATH/rhubarb --accents   # [argparse] нужен Rhubarb; русская речь: без --language
python -B scripts/expression_audio.py mouth.json QA/reuse                                           # [запускал] готовые mouthCues или ARKit CSV
python -B scripts/voice.py PROJECT lead line.wav --at 1.2 --shapes QA/line/shapes.json [--gain 0.9] # [запускал]
```
`voice.py` меняет `take.json` на месте и оставляет копию `take.before-*.json`. Метки: closed, open, round, wide. `sealed` (смыкание М, Б, П) работает только у Релея.

## Путь 6. Съёмка и выпуск
```bash
python -B scripts/gd.py check PROJECT --out poses.json                       # [запускал] 360 поз менее чем за секунду
python -B scripts/gd.py stills PROJECT --out FRAMES [--at 0 1.5 | --controls] [--width 960]   # [запускал]
python -B scripts/gd.py render PROJECT --out film.mp4                         # [запускал]
python -B scripts/review.py PROJECT film.mp4 REVIEW                           # [запускал] листы кадров вокруг склеек
python -B scripts/gd.py pack PROJECT --out P.zip ; python -B scripts/gd.py verify-pack P.zip   # [запускал через tests/smoke.py]
```
Скорость без GPU: около 2,7 с на кадр 1080×1920 при занятой машине. Лимит процесса 100 + 3·N секунд, частичный результат не сохраняется. Пробы снимай в 540×960.

## Данные и источники истины
| Файл | Что хранит | Правило |
|---|---|---|
| `take.json` (формат `"0.1"`) | размер, целый fps, планы, роли, пути, клипы, кости, рот, звук | единственный источник монтажа. Схемы: scene, shot, character |
| `cast.json` | актёры, SHA-256, `mouth_mm` | хеши вручную не правят |
| `environment.tscn` | предметы и свет | ручные правки важнее генератора |
| `cast/ID/profile.tres` | 12 целых −100…100 | можно менять, остальные ресурсы актёра под хешем |
| `source/ID/design.json`, `base.gdseed` | разметка листов; ZIP с массивами | вход сборки, хеш входит в профиль HTML |
| `LEDGER/timing.json` | SHA источника, PTS дробями, склейки, сдвиг звука | не редактировать, пересканировать |
| `LEDGER/continuity.json`, `frames.csv` | ручные заметки по планам и кадрам | программами не читаются |
| `PROJECT/blocking.json` | каналы по кадрам | создаётся из карты |
| `expression/score.json`, `performance.json` | сценарий лица; значения по кадрам | правят score, затем пересобирают |
| `contacts` план (`"1.0"`) | интервалы опоры и хвата | `contacts.py TAKE POSES PLAN --out R.json` |
| `.3dpsx/0000000N.json` | журнал решений | `checkpoint.py --revision N --modules ... --done ... --next ...` |

## Неизменяемые контракты
- **RIG-32**: 32 кости в порядке `rig_schema.NAMES`. Корпус Hips-Spine-Spine2-Chest-Neck-Head; рука Clavicle-Arm-Forearm-Hand; пять пальцев **по одной кости**; нога Leg-Shin-Boot-Toe. Глаз, челюсти и фаланг нет. T-поза только из смещений, Y вверх, лицо к +Z, метры, `.R` и `.L` стороны самого героя. До четырёх весов на вершину, каждая кость должна что-то двигать.
- Ровно пять клипов: Stand, Walk_In_Place, Head_Turn, Hand_Signal, Jump_Roll. Лишний или недостающий клип проект не откроет.
- **12 параметров профиля** в порядке: chest waist hips depth arms | width jaw nose eyes spacing smile brow. Порядок общий для `profile.gd` и `web_profile.py`. Формат `gd-3d-profile/1`.
- Версии форматов: дубль 0.1; GLB `skillVersion 2.0.1`, скин `psx-body-32`; `gd-psx-pair/0.9`; `gd-3d-native/1`; архив `gd-psx-project/1`; карта кадров 1.
- Кадр i соответствует i/fps, конец исключён. Склейка видна на первом кадре с t ≥ at. Поза вычисляется от абсолютного времени, `delta` не накапливается.
- Масштаб рига: рост в см / 176,9. Релей уже 180 см и масштаб у него 1,0.
- WAV: PCM16 48 кГц. Размеры кадра чётные.
- Любая правка файла модуля требует поднять его версию (`release.py --since HEAD`).

## Термины
Лист: изображение с ракурсами. Роль (`actors[].id`) и исполнитель (`actors[].cast`) различаются. Дубль: take.json. Экспозиция: один кадр со своим PTS. Ledger: каталог после `reel.py scan`. Слой лица: `expression/`. `source` и `cinema`: материал без света и со светом. Контрольные кадры: `control_frames`.

## Подводные камни
1. `gd.py kate` на Linux падает (кнопка «Кейт» в `gd.py studio`, вероятно, тоже, её не запускал): «Kate mesh, atlas or rig drift». Геометрия и пиксели совпадают, отличается последний разряд чисел в хеше. Вместо них бери `native_refs.py`.
2. `bones` складываются с клипом. Под абсолютную позу ставь Stand и вычитай его поворот.
3. `smooth` и повороты костей тормозят в каждом ключе. Для непрерывного движения: `linear` или частые ключи.
4. `reel_export.py` пишет цвет по BT.601 без меток, `gd.py render` по BT.709. При сравнении цвета учитывай это.
5. Порог склейки 24 может пропустить смену похожих тёплых планов. Смотри все листы.
6. В `--at` давай время с запасом (1.1334, а не 1.1333333), иначе слой лица возьмёт предыдущий кадр.
7. `scan --cuts` забирает все числа после себя: ставь его после путей.
8. Если звук короче видео на доли секунды, `sound` откажет. Проверь края и добавь `--pad`.
9. `doctor`, `check` и `validate` не смотрят на картинку. Открывай PNG.

## Тесты
```bash
python -B -m unittest discover -s tests -v        # 145 тестов, 42 с на свободной машине; Godot не нужен
GD_PROP_TEST=1 python -B -m unittest discover -s tests/environment -t tests -v
python -B scripts/release.py                      # владельцы файлов; со --since HEAD ещё и версии
python -B tests/smoke.py NEW [--stills --movie]   # движок; для снимков нужен xvfb-run
python -B tests/native/profile_check.py KATE      # только нативная Кейт с ID kate
python -B tests/native/screens.py PROJECT NEW [--relief]   # нужен xvfb-run
python -B tests/motion/probe.py NEW ; python -B scripts/audit_rig.py --out R.json
```
Базовая линия на Linux: 2 ошибки (`test_cast`, `test_kate`, пункт 1 выше) и 3 пропуска (два по GD_PROP_TEST, один только для Windows).

## Состояние на 0.22
Проверено здесь: doctor --all, сборка Лины, Кейт, Релея, Ивы, portrait и демо; check, stills, render; мимика на Лине; точная цепочка на синтетике; профиль из JSON в Godot и выгрузка HTML; voice с метками губ, cut, recast, review, expression_review; encode с WAV; аудит 25 клипов; перенос ZIP.
Не проверено здесь: Windows, GPU, интерфейс HTML в браузере, редактор `gd.py studio` и `open`, Rhubarb и Audio2Face, объёмный рот, синхронность губ на слух, настоящий MP4 референса.
Чего нет совсем: слежение за телом, руками и лицом; оценка сходства; цикл «худший кадр → правка → замер»; фаланги; предмет в руке и IK; физика волос и ткани; экранный текст; движение камеры по кадрам в стандартном плеере; дробный fps в take.json.
Полный список проблем с доказательствами: `audit.md`.
