# Семейство toon: глина и мягкий пластик

Один сборщик, два материала. Голова, рот, веки, волосы и тело строятся кодом, портретные листы не нужны. Тело стоит на RIG-32 и играет пять клипов каталога. Мимика живёт в отдельном слое `PROJECT/toon`.

```sh
python -B scripts/gd.py init "PROJECT" --set empty
python -B scripts/toon.py "PROJECT" --id hero --style clay --recipe "hero.json" --stage
python -B scripts/toon.py "PROJECT" --play "play.json"
```

Без `--recipe` собирается образец стиля: `assets/toon/clay.json` или `plastic.json`. Рецепт содержит только правки, например `{"colors":{"skin":"#c98d6a"},"hair":{"kind":"balls"}}`. Незнакомое поле и число дальше 2,5 раза от образца отклоняются. `--stage` заменяет environment.tscn фоном и светом стиля. Перед `--play` добавь роль с `"cast":"hero"` в take.json.

## Мимика и рывки

Образец: `assets/toon/demo_play.json`. Время в секундах от начала дубля, внутри дорожки растёт.

| Поле | Ключ |
|---|---|
| gaze | `[t, рыскание°, тангаж°]` |
| blink | `t` начала, цикл около 117 мс |
| lids | `[t, верхнее, нижнее, наклон]`, -1..1 |
| brow | `[t, левая, правая, наклон]` |
| mouth | `[t, форма, доля]`: closed, open, wide, round, teeth, smile |
| squash | `[t, сжатие]`, 1 = покой |
| snap | `{at, frames, bones, hands:{R,L}, move}`: поза и удержание. Кисти: open, relax, fist, point |

Из GDScript: `toon_layer.pose_face("lead", {"gaze":Vector2(10,0), "blink":0.5, "mouth":{"open":1.0}})`. Волосы помнят позы головы 2/30 и 4/30 с назад, они вычисляются заново из времени.

## Цвет

Плашка 220,161,132 при свете энергии 1 возвращает те же числа. В gl_compatibility COLOR вершины приходит в шейдер уже линейным, второй перевод делал кожу тёмно-красной. Forward+ не проверялся.
