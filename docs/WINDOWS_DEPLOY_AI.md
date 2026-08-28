# Посібник збирання Windows x64 для Codex і Gemini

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

## Контракт виконання агента

Codex або Gemini мають працювати з наявною робочою копією, а не створювати
паралельний проєкт чи переписувати скрипт збирання. Перед першою зміною агент:

1. виконує `git status --short` і `git rev-parse HEAD`;
2. читає `pyproject.toml`, `pysidedeploy.spec`, `tools/build-windows.ps1` і цей
   документ;
3. перевіряє, що працює у Windows x64 та використовує Python 3.12 x64;
4. не скидає й не перезаписує наявні незакомічені зміни;
5. не додає секрети до командного рядка, журналу, prompt або артефакту.

Якщо робоче дерево має зміни, збірка може використовуватися для локальної
перевірки, але підсумковий звіт повинен містити позначку `dirty`. Такий ZIP не
можна називати відтворюваним релізним артефактом.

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

Відкрийте PowerShell у корені робочої копії. Спочатку виконайте preflight:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
git status --short
git rev-parse HEAD
py -3.12 -c "import platform,struct; print(platform.platform()); print(struct.calcsize('P') * 8)"
& "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe" `
  -latest -products * `
  -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 `
  -property installationPath
Get-ChildItem -Path . -Filter "service-account.json" -Recurse
```

Остання команда не повинна знаходити ключ усередині дерева, яке буде
пакуватися. Після preflight виконайте канонічну збірку:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
.\tools\build-windows.ps1
```

У `tools/build-windows.ps1` немає параметрів `-Clean` або `-Install`. Агент не
повинен вигадувати їх чи підміняти шлях `tools` на `scripts`.

Скрипт самостійно виконує такі обов'язкові перевірки:

1. Встановлює проєкт, Nuitka, `ordered-set` і `zstandard`.
2. Запускає повний набір `unittest` із позаекранним бекендом Qt.
3. Знаходить MSVC x64 через `vswhere.exe` і активує DevShell.
4. Викликає `pyside6-deploy -c pysidedeploy.spec -f`.
5. Запускає упакований `ModFlow.exe --help`.
6. Запускає упакований GUI з `MODFLOW_GUI_SMOKE_TEST=1`.
7. Перевіряє SVG, 3D preview instance, WAV, Geist і тексти ліцензій усередині
   автономного каталогу.
8. Перевіряє, що Windows CLI не показує параметра ClamAV.
9. Створює ZIP, `BUILD-INFO.txt` і SHA-256.

Параметри `-SkipInstall` і `-SkipTests` дозволено використовувати лише для
локальної діагностики. Вони не допускаються для артефакту, який буде передано
користувачеві.

## Готовий prompt для Codex

```text
Працюй у поточному checkout Mod Flow на Windows x64. Не створюй інший проєкт,
не скидай незакомічені зміни й не коміть або не публікуй без окремого дозволу.
Прочитай docs/WINDOWS_DEPLOY_AI.md, pyproject.toml, pysidedeploy.spec і
tools/build-windows.ps1. Покажи git status --short та поточний commit. Перевір
Python 3.12 x64 і MSVC x64. Переконайся, що service-account.json не потрапить
до пакета. Запусти .\tools\build-windows.ps1 без -SkipInstall і -SkipTests.
Після завершення окремо перевір ZIP, SHA-256, ModFlow.exe --help, GUI smoke,
Qt Multimedia plugin, assets/previews та assets/sounds. Не виправляй помилку
вимкненням перевірки. У фіналі наведи точні команди, exit codes, версію,
commit, dirty/clean, назву ZIP, SHA-256, стан CLI/GUI smoke й неперевірені межі.
```

Codex має виконувати команди через доступний terminal tool і посилатися на
фактичний stdout/stderr. План або текст команди без її запуску не є доказом
збірки.

## Готовий prompt для Gemini

```text
Виконай перевірену portable-збірку Mod Flow у поточному Windows checkout.
Спочатку прочитай docs/WINDOWS_DEPLOY_AI.md і покажи git status --short,
git rev-parse HEAD, версію Python та шлях MSVC з vswhere. Не змінюй і не видаляй
користувацькі файли, не додавай service-account.json, не створюй тег або release.
Запусти PowerShell-скрипт .\tools\build-windows.ps1 без skip-параметрів.
Якщо команда падає, збережи точну помилку та виправ першопричину; не обходь
unittest, CLI smoke, GUI smoke або перевірку ресурсів. Потім звір .sha256,
перевір наявність Qt Multimedia, 3D preview, WAV і відсутність ключа в ZIP.
Фінальна відповідь повинна відрізняти виконані перевірки від припущень і
містити версію, commit, clean/dirty, PASS/FAIL, шлях артефакту та SHA-256.
```

Gemini не повинен трактувати згенерований PowerShell, переказ журналу чи зелені
Linux-тести як виконану Windows-збірку. Потрібні фактичні результати команд із
того Windows-середовища, де створено EXE.

## Перевірка результату

```powershell
Get-ChildItem .\artifacts
Get-FileHash .\artifacts\ModFlow-*-Windows-x64.zip -Algorithm SHA256
Expand-Archive .\artifacts\ModFlow-*-Windows-x64.zip -DestinationPath .\artifacts\inspection
Get-ChildItem .\artifacts\inspection -Recurse
```

Хеш із `Get-FileHash` має збігатися з `.sha256`. ZIP повинен містити
`ModFlow.exe`, DLL/плагіни Qt, multimedia backend, `modflow/assets/` і
`BUILD-INFO.txt`.
`service-account.json` у ZIP бути не повинен.

Для локального першого запуску власник ключа може тимчасово покласти
`service-account.json` поруч із `ModFlow.exe`. Програма імпортує його до
Credential Manager. Після успішного імпорту відкритий JSON потрібно видалити.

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
