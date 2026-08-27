project(
  'mod-flow',
  version: '0.6.1',
  meson_version: '>=1.3.0',
)

python = import('python').find_installation('python3')
prefix = get_option('prefix')

python.install_sources(
  'modflow/__init__.py',
  'modflow/__main__.py',
  'modflow/application.py',
  'modflow/cli.py',
  'modflow/dialogs.py',
  'modflow/drive.py',
  'modflow/installer.py',
  'modflow/models.py',
  'modflow/preferences.py',
  'modflow/presentation.py',
  'modflow/scanner.py',
  'modflow/tasks.py',
  'modflow/targets.py',
  'modflow/ui.py',
  subdir: 'modflow',
)

install_subdir(
  'modflow/assets',
  install_dir: join_paths(python.get_install_dir(), 'modflow'),
)

launcher_config = configuration_data()
launcher_config.set('PYTHON', python.full_path())
configure_file(
  input: 'data/modflow.in',
  output: 'modflow',
  configuration: launcher_config,
  install: true,
  install_dir: get_option('bindir'),
  install_mode: 'rwxr-xr-x',
)

install_data(
  'data/local.aventine.MinecraftModChecker.desktop',
  install_dir: join_paths(get_option('datadir'), 'applications'),
)
install_data(
  'data/local.aventine.MinecraftModChecker.metainfo.xml',
  install_dir: join_paths(get_option('datadir'), 'metainfo'),
)

configure_file(
  input: 'modflow/assets/icons/mod-flow.svg',
  output: 'local.aventine.MinecraftModChecker.svg',
  copy: true,
  install: true,
  install_dir: join_paths(get_option('datadir'), 'icons/hicolor/scalable/apps'),
)
configure_file(
  input: 'modflow/assets/icons/mod-flow-symbolic.svg',
  output: 'local.aventine.MinecraftModChecker-symbolic.svg',
  copy: true,
  install: true,
  install_dir: join_paths(get_option('datadir'), 'icons/hicolor/scalable/apps'),
)

test(
  'core',
  python,
  args: ['-m', 'unittest', 'discover', '-s', 'tests', '-v'],
  workdir: meson.project_source_root(),
)
