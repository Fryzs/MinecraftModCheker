# Windows x64 deployment runbook для AI-агента

## Цель

Получить проверенный unsigned portable-архив Mod Flow для Windows x64:

- `artifacts/ModFlow-<version>-Windows-x64.zip`;
- `artifacts/ModFlow-<version>-Windows-x64.zip.sha256`.

Этот документ предназначен для AI-агента, работающего в Windows PowerShell или
на GitHub Actions runner. Он не разрешает commit, push, tag, release или загрузку
артефакта во внешнее хранилище без отдельного подтверждения пользователя.

## Обязательное окружение

- Windows 10/11 x64 или GitHub `windows-latest`;
- Python 3.12 x64 в `PATH`;
- Visual Studio 2022 Build Tools;
- workload `Desktop development with C++` или компонент
  `Microsoft.VisualStudio.Component.VC.Tools.x86.x64`;
- доступ к PyPI для первой установки зависимостей.

Windows-сборку нельзя объявлять готовой по результатам Linux `compileall` или
Linux `.bin`. Итоговый `ModFlow.exe` должен быть создан и запущен на Windows.

## Запреты

AI-агент не должен:

- добавлять Service Account JSON, private key или credential store export в ZIP;
- отключать unit-тесты или smoke-тесты ради зелёной сборки;
- заменять `standalone` на `onefile` без проверки startup, ресурсов и keyring;
- называть unsigned EXE подписанным или скрывать предупреждение SmartScreen;
- публиковать release/tag без явного разрешения;
- менять версию только в одном файле: `pyproject.toml` и deployment metadata
  проверяются тестом на согласованность.

## Локальная сборка

Открыть PowerShell в корне чистого checkout:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
py -3.12 -m venv .venv-build
.\.venv-build\Scripts\Activate.ps1
python -m pip install --upgrade pip
.\tools\build-windows.ps1
```

Скрипт самостоятельно выполняет следующие gate’ы:

1. Устанавливает проект, Nuitka, `ordered-set` и `zstandard`.
2. Запускает весь `unittest` suite с Qt offscreen backend.
3. Находит MSVC x64 через `vswhere.exe` и активирует DevShell.
4. Вызывает `pyside6-deploy -c pysidedeploy.spec -f`.
5. Запускает упакованный `ModFlow.exe --help`.
6. Запускает упакованный GUI с `MODFLOW_GUI_SMOKE_TEST=1`.
7. Проверяет SVG, Geist и тексты лицензий внутри standalone-каталога.
8. Создаёт ZIP, `BUILD-INFO.txt` и SHA-256.

Параметры `-SkipInstall` и `-SkipTests` допустимы только для локальной диагностики.
Они не допускаются для артефакта, который будет передан пользователю.

## Проверка результата

```powershell
$zip = Get-ChildItem .\artifacts\ModFlow-*-Windows-x64.zip |
    Sort-Object LastWriteTime -Descending |
    Select-Object -First 1

if (-not $zip) { throw "Windows ZIP was not produced" }
Get-Content "$($zip.FullName).sha256"
Get-FileHash $zip.FullName -Algorithm SHA256
```

Хэш из `Get-FileHash` должен совпасть с `.sha256`. В ZIP должны находиться
`ModFlow.exe`, Qt DLL/plugins, `modflow/assets/` и `BUILD-INFO.txt`.

## GitHub Actions

Workflow находится в `.github/workflows/windows-build.yml` и запускается:

- вручную через `workflow_dispatch`, когда файл присутствует в default branch;
- при push тега `v*`.

AI-агент сначала проверяет разрешение пользователя на внешние изменения. После
разрешения он запускает workflow, ждёт завершения job `build-windows-x64`,
проверяет, что upload step не пропущен, и скачивает artifact
`ModFlow-Windows-x64`. Зелёный unit-test workflow без uploaded ZIP не считается
Windows-релизом.

## Диагностика

| Ошибка | Действие |
| --- | --- |
| `vswhere.exe was not found` | Установить Visual Studio 2022 Build Tools |
| `MSVC x64 build tools were not found` | Добавить C++ x64 component |
| `pyside6-deploy.exe was not installed` | Проверить активный venv и `python -m pip show PySide6` |
| EXE не стартует | Не упаковывать ZIP; сохранить traceback/build log |
| Не найден `modflow/assets` | Проверить `--include-data-dir` в spec |
| CLI smoke не выводит help | Сохранить console mode `attach`, проверить stdout |
| SmartScreen предупреждает | Сообщить, что сборка unsigned; не обходить policy |

## Формат итогового отчёта

AI-агент сообщает только проверенные факты:

```text
Version: <version>
Runner: <Windows version / GitHub runner image>
Tests: <passed count>
Packaged CLI smoke: PASS/FAIL
Packaged GUI smoke: PASS/FAIL
Artifact: <exact filename>
SHA-256: <hash>
Code signing: unsigned/signed with verified subject
Remaining boundary: <manual Windows launch, SmartScreen, signing, or none>
```
