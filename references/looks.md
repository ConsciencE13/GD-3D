# Стили, субтитры, слои, толпа, лампы
Один слой `assets/looks` для сцен на `film.gd`. Без полей ниже картинка прежняя.

Дубль по референсу (`take.py`, `reference/`) стиль сам не подключает: из `look` он берёт только `skin`, `msaa`, `grade`, `dither`, `pixel`. Если задано больше, `looks.py install`, `take.py init`, `check` и `render` вернут это в `warnings`. Готового `hook` для дубля в навыке нет и этот путь не проверялся: либо напиши свой (`func sample(player, i)`, площадка это `player.backdrop`, подключение ниже) и открой кадры, либо скажи автору, что стиля в ролике не будет.

```
python scripts/looks.py list
python scripts/looks.py install PROJECT --connect --look ps2_hd
python scripts/captions.py bake text.srt --out PROJECT/captions.json --style pop --mode chunk --fps 30
python scripts/looks.py check PROJECT
```
`install` кладёт `looks/` в проект, `--connect` вставляет вызовы в его `film.gd`. Старый `skin.gdshader` проекта заменит `--refresh`.

## Подключение в своём плеере
После площадки и актёров (не в режиме check): `looks = load("res://looks/look.gd").mount(stage, take)`, проверить `looks.problem`.
В конце `sample(t)`, после площадки: `looks.sample(t)`. Только стиль: `apply_look(stage, look)`, `look` это имя или объект.
Слои экрана: `grade` 8, отделка стиля 9, субтитры 17.

## Стиль: `look.preset`
`ps2_hd`, `lowpoly_night`, `soft_plastic`, `warm_island`. Любое поле можно переопределить рядом: `surface`, `objects`, `texel_mm` (face, body, objects в мм), `finish`, `finish_keys` (`{"fade":[[2,0],[2.4,1]]}`), `env`. `grade` и `dither` ставь 0.
- Размер текселя считается по плотности атласа лица и тела. Детали с цветом в вершинах (рубашка Релея) атласа не имеют и остаются гладкими.
- В `ps2_hd` свет на актёре нарисован стилем: лампы площадки на него не действуют, только лампы из `lights`. Тень от солнца он на себя не принимает.
- Материалы площадки: меняются обычные непрозрачные `StandardMaterial3D`. Прозрачные, неосвещённые и свои шейдеры остаются. Узел с метаданными `look_keep` не трогается. Карты нормалей и блеска при замене теряются.

## Субтитры
Вход: SRT, VTT или JSON `{"cues":[{"at","end","text"|"words":[{"text","at","end","key","color"}],"style","y"}],"badges":[...],"styles":{},"safe":{}}`. Выделение: `*слово*`.
Режимы: `phrase` фраза, `chunk` по 1-3 слова, `word` слово входит, звучит, гаснет. Стили: `captions.py styles`.
Без времени слов CLI делит фразу по числу букв и предупреждает: это оценка, не речь.
Плашки: `{"kind":"calendar","top":"ДЕНЬ","main":"1","bottom":"ИЗ 15","in":1,"out":3,"at":[0.16,0.14]}` или `{"kind":"tag","text":"День 1 из 15",...}`. Плашка и заголовок друг друга не обходят: разводи их через `at` и `y`.
Шрифты: сокращённые Rubik, Press Start 2P, Literata под OFL 1.1, внутренние имена изменены, лицензии рядом.

## Слои, толпа, лампы (поля `take.json`)
- `plates`: `id, file, depth, scale, fit, at, drift, sway, haze, blur, parallax, shots, in, out`. Слой стоит в мире, параллакс даёт камера. Общая дымка: `air: {density, color, from}`.
- `crowd`: `id, count, seed, area:[x0,z0,x1,z1], motion: idle|walk|cheer, face, two_way, route, keep_out, shadow, in, out`. Люди простые, для второго плана. Тень отбрасывают, на себя не принимают.
- `lights`: `id, kind: omni|spot|sun, pos, aim, range, angle, shadow, energy, color, ease, pulses, blink, lens` или `node` готовой лампы. Ключи `[[t, значение]]`. `lens` зажигает стекло лампы. Свои `lights` заменяют лампы стиля. До 8 ламп на сетку.
