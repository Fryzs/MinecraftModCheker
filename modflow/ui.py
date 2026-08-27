from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QStyledItemDelegate, QStyle, QStyleOptionViewItem


ASSET_ROOT = Path(__file__).parent / "assets"
ICON_ROOT = ASSET_ROOT / "icons"
FONT_ROOT = ASSET_ROOT / "fonts"
STATUS_ROLE = int(Qt.ItemDataRole.UserRole) + 41


def _mix(first: QColor, second: QColor, amount: float) -> QColor:
    amount = max(0.0, min(amount, 1.0))
    return QColor(
        round(first.red() * (1.0 - amount) + second.red() * amount),
        round(first.green() * (1.0 - amount) + second.green() * amount),
        round(first.blue() * (1.0 - amount) + second.blue() * amount),
    )


def _hex(color: QColor) -> str:
    return color.name(QColor.NameFormat.HexRgb)


@dataclass(frozen=True, slots=True)
class UiTheme:
    dark: bool
    window: QColor
    surface: QColor
    surface_raised: QColor
    surface_hover: QColor
    border: QColor
    border_strong: QColor
    text: QColor
    muted: QColor
    accent: QColor
    accent_hover: QColor
    accent_pressed: QColor
    accent_text: QColor
    positive: QColor
    warning: QColor
    danger: QColor
    info: QColor

    @classmethod
    def from_palette(cls, palette: QPalette) -> UiTheme:
        window = palette.color(QPalette.ColorRole.Window)
        surface = palette.color(QPalette.ColorRole.Base)
        text = palette.color(QPalette.ColorRole.WindowText)
        dark = window.lightness() < 128
        try:
            accent = palette.color(QPalette.ColorRole.Accent)
        except AttributeError:
            accent = palette.color(QPalette.ColorRole.Highlight)
        if not accent.isValid() or accent.alpha() == 0:
            accent = QColor("#5B7CFA")
        hue, saturation, lightness, alpha = accent.getHsl()
        if hue < 0:
            hue = 222
        accent.setHsl(
            hue,
            max(saturation, 145),
            max(lightness, 148) if dark else max(105, min(lightness, 138)),
            alpha,
        )
        accent_text = QColor("#0B1020") if accent.lightness() > 165 else QColor("#FFFFFF")
        return cls(
            dark=dark,
            window=window,
            surface=_mix(surface, window, 0.12),
            surface_raised=_mix(surface, text, 0.045 if dark else 0.025),
            surface_hover=_mix(surface, text, 0.10 if dark else 0.065),
            border=_mix(window, text, 0.15 if dark else 0.13),
            border_strong=_mix(window, text, 0.25 if dark else 0.22),
            text=text,
            muted=_mix(text, window, 0.38 if dark else 0.44),
            accent=accent,
            accent_hover=_mix(accent, QColor("#FFFFFF"), 0.12 if dark else 0.06),
            accent_pressed=_mix(accent, QColor("#000000"), 0.14),
            accent_text=accent_text,
            positive=QColor("#50D49B") if dark else QColor("#16865C"),
            warning=QColor("#FFBD61") if dark else QColor("#A85A00"),
            danger=QColor("#FF7788") if dark else QColor("#C83B51"),
            info=QColor("#70B7FF") if dark else QColor("#276FC2"),
        )

    def tint(self, color: QColor, amount: float = 0.14) -> QColor:
        return _mix(self.surface, color, amount)

    def css_color(self, color: QColor) -> str:
        return _hex(color)


class IconSet:
    def __init__(self, theme: UiTheme) -> None:
        self.theme = theme
        self._cache: dict[tuple[str, str], QIcon] = {}

    def icon(self, name: str, color: QColor | None = None) -> QIcon:
        actual = color or self.theme.text
        key = (name, _hex(actual))
        if key in self._cache:
            return self._cache[key]
        path = ICON_ROOT / f"{name}.svg"
        if not path.is_file():
            return QIcon()
        raw = path.read_text(encoding="utf-8").replace("currentColor", _hex(actual))
        icon = QIcon()
        for size in (16, 20, 24, 32, 48, 64):
            icon.addPixmap(self._render(raw, size))
        self._cache[key] = icon
        return icon

    def pixmap(self, name: str, size: int, color: QColor | None = None) -> QPixmap:
        return self.icon(name, color).pixmap(size, size)

    def brand_icon(self) -> QIcon:
        return QIcon(str(ICON_ROOT / "mod-flow.svg"))

    def brand_pixmap(self, size: int) -> QPixmap:
        return self.brand_icon().pixmap(size, size)

    @staticmethod
    def _render(raw: str, size: int) -> QPixmap:
        renderer = QSvgRenderer(QByteArray(raw.encode("utf-8")))
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter)
        painter.end()
        return pixmap


class StatusPillDelegate(QStyledItemDelegate):
    def __init__(self, theme: UiTheme, icons: IconSet, parent: object | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.icons = icons

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: object) -> None:
        status = index.data(STATUS_ROLE)
        if not status:
            super().paint(painter, option, index)
            return

        background_option = QStyleOptionViewItem(option)
        self.initStyleOption(background_option, index)
        background_option.text = ""
        background_option.icon = QIcon()
        style = background_option.widget.style() if background_option.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, background_option, painter)

        label, icon_name, tone = {
            "clean": ("Перевірено", "circle-check-big", self.theme.positive),
            "warning": ("Перевірити", "triangle-alert", self.theme.warning),
            "blocked": ("Заблоковано", "circle-x", self.theme.danger),
        }.get(str(status), (str(status), "info", self.theme.info))
        font = QFont(option.font)
        font.setWeight(QFont.Weight.DemiBold)
        painter.save()
        painter.setFont(font)
        metrics = painter.fontMetrics()
        width = metrics.horizontalAdvance(label) + 38
        height = 26
        rect = QRectF(
            option.rect.x() + 8,
            option.rect.y() + (option.rect.height() - height) / 2,
            min(width, max(option.rect.width() - 16, 0)),
            height,
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.theme.tint(tone, 0.18 if self.theme.dark else 0.12))
        painter.drawRoundedRect(rect, 7, 7)
        icon = self.icons.pixmap(icon_name, 15, tone)
        painter.drawPixmap(round(rect.x() + 9), round(rect.y() + 5.5), icon)
        painter.setPen(tone)
        text_rect = rect.adjusted(30, 0, -7, 0)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter, label)
        painter.restore()

    def sizeHint(self, option: QStyleOptionViewItem, index: object) -> QSize:
        hint = super().sizeHint(option, index)
        width = 156 if index.data(STATUS_ROLE) else hint.width()
        return QSize(max(hint.width(), width), max(hint.height(), 42))


class SelectionCheckDelegate(QStyledItemDelegate):
    def __init__(self, theme: UiTheme, icons: IconSet, parent: object | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.icons = icons

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: object) -> None:
        background_option = QStyleOptionViewItem(option)
        self.initStyleOption(background_option, index)
        background_option.text = ""
        background_option.icon = QIcon()
        background_option.features &= ~QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        style = background_option.widget.style() if background_option.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, background_option, painter)

        state = index.data(Qt.ItemDataRole.CheckStateRole)
        center = option.rect.center()
        rect = QRectF(center.x() - 9, center.y() - 9, 18, 18)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        checked = state in {Qt.CheckState.Checked, Qt.CheckState.Checked.value, 2}
        if checked:
            painter.drawPixmap(
                round(rect.x()),
                round(rect.y()),
                self.icons.pixmap("circle-check-big", 18, self.theme.accent),
            )
        else:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(self.theme.border_strong)
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 5, 5)
        painter.restore()

    def editorEvent(self, event: object, model: object, option: object, index: object) -> bool:
        flags = index.flags()
        if not (flags & Qt.ItemFlag.ItemIsUserCheckable and flags & Qt.ItemFlag.ItemIsEnabled):
            return False
        mouse_toggle = event.type() == QEvent.Type.MouseButtonRelease
        key_toggle = (
            event.type() == QEvent.Type.KeyPress
            and event.key() in {Qt.Key.Key_Space, Qt.Key.Key_Select}
        )
        if not mouse_toggle and not key_toggle:
            return False
        current = index.data(Qt.ItemDataRole.CheckStateRole)
        checked = current in {Qt.CheckState.Checked, Qt.CheckState.Checked.value, 2}
        new_state = Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked
        return bool(model.setData(index, new_state, Qt.ItemDataRole.CheckStateRole))

    def sizeHint(self, option: QStyleOptionViewItem, index: object) -> QSize:
        return QSize(42, max(super().sizeHint(option, index).height(), 42))
