# Архитектура Mod Flow

## Назначение

Mod Flow находит конкретную папку `mods`, получает кандидаты из локальных файлов
или Google Drive, проверяет JAR и устанавливает выбранные файлы обратимой
транзакцией. Приложение не управляет лаунчером и не меняет файлы игры, пока
пользователь явно не подтвердит установку.

## Точки входа

- `python -m modflow` запускает GUI.
- `python -m modflow --help` и остальные CLI-флаги передаются в `modflow.cli`.
- `modflow_app.py` является входом для `pyside6-deploy` и использует тот же
  диспетчер, что и модульный запуск.
- Linux desktop ID: `local.aventine.MinecraftModChecker`.

GUI и CLI обязаны вызывать один и тот же scanner, target discovery и installer.
Отдельная реализация проверки для интерфейса не допускается.

## Модули

| Модуль | Ответственность |
| --- | --- |
| `application.py` | Координация окна, переходов и пользовательских действий |
| `presentation.py` | Чистое представление banner state и генерация QSS |
| `dialogs.py` | Диалоги, не меняющие состояние приложения |
| `preferences.py` | Типизированный доступ к `QSettings` |
| `tasks.py` | Выполнение операций в `QThreadPool` и доставка сигналов в GUI |
| `targets.py` | Ограниченный поиск папок `mods` и состояние процесса Minecraft |
| `drive.py` | Service Account, Drive API и staging загрузок |
| `scanner.py` | ZIP/CRC, metadata, совместимость, static checks и ClamAV |
| `installer.py` | Карантин конфликтов, атомарная публикация и receipt |
| `models.py` | Данные и типизированные состояния без UI-зависимостей |
| `ui.py` | Палитра, SVG-иконки и delegates таблицы |

## Потоки операций

### Google Drive

1. Получить Service Account из системного credential store.
2. Сравнить удалённые JAR с выбранной папкой.
3. Скачать изменения во временный staging.
4. Выполнить тот же `scan_many`, который используется для локальных файлов.
5. Показать результаты; ничего не устанавливать автоматически.
6. После подтверждения вызвать `install_results`.

### Локальный JAR

1. Пользователь выбирает один или несколько `.jar`.
2. Scanner проверяет каждый файл вне целевой папки.
3. Установить можно только отмеченные и не заблокированные результаты.

### Установка

1. Повторно проверить, что Minecraft не использует целевую папку.
2. Определить конфликты только по имени файла или mod ID.
3. Перенести конфликтующие JAR в `recycle_bin/mod-flow-<transaction>`.
4. Скопировать новые байты во временные файлы и сверить SHA-256.
5. Выполнить атомарный rename и записать `receipt.json`.
6. При ошибке откатить изменения текущей транзакции.

## Инварианты

- Не удалять неизвестные локальные JAR только потому, что их нет в Google Drive.
- Не хранить Service Account JSON или private key в репозитории и сборке.
- Не заявлять, что JAR безопасен: scanner даёт ограниченные свидетельства.
- Не устанавливать файл при `RuntimeState.RUNNING` или `RuntimeState.UNKNOWN`.
- Не выполнять сетевые запросы и файловый I/O в GUI thread.
- Не добавлять строковые UI-state рядом с `SyncState` и `ViewState`.
- Не дублировать бизнес-логику между CLI и GUI.

## Проверки перед изменением

```bash
python -m compileall -q modflow modflow_app.py
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
meson test -C build --print-errorlogs
```

Изменение discovery требует тестов Linux и Windows path layouts. Изменение
scanner требует негативного JAR fixture. Изменение installer требует проверки
receipt, quarantine и отката. Изменение desktop identity требует свежего запуска
через `.desktop`, а не только проверки установленного файла.
