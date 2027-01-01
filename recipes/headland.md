# Мыс и маяк

Воспроизводимый пример окружения без актёров. Из корня репозитория выбери новый путь PROJECT и свободную папку PNG.

```sh
python -B scripts/gd.py init "PROJECT" --set headland
python -B scripts/validate.py "PROJECT"
python -B scripts/gd.py check "PROJECT"
python -B scripts/gd.py stills "PROJECT" --at 0 --width 960 --out "PNG"
```

Контрольный вид включает настил и фонарь слева, ограду и цветы, отражение солнца, дальнюю скалу и маяк справа. Проверь, что каждая опора доходит до поверхности настила. Для второго ракурса с жестом создай отдельную папку через `gd.py init "SECOND" --set headland --ref mira`.

Геометрия и свет описаны в `headland.gd`, небо в `dusk.gdshader`, отражения в `tide.gdshader`, ореол в `halo.gdshader`. Сохрани сид и разнесение планов. Для переноса приёма в новую локацию пересчитай размеры по её камере. Не повторяй маяк без сюжетной причины.
