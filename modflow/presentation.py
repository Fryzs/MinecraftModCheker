from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from PySide6.QtGui import QFont

from .models import RuntimeState, SyncState
from .ui import UiTheme


class BannerAction(StrEnum):
    NONE = "none"
    REFRESH_RUNTIME = "refresh-runtime"


@dataclass(frozen=True, slots=True)
class BannerSpec:
    tone: str
    icon: str
    color_role: str
    title: str
    body: str
    action: BannerAction = BannerAction.NONE
    action_label: str = ""
    action_icon: str = ""


def status_banner(
    *,
    target_ready: bool,
    credentials_ready: bool,
    runtime_state: RuntimeState,
    sync_state: SyncState,
    sync_message: str,
    auto_sync_enabled: bool,
) -> BannerSpec:
    """Resolve banner copy and tone without touching widgets."""

    if not target_ready:
        return BannerSpec(
            "error",
            "folder-search",
            "danger",
            "Теку mods не вибрано",
            "Оберіть теку Minecraft вручну або повторіть автоматичний пошук.",
        )
    if sync_state is SyncState.CHECKING:
        body = sync_message or "Порівнюємо віддалену збірку з вибраною текою mods."
        if runtime_state is not RuntimeState.STOPPED:
            body += " Встановлення залишиться заблокованим до повного виходу з Minecraft."
        return BannerSpec(
            "checking",
            "refresh-cw",
            "info",
            "Перевіряємо Google Drive",
            body,
        )
    if runtime_state is RuntimeState.RUNNING:
        return BannerSpec(
            "running",
            "shield-alert",
            "danger",
            "Minecraft зараз запущено",
            "Оновлення можна перевірити, але встановлення стане доступним лише після повного виходу з гри.",
            BannerAction.REFRESH_RUNTIME,
            "Оновити стан",
            "refresh-cw",
        )
    if runtime_state is RuntimeState.UNKNOWN:
        return BannerSpec(
            "unknown",
            "triangle-alert",
            "warning",
            "Стан Minecraft не підтверджено",
            "Для захисту файлів встановлення заблоковано, доки стан гри не буде визначено.",
            BannerAction.REFRESH_RUNTIME,
            "Перевірити стан",
            "refresh-cw",
        )
    if sync_state is SyncState.CURRENT:
        return BannerSpec(
            "current",
            "circle-check-big",
            "positive",
            "Збірка актуальна",
            sync_message or "Нових або змінених модів у Google Drive немає.",
        )
    if sync_state is SyncState.UPDATES:
        return BannerSpec(
            "updates",
            "cloud-download",
            "warning",
            "Знайдено оновлення",
            sync_message or "Перевірте результати та виберіть файли для встановлення.",
        )
    if sync_state is SyncState.ERROR:
        return BannerSpec(
            "error",
            "circle-x",
            "danger",
            "Синхронізацію не завершено",
            sync_message or "Google Drive не вдалося перевірити.",
        )
    if sync_state is SyncState.SETUP or not credentials_ready:
        return BannerSpec(
            "setup",
            "key-round",
            "warning",
            "Підключіть Google Drive",
            "Оберіть service-account.json один раз; ключ зберігатиметься у системному сховищі.",
        )
    return BannerSpec(
        "ready",
        "cloud-download",
        "info",
        "Google Drive готовий до перевірки",
        "Автоматична перевірка ввімкнена."
        if auto_sync_enabled
        else "Автоматична перевірка вимкнена.",
    )


def interface_font(base: QFont) -> QFont:
    font = QFont(base)
    font.setFamilies(["Geist", "IBM Plex Sans", "Adwaita Sans", "Segoe UI Variable"])
    font.setPointSizeF(10.25)
    return font


def build_stylesheet(theme: UiTheme) -> str:
    color = theme.css_color
    positive_bg = color(theme.tint(theme.positive, 0.17 if theme.dark else 0.10))
    warning_bg = color(theme.tint(theme.warning, 0.16 if theme.dark else 0.10))
    danger_bg = color(theme.tint(theme.danger, 0.16 if theme.dark else 0.09))
    info_bg = color(theme.tint(theme.info, 0.13 if theme.dark else 0.08))
    return f"""
        QMainWindow, QWidget#centralSurface {{
            background: {color(theme.window)};
            color: {color(theme.text)};
        }}
        QFrame#appHeader {{ border: none; background: transparent; }}
        QToolButton#headerIconButton {{
            min-width: 38px; max-width: 38px;
            min-height: 38px; max-height: 38px;
            border: 1px solid transparent;
            border-radius: 7px;
            background: transparent;
        }}
        QToolButton#headerIconButton:hover {{
            border-color: {color(theme.border)};
            background: {color(theme.surface_hover)};
        }}
        QToolButton#headerIconButton:pressed {{ background: {color(theme.surface_raised)}; }}
        QToolButton#headerIconButton:disabled {{ color: {color(theme.muted)}; }}
        QLabel#appTitle {{ font-size: 21px; font-weight: 750; }}
        QLabel#fieldLabel {{
            color: {color(theme.muted)};
            font-size: 11px;
            font-weight: 700;
        }}
        QFrame#targetPanel {{
            border: 1px solid {color(theme.border)};
            border-radius: 8px;
            background: {color(theme.surface_raised)};
        }}
        QFrame#contextPanel {{
            border: 1px solid {color(theme.border)};
            border-radius: 8px;
            background: {color(theme.surface)};
        }}
        QFrame#syncPrimaryPanel {{
            border: 1px solid {color(theme.accent)};
            border-radius: 8px;
            background: {info_bg};
        }}
        QLabel#syncIconWell {{
            border: none;
            border-radius: 8px;
            background: {color(theme.surface)};
        }}
        QLabel#syncEyebrow {{ color: {color(theme.info)}; font-size: 10px; font-weight: 800; }}
        QLabel#syncBody {{ color: {color(theme.muted)}; }}
        QPushButton#syncPrimaryButton {{
            min-height: 44px;
            padding: 0 17px;
            color: {color(theme.accent_text)};
            border-color: {color(theme.accent)};
            background: {color(theme.accent)};
            font-weight: 750;
        }}
        QPushButton#syncPrimaryButton:hover {{
            border-color: {color(theme.accent_hover)};
            background: {color(theme.accent_hover)};
        }}
        QPushButton#syncPrimaryButton:pressed {{ background: {color(theme.accent_pressed)}; }}
        QPushButton#syncPrimaryButton:disabled {{
            color: {color(theme.muted)};
            border-color: {color(theme.border)};
            background: {color(theme.surface_raised)};
        }}
        QFrame#stateBanner {{
            border: 1px solid {color(theme.border)};
            border-radius: 8px;
            background: {color(theme.surface_raised)};
        }}
        QFrame#stateBanner[tone="ready"], QFrame#stateBanner[tone="checking"] {{
            border-color: {color(theme.accent)};
            background: {info_bg};
        }}
        QFrame#stateBanner[tone="current"] {{
            border-color: {color(theme.positive)};
            background: {positive_bg};
        }}
        QFrame#stateBanner[tone="updates"], QFrame#stateBanner[tone="setup"],
        QFrame#stateBanner[tone="unknown"] {{
            border-color: {color(theme.warning)};
            background: {warning_bg};
        }}
        QFrame#stateBanner[tone="running"], QFrame#stateBanner[tone="error"] {{
            border-color: {color(theme.danger)};
            background: {danger_bg};
        }}
        QLabel#bannerTitle {{ color: {color(theme.text)}; font-size: 13px; font-weight: 750; }}
        QLabel#bannerBody {{ color: {color(theme.muted)}; font-size: 11px; }}
        QPushButton#bannerButton {{ min-width: 112px; }}
        QFrame#bottomBar {{
            border: none;
            border-top: 1px solid {color(theme.border)};
            background: transparent;
        }}
        QFrame#statusIconWell {{
            border: 1px solid {color(theme.border)};
            border-radius: 8px;
            background: {color(theme.surface_raised)};
        }}
        QFrame#statusIconWell[tone="positive"] {{
            border-color: {color(theme.positive)};
            background: {positive_bg};
        }}
        QFrame#statusIconWell[tone="danger"] {{
            border-color: {color(theme.danger)};
            background: {danger_bg};
        }}
        QLabel#pageTitle {{ font-size: 23px; font-weight: 750; }}
        QLabel#sectionTitle {{ font-size: 19px; font-weight: 750; }}
        QLabel#secondaryLabel {{ color: {color(theme.muted)}; }}
        QLabel#targetMetaBadge, QLabel#targetSourceBadge {{
            min-height: 23px;
            padding: 1px 8px;
            border: none;
            border-radius: 6px;
            color: {color(theme.muted)};
            background: {color(theme.window)};
            font-size: 10px;
            font-weight: 650;
        }}
        QLabel#targetSourceBadge {{ color: {color(theme.info)}; background: {info_bg}; }}
        QLabel#neutralBadge, QLabel#positiveBadge, QLabel#warningBadge, QLabel#dangerBadge {{
            min-height: 24px;
            padding: 1px 9px;
            border-radius: 7px;
            font-size: 10px;
            font-weight: 700;
        }}
        QLabel#neutralBadge {{ color: {color(theme.info)}; background: {info_bg}; }}
        QLabel#positiveBadge {{ color: {color(theme.positive)}; background: {positive_bg}; }}
        QLabel#warningBadge {{ color: {color(theme.warning)}; background: {warning_bg}; }}
        QLabel#dangerBadge {{ color: {color(theme.danger)}; background: {danger_bg}; }}
        QPushButton {{
            min-height: 34px;
            padding: 0 12px;
            border: 1px solid {color(theme.border)};
            border-radius: 7px;
            background: {color(theme.surface_raised)};
            font-weight: 600;
        }}
        QPushButton:hover {{
            border-color: {color(theme.border_strong)};
            background: {color(theme.surface_hover)};
        }}
        QPushButton:pressed {{ background: {color(theme.surface)}; }}
        QPushButton:disabled {{
            color: {color(theme.muted)};
            border-color: {color(theme.border)};
            background: {color(theme.window)};
        }}
        QPushButton#primaryButton {{
            color: {color(theme.accent_text)};
            border-color: {color(theme.accent)};
            background: {color(theme.accent)};
            font-weight: 750;
        }}
        QPushButton#primaryButton:hover {{
            border-color: {color(theme.accent_hover)};
            background: {color(theme.accent_hover)};
        }}
        QPushButton#primaryButton:pressed {{ background: {color(theme.accent_pressed)}; }}
        QPushButton#primaryButton:disabled {{
            color: {color(theme.muted)};
            border-color: {color(theme.border)};
            background: {color(theme.surface_raised)};
        }}
        QPushButton#iconButton {{ min-width: 34px; max-width: 34px; padding: 0; }}
        QCheckBox {{ color: {color(theme.text)}; spacing: 8px; }}
        QComboBox#targetCombo {{
            min-height: 36px;
            padding: 0 10px;
            border: 1px solid {color(theme.border_strong)};
            border-radius: 7px;
            background: {color(theme.surface_raised)};
            font-weight: 650;
        }}
        QComboBox#targetCombo:hover {{ border-color: {color(theme.accent)}; }}
        QComboBox#targetCombo::drop-down {{ width: 28px; border: none; }}
        QComboBox QAbstractItemView {{
            padding: 5px;
            border: 1px solid {color(theme.border_strong)};
            border-radius: 7px;
            background: {color(theme.surface)};
            selection-background-color: {color(theme.accent)};
            selection-color: {color(theme.accent_text)};
            outline: none;
        }}
        QProgressBar {{
            min-height: 8px;
            max-height: 8px;
            border: none;
            border-radius: 4px;
            background: {color(theme.surface_hover)};
        }}
        QProgressBar::chunk {{ border-radius: 4px; background: {color(theme.accent)}; }}
        QTreeWidget#resultTree {{
            border: 1px solid {color(theme.border)};
            border-radius: 8px;
            background: {color(theme.surface)};
            alternate-background-color: {color(theme.surface_raised)};
            outline: none;
        }}
        QTreeWidget#resultTree::item {{
            border-bottom: 1px solid {color(theme.border)};
            padding: 2px 4px;
        }}
        QTreeWidget#resultTree::item:hover {{ background: {color(theme.surface_hover)}; }}
        QTreeWidget#resultTree::item:selected {{
            color: {color(theme.text)};
            background: {info_bg};
        }}
        QHeaderView::section {{
            min-height: 34px;
            padding: 0 8px;
            border: none;
            border-bottom: 1px solid {color(theme.border_strong)};
            background: {color(theme.surface_raised)};
            color: {color(theme.muted)};
            font-size: 10px;
            font-weight: 700;
        }}
        QPlainTextEdit#detailText {{
            padding: 12px;
            border: 1px solid {color(theme.border)};
            border-radius: 8px;
            background: {color(theme.surface)};
            font-family: "JetBrains Mono", "Cascadia Mono", "Noto Sans Mono";
            font-size: 10px;
        }}
        QStatusBar {{
            border-top: 1px solid {color(theme.border)};
            background: {color(theme.surface)};
            color: {color(theme.muted)};
        }}
        QStatusBar::item {{ border: none; }}
        QToolTip {{
            padding: 5px 7px;
            border: 1px solid {color(theme.border_strong)};
            border-radius: 5px;
            background: {color(theme.surface)};
            color: {color(theme.text)};
        }}
    """
