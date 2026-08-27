# Linux desktop identity

GNOME связывает окно с launcher по идентичности, а не по изображению внутри
окна. Для Mod Flow должны совпадать три значения:

1. Qt `QApplication.desktopFileName()`:
   `local.aventine.MinecraftModChecker`.
2. Имя desktop-файла:
   `local.aventine.MinecraftModChecker.desktop`.
3. `Icon=` и имя hicolor-ресурса:
   `local.aventine.MinecraftModChecker`.

`StartupWMClass` с тем же значением оставлен как fallback для X11/XWayland.
Если Qt публикует имя исполняемого интерпретатора, GNOME группирует окно как
`python3` и показывает иконку Python, даже когда правильный SVG установлен.

## Установка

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

Полностью закрыть старый процесс и запустить зарегистрированное приложение:

```bash
gtk-launch local.aventine.MinecraftModChecker
```

Проверка исходного и установленного icon asset:

```bash
sha256sum \
  modflow/assets/icons/mod-flow.svg \
  "$HOME/.local/share/icons/hicolor/scalable/apps/local.aventine.MinecraftModChecker.svg"
```

Совпадающие хэши и валидный desktop-файл подтверждают регистрацию, но не видимый
результат GNOME Shell. Финальный gate — новый процесс после полного закрытия
старого окна и визуальная проверка dock grouping.
