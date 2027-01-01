# Локальные эталоны

`python -B scripts/doctor.py catalog` проверяет пять GLB из `assets/cast/`, SHA-256, происхождение, веса и клипы. При расхождении останови только работу с этим набором. Не подбирай замену в кеше или прошлых проектах.

| ID | Персонаж |
|---|---|
| mira | Мира |
| beach_girl | Бичгерл |
| patrol | Патрульный |
| relay | Релей |
| vibeman | Вайбмен |

```sh
python -B scripts/gd.py init "PROJECT" --set studio --ref relay
python -B scripts/gd.py cast "PROJECT" alternate --ref mira
python -B scripts/gd.py cast "PROJECT" custom --model "DEST/own.glb"
python -B scripts/validate.py "PROJECT" --all-cast
```

Для выдачи точной копии после проверки скопируй `assets/cast/ID.glb` в свободный путь. Для нового актёра используй данные задачи и [генератор](character.md). Отдельно есть калиброванная [Кейт](kate.md). Команда `cast` регистрирует модель, оставляя исходный дубль как есть. Для смены модели выполни `python -B scripts/cut.py "PROJECT" "NEW" --recast lead alternate`. Эта команда меняет исполнителя роли lead на зарегистрированную модель alternate в новой копии. Время, камеры, пути, локальные скрипты и имена ролей сохраняются. История замены и прежний дубль лежат в edits. Проверь [контакты](animation.md) с учётом новой длины рук и ног. Для подстановки в пустую сцену добавь запись роли по [формату дубля](direction.md).

`--model` принимает собственный совместимый RIG-32 из текущей постановки. Импорт GLB сохраняет клипы, но не переносит отчёт сборки и калибровку губ. Для полного переноса используй [архив проекта](transfer.md).
