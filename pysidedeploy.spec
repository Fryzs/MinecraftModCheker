[app]
title = ModFlow
project_dir = .
input_file = modflow_app.py
exec_directory = dist
project_file =
icon = data/windows/mod-flow.ico

[python]
python_path = python
packages = nuitka,ordered_set,zstandard
android_packages =

[qt]
qml_files =
excluded_qml_plugins =
wheel_pyside =
wheel_shiboken =
modules = Core,Gui,Widgets,Svg,Multimedia
plugins = platforms,imageformats,iconengines,styles,multimedia

[nuitka]
mode = standalone
macos.permissions =
extra_args = --quiet
    --assume-yes-for-downloads
    --noinclude-qt-translations=True
    --include-package=modflow
    --include-package=keyring.backends
    --include-data-dir=modflow/assets=modflow/assets
    --windows-console-mode=attach
    --output-filename=ModFlow.exe
    --company-name=Fryzs
    --product-name=Mod Flow
    --file-description=Minecraft mod synchronization and validation
    --file-version=0.7.0.0
    --product-version=0.7.0

[buildozer]
mode = debug
recipe_dir =
jars_dir =
ndk_path =
sdk_path =
modules =
local_libs =
arch =
