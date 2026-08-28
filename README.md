# Mod Flow

Кросплатформний Qt-інструмент для перевірки та встановлення з можливістю відкату
модів Minecraft до конкретної теки `mods`. Спільна кодова база працює у
Windows і Linux та не керує жодним лаунчером.

## Можливості

1. Автоматично знаходить теки `mods` у стандартній теці `.minecraft` та в
   обмеженому наборі відомих кореневих каталогів програм.
2. Дає змогу вручну вибрати будь-яку теку `mods` або корінь Minecraft.
3. Приймає локальні JAR або паралельно завантажує до восьми нових чи
   змінених JAR із налаштованої теки Google Drive.
4. Перевіряє SHA-256, ZIP/CRC, безпечність шляхів архіву, метадані
   завантажувача, заявлений діапазон версій Minecraft та обмежені статичні
   індикатори.
5. У Linux використовує ClamAV, якщо доступна команда `clamscan`. У Windows
   інтеграцію ClamAV не запущено й не показано; за потреби користувач може
   окремо скористатися Microsoft Defender.
6. Встановлює вибрані файли однією транзакцією. Замінювані JAR переміщуються
   до `recycle_bin`, а `receipt.json` зберігає повний план відкату.
7. Блокує зміну теки, якщо її використовує запущений процес Minecraft або
   стан процесу неможливо достовірно визначити.
8. Дозволяє зупинити завантаження або перевірку. Тимчасова зона
   видаляється, а цільова тека `mods` не змінюється.
9. Додає короткі звукові сигнали для запуску, успіху, скасування та помилки.
   Звуки завантажуються лише за потреби й вимикаються кнопкою в заголовку.

Відсутність структурних чи антивірусних спрацювань не гарантує безпечність
JAR.

## Автопошук

У Linux перевіряються `~/.minecraft`, домашній каталог даних XDG, актуальні
та застарілі кореневі каталоги Modrinth App, стандартні каталоги CurseForge і
кілька поширених кореневих каталогів лаунчерів та Flatpak. У Windows перевіряються
`%APPDATA%\.minecraft`, `%APPDATA%\ModrinthApp`, стандартний каталог
CurseForge і поширені корені програм у `%APPDATA%`.

Пошук обмежено глибиною та кількістю каталогів. Mod Flow не обходить увесь
домашній каталог, не переходить за символічними посиланнями й додає лише
каталоги з назвою `mods`. Знайдений шлях є звичайною файловою ціллю: програма
не потребує API лаунчера, не запускає його й не змінює його налаштувань.

Додаткові шляхи можна передати через змінну `MODFLOW_MODS_DIRS`, розділивши
їх системним роздільником шляхів. Шляхи, вибрані вручну, зберігаються через
`QSettings`.

Якщо поруч знайдено сумісний `mmc-pack.json`, Mod Flow читає з нього версію
Minecraft і завантажувач. В інших випадках сумісність не вгадується: кожен JAR
отримує попередження про потребу вручну перевірити версію.

## Google Drive

ID теки-джерела `1RnswiA8_a2gawsEiDqvflwwLqhc1JcDH` налаштовано в коді. Для
приватної теки користувач вибирає `service-account.json`; його `client_email`
повинен мати щонайменше доступ Viewer.

Після перевірки зберігаються лише `client_email` та приватний ключ RSA:

- у Windows: через кілька обмежених за розміром зашифрованих записів Windows
  Credential Manager бібліотеки `keyring`; поділ потрібен через системний ліміт
  на розмір однієї credential-запису;
- у Linux: через механізм Secret Service/KWallet бібліотеки `keyring`, із
  `secret-tool` як резервним варіантом для GNOME Keyring.

Ключ не копіюється до репозиторію чи відкритого конфігураційного файлу. Для
автоматизованого запуску шлях можна передати через
`MODFLOW_GOOGLE_SERVICE_ACCOUNT`.

У Windows Mod Flow спочатку шукає `service-account.json` поруч із
`ModFlow.exe`. Знайдений ключ перевіряється й імпортується до Windows
Credential Manager. Файл поруч із EXE залишається відкритим секретом: його не можна
додавати до ZIP, коміту чи релізу, а після успішного імпорту його варто видалити.
Якщо файлу поруч немає, UI пропонує вибрати його вручну.

Під час запуску Mod Flow не звертається до Google Drive і нічого не
завантажує. Перевірка починається лише після натискання помітної кнопки
`Перевірити оновлення`. Встановлення завжди потребує окремого підтвердження.

## Запуск

Потрібні Python 3.11+ і залежності з `pyproject.toml`: PySide6, cryptography,
keyring, platformdirs та psutil.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m modflow
```

У Windows активація середовища та запуск мають такий вигляд:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
py -m pip install -e .
py -m modflow
```

Linux-лаунчер із репозиторію:

```bash
./run-modflow
```

## Візуальні ресурси

Інтерфейс використовує системну палітру Qt та акцентний колір. Знак Mod Flow
і градієнтні 3D-іконки станів є оригінальними ресурсами проєкту. Вбудований
fallback для preview instance згенеровано для Mod Flow засобом OpenAI Image
Generation, вручну перевірено й оптимізовано до локального RGBA PNG. Під час
роботи застосунок не завантажує візуальних ресурсів із мережі. Базові іконки
елементів керування взято з [Lucide](https://lucide.dev/) і поширюються за
ліцензією ISC/MIT. Повний текст ліцензії зберігається в
`modflow/assets/icons/LICENSE.lucide.txt`. Короткі звукові сигнали синтезовано
для Mod Flow і включено до пакета як PCM WAV без зовнішніх мережевих ресурсів.

Шрифт [Geist](https://vercel.com/font) вбудовано для однакової типографіки у
Windows і Linux. Текст ліцензії OFL-1.1 зберігається в
`modflow/assets/fonts/LICENSE.geist.txt`.

## Архітектура

Межі модулів, потоки синхронізації та встановлення, а також обов'язкові
інваріанти описано в [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md). Виправлення
ідентичності Linux-лаунчера та вікна задокументовано в
[`docs/LINUX_DESKTOP.md`](docs/LINUX_DESKTOP.md).
Сітку відступів, ієрархію 3D/контурних іконок та preview instance описано в
[`docs/DESIGN_SYSTEM.md`](docs/DESIGN_SYSTEM.md).

## CLI

```bash
./run-modflow --list-targets
./run-modflow --list-targets --json
./run-modflow --audit candidate.jar --mods-dir ~/.minecraft/mods --json
./run-modflow --audit-folder --mods-dir ~/.minecraft/mods
./run-modflow --audit candidate.jar --mods-dir ~/.minecraft/mods --install
```

Без `--mods-dir` CLI використовує перший результат автопошуку. Встановлення
ніколи не виконується без явного `--install`.

## Тести та встановлення у Linux

```bash
python -m unittest discover -s tests -v

meson setup build --prefix="$HOME/.local"
meson compile -C build
meson test -C build
meson install -C build
```

Desktop ID: `local.aventine.MinecraftModChecker`.

## Переносна збірка Windows x64

У Windows 10/11 x64 потрібні Python 3.12 і Visual Studio 2022 Build Tools з
MSVC x64. Скрипт установлює залежності Python, запускає модульні тести, збирає
автономний каталог, перевіряє CLI та GUI, а потім створює переносний ZIP:

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\build-windows.ps1
```

Результати з'являться в `artifacts/`:

- `ModFlow-<version>-Windows-x64.zip`;
- `ModFlow-<version>-Windows-x64.zip.sha256`.

Ту саму збірку можна запустити вручну в GitHub Actions через робочий процес
`Windows portable build`; вона також запускається для тегів `v*`. ZIP і
SHA-256 публікуються як артефакти робочого процесу на 14 днів.

Точний посібник для ШІ-агента, зокрема заборони, критерії успіху та формат
звіту: [`docs/WINDOWS_DEPLOY_AI.md`](docs/WINDOWS_DEPLOY_AI.md).

Збірку поки не підписано цифровим сертифікатом, тому Windows SmartScreen може
показати попередження. Інсталятор MSI/MSIX і підписування коду є окремими
етапами публікації.

## Збірка у Linux

Qt for Python створює нативний пакет окремо в кожній цільовій ОС. У Linux
`pyside6-deploy` створює виконуваний файл `.bin`; AppImage або Flatpak
потребують окремого пакування.

Аналіз ризиків початкової реалізації WinForms міститься в
[`docs/LOGIC_REVIEW.md`](docs/LOGIC_REVIEW.md).
