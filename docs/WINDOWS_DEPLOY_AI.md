# Посібник розгортання Windows x64 для ШІ-агента

## Мета

Отримати перевірений непідписаний переносний архів Mod Flow для Windows x64:

- `artifacts/ModFlow-<version>-Windows-x64.zip`;
- `artifacts/ModFlow-<version>-Windows-x64.zip.sha256`.

Цей документ призначено для ШІ-агента, який працює у Windows PowerShell або
в середовищі GitHub Actions. Він не дозволяє створення коміту, надсилання змін,
тега чи релізу, а також завантаження артефакту до зовнішнього сховища без
окремого підтвердження користувача.

## Обов'язкове середовище

- Windows 10/11 x64 або GitHub `windows-latest`;
- Python 3.12 x64 у `PATH`;
- Visual Studio 2022 Build Tools;
- робочий набір `Desktop development with C++` або компонент
  `Microsoft.VisualStudio.Component.VC.Tools.x86.x64`;
- доступ до PyPI для першого встановлення залежностей.

Windows-збірку не можна оголошувати готовою за результатами Linux `compileall`
або Linux `.bin`. Підсумковий `ModFlow.exe` має бути створено й запущено у
Windows.

## Заборони

ШІ-агент не повинен:

- додавати Service Account JSON, приватний ключ або експорт сховища облікових
  даних до ZIP;
- вимикати модульні тести чи перевірки запуску заради зеленої збірки;
- замінювати `standalone` на `onefile` без перевірки запуску, ресурсів і
  `keyring`;
- називати непідписаний EXE підписаним або приховувати попередження SmartScreen;
- публікувати реліз чи тег без явного дозволу;
- змінювати версію лише в одному файлі: `pyproject.toml` і метадані розгортання
  перевіряються тестом на узгодженість.

## Локальна збірка

Відкрийте PowerShell у корені чистої робочої копії:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
.\scripts\build-windows.ps1 -Clean -Install
```

Скрипт самостійно виконує такі обов'язкові перевірки:

1. Встановлює проєкт, Nuitka, `ordered-set` і `zstandard`.
2. Запускає повний набір `unittest` із позаекранним бекендом Qt.
3. Знаходить MSVC x64 через `vswhere.exe` і активує DevShell.
4. Викликає `pyside6-deploy -c pysidedeploy.spec -f`.
5. Запускає упакований `ModFlow.exe --help`.
6. Запускає упакований GUI з `MODFLOW_GUI_SMOKE_TEST=1`.
7. Перевіряє SVG, Geist і тексти ліцензій усередині автономного каталогу.
8. Створює ZIP, `BUILD-INFO.txt` і SHA-256.

Параметри `-SkipInstall` і `-SkipTests` дозволено використовувати лише для
локальної діагностики. Вони не допускаються для артефакту, який буде передано
користувачеві.

## Перевірка результату

```powershell
Get-ChildItem .\artifacts
Get-FileHash .\artifacts\ModFlow-*-Windows-x64.zip -Algorithm SHA256
Expand-Archive .\artifacts\ModFlow-*-Windows-x64.zip -DestinationPath .\artifacts\inspection
Get-ChildItem .\artifacts\inspection -Recurse
```

Хеш із `Get-FileHash` має збігатися з `.sha256`. ZIP повинен містити
`ModFlow.exe`, DLL/плагіни Qt, `modflow/assets/` і `BUILD-INFO.txt`.

## GitHub Actions

Робочий процес міститься в `.github/workflows/windows-build.yml` і запускається:

- вручну через `workflow_dispatch`, коли файл є в гілці за замовчуванням;
- після надсилання тега `v*` до репозиторію.

ШІ-агент спочатку перевіряє дозвіл користувача на зовнішні зміни. Після
отримання дозволу він запускає робочий процес, чекає завершення завдання
`build-windows-x64`, перевіряє, що крок завантаження не пропущено, і завантажує
артефакт `ModFlow-Windows-x64`. Зелений робочий процес модульних тестів без
завантаженого ZIP не вважається Windows-релізом.

## Діагностика

| Помилка | Дія |
| --- | --- |
| `vswhere.exe was not found` | Встановити Visual Studio 2022 Build Tools |
| `MSVC x64 build tools were not found` | Додати компонент C++ x64 |
| `pyside6-deploy.exe was not installed` | Перевірити активний venv і `python -m pip show PySide6` |
| EXE не запускається | Не пакувати ZIP; зберегти трасування помилки та журнал збірки |
| Не знайдено `modflow/assets` | Перевірити `--include-data-dir` у файлі специфікації |
| Перевірка запуску CLI не виводить довідку | Зберегти режим консолі `attach`, перевірити stdout |
| `CredWrite` повертає 1783 | Використати версію 0.6.1 або новішу, де Service Account поділено на записи допустимого розміру |
| SmartScreen попереджає | Повідомити, що збірка непідписана; не обходити політику |

## Формат підсумкового звіту

ШІ-агент повідомляє лише перевірені факти:

```text
Версія: <версія>
Середовище: <версія Windows / образ середовища GitHub>
Тести: <кількість пройдених тестів>
Перевірка запуску упакованого CLI: PASS/FAIL
Перевірка запуску упакованого GUI: PASS/FAIL
Артефакт: <точна назва файлу>
SHA-256: <контрольна сума>
Підписування коду: <непідписаний / підписаний із перевіреним суб'єктом>
Неперевірена межа: <ручний запуск у Windows, SmartScreen, підписування або відсутня>
```
