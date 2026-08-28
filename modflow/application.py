from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPropertyAnimation,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    QUrl,
)
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QDesktopServices,
    QFontDatabase,
    QIcon,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtMultimedia import QSoundEffect

from . import APP_ID, APP_NAME, ORGANIZATION_NAME
from .dialogs import show_scan_result_details
from .drive import (
    DEFAULT_FOLDER_ID,
    DriveCredentialsMissing,
    GoogleDriveClient,
    has_credentials_hint,
    load_service_account,
    store_service_account,
)
from .installer import InstallError, InstallReceipt, install_results
from .models import (
    CheckSeverity,
    ModTarget,
    OperationProgress,
    RuntimeState,
    ScanResult,
    ScanStatus,
    SyncState,
    ViewState,
)
from .preferences import AppPreferences
from .presentation import (
    BannerAction,
    build_stylesheet,
    interface_font,
    status_banner,
)
from .scanner import scan_many
from .tasks import BackgroundTask, CancellationToken, ProgressCallback, TaskOperation
from .targets import count_installed_mods, discover_mod_targets, target_runtime_state
from .ui import (
    FONT_ROOT,
    GRID,
    ICON_ROOT,
    SOUND_ROOT,
    STATUS_ROLE,
    IconSet,
    InstanceComboBox,
    InstancePreviewDelegate,
    SelectionCheckDelegate,
    StatusPillDelegate,
    TARGET_SUBTITLE_ROLE,
    UiTheme,
)


def _format_bytes(value: float) -> str:
    amount = max(float(value), 0.0)
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if amount < 1024 or unit == "ГБ":
            precision = 0 if unit in {"Б", "КБ"} else 1
            return f"{amount:.{precision}f} {unit}"
        amount /= 1024
    return f"{amount:.1f} ГБ"


def _format_eta(seconds: float) -> str:
    seconds = max(int(seconds), 0)
    if seconds < 60:
        return f"~{seconds} с"
    minutes, remainder = divmod(seconds, 60)
    return f"~{minutes} хв {remainder:02d} с"


class ModFlowWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(720, 560)
        self.resize(1040, 720)

        self._font_id = QFontDatabase.addApplicationFont(
            str(FONT_ROOT / "Geist-Variable.ttf")
        )

        self.theme = UiTheme.from_palette(self.palette())
        self.icons = IconSet(self.theme)
        self.setWindowIcon(self.icons.brand_icon())
        self._page_animation: QPropertyAnimation | None = None
        self._drive_state_animation: QPropertyAnimation | None = None
        self._cta_shadow_animation: QPropertyAnimation | None = None
        self._progress_animation: QPropertyAnimation | None = None
        self._drive_visual_state = ""
        self._sound_effects: dict[str, QSoundEffect] = {}
        self._theme_refresh_pending = False
        self._theme_refresh_active = False

        self.preferences = AppPreferences()
        self.thread_pool = QThreadPool.globalInstance()
        self.workers: set[BackgroundTask] = set()
        self.active_worker: BackgroundTask | None = None
        self.targets: list[ModTarget] = []
        self.current_target: ModTarget | None = None
        self.results: list[ScanResult] = []
        self.drive_staging_dir: Path | None = None
        self.last_receipt: InstallReceipt | None = None
        self.busy = False
        self.runtime_state = RuntimeState.STOPPED
        self.sync_state = SyncState.READY if has_credentials_hint() else SyncState.SETUP
        self.sync_message = ""
        self.banner_action: Callable[[], None] | None = None
        self.view_state = ViewState.IDLE
        self.error_primary_action: Callable[[], None] | None = None
        self.error_secondary_action: Callable[[], None] | None = None
        self._progress_phase = ""
        self._progress_sample_time = 0.0
        self._progress_sample_value = 0
        self._progress_bytes_per_second = 0.0

        self._build_toolbar()
        self._build_content()
        self._apply_icons()
        self._apply_style()
        self._refresh_targets(initial=True)
        self._refresh_status_banner()

        self.runtime_timer = QTimer(self)
        self.runtime_timer.setInterval(3_000)
        self.runtime_timer.timeout.connect(self._poll_runtime_state)
        self.runtime_timer.start()

    def _build_toolbar(self) -> None:
        self.drive_action = QAction(
            self.icons.icon("cloud-download"),
            "Google Drive",
            self,
        )
        self.drive_action.setToolTip("Синхронізувати нові та змінені JAR із Google Drive")
        self.drive_action.triggered.connect(self._on_drive_sync)

        self.add_action = QAction(
            self.icons.icon("file-plus"),
            "Локальні JAR",
            self,
        )
        self.add_action.setToolTip("Вибрати локальні JAR-файли")
        self.add_action.triggered.connect(self._on_add_files)

        self.audit_action = QAction(
            self.icons.icon("shield-check"),
            "Аудит теки",
            self,
        )
        self.audit_action.setToolTip("Перевірити JAR, вже встановлені в поточній теці mods")
        self.audit_action.triggered.connect(self._on_audit_target)

        self.open_action = QAction(
            self.icons.icon("folder-open"),
            "Відкрити mods",
            self,
        )
        self.open_action.setToolTip("Відкрити поточну теку mods")
        self.open_action.triggered.connect(self._on_open_mods)

        self.credentials_action = QAction(
            self.icons.icon("key-round"),
            "",
            self,
        )
        self.credentials_action.setToolTip("Підключити Google Service Account JSON")
        self.credentials_action.triggered.connect(self._on_choose_drive_key)

        self.refresh_action = QAction(
            self.icons.icon("refresh-cw"),
            "",
            self,
        )
        self.refresh_action.setToolTip("Повторити автоматичний пошук тек mods")
        self.refresh_action.triggered.connect(self._refresh_targets)

        self.sound_action = QAction(
            self.icons.icon("volume-2"),
            "Звуки інтерфейсу",
            self,
        )
        self.sound_action.setToolTip("Увімкнути або вимкнути звуки інтерфейсу")
        self.sound_action.setCheckable(True)
        self.sound_action.setChecked(self.preferences.sound_enabled())
        self.sound_action.toggled.connect(self._on_sound_toggled)

    def _build_content(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        central.setObjectName("centralSurface")
        root.setContentsMargins(GRID * 6, GRID * 5, GRID * 6, GRID * 4)
        root.setSpacing(GRID * 4)
        self.setCentralWidget(central)

        self.app_header = QFrame()
        self.app_header.setObjectName("appHeader")
        app_header_layout = QHBoxLayout(self.app_header)
        app_header_layout.setContentsMargins(0, 0, 0, 0)
        app_header_layout.setSpacing(GRID * 3)
        self.brand_label = QLabel()
        self.brand_label.setPixmap(self.icons.brand_pixmap(GRID * 10))
        self.brand_label.setFixedSize(GRID * 12, GRID * 12)
        app_header_layout.addWidget(self.brand_label)
        identity = QVBoxLayout()
        identity.setSpacing(0)
        title = QLabel("Mod Flow")
        title.setObjectName("appTitle")
        identity.addWidget(title)
        subtitle = QLabel("Контроль модів Minecraft")
        subtitle.setObjectName("secondaryLabel")
        identity.addWidget(subtitle)
        app_header_layout.addLayout(identity)
        app_header_layout.addStretch(1)
        self.header_add_button = QToolButton()
        self.header_add_button.setObjectName("headerIconButton")
        self.header_add_button.setDefaultAction(self.add_action)
        self.header_add_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.header_add_button.setIconSize(QSize(GRID * 6, GRID * 6))
        app_header_layout.addWidget(self.header_add_button)
        self.header_audit_button = QToolButton()
        self.header_audit_button.setObjectName("headerIconButton")
        self.header_audit_button.setDefaultAction(self.audit_action)
        self.header_audit_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.header_audit_button.setIconSize(QSize(GRID * 6, GRID * 6))
        app_header_layout.addWidget(self.header_audit_button)
        header_divider = QFrame()
        header_divider.setObjectName("headerDivider")
        app_header_layout.addWidget(header_divider)
        self.header_open_button = QToolButton()
        self.header_open_button.setObjectName("headerIconButton")
        self.header_open_button.setDefaultAction(self.open_action)
        self.header_open_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.header_open_button.setIconSize(QSize(GRID * 6, GRID * 6))
        app_header_layout.addWidget(self.header_open_button)
        self.header_credentials_button = QToolButton()
        self.header_credentials_button.setObjectName("headerIconButton")
        self.header_credentials_button.setDefaultAction(self.credentials_action)
        self.header_credentials_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.header_credentials_button.setIconSize(QSize(GRID * 6, GRID * 6))
        app_header_layout.addWidget(self.header_credentials_button)
        self.header_sound_button = QToolButton()
        self.header_sound_button.setObjectName("headerIconButton")
        self.header_sound_button.setDefaultAction(self.sound_action)
        self.header_sound_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.header_sound_button.setIconSize(QSize(GRID * 6, GRID * 6))
        app_header_layout.addWidget(self.header_sound_button)
        self.header_refresh_button = QToolButton()
        self.header_refresh_button.setObjectName("headerIconButton")
        self.header_refresh_button.setDefaultAction(self.refresh_action)
        self.header_refresh_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.header_refresh_button.setIconSize(QSize(GRID * 6, GRID * 6))
        app_header_layout.addWidget(self.header_refresh_button)
        root.addWidget(self.app_header)

        self.context_panel = QFrame()
        self.context_panel.setObjectName("targetPanel")
        context_layout = QGridLayout(self.context_panel)
        context_layout.setContentsMargins(GRID * 4, GRID * 4, GRID * 4, GRID * 4)
        context_layout.setHorizontalSpacing(GRID * 3)
        context_layout.setVerticalSpacing(GRID)
        self.target_label = QLabel("Цільовий instance / тека mods")
        self.target_label.setObjectName("fieldLabel")
        context_layout.addWidget(self.target_label, 0, 0, 1, 3)

        self.target_combo = InstanceComboBox(self.theme, self.icons)
        self.target_combo.setObjectName("targetCombo")
        self.target_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.target_combo.setMinimumContentsLength(24)
        self.target_combo.setIconSize(QSize(GRID * 10, GRID * 10))
        self.target_combo.setMaxVisibleItems(8)
        self.target_delegate = InstancePreviewDelegate(self.theme, self.icons, self.target_combo)
        self.target_combo.view().setItemDelegate(self.target_delegate)
        self.target_combo.view().setUniformItemSizes(True)
        if hasattr(self.target_combo.view(), "setSpacing"):
            self.target_combo.view().setSpacing(GRID)
        self.target_combo.currentIndexChanged.connect(self._on_target_selected)
        context_layout.addWidget(self.target_combo, 1, 0, 1, 2)

        self.choose_folder_button = QPushButton(
            self.icons.icon("folder-search"),
            "Інша тека",
        )
        self.choose_folder_button.setObjectName("targetBrowseButton")
        self.choose_folder_button.setToolTip("Вибрати теку mods або корінь Minecraft вручну")
        self.choose_folder_button.clicked.connect(self._on_choose_mods_folder)
        context_layout.addWidget(self.choose_folder_button, 1, 2)

        target_meta = QHBoxLayout()
        target_meta.setSpacing(GRID * 2)
        self.mods_count_badge = QLabel()
        self.mods_count_badge.setObjectName("targetMetaBadge")
        target_meta.addWidget(self.mods_count_badge)
        self.minecraft_badge = QLabel()
        self.minecraft_badge.setObjectName("targetMetaBadge")
        target_meta.addWidget(self.minecraft_badge)
        self.loader_badge = QLabel()
        self.loader_badge.setObjectName("targetMetaBadge")
        target_meta.addWidget(self.loader_badge)
        self.discovery_badge = QLabel("Автопошук")
        self.discovery_badge.setObjectName("targetSourceBadge")
        target_meta.addWidget(self.discovery_badge)
        target_meta.addStretch(1)
        context_layout.addLayout(target_meta, 2, 0, 1, 3)
        context_layout.setColumnStretch(0, 1)
        context_layout.setColumnStretch(1, 1)
        root.addWidget(self.context_panel)

        self.runtime_banner = QFrame()
        self.runtime_banner.setObjectName("stateBanner")
        banner_layout = QHBoxLayout(self.runtime_banner)
        banner_layout.setContentsMargins(GRID * 3, GRID * 3, GRID * 3, GRID * 3)
        banner_layout.setSpacing(GRID * 3)
        self.runtime_accent = QFrame()
        self.runtime_accent.setObjectName("bannerAccent")
        self.runtime_accent.setFixedWidth(GRID)
        banner_layout.addWidget(self.runtime_accent)
        self.runtime_icon_well = QFrame()
        self.runtime_icon_well.setObjectName("bannerIconWell")
        self.runtime_icon_well.setFixedSize(GRID * 10, GRID * 10)
        runtime_icon_layout = QVBoxLayout(self.runtime_icon_well)
        runtime_icon_layout.setContentsMargins(0, 0, 0, 0)
        self.runtime_icon_label = QLabel()
        self.runtime_icon_label.setFixedSize(GRID * 10, GRID * 10)
        self.runtime_icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        runtime_icon_layout.addWidget(self.runtime_icon_label)
        banner_layout.addWidget(self.runtime_icon_well)
        banner_copy = QVBoxLayout()
        banner_copy.setSpacing(GRID)
        self.runtime_title_label = QLabel()
        self.runtime_title_label.setObjectName("bannerTitle")
        banner_copy.addWidget(self.runtime_title_label)
        self.runtime_label = QLabel()
        self.runtime_label.setObjectName("bannerBody")
        self.runtime_label.setWordWrap(True)
        banner_copy.addWidget(self.runtime_label)
        banner_layout.addLayout(banner_copy, 1)
        self.runtime_refresh_button = QPushButton(
            self.icons.icon("refresh-cw"),
            "Перевірити",
        )
        self.runtime_refresh_button.setObjectName("bannerButton")
        self.runtime_refresh_button.clicked.connect(self._on_banner_action)
        banner_layout.addWidget(self.runtime_refresh_button)
        root.insertWidget(1, self.runtime_banner)

        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        root.addWidget(self.stack, 1)
        self._build_idle_page()
        self._build_progress_page()
        self._build_results_page()
        self._build_error_page()
        self._build_done_page()

        self.bottom_bar = QFrame()
        self.bottom_bar.setObjectName("bottomBar")
        bottom_layout = QHBoxLayout(self.bottom_bar)
        bottom_layout.setContentsMargins(GRID * 3, GRID * 3, 0, 0)
        bottom_layout.setSpacing(GRID * 2)
        self.selection_label = QLabel()
        self.selection_label.setObjectName("secondaryLabel")
        bottom_layout.addWidget(self.selection_label, 1)
        self.details_button = QPushButton(self.icons.icon("info"), "Подробиці")
        self.details_button.setEnabled(False)
        self.details_button.clicked.connect(self._show_selected_details)
        bottom_layout.addWidget(self.details_button)
        self.clear_button = QPushButton(self.icons.icon("trash-2"), "Очистити")
        self.clear_button.clicked.connect(self._clear_results)
        bottom_layout.addWidget(self.clear_button)
        self.install_button = QPushButton(
            self.icons.icon("download", self.theme.accent_text),
            "Встановити",
        )
        self.install_button.setObjectName("primaryButton")
        self.install_button.clicked.connect(self._on_install)
        bottom_layout.addWidget(self.install_button)
        self.bottom_bar.hide()
        root.addWidget(self.bottom_bar)

        self.statusBar().showMessage("Готово")

    def _status_page(
        self,
        icon_name: str,
        tone_name: str,
        title: str,
        body: str,
    ) -> tuple[QWidget, QVBoxLayout, QLabel, QLabel, QLabel]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 28, 24, 28)
        layout.setSpacing(12)
        layout.addStretch(1)
        icon_well = QFrame()
        icon_well.setObjectName("statusIconWell")
        icon_well.setProperty("tone", tone_name)
        icon_well.setFixedSize(GRID * 20, GRID * 20)
        icon_layout = QVBoxLayout(icon_well)
        icon_layout.setContentsMargins(0, 0, 0, 0)
        icon_label = QLabel()
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tone = getattr(self.theme, tone_name)
        icon_label.setPixmap(self.icons.pixmap(icon_name, 38, tone))
        icon_layout.addWidget(icon_label)
        icon_row = QHBoxLayout()
        icon_row.addStretch(1)
        icon_row.addWidget(icon_well)
        icon_row.addStretch(1)
        layout.addLayout(icon_row)
        title_label = QLabel(title)
        title_label.setObjectName("pageTitle")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_label.setWordWrap(True)
        layout.addWidget(title_label)
        body_label = QLabel(body)
        body_label.setObjectName("secondaryLabel")
        body_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body_label.setWordWrap(True)
        layout.addWidget(body_label)
        layout.addStretch(1)
        return page, layout, icon_label, title_label, body_label

    def _build_idle_page(self) -> None:
        self.idle_page = QWidget()
        layout = QVBoxLayout(self.idle_page)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(16)

        self.sync_panel = QFrame()
        self.sync_panel.setObjectName("syncPrimaryPanel")
        sync_layout = QHBoxLayout(self.sync_panel)
        sync_layout.setContentsMargins(GRID * 5, GRID * 5, GRID * 5, GRID * 5)
        sync_layout.setSpacing(GRID * 4)

        self.idle_drive_icon = QLabel()
        self.idle_drive_icon.setObjectName("syncIconWell")
        self.idle_drive_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.idle_drive_icon.setFixedSize(64, 64)
        sync_layout.addWidget(self.idle_drive_icon)

        sync_copy = QVBoxLayout()
        sync_copy.setSpacing(GRID)
        self.sync_eyebrow = QLabel("GOOGLE DRIVE")
        self.sync_eyebrow.setObjectName("syncEyebrow")
        sync_copy.addWidget(self.sync_eyebrow)
        self.sync_title = QLabel("Оновити моди з Google Drive")
        self.sync_title.setObjectName("pageTitle")
        sync_copy.addWidget(self.sync_title)
        self.sync_body = QLabel(
            "Завантажимо тільки нові та змінені JAR, паралельно перевіримо "
            "їх і покажемо точний план перед встановленням."
        )
        self.sync_body.setObjectName("syncBody")
        self.sync_body.setWordWrap(True)
        sync_copy.addWidget(self.sync_body)
        sync_layout.addLayout(sync_copy, 1)

        self.idle_drive_button = QPushButton("Перевірити оновлення")
        self.idle_drive_button.setObjectName("syncPrimaryButton")
        self.idle_drive_button.setMinimumWidth(184)
        self.idle_drive_button.clicked.connect(self.drive_action.trigger)
        self._cta_shadow = QGraphicsDropShadowEffect(self.idle_drive_button)
        self._cta_shadow.setOffset(0, 4)
        self._cta_shadow.setBlurRadius(14)
        self.idle_drive_button.setGraphicsEffect(self._cta_shadow)
        self.idle_drive_button.installEventFilter(self)
        sync_layout.addWidget(self.idle_drive_button)
        layout.addWidget(self.sync_panel)

        safety = QHBoxLayout()
        safety.setSpacing(8)
        self.security_icon = QLabel()
        safety.addWidget(self.security_icon)
        security_text = QLabel("Жоден файл не встановлюється без вашого підтвердження")
        security_text.setObjectName("secondaryLabel")
        safety.addWidget(security_text)
        safety.addStretch(1)
        layout.addLayout(safety)
        layout.addStretch(1)
        self.stack.addWidget(self.idle_page)

    def _build_progress_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(80, 48, 80, 48)
        layout.setSpacing(12)
        layout.addStretch(1)
        self.progress_icon = QLabel()
        self.progress_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.progress_icon.setPixmap(self.icons.pixmap("search", 34, self.theme.accent))
        layout.addWidget(self.progress_icon)
        self.progress_title = QLabel("Підготовка")
        self.progress_title.setObjectName("pageTitle")
        self.progress_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.progress_title)
        self.progress_stage = QLabel()
        self.progress_stage.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.progress_stage.setWordWrap(True)
        layout.addWidget(self.progress_stage)
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        layout.addWidget(self.progress_bar)
        progress_line = QHBoxLayout()
        self.progress_detail = QLabel()
        self.progress_detail.setObjectName("secondaryLabel")
        self.progress_detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        progress_line.addWidget(self.progress_detail, 1)
        self.progress_speed = QLabel()
        self.progress_speed.setObjectName("progressSpeed")
        progress_line.addWidget(self.progress_speed)
        self.progress_count = QLabel()
        self.progress_count.setObjectName("secondaryLabel")
        progress_line.addWidget(self.progress_count)
        layout.addLayout(progress_line)
        progress_actions = QHBoxLayout()
        progress_actions.addStretch(1)
        self.cancel_task_button = QPushButton(
            self.icons.icon("circle-x", self.theme.danger),
            "Зупинити",
        )
        self.cancel_task_button.setObjectName("cancelButton")
        self.cancel_task_button.clicked.connect(self._on_cancel_task)
        self.cancel_task_button.hide()
        progress_actions.addWidget(self.cancel_task_button)
        progress_actions.addStretch(1)
        layout.addLayout(progress_actions)
        layout.addStretch(1)
        self.progress_page = page
        self.stack.addWidget(page)

    def _build_results_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(GRID * 3)
        results_header = QHBoxLayout()
        results_header.setSpacing(8)
        self.results_title = QLabel("Результати перевірки")
        self.results_title.setObjectName("sectionTitle")
        results_header.addWidget(self.results_title)
        results_header.addStretch(1)
        self.clean_badge = QLabel()
        self.clean_badge.setObjectName("positiveBadge")
        results_header.addWidget(self.clean_badge)
        self.warning_badge = QLabel()
        self.warning_badge.setObjectName("warningBadge")
        results_header.addWidget(self.warning_badge)
        self.blocked_badge = QLabel()
        self.blocked_badge.setObjectName("dangerBadge")
        results_header.addWidget(self.blocked_badge)
        layout.addLayout(results_header)
        self.results_summary = QLabel()
        self.results_summary.setObjectName("secondaryLabel")
        layout.addWidget(self.results_summary)
        self.result_tree = QTreeWidget()
        self.result_tree.setColumnCount(6)
        self.result_tree.setHeaderLabels(["", "Стан", "Мод", "Файл", "Завантажувач", "Версія"])
        self.result_tree.setObjectName("resultTree")
        self.result_tree.setRootIsDecorated(False)
        self.result_tree.setAlternatingRowColors(False)
        self.result_tree.setUniformRowHeights(True)
        self.result_tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.result_tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.result_tree.itemChanged.connect(self._on_result_toggled)
        self.result_tree.itemSelectionChanged.connect(self._on_result_selection_changed)
        self.result_tree.itemDoubleClicked.connect(lambda *_args: self._show_selected_details())
        self.selection_delegate = SelectionCheckDelegate(
            self.theme,
            self.icons,
            self.result_tree,
        )
        self.result_tree.setItemDelegateForColumn(0, self.selection_delegate)
        self.status_delegate = StatusPillDelegate(
            self.theme,
            self.icons,
            self.result_tree,
        )
        self.result_tree.setItemDelegateForColumn(1, self.status_delegate)
        header = self.result_tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(1, 156)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.result_tree, 1)
        self.results_page = page
        self.stack.addWidget(page)

    def _build_error_page(self) -> None:
        (
            self.error_page,
            layout,
            self.error_icon,
            self.error_title,
            self.error_body,
        ) = self._status_page(
            "state-error",
            "danger",
            "Операцію не завершено",
            "",
        )
        actions = QHBoxLayout()
        actions.addStretch(1)
        self.error_secondary_button = QPushButton("Назад")
        self.error_secondary_button.clicked.connect(self._on_error_secondary)
        actions.addWidget(self.error_secondary_button)
        self.error_primary_button = QPushButton("Повторити")
        self.error_primary_button.setObjectName("primaryButton")
        self.error_primary_button.clicked.connect(self._on_error_primary)
        actions.addWidget(self.error_primary_button)
        actions.addStretch(1)
        layout.insertLayout(layout.count() - 1, actions)
        self.stack.addWidget(self.error_page)

    def _build_done_page(self) -> None:
        (
            self.done_page,
            layout,
            self.done_icon,
            self.done_title,
            self.done_body,
        ) = self._status_page(
            "state-done",
            "positive",
            "Готово",
            "",
        )
        actions = QHBoxLayout()
        actions.addStretch(1)
        self.done_secondary_button = QPushButton("Відкрити mods")
        self.done_secondary_button.clicked.connect(self._on_done_secondary)
        actions.addWidget(self.done_secondary_button)
        self.done_primary_button = QPushButton("Перевірити ще раз")
        self.done_primary_button.setObjectName("primaryButton")
        self.done_primary_button.clicked.connect(self._on_done_primary)
        actions.addWidget(self.done_primary_button)
        actions.addStretch(1)
        layout.insertLayout(layout.count() - 1, actions)
        self.stack.addWidget(self.done_page)

    def _apply_style(self) -> None:
        self.setFont(interface_font(self.font()))
        self.setStyleSheet(build_stylesheet(self.theme))

    def _transition_to(self, page: QWidget) -> None:
        self._update_responsive_layout()
        if self.stack.currentWidget() is page:
            return
        self.stack.setCurrentWidget(page)
        if not self.isVisible():
            return
        effect = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(effect)
        animation = QPropertyAnimation(effect, b"opacity", self)
        animation.setDuration(170)
        animation.setStartValue(0.28)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(lambda: page.setGraphicsEffect(None))
        self._page_animation = animation
        animation.start()

    def _update_responsive_layout(self) -> None:
        if not hasattr(self, "app_header"):
            return
        compact_results = (
            self.width() <= 760
            and self.height() <= 600
            and self.view_state is ViewState.RESULTS
        )
        self.app_header.setVisible(not compact_results)

    def _apply_icons(self) -> None:
        self.setWindowIcon(self.icons.brand_icon())
        self.brand_label.setPixmap(self.icons.brand_pixmap(GRID * 10))
        self.drive_action.setIcon(self.icons.icon("cloud-download"))
        self.add_action.setIcon(self.icons.icon("file-plus"))
        self.audit_action.setIcon(self.icons.icon("shield-check"))
        self.open_action.setIcon(self.icons.icon("folder-open"))
        self.credentials_action.setIcon(self.icons.icon("key-round"))
        self.refresh_action.setIcon(self.icons.icon("refresh-cw"))
        sound_enabled = self.sound_action.isChecked()
        sound_icon = "volume-2" if sound_enabled else "volume-x"
        sound_color = self.theme.info if sound_enabled else self.theme.muted
        self.sound_action.setIcon(self.icons.icon(sound_icon, sound_color))
        self.choose_folder_button.setIcon(self.icons.icon("folder-search"))
        self.security_icon.setPixmap(self.icons.pixmap("shield-check", 17, self.theme.positive))
        self.idle_drive_button.setIcon(QIcon())
        shadow_color = QColor(self.theme.accent)
        shadow_color.setAlpha(78 if self.theme.dark else 54)
        self._cta_shadow.setColor(shadow_color)
        self.progress_icon.setPixmap(self.icons.pixmap("search", 34, self.theme.accent))
        self.cancel_task_button.setIcon(self.icons.icon("circle-x", self.theme.danger))
        self.error_icon.setPixmap(self.icons.pixmap("state-error", 40))
        self.error_primary_button.setIcon(self.icons.icon("rotate-ccw", self.theme.accent_text))
        self.done_icon.setPixmap(self.icons.pixmap("state-done", 40))
        self.details_button.setIcon(self.icons.icon("info"))
        self.clear_button.setIcon(self.icons.icon("trash-2"))
        self.install_button.setIcon(self.icons.icon("download", self.theme.accent_text))
        for row in range(self.result_tree.topLevelItemCount()):
            self.result_tree.topLevelItem(row).setIcon(2, self.icons.icon("box", self.theme.muted))

        self.selection_delegate.theme = self.theme
        self.selection_delegate.icons = self.icons
        self.status_delegate.theme = self.theme
        self.status_delegate.icons = self.icons
        self.target_delegate.theme = self.theme
        self.target_delegate.icons = self.icons
        self.target_combo.set_theme(self.theme, self.icons)
        for index, target in enumerate(self.targets):
            self.target_combo.setItemIcon(index, self.icons.target_preview(target, GRID * 10))
        self.result_tree.viewport().update()
        self._refresh_status_banner()

    def _refresh_theme(self) -> None:
        self._theme_refresh_pending = False
        if self._theme_refresh_active or not hasattr(self, "app_header"):
            return
        next_theme = UiTheme.from_palette(self.palette())
        if next_theme == self.theme:
            return
        self._theme_refresh_active = True
        try:
            self.theme = next_theme
            self.icons = IconSet(self.theme)
            self._apply_icons()
            self._apply_style()
        finally:
            self._theme_refresh_active = False

    def event(self, event: QEvent) -> bool:
        handled = super().event(event)
        # Applying this window's QSS emits PaletteChange. Treating that event as
        # an external theme change creates an unbounded refresh and allocation loop.
        palette_events = {
            QEvent.Type.ApplicationPaletteChange,
            QEvent.Type.ThemeChange,
        }
        if (
            event.type() in palette_events
            and hasattr(self, "_theme_refresh_pending")
            and hasattr(self, "_theme_refresh_active")
            and hasattr(self, "app_header")
            and not self._theme_refresh_pending
            and not self._theme_refresh_active
        ):
            self._theme_refresh_pending = True
            QTimer.singleShot(0, self._refresh_theme)
        return handled

    def eventFilter(self, watched: object, event: QEvent) -> bool:
        if watched is getattr(self, "idle_drive_button", None):
            blur = None
            if event.type() == QEvent.Type.Enter:
                blur = 24.0
            elif event.type() == QEvent.Type.Leave:
                blur = 14.0
            elif event.type() == QEvent.Type.MouseButtonPress:
                blur = 10.0
            elif event.type() == QEvent.Type.MouseButtonRelease:
                blur = 24.0
            if blur is not None:
                self._animate_cta_shadow(blur)
        return super().eventFilter(watched, event)

    def _animate_cta_shadow(self, end_value: float) -> None:
        animation = self._cta_shadow_animation
        if animation is not None:
            animation.stop()
        animation = QPropertyAnimation(self._cta_shadow, b"blurRadius", self)
        animation.setDuration(150)
        animation.setStartValue(self._cta_shadow.blurRadius())
        animation.setEndValue(end_value)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._cta_shadow_animation = animation
        animation.start()

    def _on_sound_toggled(self, enabled: bool) -> None:
        self.preferences.set_sound_enabled(enabled)
        self.sound_action.setIcon(
            self.icons.icon(
                "volume-2" if enabled else "volume-x",
                self.theme.info if enabled else self.theme.muted,
            )
        )
        self.sound_action.setToolTip(
            "Вимкнути звуки інтерфейсу"
            if enabled
            else "Увімкнути звуки інтерфейсу"
        )
        if enabled:
            self._play_sound("start")

    def _play_sound(self, cue: str) -> None:
        if not self.preferences.sound_enabled():
            return
        path = SOUND_ROOT / f"{cue}.wav"
        if not path.is_file():
            return
        effect = self._sound_effects.get(cue)
        if effect is None:
            effect = QSoundEffect(self)
            effect.setSource(QUrl.fromLocalFile(str(path)))
            effect.setVolume(0.16)
            self._sound_effects[cue] = effect
        effect.play()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_responsive_layout()

    def _manual_paths(self) -> list[str]:
        return self.preferences.manual_mod_folders()

    def _refresh_targets(self, _checked: bool = False, *, initial: bool = False) -> None:
        if self.busy:
            return
        previous = str(self.current_target.mods_dir) if self.current_target else ""
        self.targets = discover_mod_targets(self._manual_paths())
        self.target_combo.blockSignals(True)
        self.target_combo.clear()
        for target in self.targets:
            version = (
                f"Minecraft {target.minecraft_version}"
                if target.minecraft_version != "unknown"
                else "Minecraft не визначено"
            )
            loader = (
                target.loader.title()
                if target.loader != "unknown"
                else "Завантажувач не визначено"
            )
            if target.loader_version != "unknown" and target.loader != "unknown":
                loader += f" {target.loader_version}"
            installed = count_installed_mods(target)
            self.target_combo.addItem(
                self.icons.target_preview(target, GRID * 10),
                target.name,
                target.target_id,
            )
            self.target_combo.setItemData(
                self.target_combo.count() - 1,
                f"{version} · {loader} · {installed} JAR",
                TARGET_SUBTITLE_ROLE,
            )
            self.target_combo.setItemData(
                self.target_combo.count() - 1,
                str(target.mods_dir),
                Qt.ItemDataRole.ToolTipRole,
            )
        if not self.targets:
            self.target_combo.addItem("Теки mods не знайдено")
            self.target_combo.setEnabled(False)
            self.current_target = None
        else:
            self.target_combo.setEnabled(True)
            selected = next(
                (index for index, target in enumerate(self.targets) if str(target.mods_dir) == previous),
                0,
            )
            self.target_combo.setCurrentIndex(selected)
            self.current_target = self.targets[selected]
        self.target_combo.blockSignals(False)
        self.discovery_badge.setText(
            "Автопошук"
            + (f" • {len(self.targets)}" if self.targets else " • не знайдено")
        )
        self._clear_results(show_idle=False)
        self.sync_state = SyncState.READY if has_credentials_hint() else SyncState.SETUP
        self.sync_message = ""
        self._refresh_target_details()
        self._poll_runtime_state()
        self._show_idle_state()
        if not initial:
            self.statusBar().showMessage(f"Знайдено тек mods: {len(self.targets)}", 5_000)

    def _on_target_selected(self, index: int) -> None:
        if self.busy or index < 0 or index >= len(self.targets):
            return
        self.current_target = self.targets[index]
        self._clear_results(show_idle=False)
        self.sync_state = SyncState.READY if has_credentials_hint() else SyncState.SETUP
        self.sync_message = ""
        self._refresh_target_details()
        self._poll_runtime_state()
        self._show_idle_state()

    def _on_choose_mods_folder(self) -> None:
        if self.busy:
            return
        start = str(self.current_target.game_dir if self.current_target else Path.home())
        selected = QFileDialog.getExistingDirectory(
            self,
            "Виберіть теку mods або корінь Minecraft",
            start,
            QFileDialog.Option.ShowDirsOnly,
        )
        if not selected:
            return
        path = Path(selected).expanduser().resolve(strict=False)
        mods_dir = path if path.name.casefold() == "mods" else path / "mods"
        self.preferences.remember_mod_folder(mods_dir)
        self.current_target = None
        self._refresh_targets()
        for index, target in enumerate(self.targets):
            if target.mods_dir == mods_dir:
                self.target_combo.setCurrentIndex(index)
                break

    def _refresh_target_details(self) -> None:
        target = self.current_target
        if target is None:
            self.target_combo.setToolTip("Автопошук не знайшов жодної теки mods")
            self.mods_count_badge.setText("0 JAR")
            self.minecraft_badge.setText("Minecraft не визначено")
            self.loader_badge.hide()
            self.discovery_badge.setText("Не знайдено")
            self._refresh_actions()
            return
        self.target_combo.setToolTip(str(target.mods_dir))
        if not target.valid:
            self.mods_count_badge.setText("Тека недоступна")
            self.minecraft_badge.hide()
            self.loader_badge.hide()
            self.discovery_badge.setText("Потрібна увага")
            self._refresh_actions()
            return
        installed = count_installed_mods(target)
        self.mods_count_badge.setText(f"{installed} JAR")
        self.mods_count_badge.show()
        if target.minecraft_version == "unknown":
            self.minecraft_badge.setText("Minecraft не визначено")
        else:
            self.minecraft_badge.setText(f"Minecraft {target.minecraft_version}")
        self.minecraft_badge.show()
        if target.loader == "unknown":
            self.loader_badge.hide()
        else:
            loader = target.loader.title()
            if target.loader_version != "unknown":
                loader += f" {target.loader_version}"
            self.loader_badge.setText(loader)
            self.loader_badge.show()
        source = {
            "manual": "ручний шлях",
            "environment": "змінна середовища",
            "standard": "стандартний Minecraft",
            "automatic": "автопошук",
        }.get(target.source, target.source)
        self.discovery_badge.setText(source[:1].upper() + source[1:])
        self._refresh_actions()

    def _poll_runtime_state(self) -> None:
        target = self.current_target
        self.runtime_state = target_runtime_state(target) if target is not None else RuntimeState.STOPPED
        self._refresh_status_banner()
        self._refresh_actions()

    def _set_sync_state(self, state: SyncState, message: str = "") -> None:
        self.sync_state = state
        self.sync_message = message
        self._refresh_status_banner()

    def _refresh_status_banner(self) -> None:
        if not hasattr(self, "runtime_banner"):
            return

        target_ready = self.current_target is not None and self.current_target.valid
        spec = status_banner(
            target_ready=target_ready,
            credentials_ready=has_credentials_hint(),
            runtime_state=self.runtime_state,
            sync_state=self.sync_state,
            sync_message=self.sync_message,
        )
        icon_color = getattr(self.theme, spec.color_role)
        self.runtime_title_label.setText(spec.title)
        self.runtime_label.setText(spec.body)
        self.runtime_banner.setVisible(spec.visible)
        self.runtime_banner.setProperty("tone", spec.tone)
        self.runtime_accent.setProperty("tone", spec.tone)
        self.runtime_icon_well.setProperty("tone", spec.tone)
        self.runtime_icon_label.setPixmap(self.icons.pixmap(spec.icon, 24, icon_color))
        self.banner_action = (
            self._poll_runtime_state
            if spec.action is BannerAction.REFRESH_RUNTIME
            else None
        )
        self.runtime_refresh_button.setVisible(self.banner_action is not None)
        if self.banner_action is not None:
            self.runtime_refresh_button.setText(spec.action_label)
            self.runtime_refresh_button.setIcon(self.icons.icon(spec.action_icon))
        self.runtime_banner.style().unpolish(self.runtime_banner)
        self.runtime_banner.style().polish(self.runtime_banner)
        for widget in (self.runtime_accent, self.runtime_icon_well):
            widget.style().unpolish(widget)
            widget.style().polish(widget)
        self._refresh_drive_panel()

    def _refresh_drive_panel(self) -> None:
        if not hasattr(self, "sync_title"):
            return
        credentials_ready = has_credentials_hint()
        if not credentials_ready:
            self.sync_eyebrow.setText("GOOGLE DRIVE · ПІДКЛЮЧЕННЯ")
            self.sync_title.setText("Підключити Google Drive")
            self.sync_body.setText(
                "Оберіть service-account.json один раз. Ключ буде збережено "
                "у системному сховищі облікових даних."
            )
            self._set_drive_visual("setup", "drive-connect", self.theme.warning)
            self.idle_drive_button.setText("Підключити Drive")
            return
        if self.sync_state is SyncState.CURRENT:
            self.sync_eyebrow.setText("GOOGLE DRIVE · АКТУАЛЬНО")
            self.sync_title.setText("Моди актуальні")
            self.sync_body.setText(
                self.sync_message or "Нових або змінених JAR у Google Drive немає."
            )
            self._set_drive_visual("current", "drive-current", self.theme.positive)
            self.idle_drive_button.setText("Перевірити ще раз")
            return
        self.sync_eyebrow.setText("GOOGLE DRIVE · ОСНОВНЕ ДЖЕРЕЛО")
        self.sync_title.setText("Оновити моди з Google Drive")
        self.sync_body.setText(
            "Завантажимо тільки нові та змінені JAR, паралельно перевіримо "
            "їх і покажемо точний план перед встановленням."
        )
        self._set_drive_visual("ready", "drive-ready", self.theme.info)
        self.idle_drive_button.setText("Перевірити оновлення")

    def _set_drive_visual(self, state: str, icon_name: str, color: QColor) -> None:
        changed = state != self._drive_visual_state
        self._drive_visual_state = state
        self.sync_panel.setProperty("state", state)
        self.idle_drive_icon.setProperty("state", state)
        self.idle_drive_icon.setPixmap(self.icons.pixmap(icon_name, GRID * 10, color))
        for widget in (self.sync_panel, self.idle_drive_icon):
            widget.style().unpolish(widget)
            widget.style().polish(widget)
        if not changed or not self.isVisible():
            return
        if self._drive_state_animation is not None:
            self._drive_state_animation.stop()
        effect = QGraphicsOpacityEffect(self.idle_drive_icon)
        self.idle_drive_icon.setGraphicsEffect(effect)
        animation = QPropertyAnimation(effect, b"opacity", self)
        animation.setDuration(240)
        animation.setStartValue(0.35)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(lambda: self.idle_drive_icon.setGraphicsEffect(None))
        self._drive_state_animation = animation
        animation.start()

    def _on_banner_action(self, _checked: bool = False) -> None:
        if self.banner_action is not None:
            self.banner_action()

    def _refresh_actions(self) -> None:
        has_target = self.current_target is not None and self.current_target.valid
        ready = has_target and not self.busy
        self.drive_action.setEnabled(ready)
        self.add_action.setEnabled(ready)
        self.audit_action.setEnabled(ready)
        self.open_action.setEnabled(ready)
        self.refresh_action.setEnabled(not self.busy)
        self.credentials_action.setEnabled(not self.busy)
        self.choose_folder_button.setEnabled(not self.busy)
        self.target_combo.setEnabled(bool(self.targets) and not self.busy)
        self.idle_drive_button.setEnabled(ready)
        self._cta_shadow.setEnabled(ready)
        self._refresh_drive_panel()
        selected = len(self._selected_results()) if hasattr(self, "result_tree") else 0
        self.install_button.setEnabled(
            ready and selected > 0 and self.runtime_state == RuntimeState.STOPPED
        )

    def _start_progress(self, title: str, stage: str, *, cancellable: bool = False) -> None:
        self.busy = True
        self.view_state = ViewState.PROGRESS
        self.progress_title.setText(title)
        self.progress_stage.setText(stage)
        self.progress_detail.setText("")
        self.progress_speed.setText("")
        self.progress_count.setText("")
        self.progress_bar.setRange(0, 0)
        self.cancel_task_button.setVisible(cancellable)
        self.cancel_task_button.setEnabled(cancellable)
        self.cancel_task_button.setText("Зупинити")
        self._progress_phase = ""
        self._progress_sample_time = time.monotonic()
        self._progress_sample_value = 0
        self._progress_bytes_per_second = 0.0
        self._transition_to(self.progress_page)
        self.bottom_bar.hide()
        self.statusBar().showMessage(stage)
        self._refresh_actions()
        self._start_progress_pulse()
        self._play_sound("start")

    def _finish_busy(self) -> None:
        self.busy = False
        if self._progress_animation is not None:
            self._progress_animation.stop()
            self._progress_animation = None
        self.progress_icon.setGraphicsEffect(None)
        self.cancel_task_button.hide()
        self._refresh_actions()

    def _start_progress_pulse(self) -> None:
        if self._progress_animation is not None:
            self._progress_animation.stop()
        effect = QGraphicsOpacityEffect(self.progress_icon)
        self.progress_icon.setGraphicsEffect(effect)
        animation = QPropertyAnimation(effect, b"opacity", self)
        animation.setDuration(1_100)
        animation.setStartValue(1.0)
        animation.setKeyValueAt(0.5, 0.48)
        animation.setEndValue(1.0)
        animation.setLoopCount(-1)
        animation.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._progress_animation = animation
        animation.start()

    def _apply_progress(self, update: OperationProgress) -> None:
        labels = {
            "local-inventory": "Аналіз локальних файлів",
            "drive-compare": "Порівняння з Google Drive",
            "drive-download": "Завантаження з Google Drive",
            "scan": "Структурна перевірка JAR",
            "inventory": "Порівняння з установленими модами",
            "antivirus": "Антивірусна перевірка",
            "prepare": "Підготовка транзакції",
            "quarantine": "Перенесення попередніх версій",
            "commit": "Встановлення нових JAR",
            "receipt": "Збереження звіту",
        }
        self.progress_stage.setText(labels.get(update.phase, update.phase))
        self.progress_detail.setText(update.current_name)
        if self.sync_state is SyncState.CHECKING:
            detail = labels.get(update.phase, update.phase)
            if update.current_name:
                detail += f": {update.current_name}"
            self.sync_message = detail
            self.runtime_label.setText(detail)
        if update.total > 0:
            if update.total > 2_000_000_000:
                maximum = 1_000
                value = int(maximum * min(update.completed, update.total) / update.total)
            else:
                maximum = int(update.total)
                value = int(min(update.completed, update.total))
            self.progress_bar.setRange(0, max(maximum, 1))
            self.progress_bar.setValue(value)
            if update.phase == "drive-download":
                now = time.monotonic()
                if update.phase != self._progress_phase:
                    self._progress_phase = update.phase
                    self._progress_sample_time = now
                    self._progress_sample_value = update.completed
                    self._progress_bytes_per_second = 0.0
                else:
                    elapsed = now - self._progress_sample_time
                    advanced = update.completed - self._progress_sample_value
                    if elapsed >= 0.15 and advanced >= 0:
                        instant = advanced / elapsed
                        self._progress_bytes_per_second = (
                            instant
                            if self._progress_bytes_per_second <= 0
                            else self._progress_bytes_per_second * 0.72 + instant * 0.28
                        )
                        self._progress_sample_time = now
                        self._progress_sample_value = update.completed
                self.progress_count.setText(
                    f"{_format_bytes(update.completed)} / {_format_bytes(update.total)}"
                )
                if self._progress_bytes_per_second > 0:
                    remaining = max(update.total - update.completed, 0)
                    self.progress_speed.setText(
                        f"{_format_bytes(self._progress_bytes_per_second)}/с  •  "
                        f"{_format_eta(remaining / self._progress_bytes_per_second)}"
                    )
            else:
                self._progress_phase = update.phase
                self.progress_speed.setText("")
                self.progress_count.setText(f"{update.completed} / {update.total}")
        else:
            self.progress_bar.setRange(0, 0)
            self.progress_speed.setText("")
            self.progress_count.setText("")

    def _run_task(
        self,
        operation: TaskOperation,
        succeeded: Callable[[object], None],
        failed: Callable[[Exception], None],
        cancelled: Callable[[], None] | None = None,
    ) -> None:
        worker = BackgroundTask(operation)
        self.workers.add(worker)
        self.active_worker = worker
        worker.signals.progress.connect(self._apply_progress)
        worker.signals.succeeded.connect(succeeded)
        worker.signals.failed.connect(failed)
        if cancelled is not None:
            worker.signals.cancelled.connect(cancelled)
        worker.signals.finished.connect(lambda task=worker: self._task_finished(task))
        self.thread_pool.start(worker)

    def _task_finished(self, worker: BackgroundTask) -> None:
        self.workers.discard(worker)
        if self.active_worker is worker:
            self.active_worker = None

    def _on_cancel_task(self, _checked: bool = False) -> None:
        worker = self.active_worker
        if worker is None or not self.busy:
            return
        worker.cancel()
        self.cancel_task_button.setEnabled(False)
        self.cancel_task_button.setText("Зупиняємо…")
        self.progress_stage.setText("Безпечна зупинка операції")
        self.progress_speed.setText("")
        self.statusBar().showMessage("Зупиняємо поточну операцію…")
        self._play_sound("cancel")

    def _on_choose_drive_key(self) -> None:
        if self.busy:
            return
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            "Виберіть Google Service Account JSON",
            str(Path.home()),
            "Google Service Account (*.json)",
        )
        if not selected:
            return
        path = Path(selected)
        self._start_progress("Підключення Google Drive", "Перевірка та збереження ключа")

        def operation(
            _progress: ProgressCallback,
            _cancellation: CancellationToken,
        ) -> object:
            return store_service_account(path.read_text(encoding="utf-8"))

        def succeeded(_account: object) -> None:
            self._finish_busy()
            self._set_sync_state(
                SyncState.READY,
                "Google Drive підключено та готовий до перевірки.",
            )
            self.statusBar().showMessage("Google Drive підключено", 5_000)
            if self.current_target is not None:
                self._start_drive_sync()
            else:
                self._show_idle_state()

        def failed(error: Exception) -> None:
            self._finish_busy()
            self._set_sync_state(SyncState.ERROR, str(error))
            self._show_error_state(
                "Ключ Google Drive не збережено",
                str(error),
                "Вибрати інший ключ",
                self._on_choose_drive_key,
                "До початку",
                self._show_idle_state,
            )

        self._run_task(operation, succeeded, failed)

    def _on_drive_sync(self) -> None:
        if self.current_target is None or self.busy:
            return
        if not has_credentials_hint():
            self._on_choose_drive_key()
            return
        self._start_drive_sync()

    def _start_drive_sync(self) -> None:
        target = self.current_target
        if target is None or self.busy:
            return
        self._clear_results(show_idle=False)
        self._set_sync_state(
            SyncState.CHECKING,
            "Авторизація та отримання списку файлів.",
        )
        self._start_progress(
            "Синхронізація з Google Drive",
            "Авторизація та отримання списку",
            cancellable=True,
        )
        staging_root = Path(tempfile.mkdtemp(prefix="mod-flow-drive-"))
        self.drive_staging_dir = staging_root
        staging_dir = staging_root / "downloads"

        def operation(
            progress: ProgressCallback,
            cancellation: CancellationToken,
        ) -> object:
            account = load_service_account()
            client = GoogleDriveClient(account)
            download = client.download_changed(
                target.mods_dir,
                staging_dir,
                DEFAULT_FOLDER_ID,
                progress,
                cancellation,
            )
            results = scan_many(
                download.downloaded,
                target,
                run_clamav=os.name != "nt",
                compare_installed=True,
                source_kind="drive",
                progress=progress,
                cancellation=cancellation,
            )
            return results, download

        def succeeded(payload: object) -> None:
            results, download = payload
            self._finish_busy()
            if not results:
                self._cleanup_drive_staging()
                self._set_sync_state(
                    SyncState.CURRENT,
                    f"Усі {download.unchanged} із {download.remote_total} JAR вже присутні локально.",
                )
                self._show_done_state(
                    "Google Drive актуальний",
                    f"Усі {download.unchanged} із {download.remote_total} JAR вже присутні локально.",
                )
                return
            self.results = list(results)
            self._set_sync_state(
                SyncState.UPDATES,
                f"Завантажено й перевірено {len(download.downloaded)} нових або змінених JAR.",
            )
            self._render_results("Зміни Google Drive")
            self.statusBar().showMessage(
                f"Завантажено {len(download.downloaded)}; актуально {download.unchanged}",
                7_000,
            )

        def failed(error: Exception) -> None:
            self._finish_busy()
            self._cleanup_drive_staging()
            self._set_sync_state(SyncState.ERROR, str(error))
            secondary_label = "Підключити ключ" if isinstance(error, DriveCredentialsMissing) else "До початку"
            secondary_action = self._on_choose_drive_key if isinstance(error, DriveCredentialsMissing) else self._show_idle_state
            self._show_error_state(
                "Google Drive не синхронізовано",
                str(error),
                "Повторити",
                self._start_drive_sync,
                secondary_label,
                secondary_action,
            )

        def cancelled() -> None:
            self._finish_busy()
            self._cleanup_drive_staging()
            self._set_sync_state(
                SyncState.READY,
                "Перевірку зупинено. Локальні моди не змінено.",
            )
            self.statusBar().showMessage("Синхронізацію зупинено", 5_000)
            self._show_idle_state()

        self._run_task(operation, succeeded, failed, cancelled)

    def _on_add_files(self) -> None:
        if self.current_target is None or self.busy:
            return
        paths, _filter = QFileDialog.getOpenFileNames(
            self,
            "Виберіть JAR-файли",
            str(Path.home()),
            "Minecraft mods (*.jar)",
        )
        if paths:
            self._start_scan(
                [Path(path) for path in paths],
                "candidate",
                True,
                os.name != "nt",
                "Нові моди",
            )

    def _on_audit_target(self) -> None:
        target = self.current_target
        if target is None or self.busy:
            return
        paths = sorted(target.mods_dir.glob("*.jar"), key=lambda path: path.name.casefold())
        if not paths:
            self.statusBar().showMessage("У вибраній теці немає JAR-файлів", 5_000)
            return
        self._start_scan(paths, "installed", False, False, "Аудит установлених модів")

    def _start_scan(
        self,
        paths: list[Path],
        source_kind: str,
        compare_installed: bool,
        run_clamav: bool,
        title: str,
    ) -> None:
        target = self.current_target
        if target is None or self.busy:
            return
        self._clear_results(show_idle=False)
        self._start_progress(
            "Перевірка модів",
            f"Підготовка {len(paths)} JAR",
            cancellable=True,
        )

        def operation(
            progress: ProgressCallback,
            cancellation: CancellationToken,
        ) -> object:
            return scan_many(
                paths,
                target,
                run_clamav=run_clamav,
                compare_installed=compare_installed,
                source_kind=source_kind,
                progress=progress,
                cancellation=cancellation,
            )

        def succeeded(results: object) -> None:
            self._finish_busy()
            self.results = list(results)
            self._render_results(title)

        def failed(error: Exception) -> None:
            self._finish_busy()
            self._show_error_state(
                "Перевірку не завершено",
                str(error),
                "Повторити",
                lambda: self._start_scan(paths, source_kind, compare_installed, run_clamav, title),
                "До початку",
                self._show_idle_state,
            )

        def cancelled() -> None:
            self._finish_busy()
            self.statusBar().showMessage("Перевірку зупинено", 5_000)
            self._show_idle_state()

        self._run_task(operation, succeeded, failed, cancelled)

    def _render_results(self, title: str) -> None:
        self.result_tree.blockSignals(True)
        self.result_tree.clear()
        for index, result in enumerate(self.results):
            item = QTreeWidgetItem()
            item.setData(0, Qt.ItemDataRole.UserRole, index)
            item.setData(1, STATUS_ROLE, result.status.value)
            item.setText(2, result.display_name)
            item.setIcon(2, self.icons.icon("box", self.theme.muted))
            item.setText(3, result.path.name)
            item.setText(4, result.metadata.loader if result.metadata.loader != "unknown" else "-")
            item.setText(5, result.metadata.version or "-")
            flags = item.flags() | Qt.ItemFlag.ItemIsSelectable
            if result.installable:
                flags |= Qt.ItemFlag.ItemIsUserCheckable
                item.setCheckState(0, Qt.CheckState.Checked)
            else:
                item.setCheckState(0, Qt.CheckState.Unchecked)
            item.setFlags(flags)
            important = [check.title for check in result.checks if check.severity is not CheckSeverity.INFO]
            item.setToolTip(2, important[0] if important else result.path.name)
            self.result_tree.addTopLevelItem(item)
        self.result_tree.blockSignals(False)
        clean = sum(result.status is ScanStatus.CLEAN for result in self.results)
        warning = sum(result.status is ScanStatus.WARNING for result in self.results)
        blocked = sum(result.status is ScanStatus.BLOCKED for result in self.results)
        self.results_title.setText(title)
        self.clean_badge.setText(f"Перевірено {clean}")
        self.warning_badge.setText(f"Увага {warning}")
        self.blocked_badge.setText(f"Заблоковано {blocked}")
        self.warning_badge.setVisible(warning > 0)
        self.blocked_badge.setVisible(blocked > 0)
        installable = sum(result.installable for result in self.results)
        self.results_summary.setText(
            f"Проаналізовано {len(self.results)} JAR • доступно для встановлення {installable}"
        )
        self.view_state = ViewState.RESULTS
        self._transition_to(self.results_page)
        self.bottom_bar.show()
        self._update_selection()
        self._play_sound("success")

    def _on_result_toggled(self, _item: QTreeWidgetItem, _column: int) -> None:
        self._update_selection()

    def _on_result_selection_changed(self) -> None:
        self.details_button.setEnabled(bool(self.result_tree.selectedItems()))

    def _selected_results(self) -> list[ScanResult]:
        selected: list[ScanResult] = []
        for row in range(self.result_tree.topLevelItemCount()):
            item = self.result_tree.topLevelItem(row)
            index = item.data(0, Qt.ItemDataRole.UserRole)
            if item.checkState(0) == Qt.CheckState.Checked and isinstance(index, int):
                selected.append(self.results[index])
        return selected

    def _update_selection(self) -> None:
        selected = len(self._selected_results())
        installable = sum(result.installable for result in self.results)
        self.selection_label.setText(f"Вибрано {selected} із {installable}")
        self.install_button.setText(f"Встановити {selected}" if selected else "Встановити")
        self._refresh_actions()

    def _show_selected_details(self) -> None:
        selected = self.result_tree.selectedItems()
        if not selected:
            return
        index = selected[0].data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(index, int) or index >= len(self.results):
            return
        show_scan_result_details(self, self.results[index], self.theme, self.icons)

    def _on_install(self) -> None:
        target = self.current_target
        selected = self._selected_results()
        if target is None or not selected or self.busy:
            return
        self._poll_runtime_state()
        if self.runtime_state != RuntimeState.STOPPED:
            return
        warnings = sum(result.status is ScanStatus.WARNING for result in selected)
        if warnings:
            answer = QMessageBox.warning(
                self,
                "Встановити файли з попередженнями?",
                f"Попередження є для {warnings} із {len(selected)} файлів. "
                "Вони не підтверджують шкідливість, але потребують вашого рішення.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self._start_install(selected)

    def _start_install(self, selected: list[ScanResult]) -> None:
        target = self.current_target
        if target is None or self.busy:
            return
        installing_drive_results = any(result.source_kind == "drive" for result in selected)
        self._start_progress("Встановлення модів", f"Підготовка {len(selected)} JAR")

        def operation(
            progress: ProgressCallback,
            _cancellation: CancellationToken,
        ) -> object:
            return install_results(selected, target, progress=progress)

        def succeeded(receipt: object) -> None:
            self._finish_busy()
            assert isinstance(receipt, InstallReceipt)
            self.last_receipt = receipt
            self._cleanup_drive_staging()
            self._refresh_target_details()
            if installing_drive_results:
                self._set_sync_state(
                    SyncState.CURRENT,
                    f"Встановлено {len(receipt.installed)} JAR із останньої перевірки Google Drive.",
                )
            quarantined = (
                f" Замінено з перенесенням до recycle_bin: {len(receipt.quarantined)}."
                if receipt.quarantined
                else ""
            )
            self._show_done_state(
                f"Встановлено JAR: {len(receipt.installed)}",
                f"Транзакцію {receipt.transaction_id} завершено.{quarantined}",
            )

        def failed(error: Exception) -> None:
            self._finish_busy()
            message = str(error) if isinstance(error, InstallError) else f"Непередбачена помилка: {error}"
            self._show_error_state(
                "Встановлення не виконано",
                message,
                "Повторити",
                lambda: self._start_install(selected),
                "До результатів",
                self._show_results_state,
            )

        self._run_task(operation, succeeded, failed)

    def _show_error_state(
        self,
        title: str,
        body: str,
        primary_label: str,
        primary_action: Callable[[], None],
        secondary_label: str,
        secondary_action: Callable[[], None],
    ) -> None:
        self.view_state = ViewState.ERROR
        self.error_title.setText(title)
        self.error_body.setText(body)
        self.error_primary_button.setText(primary_label)
        self.error_secondary_button.setText(secondary_label)
        self.error_primary_action = primary_action
        self.error_secondary_action = secondary_action
        self._transition_to(self.error_page)
        self.bottom_bar.hide()
        QApplication.alert(self, 1_500)
        self._play_sound("error")

    def _show_done_state(self, title: str, body: str) -> None:
        self.view_state = ViewState.DONE
        self.done_title.setText(title)
        self.done_body.setText(body)
        self.done_primary_button.setText("Перевірити ще раз")
        self.done_secondary_button.setText("Відкрити mods")
        self.done_primary_button.setIcon(
            self.icons.icon("refresh-cw", self.theme.accent_text)
        )
        self.done_secondary_button.setIcon(self.icons.icon("folder-open"))
        self._transition_to(self.done_page)
        self.bottom_bar.hide()
        QApplication.alert(self, 1_200)
        self._play_sound("success")

    def _show_idle_state(self) -> None:
        self.view_state = ViewState.IDLE
        self._transition_to(self.idle_page)
        self.bottom_bar.hide()
        self._refresh_actions()

    def _show_results_state(self) -> None:
        if self.results:
            self.view_state = ViewState.RESULTS
            self._transition_to(self.results_page)
            self.bottom_bar.show()
            self._update_selection()
        else:
            self._show_idle_state()

    def _on_error_primary(self) -> None:
        if self.error_primary_action is not None:
            self.error_primary_action()

    def _on_error_secondary(self) -> None:
        if self.error_secondary_action is not None:
            self.error_secondary_action()

    def _on_done_primary(self) -> None:
        self._start_drive_sync()

    def _on_done_secondary(self) -> None:
        self._on_open_mods()

    def _clear_results(self, _checked: bool = False, *, show_idle: bool = True) -> None:
        self._cleanup_drive_staging()
        self.results.clear()
        self.result_tree.clear()
        if show_idle:
            if self.sync_state is SyncState.UPDATES:
                self._set_sync_state(
                    SyncState.READY,
                    "Результати очищено. Можна виконати нову перевірку.",
                )
            self._show_idle_state()

    def _cleanup_drive_staging(self) -> None:
        if self.drive_staging_dir is not None:
            shutil.rmtree(self.drive_staging_dir, ignore_errors=True)
            self.drive_staging_dir = None

    def _on_open_mods(self) -> None:
        target = self.current_target
        if target is None:
            return
        try:
            target.mods_dir.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            QMessageBox.critical(self, "Не вдалося створити теку mods", str(error))
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.mods_dir))):
            QMessageBox.warning(self, "Не вдалося відкрити теку mods", str(target.mods_dir))

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.busy:
            QMessageBox.information(
                self,
                "Операція виконується",
                "Дочекайтеся завершення поточної операції перед закриттям Mod Flow.",
            )
            event.ignore()
            return
        self._cleanup_drive_staging()
        event.accept()


def configure_application(app: QApplication) -> None:
    """Set package and desktop identity before the first window is created."""

    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName(ORGANIZATION_NAME)
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(QIcon(str(ICON_ROOT / "mod-flow.svg")))


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    configure_application(app)
    window = ModFlowWindow()
    window.show()
    if os.environ.get("MODFLOW_GUI_SMOKE_TEST") == "1":
        QTimer.singleShot(150, app.quit)
    return app.exec()
