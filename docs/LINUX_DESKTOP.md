# Ідентичність програми у Linux

GNOME пов'язує вікно з лаунчером за ідентичністю, а не за зображенням усередині
вікна. Для Mod Flow мають збігатися три значення:

1. Qt `QApplication.desktopFileName()`:
   `local.aventine.MinecraftModChecker`.
2. Назва desktop-файлу:
   `local.aventine.MinecraftModChecker.desktop`.
3. `Icon=` і назва ресурсу hicolor:
   `local.aventine.MinecraftModChecker`.

Для меню програм і доку встановлюється повноколірний SVG, а для системних
повідомлень і інших компактних поверхонь GNOME — спрощений ресурс
`local.aventine.MinecraftModChecker-symbolic.svg`. Symbolic-версія навмисно
зберігає лише силует куба та позначку перевірки, щоб іконка читалася у 16 px.

`StartupWMClass` із тим самим значенням залишено як резервний механізм для
X11/XWayland. Якщо Qt публікує назву виконуваного інтерпретатора, GNOME групує
вікно як `python3` і показує іконку Python, навіть коли правильний SVG вже
встановлено.

## Встановлення

```bash
meson setup build --prefix="$HOME/.local" --reconfigure
meson compile -C build
meson test -C build --print-errorlogs
meson install -C build

desktop-file-validate \
  "$HOME/.local/share/applications/local.aventine.MinecraftModChecker.desktop"
update-desktop-database "$HOME/.local/share/applications"
gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor"
```

Повністю закрийте попередній процес і запустіть зареєстровану програму:

```bash
gtk-launch local.aventine.MinecraftModChecker
```

Перевірка вихідного та встановленого ресурсу іконки:

```bash
sha256sum \
  modflow/assets/icons/mod-flow.svg \
  "$HOME/.local/share/icons/hicolor/scalable/apps/local.aventine.MinecraftModChecker.svg"

test -f \
  "$HOME/.local/share/icons/hicolor/scalable/apps/local.aventine.MinecraftModChecker-symbolic.svg"
```

Однакові хеші та валідний desktop-файл підтверджують реєстрацію, але не видимий
результат у GNOME Shell. Остаточний критерій приймання: новий процес після
повного закриття попереднього вікна та візуальна перевірка групування в доку.
