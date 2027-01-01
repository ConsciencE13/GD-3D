# Карта навыка для разработчика

Нужна тому, кто меняет код или тексты навыка. Для роликов и героев хватает [SKILL.md](SKILL.md), порядок правок и приёмка в [HANDOFF.md](HANDOFF.md). Здесь только нынешнее состояние, история в [CHANGELOG.md](CHANGELOG.md). Нашёл расхождение с кодом: верь коду и поправь строку.

- [Модули](#модули)
- [Два плеера](#два-плеера)
- [Данные и источники истины](#данные-и-источники-истины)
- [Неизменяемые контракты](#неизменяемые-контракты)
- [Среда](#среда)
- [Подводные камни](#подводные-камни)
- [Тесты](#тесты)
- [Термины](#термины)

## Модули

Карточка `modules/ID.json`: version, requires (мажор), owns (файлы), match (слова для `route.py`). У каждого файла ровно один владелец, это проверяет `release.py`.

| Модуль | Главные файлы | Роль |
|---|---|---|
| core | `route.py`, `doctor.py`, `release.py`, корневые `.md`, `agents/`, `subskills/` | вход, диагностика, пакет, версии, помощник |
| video | `ingest.py`, `reel.py`, `track.py`, `shotmap.py`, `take.py`, `pose_fit.py`, `action.py`, `reel_export.py`, `likeness.py`, `assets/reference` | приём MP4, измерение, карта кадров, плеер дубля, экспорт, сверка |
| character | `native_refs.py`, `studio*.py`, `relay*.py`, `design*.py`, `native.py`, `web_profile.py`, `expression*.py`, `toon*.py`, `pair*.py`, `atelier*.py` | герои, форма, мимика |
| rig | `rig_schema.py`, `rig_levels.py`, `rig_hand*.py`, `rig_face.py`, `rig_grasp.py`, `cast.py`, `assets/rig` | скелет, уровни, хват, реестр актёров |
| animation | `timeline.py`, `contacts.py`, `motion_fit.py` | проверка `take.json`, опора и хват |
| godot | `gd.py`, `transfer.py`, `template/film.gd` | проект, съёмка, архив |
| render / shorts | `movie.py`, `voice.py` / `cut.py`, `review.py`, `demo.py` | MP4 и реплики / монтаж с целым fps |
| environment / lighting | `scenery.py`, `assets/empty`, `marea`, `platform`, `surf`, `examples/headland`, `fir_bay`, `prop_edit.py` / `looks.py`, `captions.py`, `assets/looks` | площадки (каждая описана своим `site.json`) / стиль, свет, субтитры |
| directing / quality / memory | `board.py` / `validate.py`, `schemas/` / `checkpoint.py` | раскадровка / схемы / журнал решений |
| portrait / catalog | `scripts/portrait/` / `assets/cast/*.glb` | старый генератор GLB / пять старых GLB |

`pair*.py` и `atelier*.py` нужны не только старым проектам: нативная сборка берёт из них части, удалять нельзя.

## Два плеера

| | `film.gd` | `take_player.gd` |
|---|---|---|
| Данные | `take.json` | `reference/blocking.json` и `reference/stage.json` |
| Время | i/fps, fps целый | PTS исходника, дробная и переменная частота |
| Запуск | `gd.py check`, `stills`, `render` | `take.py check`, `render` |
| Камера | две точки на план | каждый кадр |
| Кости | добавка к клипу | абсолютный локальный поворот |
| IK, предмет в кисти, надпись | нет | есть |
| Стили `looks.py`, мимика `expression.py` | есть | не подключаются. Из `look` читает `skin`, `msaa`, `grade`, `dither`, `pixel`; лицо через `hook` |

## Данные и источники истины

| Файл | Что хранит | Правило |
|---|---|---|
| `take.json` (формат `"0.1"`) | размер, целый fps, планы, роли, клипы, рот, звук | источник монтажа для `film.gd` |
| `blocking.json` | каналы по кадрам | создаёт `shotmap.py bake` из `staging.json`. Руками не правят |
| `reference/stage.json` | роли, предметы, точки, надписи | создаёт `take.py init`, дальше правят руками; `init --update` правки сохраняет |
| `cast.json` | актёры, SHA-256, уровень рига | хеши вручную не правят |
| `gd-3d.json` | версия навыка, собравшая проект и плеер | пишет `gd.py` и `take.py` |
| `environment.tscn` | предметы и свет | ручные правки важнее генератора |
| `cast/ID/profile.tres` | 12 целых −100…100 | можно менять, остальные ресурсы актёра под хешем |
| `source/ID/design.json`, `base.gdseed` | разметка листов, ZIP с массивами | вход сборки, хеш входит в профиль HTML |
| `ledger/timing.json` | SHA исходника, PTS дробями, склейки, сдвиг звука | не редактировать, пересканировать |
| `expression/score.json` | сценарий лица | правят его и пересобирают слой |
| `.3dpsx/0000000N.json` | журнал решений | пишет `checkpoint.py` |

## Неизменяемые контракты

- **RIG-32.** Первые 32 кости в порядке `rig_schema.NAMES` у всех уровней: `core` 32, `hands` 52, `full` 77 и больше. Новые кости только дописываются следом. T-поза из одних смещений, Y вверх, лицо к +Z, метры, `.R` и `.L` это стороны героя. До четырёх весов на вершину.
- Ровно пять клипов: Stand, Walk_In_Place, Head_Turn, Hand_Signal, Jump_Roll.
- **12 параметров профиля** по порядку: chest waist hips depth arms width jaw nose eyes spacing smile brow. Порядок общий для `profile.gd` и `web_profile.py`.
- Форматы: дубль 0.1; GLB `skillVersion 2.0.1`, скин `psx-body-32`; `gd-psx-pair/0.9`; `gd-3d-native/1`; `gd-3d-profile/1`; архив `gd-psx-project/1`; карта кадров 1.
- Склейка видна на первом кадре с t ≥ at, конец исключён. Поза считается от абсолютного времени, `delta` не накапливается.
- Масштаб рига: рост в см / 176,9.
- WAV PCM16 48 кГц, размеры кадра чётные, экспорт BT.709 с метками.
- Правка файла модуля поднимает его версию (`release.py --since HEAD` в репозитории Git).

## Среда

- Python 3.11+ и `requirements.txt`. Для `track.py` нужен OpenCV, для людей ещё MediaPipe с моделями. Godot 4.5+, проверена 4.6.3.
- Движок ищется так: `GODOT4`, `GODOT`, портативная копия 4.6.3 в Windows, `godot4`, `godot` (`gd.find_binary`).
- Без экрана работает `check`. Для `stills` и `render` в Linux нужен `xvfb-run -a`. Драйвер меняет `GDPSX_DRIVER`.
- Съёмка прерывается, если нет нового кадра: `gd.py` через 180 с (`GDPSX_STALL`), `take.py` через 240 с. У `gd.py check` предел 100 с плюс 3 с на кадр.
- Служебные окна Godot скрыты (`gd.hidden`).
- Все команды печатают UTF-8 (иначе на Windows с cp1252 падали на русском тексте); новой команде добавляй те же две строки `reconfigure`, это проверяет тест.

## Подводные камни

1. В `gl_compatibility` свои ALBEDO и EMISSION это экранный цвет. Линейное значение без кодирования даёт кислотный тон. Проверяй плашкой известного цвета.
2. В `take.json` повороты `bones` складываются с клипом. Под абсолютную позу ставь Stand и вычитай его поворот.
3. `smooth` тормозит в каждом ключе. Для непрерывного движения бери `spline` или `linear`.
4. Порог склейки 24 может пропустить смену похожих планов. Смотри все листы.
5. `--cuts` забирает все числа после себя: ставь его после путей.
6. Слой лица привязан к точному размеру атласа (`assets/expression/profiles.json`). Другой атлас драйвер отклонит.
7. `likeness.py` и `reel.py audit` меряют разное: `timing_matched` говорит только о времени.
8. `doctor`, `check` и `validate` не смотрят на картинку. Открывай PNG.
9. `checkpoint.py` сам следит за `take.json`, `cast.json`, `project.godot`, файлами `reference/`, `blocking.json`, `*_keys.json` и скриптом площадки. Остальное назови в `--track`.
10. `shotmap.py bake` создаёт папку, но не перезаписывает файл; повёрнутый и нечётный ролик отклоняет.
11. Годные для приёмки числа `likeness` подобраны на одном ролике, для другого стиля это начало.

## Тесты

```bash
python -B -m unittest discover -s tests      # несколько минут, Godot не нужен
python -B scripts/release.py                 # владельцы файлов
python -B tests/smoke.py "NEW" --stills --movie   # с движком
```

- С движком: `GD_PROP_TEST=1`, `GD_SURF_TEST=1`, `GD_TAKE_TEST=1`, кадры плеера `GD_TAKE_TEST=draw`.
- В копии из пакета нет четырёх GLB каталога и листов патрульного (`OMIT` в `release.py`). Тесты, которым они нужны, там падают: сравнивай список падений с нетронутой копией, а не с нулём.

## Термины

Роль (`actors[].id`) и исполнитель (`actors[].cast`) различаются. Дубль: `take.json` или карта с плеером. Экспозиция: один кадр со своим PTS. Ledger: папка после `reel.py scan`, в задании `JOB/ledger`. Площадка: окружение сцены. `source` и `cinema`: материал без света и со светом.
