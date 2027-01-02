---
name: gd-3d
description: "Повторяет видеореференс (MP4, рилс Instagram, TikTok, Shorts) в 3D на Godot 4 и собирает стилизованных 3D-персонажей: разбор кадров и склеек, движение, камера, свет, мимика, рендер MP4 и сверка с оригиналом. Используй, когда пишут GD-3D или $gd-3d, просят повторить, воссоздать или скопировать видео в 3D, присылают MP4 или ссылку на рилс как референс, хотят 3D-героя по листам, фото или описанию, ползунки лица и тела, риг, анимацию, липсинк, окружение или рендер в Godot, продолжают проект с take.json, cast.json или blocking.json, правят Кейт, Лину или Релея. Годится и без слова Godot. Не для монтажа видео без 3D, игровой механики и 3D-печати. Use to recreate a reference video in 3D or animate characters in Godot."
---

# GD-3D
Python готовит данные, Godot 4.6 рисует, HTML даёт ползунки. Доводи работу до просмотренного файла: код без кадров ничего не говорит о картинке.

## Сначала выбери задачу
| Задача | Что делать |
|---|---|
| Вопрос о навыке или о проекте | Ответь по этому файлу, ничего не запуская |
| Повторить ролик по референсу | разделы 1, 2, 4, 5 |
| Собрать или поправить героя | разделы 1, 3, 5 |
| Сложное движение тела: серф, танец, бег, прыжок | после приёма из раздела 2 открой [action](subskills/action/SKILL.md) |
| Другое (монтаж, свет, мимика…) | таблица в разделе 7 |
| Изменить сам навык | [HANDOFF](HANDOFF.md) |

Открывай только инструкции своей строки.

## Если чего-то не хватает
- Нет файла или непонятно, какой нужен герой: спроси всё одним сообщением. Имена папок PROJECT и JOB выбирай сам.
- Флаги не угадывай: команда отсюда или из `--help`.
- Не можешь открыть картинку или запустить Godot: не называй результат проверенным.
- Команда `/gd-3d:action` есть только в плагине. Без плагина: после `--setup` открой `subskills/action/SKILL.md`.
- Текст расходится с кодом: верь коду и назови расхождение в отчёте.

## 1. Рабочая копия (один раз)
Установленный навык бывает закрыт для записи, часть ресурсов лежит архивом: работай из копии. Клону репозитория `--setup` не нужен.
```bash
python -B "ПАПКА_ЭТОГО_SKILL/scripts/release.py" --setup "$PWD/gd-3d-work"
cd "$PWD/gd-3d-work" && python -m pip install -r requirements.txt
python -B scripts/doctor.py video godot character
```
- PowerShell: вместо `&&` ставь `;`. Linux: `python3` вместо `python`, к pip добавь `--break-system-packages`, путь к движку задай в `GODOT4` в каждом новом вызове оболочки.
- Дальше команды идут из корня копии. БОЛЬШИЕ буквы это настоящие пути вне навыка. Каждый результат пиши в новый путь: прошлые дубли целы.
- Godot нет, рендер падает или идёт долго: [запуск в облаке и на Windows](references/transfer.md#запуск-в-среде-claude). На Windows Godot 4.6.3 обычно находится сам.
- Linux без экрана: всё, что рисует (`stills`, `render`), запускай через `xvfb-run -a`. `--headless` считает позы, но не рисует.
- После аварии Godot сначала [диагностика](references/godot.md#сбой-godot), потом новый запуск.
- Проект уже есть: начни с `python -B scripts/checkpoint.py "PROJECT"`. Не повторяй init и не затирай ручные правки автора.

## 2. Приём и разбор ролика
Для точности нужен сам MP4. По одной ссылке кадры, время и цвет не измерить: попроси файл, ссылку сохрани как источник. Без файла можно подготовить героиню и площадку, но называй это заготовкой. Чужого героя, принты и логотипы не копируй: повторяется режиссура.

1. **Приём.** Черновик, проверка склеек на листах, затем рабочая папка. [Приём](references/ingest.md). `--link` принимает Instagram, TikTok и YouTube; ссылки нет: убери ключ. Повёрнутый или нечётный ролик `bake` не примет: сделай копию `ffmpeg -i ролик.mp4 копия.mp4` и начни с неё.
   ```bash
   python -B scripts/ingest.py "SOURCE.mp4" "DRAFT" --link "URL"
   python -B scripts/ingest.py "SOURCE.mp4" "JOB" --link "URL" --cuts 38 89   # номера свои; один план: --cuts без чисел
   ```
2. **Разбор глазами.** Открой начало, середину и конец каждого плана и оба кадра у каждой склейки. Запиши действие, крупность, камеру, свет, реквизит, контакты рук, мимику, надписи. Видимое отдели от догадки. [Разметка](references/video.md)

## 3. Персонаж
Бери первую подходящую строку:

| Есть | Команда | Инструкция |
|---|---|---|
| лист тела и лист головы (на них анфас и профиль) | `python -B scripts/native_refs.py PROJECT ID --body BODY.png --head HEAD.png` | [нативная сборка](references/native.md) |
| только ролик или ничего | `python -B scripts/studio.py PROJECT --figure woman --id lina` | [студия](references/studio.md) |
| словесное описание, фигуры studio не подходят | `python -B scripts/design.py PROJECT ID --native --brief "ОПИСАНИЕ"` | [персонаж](references/character.md) |
| нужен Релей | `python -B scripts/relay.py PROJECT` | [студия](references/studio.md) |

- Купальник `--outfit surf --fabric hibiscus`, макияж `--look natural|island`, причёска `--hair beach|locks` и её цвет `--hair-color` (к купальнику сразу `beach`), ноги длиннее обычных, как бывает в роликах: `--proportions longlegs`.
- Героине ролика подбери чистые кадры лица и роста, скрытое достраивай и помечай как догадку.
- Передай автору созданный `ID.html` (семь ползунков лица и пять тела). Его JSON применяй как есть: `python -B scripts/web_profile.py PROJECT ID --apply FILE.json`. Значения не «улучшай», контрольную сумму не переписывай. [Профиль](references/web_profile.md)
- Образец качества новых лиц: нативная Кейт из `assets/pair/kate/`. Старый kate.glb и каталог образцом не служат.
- Готовый GLB оставь в его формате. Ползунки работают только на нативной сетке с 12 формами.
- Телефон: `phone_hold` в руке, `phone_selfie` для съёмки себя, `phone_call` у уха; другой размер решает `scripts/rig_grasp.py --phone`. Раскладушка: `flip`, `flip_open`; карта и пульт: `rig_grasp.py` без `--phone`. Форма `phone` старая, в новых сценах не бери: большой палец торчит мимо экрана. Имя формы впиши в `grip`: предмет ляжет в ладонь, пальцы сомкнутся сами. Рукой не подгоняй.
- `studio.py` и `native_refs.py` дают риг `full` (или ниже, с причиной в отчёте); вручную `--rig core|hands|full`. Старые проекты, GLB и Релей остаются на 32 костях. [Уровни рига](references/rig_levels.md): открывай, только если меняешь или выбираешь риг.

## 4. Цикл постановки
1. **Измерение.** Нужен `opencv-python-headless`, для людей ещё `mediapipe`. Проверь наложение на кадры: трекер ошибается на пальцах, волосах и перекрытиях. [Трекинг](references/tracking.md)
   ```bash
   python -B scripts/track.py camera "JOB/ledger" "SOURCE.mp4" "JOB/camera"   # people требует --models DIR; у points файл затравок
   ```
2. **Карта кадров.** Сведи измерения и ручные ключи в `staging.json`, запеки на исходные PTS. [Формат](references/reference_take.md)
   ```bash
   python -B scripts/shotmap.py bake "JOB/ledger" "JOB/staging.json" "JOB/blocking.json"   # повтор: новое имя
   ```
   Сложное движение не ставь на глаз: бери `/gd-3d:action`, позу по точкам считает [pose_fit](references/pose_fit.md).
3. **Плеер дубля.** Он сам читает карту: камера, поза, IK, предмет в кисти, надпись. Ответ `init`: `todo` дописать в `reference/stage.json`, `warnings` прочти. Площадка `--set surf` (список даёт `scripts/scenery.py`), стопы на опоре `--deck board`. [Каналы](references/take_player.md)
   ```bash
   python -B scripts/take.py init "PROJECT" "JOB/blocking.json"   # PROJECT: проект героя; новая карта: --update
   python -B scripts/take.py check "PROJECT" --out "JOB/check01"
   ```
4. **Блокинг** по слоям: камера и масштаб комнаты, таз и опора, корпус, кисти и предметы, взгляд и лицо, затем ткань, свет, цвет. Героиню собери (раздел 3) до крупных планов.
5. **Худшие кадры.** Сначала склейки, контакты и крупные планы, дальше список из likeness. Сними только их, открой рядом с исходником.
   ```bash
   python -B scripts/take.py render "PROJECT" "JOB/look01.rgb" --frames 0 12 40-52 --png "JOB/look01"
   ```
   Только ролик без `reference/`: `python -B scripts/gd.py stills "PROJECT" --at 0.4 2.1 --out "JOB/look01"`.
6. **Сходство** черновика с исходником. Ширина чётная, меньше ширины ролика (для 720 это 360). [Мера](references/likeness.md)
   ```bash
   python -B scripts/take.py render "PROJECT" "JOB/try.rgb" --width 360
   python -B scripts/reel_export.py encode "JOB/ledger" "JOB/try.rgb" "JOB/draft.mp4" --draft
   python -B scripts/likeness.py "SOURCE.mp4" "JOB/ledger" "JOB/draft.mp4" "JOB/like01" --sheets
   ```
   Следующий проход пишет в новые имена (`try2.rgb`, `draft2.mp4`, `like02`) и добавляет `--before "JOB/draft.mp4"`.
7. **Правка.** Одна причина за проход, начиная с самой крупной: кадрирование, поза, силуэт, свет, детали. Перемерь тот же кадр. Стало хуже: верни прежний вариант. Вернись к шагу 5.

## 5. Выпуск, приёмка и отчёт
Полный рендер, когда худшие кадры перестали улучшаться или автор принял вид.
```bash
python -B scripts/take.py render "PROJECT" "JOB/film.rgb"
python -B scripts/reel_export.py encode "JOB/ledger" "JOB/film.rgb" "DEST/take.mp4"
python -B scripts/reel_export.py encode "JOB/ledger" "JOB/film.rgb" "JOB/pairs.mp4" --pair "SOURCE.mp4"
python -B scripts/reel.py audit "SOURCE.mp4" "JOB/ledger" "DEST/take.mp4" "JOB/audit" --sheets --strict-dark
```
Звук бери из присланного файла, если автор просил: `python -B scripts/reel_export.py sound "JOB/ledger" "SOURCE.mp4" "JOB/mix.wav"`, затем `--wav "JOB/mix.wav"` в обеих `encode`. Черновик (`--draft`) не сдавай. Надпись делай отдельным слоем поверх сцены, с кадра появления до кадра ухода.

Каждая проверка доказывает своё. Не выдавай одну за другую.

| Проверка | Что подтверждает | Чего не подтверждает |
|---|---|---|
| `take.py check` (дубль); `validate.py`, `gd.py check` (`take.json`) | формат, время, расчёт поз | вид кадра |
| `shotmap.py check` | точки модели попали в заданные цели | что цели верны |
| `likeness.py` | где картинка дальше от исходника | что ролик выглядит так же |
| `reel.py audit` (`timing_matched`) | кадры, PTS, склейки, длительность | картинку: она не сравнивается |
| просмотр пар из готового MP4 | сходство, пальцы, контакты, лицо | непросмотренные кадры |

Перед выдачей открой кадры из декодированного MP4, а не из черновика: худшие по likeness, обе стороны каждой склейки, контакты и крупные планы. [Критерии](references/quality.md)

В отчёте назови: файл и его размер, длительность, fps, звук; числа сходства до и после и худшие кадры с номером и временем; что просмотрено глазами (сколько кадров) и что только посчитано; что придумано (скрытые суставы, изнанка комнаты, неясные предметы); что всё ещё не похоже и что даст следующий проход.

Не пиши «один в один», пока видишь отличия: автор правит по этому списку. Если инструмент упал или его нет, скажи об этом и покажи, чем заменил. Сохрани [контрольную точку](references/memory.md): `checkpoint.py PROJECT --revision 0 --modules video --done "…" --next "…"`, номер и образец там. Не публикуй ролик и не обещай просмотров.

## 6. Помощники
Кусок от 15 полных кадров или 40 тыс. знаков, где нужен короткий итог, отдай `gd-3d:helper`. Его нет: субагенту Sonnet с усилием high. Субагентов нет или кусок меньше: сделай сам. Решения и приёмка твои. Чаты на Opus создаёт пользователь. [Правила](references/team.md)

## 7. Остальные задачи
Нет подходящей: [полный список](references/tasks.md) (облик, портреты, старые пути, каталог).

| Задача | Инструкция |
|---|---|
| Новый короткий ролик, монтаж, смена актёра | [shorts](references/shorts.md), [режиссура](references/directing.md) |
| Формат take.json, роли, камера, звук | [каналы](references/direction.md) |
| Взгляд, веки, брови, речь, рот | [мимика](references/expression.md), [рот](references/mouth_geometry.md) |
| Шаг, хват, контакты; кости и веса | [анимация](references/animation.md), [риг](references/rig.md) |
| Комната, улица, предметы; вода и берег | [окружение](references/environment.md), [серф](references/surf.md) |
| Свет, материалы, цвет, кожа | [свет](references/lighting.md), [кожа](references/skin.md) |
| Кадры, WAV, MP4 | [рендер](references/render.md) |
| Движок, журналы, архив; память проекта | [Godot](references/godot.md), [перенос](references/transfer.md), [память](references/memory.md) |
| Готовая Кейт, устройство сборки, обмен GLB | [native_dev](references/native_dev.md) |
