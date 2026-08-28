from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QByteArray, QEasingCurve, QEvent, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QStyledItemDelegate,
    QStyle,
    QStyleOptionViewItem,
)


ASSET_ROOT = Path(__file__).parent / "assets"
ICON_ROOT = ASSET_ROOT / "icons"
FONT_ROOT = ASSET_ROOT / "fonts"
SOUND_ROOT = ASSET_ROOT / "sounds"
PREVIEW_ROOT = ASSET_ROOT / "previews"
GRID = 4
STATUS_ROLE = int(Qt.ItemDataRole.UserRole) + 41
TARGET_SUBTITLE_ROLE = int(Qt.ItemDataRole.UserRole) + 42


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
        self._preview_cache: dict[tuple[str, int, bool], QIcon] = {}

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

    def target_preview(self, target: object, size: int = GRID * 10) -> QIcon:
        custom = getattr(target, "icon_path", None)
        source = Path(custom) if custom else PREVIEW_ROOT / "instance-generic.png"
        if not source.is_file():
            return self.brand_icon()
        key = (str(source), size, self.theme.dark)
        if key in self._preview_cache:
            return self._preview_cache[key]

        image = QPixmap(str(source))
        if image.isNull():
            return self.brand_icon()
        scaled = image.scaled(
            size,
            size,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        x = max((scaled.width() - size) // 2, 0)
        y = max((scaled.height() - size) // 2, 0)
        cropped = scaled.copy(x, y, size, size)
        rounded = QPixmap(size, size)
        rounded.fill(Qt.GlobalColor.transparent)
        painter = QPainter(rounded)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, size, size), GRID * 2, GRID * 2)
        painter.setClipPath(clip)
        painter.fillRect(0, 0, size, size, self.theme.surface_hover)
        painter.drawPixmap(0, 0, cropped)
        painter.end()
        icon = QIcon(rounded)
        self._preview_cache[key] = icon
        return icon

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


class InstanceComboBox(QComboBox):
    """Render the selected instance independently from the host Qt style."""

    def __init__(self, theme: UiTheme, icons: IconSet, parent: object | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.icons = icons
        self._hovered = False
        self._popup_open = False
        self._chevron_rotation = 0.0
        self._chevron_animation = QVariantAnimation(self)
        self._chevron_animation.setDuration(140)
        self._chevron_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._chevron_animation.valueChanged.connect(self._set_chevron_rotation)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_theme(self, theme: UiTheme, icons: IconSet) -> None:
        self.theme = theme
        self.icons = icons
        self.update()
        self.view().viewport().update()

    def showPopup(self) -> None:
        self._popup_open = True
        self.view().setMinimumWidth(self.width())
        self._animate_chevron(180.0)
        self.update()
        super().showPopup()

    def hidePopup(self) -> None:
        super().hidePopup()
        self._popup_open = False
        self._animate_chevron(0.0)
        self.update()

    def enterEvent(self, event: object) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: object) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def focusInEvent(self, event: object) -> None:
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event: object) -> None:
        super().focusOutEvent(event)
        self.update()

    def paintEvent(self, event: object) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        enabled = self.isEnabled()
        emphasized = enabled and (self._popup_open or self._hovered or self.hasFocus())
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        background = self.theme.surface_hover if emphasized else self.theme.surface_raised
        border = self.theme.accent if emphasized else self.theme.border_strong
        painter.setPen(QPen(border, 1.0))
        painter.setBrush(background)
        painter.drawRoundedRect(frame, GRID * 2, GRID * 2)

        arrow_well = QRectF(self.width() - GRID * 10, GRID * 2, GRID * 8, GRID * 8)
        arrow_fill = self.theme.tint(
            self.theme.accent,
            0.18 if emphasized else (0.10 if self.theme.dark else 0.06),
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(arrow_fill)
        painter.drawRoundedRect(arrow_well, GRID * 2, GRID * 2)
        chevron = self.icons.pixmap("chevron-down", GRID * 4)
        painter.save()
        painter.setOpacity(1.0 if enabled else 0.45)
        painter.translate(arrow_well.center())
        painter.rotate(self._chevron_rotation)
        painter.drawPixmap(-GRID * 2, -GRID * 2, chevron)
        painter.restore()

        index = self.currentIndex()
        if index < 0:
            painter.end()
            return
        preview_size = GRID * 9
        preview_x = GRID * 2
        preview_y = (self.height() - preview_size) // 2
        item_icon = self.itemIcon(index)
        if not item_icon.isNull():
            painter.drawPixmap(
                preview_x,
                preview_y,
                item_icon.pixmap(preview_size, preview_size),
            )
            text_left = preview_x + preview_size + GRID * 2
        else:
            text_left = GRID * 3

        text_right = round(arrow_well.left()) - GRID * 2
        text_width = max(text_right - text_left, 0)
        title = self.itemText(index)
        subtitle = str(self.itemData(index, TARGET_SUBTITLE_ROLE) or "")
        title_color = self.theme.text if enabled else self.theme.muted
        painter.setPen(title_color)
        title_font = QFont(self.font())
        title_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(title_font)
        if subtitle:
            title_rect = QRectF(text_left, GRID, text_width, GRID * 6)
        else:
            title_rect = QRectF(text_left, 0, text_width, self.height())
        title = painter.fontMetrics().elidedText(
            title,
            Qt.TextElideMode.ElideRight,
            round(title_rect.width()),
        )
        painter.drawText(title_rect, Qt.AlignmentFlag.AlignVCenter, title)

        if subtitle:
            subtitle_font = QFont(self.font())
            if subtitle_font.pointSizeF() > 0:
                subtitle_font.setPointSizeF(max(subtitle_font.pointSizeF() - 1.0, 8.0))
            painter.setFont(subtitle_font)
            painter.setPen(self.theme.muted)
            subtitle_rect = QRectF(text_left, GRID * 6, text_width, GRID * 5)
            subtitle = painter.fontMetrics().elidedText(
                subtitle,
                Qt.TextElideMode.ElideRight,
                round(subtitle_rect.width()),
            )
            painter.drawText(subtitle_rect, Qt.AlignmentFlag.AlignVCenter, subtitle)
        painter.end()

    def _animate_chevron(self, target: float) -> None:
        self._chevron_animation.stop()
        self._chevron_animation.setStartValue(self._chevron_rotation)
        self._chevron_animation.setEndValue(target)
        self._chevron_animation.start()

    def _set_chevron_rotation(self, value: object) -> None:
        self._chevron_rotation = float(value)
        self.update()


class InstancePreviewDelegate(QStyledItemDelegate):
    """Paint a compact two-line instance row on the 4 px layout grid."""

    def __init__(
        self,
        theme: UiTheme,
        icons: IconSet,
        parent: object | None = None,
    ) -> None:
        super().__init__(parent)
        self.theme = theme
        self.icons = icons

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: object) -> None:
        background = QStyleOptionViewItem(option)
        self.initStyleOption(background, index)
        background.text = ""
        background.icon = QIcon()
        style = background.widget.style() if background.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, background, painter)

        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        title_color = self.theme.text
        subtitle_color = self.theme.muted
        preview_size = GRID * 10
        margin = GRID * 2
        preview_rect = QRectF(
            option.rect.x() + margin,
            option.rect.y() + (option.rect.height() - preview_size) / 2,
            preview_size,
            preview_size,
        )
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(icon, QIcon) and not icon.isNull():
            painter.drawPixmap(
                round(preview_rect.x()),
                round(preview_rect.y()),
                icon.pixmap(preview_size, preview_size),
            )

        text_left = round(preview_rect.right()) + GRID * 2
        selection_space = GRID * 6 if selected else 0
        text_width = max(option.rect.right() - margin - text_left - selection_space, 0)
        title_rect = QRectF(text_left, option.rect.y() + GRID * 2, text_width, GRID * 5)
        subtitle_rect = QRectF(text_left, option.rect.y() + GRID * 7, text_width, GRID * 4)
        painter.save()
        title_font = QFont(option.font)
        title_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(title_color)
        title = painter.fontMetrics().elidedText(
            str(index.data(Qt.ItemDataRole.DisplayRole) or ""),
            Qt.TextElideMode.ElideRight,
            round(title_rect.width()),
        )
        painter.drawText(title_rect, Qt.AlignmentFlag.AlignVCenter, title)
        painter.setFont(option.font)
        painter.setPen(subtitle_color)
        subtitle = painter.fontMetrics().elidedText(
            str(index.data(TARGET_SUBTITLE_ROLE) or ""),
            Qt.TextElideMode.ElideRight,
            round(subtitle_rect.width()),
        )
        painter.drawText(subtitle_rect, Qt.AlignmentFlag.AlignVCenter, subtitle)
        if selected:
            check = self.icons.pixmap("circle-check-big", GRID * 4, self.theme.accent)
            painter.drawPixmap(
                option.rect.right() - margin - GRID * 4,
                option.rect.y() + (option.rect.height() - GRID * 4) // 2,
                check,
            )
        painter.restore()

    def sizeHint(self, option: QStyleOptionViewItem, index: object) -> QSize:
        hint = super().sizeHint(option, index)
        return QSize(max(hint.width(), GRID * 60), GRID * 14)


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
