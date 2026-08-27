# Mod Flow

Кроссплатформенный Qt-инструмент для проверки и обратимой установки
Minecraft-модов в конкретную папку `mods`. Общая кодовая база работает в
Windows и Linux и не управляет каким-либо лаунчером.

## Возможности

1. Автоматически находит папки `mods` в стандартном `.minecraft` и в
   ограниченном наборе известных корней приложений.
2. Позволяет выбрать любую папку `mods` или корень Minecraft вручную.
3. Принимает локальные JAR или загружает только новые/изменившиеся JAR из
   настроенной Google Drive-папки.
4. Проверяет SHA-256, ZIP/CRC, безопасные пути архива, loader metadata,
   заявленный диапазон Minecraft и ограниченные статические индикаторы.
5. Использует ClamAV, если `clamscan` доступен. Его отсутствие показывается как
   отдельное предупреждение.
6. Устанавливает выбранные файлы одной транзакцией. Заменяемые JAR перемещаются
   в `recycle_bin`, а `receipt.json` сохраняет полный план отката.
7. Блокирует изменение папки, если она используется запущенным процессом
   Minecraft или состояние процесса нельзя надежно подтвердить.

Отсутствие структурных или антивирусных срабатываний не является гарантией
безопасности JAR.

## Автопоиск

В Linux проверяются `~/.minecraft`, XDG data home, актуальные и старые корни
Modrinth App, стандартные каталоги CurseForge и несколько распространенных
корней лаунчеров/Flatpak. В Windows проверяются `%APPDATA%\.minecraft`,
`%APPDATA%\ModrinthApp`, стандартный каталог CurseForge и распространенные
корни приложений в `%APPDATA%`.

Поиск ограничен глубиной и количеством каталогов. Mod Flow не обходит весь
домашний каталог, не следует по симлинкам и добавляет только директории с именем
`mods`. Найденный путь является обычной файловой целью: приложение не требует
API лаунчера, не запускает его и не меняет его настройки.

Дополнительные пути можно передать через переменную `MODFLOW_MODS_DIRS`, разделив
их системным разделителем путей. Ручные пути сохраняются через `QSettings`.

Если рядом найден совместимый `mmc-pack.json`, Mod Flow читает из него версию
Minecraft и loader. В остальных случаях совместимость не угадывается: каждый
JAR получает предупреждение о необходимости ручной проверки версии.

## Google Drive

Исходный Folder ID `1RnswiA8_a2gawsEiDqvflwwLqhc1JcDH` настроен в коде. Для
приватной папки пользователь выбирает `service-account.json`; его `client_email`
должен иметь как минимум Viewer-доступ.

После проверки сохраняются только `client_email` и RSA private key:

- Windows: через backend Windows Credential Manager библиотеки `keyring`;
- Linux: через Secret Service/KWallet backend `keyring`, с `secret-tool` как
  fallback для GNOME Keyring.

Ключ не копируется в репозиторий или открытый конфигурационный файл. Для
автоматизированного запуска путь можно передать через
`MODFLOW_GOOGLE_SERVICE_ACCOUNT`.

После подключения ключа Mod Flow по умолчанию один раз проверяет Google Drive
при запуске. Настройку можно отключить на главном экране. Автоматическая
проверка только сравнивает файлы, загружает изменённые JAR во временную папку и
анализирует их. Установка всегда требует отдельного подтверждения.

## Запуск

Нужны Python 3.11+ и зависимости из `pyproject.toml`: PySide6, cryptography,
keyring, platformdirs и psutil.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m modflow
```

В Windows активация окружения и запуск выглядят так:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
py -m pip install -e .
py -m modflow
```

Linux launcher из репозитория:

```bash
./run-modflow
```

## Визуальные ресурсы

Интерфейс следует системной Qt-палитре и акцентному цвету. Знак Mod Flow
является оригинальным ресурсом проекта. Иконки управления взяты из
[Lucide](https://lucide.dev/) и распространяются по лицензии ISC/MIT. Полный текст
лицензии хранится в `modflow/assets/icons/LICENSE.lucide.txt`.

Шрифт [Geist](https://vercel.com/font) встроен для одинаковой типографики в Windows и Linux. Текст
лицензии OFL-1.1 хранится в `modflow/assets/fonts/LICENSE.geist.txt`.

## Архитектура

Границы модулей, потоки синхронизации и установки, а также обязательные
инварианты описаны в [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md). Исправление
Linux launcher/window identity документировано в
[`docs/LINUX_DESKTOP.md`](docs/LINUX_DESKTOP.md).

## CLI

```bash
./run-modflow --list-targets
./run-modflow --list-targets --json
./run-modflow --audit candidate.jar --mods-dir ~/.minecraft/mods --json
./run-modflow --audit-folder --mods-dir ~/.minecraft/mods
./run-modflow --audit candidate.jar --mods-dir ~/.minecraft/mods --install
```

Без `--mods-dir` CLI использует первый результат автопоиска. Установка никогда
не выполняется без явного `--install`.

## Тесты и Linux-установка

```bash
python -m unittest discover -s tests -v

meson setup build --prefix="$HOME/.local"
meson compile -C build
meson test -C build
meson install -C build
```

Desktop ID: `local.aventine.MinecraftModChecker`.

## Windows x64 portable

На Windows 10/11 x64 нужны Python 3.12 и Visual Studio 2022 Build Tools с
MSVC x64. Скрипт устанавливает Python-зависимости, запускает unit-тесты,
собирает standalone-каталог, проверяет CLI и GUI, а затем создает portable ZIP:

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\build-windows.ps1
```

Результаты появятся в `artifacts/`:

- `ModFlow-<version>-Windows-x64.zip`;
- `ModFlow-<version>-Windows-x64.zip.sha256`.

Ту же сборку можно запустить в GitHub Actions вручную через workflow
`Windows portable build`; также она запускается для тегов `v*`. ZIP и SHA-256
публикуются как workflow artifact на 14 дней.

Точный runbook для AI-агента, включая запреты, success gates и формат
отчёта: [`docs/WINDOWS_DEPLOY_AI.md`](docs/WINDOWS_DEPLOY_AI.md).

Сборка пока не подписана цифровым сертификатом, поэтому Windows SmartScreen может
показать предупреждение. MSI/MSIX-установщик и code signing являются отдельными
этапами публикации.

## Linux build

Qt for Python собирает нативный пакет отдельно в каждой целевой ОС. В Linux
`pyside6-deploy` создаёт исполняемый `.bin`; AppImage или Flatpak требуют отдельной
упаковки.

Разбор рисков исходной WinForms-реализации находится в
[`docs/LOGIC_REVIEW.md`](docs/LOGIC_REVIEW.md).
