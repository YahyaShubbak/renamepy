#!/usr/bin/env python3
"""
Custom GUI widgets for the RenameFiles application.

Provides the interactive (drag-and-drop) filename preview and a collapsible
options section.
"""

from __future__ import annotations

from PyQt6.QtCore import QByteArray, QMimeData, QPoint, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QDrag,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QPainter,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

# Item data roles kept for backwards-compatible imports
ITEM_TYPE_ROLE = Qt.ItemDataRole.UserRole
COMPONENT_ID_ROLE = Qt.ItemDataRole.UserRole + 1

_COMPONENT_TILE_MIME = "application/x-renamepy-component"

_DEFAULT_LIGHT_TILE_PALETTE: dict[str, str] = {
    "container_bg": "#ffffff",
    "container_border": "#cbd5e1",
    "tile_bg": "#f8fafc",
    "tile_border": "#cbd5e1",
    "tile_hover_bg": "#eef2f6",
    "tile_drag_bg": "#f1f5f9",
    "tile_drag_border": "#94a3b8",
    "tile_swap_bg": "#e6f2fc",
    "accent": "#0078d4",
    "fg": "#0f172a",
    "muted": "#64748b",
    "faint": "#94a3b8",
}

_DEFAULT_DARK_TILE_PALETTE: dict[str, str] = {
    "container_bg": "#2b2b2b",
    "container_border": "#5a5a5a",
    "tile_bg": "#3c3c3c",
    "tile_border": "#5a5a5a",
    "tile_hover_bg": "#484848",
    "tile_drag_bg": "#333333",
    "tile_drag_border": "#7a7a7a",
    "tile_swap_bg": "#1e3a56",
    "accent": "#3898e8",
    "fg": "#f1f5f9",
    "muted": "#a8a8a8",
    "faint": "#808080",
}


class _ComponentTile(QFrame):
    """Single draggable filename component tile with a crisp 2x3 dot grip handle."""

    def __init__(
        self,
        component_id: str,
        display_text: str,
        palette: dict[str, str],
        parent: InteractivePreviewWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.component_id = component_id
        self.display_text = display_text
        self._owner = parent
        self._palette = dict(palette)
        self._dragging = False
        self._swap_target = False
        self._drag_start_pos: QPoint | None = None

        self.setAcceptDrops(False)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        if component_id == "Number":
            self.setToolTip("Sequential number — drag onto a tile to swap, or between tiles to insert")
        else:
            clean_name = component_id.replace("Meta_", "")
            self.setToolTip(f"{clean_name} — drag onto a tile to swap, or between tiles to insert")

        layout = QHBoxLayout(self)
        # Leave room on the left for the painted 2x3 grip dots
        layout.setContentsMargins(17, 5, 10, 5)
        layout.setSpacing(0)

        self.label = QLabel(display_text)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(self.label)

        self._apply_style()

    def set_tile_palette(self, palette: dict[str, str]) -> None:
        self._palette = dict(palette)
        self._apply_style()

    def set_dragging(self, dragging: bool) -> None:
        if self._dragging != dragging:
            self._dragging = dragging
            self._apply_style()

    def set_swap_target(self, active: bool) -> None:
        if self._swap_target != active:
            self._swap_target = active
            self._apply_style()

    def _apply_style(self) -> None:
        p = self._palette
        if self._swap_target:
            bg = p["tile_swap_bg"]
            border = f"1.5px solid {p['accent']}"
            fg = p["fg"]
            hover_bg = p["tile_swap_bg"]
            hover_border = p["accent"]
        elif self._dragging:
            bg = p["tile_drag_bg"]
            border = f"1px dashed {p['tile_drag_border']}"
            fg = p["muted"]
            hover_bg = bg
            hover_border = p["tile_drag_border"]
        else:
            bg = p["tile_bg"]
            border = f"1px solid {p['tile_border']}"
            fg = p["fg"]
            hover_bg = p["tile_hover_bg"]
            hover_border = p["accent"]

        self.setStyleSheet(
            f"_ComponentTile {{ background-color: {bg}; border: {border}; border-radius: 4px; }}"
            f"_ComponentTile:hover {{ background-color: {hover_bg}; border-color: {hover_border}; }}"
        )
        self.label.setStyleSheet(
            f"color: {fg}; font-size: 12px; font-weight: 500; background: transparent; border: none;"
        )
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        p = self._palette
        dot_color = QColor(p["accent"] if self._swap_target else p["faint"])
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(dot_color)
        cy = self.height() / 2.0
        for col_x in (6.5, 10.5):
            for dy in (-4.0, 0.0, 4.0):
                painter.drawEllipse(QPoint(int(round(col_x)), int(round(cy + dy))), 1, 1)
        painter.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = event.position().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_start_pos = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if not (event.buttons() & Qt.MouseButton.LeftButton) or self._drag_start_pos is None:
            super().mouseMoveEvent(event)
            return
        cur = event.position().toPoint()
        if (cur - self._drag_start_pos).manhattanLength() < QApplication.startDragDistance():
            return

        hotspot = self._drag_start_pos
        self._drag_start_pos = None

        src_pix = self.grab()
        ghost = QPixmap(src_pix.size())
        ghost.fill(Qt.GlobalColor.transparent)
        painter = QPainter(ghost)
        painter.setOpacity(0.86)
        painter.drawPixmap(0, 0, src_pix)
        painter.end()

        mime = QMimeData()
        mime.setData(_COMPONENT_TILE_MIME, QByteArray(self.component_id.encode("utf-8")))

        self.set_dragging(True)
        if self._owner is not None:
            self._owner._begin_drag(self.component_id)

        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(ghost)
        drag.setHotSpot(
            QPoint(
                max(0, min(hotspot.x(), max(0, ghost.width() - 1))),
                max(0, min(hotspot.y(), max(0, ghost.height() - 1))),
            )
        )
        try:
            drag.exec(Qt.DropAction.MoveAction)
        finally:
            if self._owner is not None:
                self._owner._end_drag()
            try:
                self.set_dragging(False)
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            except RuntimeError:
                pass


class InteractivePreviewWidget(QFrame):
    """
    Interactive preview widget that allows drag & drop reordering of filename components.

    Each tile carries its component id (Date, Prefix, Camera, Number,
    Meta_iso, ...), so reordering never depends on the displayed text - two
    components may well show the same text.

    Drop behavior:
    - Drop onto a tile's center: swaps both tiles.
    - Drop before / between / after tiles (including onto separators):
      inserts the dragged tile at that position and shifts the rest.
    """

    order_changed = pyqtSignal(list)  # new order of component ids

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.separator = "-"
        self.components: list[tuple[str, str]] = []  # (component_id, text)
        self._tiles: list[_ComponentTile] = []
        self._sep_labels: list[QLabel] = []
        self._tile_palette: dict[str, str] = dict(_DEFAULT_LIGHT_TILE_PALETTE)
        self._dragging_id: str | None = None
        self._drag_active: bool = False
        self._drop_indicator: tuple[str, str, int] | None = None  # (mode, target_id, line_x)

        self.setAcceptDrops(True)
        self.setMinimumHeight(46)
        self.setMaximumHeight(56)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(10, 6, 10, 6)
        self._row.setSpacing(6)

        self._placeholder_lbl = QLabel("Drop files or enter text above to see preview", self)
        self._placeholder_lbl.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self._placeholder_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._apply_container_style()
        self.update_display()

    def apply_theme_palette(self, theme_colors: dict[str, str], *, is_dark: bool = False) -> None:
        """Update container, tile, separator, and drop-indicator colours from ThemeManager."""
        base = _DEFAULT_DARK_TILE_PALETTE if is_dark else _DEFAULT_LIGHT_TILE_PALETTE
        p = dict(base)
        if theme_colors:
            p["accent"] = theme_colors.get("accent", p["accent"])
            if is_dark:
                p["container_bg"] = theme_colors.get("preview_bg", p["container_bg"])
                p["container_border"] = theme_colors.get("preview_bdr", p["container_border"])
                p["tile_bg"] = theme_colors.get("item_bg", p["tile_bg"])
                p["tile_border"] = theme_colors.get("item_border", p["tile_border"])
                p["tile_hover_bg"] = theme_colors.get("item_hover", p["tile_hover_bg"])
                p["fg"] = theme_colors.get("fg", p["fg"])
                p["muted"] = theme_colors.get("muted", p["muted"])
        self._tile_palette = p
        self._apply_container_style()
        self._placeholder_lbl.setStyleSheet(
            f"color: {p['muted']}; font-size: 12px; background: transparent; border: none;"
        )
        for tile in self._tiles:
            tile.set_tile_palette(p)
        for sep_lbl in self._sep_labels:
            sep_lbl.setStyleSheet(
                f"color: {p['muted']}; font-size: 12px; font-weight: 600; background: transparent; border: none;"
            )
        self.update()

    def _apply_container_style(self) -> None:
        p = self._tile_palette
        border = p["accent"] if self._drag_active else p["container_border"]
        self.setStyleSheet(
            f"InteractivePreviewWidget {{ background-color: {p['container_bg']}; "
            f"border: 1px solid {border}; border-radius: 5px; }}"
        )

    def set_separator(self, separator: str) -> None:
        """Set the separator character displayed between tiles."""
        new_sep = "" if separator == "None" else separator
        if new_sep == self.separator:
            return
        self.separator = new_sep
        self.update_display()

    def set_components(self, components: list[tuple[str, str]]) -> None:
        """Set the filename components to display as (component_id, text) pairs."""
        new_comps = list(components)
        if new_comps == self.components and bool(self._tiles) == bool(new_comps):
            return
        self.components = new_comps
        self.update_display()

    def _clear_layout(self) -> None:
        while self._row.count():
            item = self._row.takeAt(0)
            w = item.widget()
            if w is not None and w is not self._placeholder_lbl:
                # Hide in-place before deleteLater() without setParent(None):
                # reparenting a visible child to None briefly turns it into a
                # flashing top-level window on Windows.
                w.hide()
                w.deleteLater()

    def update_display(self) -> None:
        """Rebuild the horizontal tile bar from the current components and separator."""
        self.setUpdatesEnabled(False)
        try:
            self._clear_layout()
            self._tiles = []
            self._sep_labels = []
            p = self._tile_palette

            if not self.components:
                self._placeholder_lbl.setStyleSheet(
                    f"color: {p['muted']}; font-size: 12px; background: transparent; border: none;"
                )
                self._placeholder_lbl.show()
                self._row.addWidget(self._placeholder_lbl)
                self._row.addStretch(1)
                return

            self._placeholder_lbl.hide()
            self._row.setSpacing(6 if self.separator else 10)
            for i, (component_id, text) in enumerate(self.components):
                tile = _ComponentTile(component_id, text, p, parent=self)
                self._tiles.append(tile)
                self._row.addWidget(tile)

                if self.separator and i < len(self.components) - 1:
                    sep_lbl = QLabel(self.separator)
                    sep_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    sep_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                    sep_lbl.setStyleSheet(
                        f"color: {p['muted']}; font-size: 12px; font-weight: 600; "
                        "background: transparent; border: none; padding: 0px 1px;"
                    )
                    self._sep_labels.append(sep_lbl)
                    self._row.addWidget(sep_lbl)

            self._row.addStretch(1)
        finally:
            self.setUpdatesEnabled(True)

    def get_component_order(self) -> list[str]:
        """Current order of component ids (separators excluded)."""
        return [component_id for component_id, _text in self.components]

    def move_component(self, dragged_id: str, drop_id: str | None = None) -> None:
        """Swap *dragged_id* with *drop_id*, or move it to the end if None."""
        ids = self.get_component_order()
        if dragged_id not in ids:
            return
        if drop_id is None:
            index = ids.index(dragged_id)
            self.components.append(self.components.pop(index))
        elif drop_id in ids and drop_id != dragged_id:
            a, b = ids.index(dragged_id), ids.index(drop_id)
            self.components[a], self.components[b] = self.components[b], self.components[a]
        else:
            return
        self.update_display()
        self.order_changed.emit(self.get_component_order())

    def _begin_drag(self, component_id: str) -> None:
        self._dragging_id = component_id

    def _end_drag(self) -> None:
        self._dragging_id = None
        self._drag_active = False
        self._set_drop_indicator(None)
        self._apply_container_style()

    def _set_drop_indicator(self, indicator: tuple[str, str, int] | None) -> None:
        if indicator == self._drop_indicator:
            return
        self._drop_indicator = indicator
        swap_id = indicator[1] if (indicator and indicator[0] == "swap") else None
        for tile in self._tiles:
            tile.set_swap_target(tile.component_id == swap_id)
        self.update()

    def compute_drop_target(self, x: int, src_id: str) -> tuple[str, str, int] | None:
        """Compute drop target from X coordinate: ('swap'|'insert_before'|'insert_after', target_id, line_x)."""
        tiles = self._tiles
        if len(tiles) < 2:
            return None
        src_idx = next((i for i, t in enumerate(tiles) if t.component_id == src_id), -1)
        if src_idx < 0:
            return None

        rects = [t.geometry() for t in tiles]
        edges = [max(8, min(14, int(r.width() * 0.24))) for r in rects]

        # 1) Insert before first tile
        if x < rects[0].left() + edges[0]:
            if src_idx == 0:
                return None
            return ("insert_before", tiles[0].component_id, max(4, rects[0].left() - 5))

        # 2) Insert after last tile
        if x > rects[-1].right() - edges[-1]:
            if src_idx == len(tiles) - 1:
                return None
            return ("insert_after", tiles[-1].component_id, min(self.width() - 4, rects[-1].right() + 5))

        # 3) Middle core of a tile -> swap places
        for i, r in enumerate(rects):
            if (r.left() + edges[i]) <= x <= (r.right() - edges[i]):
                if i == src_idx:
                    return None
                return ("swap", tiles[i].component_id, -1)

        # 4) Gap / separator / edge zone between two tiles -> insert before next tile (shift)
        for i in range(len(rects) - 1):
            if (rects[i].right() - edges[i]) < x < (rects[i + 1].left() + edges[i + 1]):
                if src_idx in (i, i + 1):
                    return None
                mid_x = (rects[i].right() + rects[i + 1].left()) // 2
                return ("insert_before", tiles[i + 1].component_id, mid_x)

        return None

    def apply_drop(self, src_id: str, mode: str, target_id: str) -> bool:
        """Apply swap or insert ('insert_before' / 'insert_after') to the component order."""
        ids = self.get_component_order()
        if src_id not in ids or target_id not in ids or src_id == target_id:
            return False

        new_components = list(self.components)
        if mode == "swap":
            a, b = ids.index(src_id), ids.index(target_id)
            new_components[a], new_components[b] = new_components[b], new_components[a]
        elif mode == "insert_before":
            moved = new_components.pop(ids.index(src_id))
            new_ids = [cid for cid, _ in new_components]
            new_components.insert(new_ids.index(target_id), moved)
        elif mode == "insert_after":
            moved = new_components.pop(ids.index(src_id))
            new_ids = [cid for cid, _ in new_components]
            new_components.insert(new_ids.index(target_id) + 1, moved)
        else:
            return False

        if [cid for cid, _ in new_components] == ids:
            return False

        self.components = new_components
        self.update_display()
        self.order_changed.emit(self.get_component_order())
        return True

    @staticmethod
    def _extract_component_id(mime: QMimeData | None) -> str:
        if mime is None or not mime.hasFormat(_COMPONENT_TILE_MIME):
            return ""
        return bytes(mime.data(_COMPONENT_TILE_MIME)).decode("utf-8", errors="ignore").strip()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        src_id = self._extract_component_id(event.mimeData())
        if src_id and src_id in self.get_component_order():
            self._drag_active = True
            self._apply_container_style()
            x = int(round(event.position().x()))
            self._set_drop_indicator(self.compute_drop_target(x, src_id))
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        src_id = self._extract_component_id(event.mimeData())
        if src_id and src_id in self.get_component_order():
            x = int(round(event.position().x()))
            self._set_drop_indicator(self.compute_drop_target(x, src_id))
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self._drag_active = False
        self._set_drop_indicator(None)
        self._apply_container_style()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        src_id = self._extract_component_id(event.mimeData())
        x = int(round(event.position().x()))
        indicator = self.compute_drop_target(x, src_id) if src_id else None
        self._drag_active = False
        self._set_drop_indicator(None)
        self._apply_container_style()
        if src_id and indicator is not None:
            mode, target_id, _ = indicator
            self.apply_drop(src_id, mode, target_id)
            event.acceptProposedAction()
            return
        event.ignore()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._drop_indicator and self._drop_indicator[0] in ("insert_before", "insert_after"):
            line_x = self._drop_indicator[2]
            if line_x >= 0:
                accent = QColor(self._tile_palette["accent"])
                painter = QPainter(self)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                pen = QPen(accent, 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                top_y = 8
                bot_y = max(top_y + 4, self.height() - 8)
                painter.drawLine(line_x, top_y, line_x, bot_y)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(accent)
                painter.drawEllipse(QPoint(line_x, top_y), 3, 3)
                painter.drawEllipse(QPoint(line_x, bot_y), 3, 3)
                painter.end()


class CollapsibleSection(QWidget):
    """A collapsible section with a toggle-button header.

    Used to move less-frequently-used options (EXIF date sync, metadata
    and sidecar toggles) out of the always-visible
    surface, so the primary naming controls aren't visually competing with
    things most people touch far less often. Collapsed by default.

    Exposes addLayout()/addWidget() so existing UI-setup code that already
    calls those on a plain layout can target this section with a one-line
    change, without needing to restructure how each row itself is built.
    """

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self._title = title

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 4, 0, 0)
        outer.setSpacing(4)

        self.toggle_button = QPushButton()
        self.toggle_button.setCheckable(True)
        self.toggle_button.setChecked(False)
        self.toggle_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_button.setStyleSheet("""
            QPushButton {
                text-align: left;
                padding: 6px 10px;
                border: 1px solid palette(mid);
                border-radius: 4px;
                background-color: palette(button);
            }
            QPushButton:hover {
                background-color: palette(light);
            }
        """)
        self.toggle_button.clicked.connect(self._on_toggled)
        outer.addWidget(self.toggle_button)

        self.content_widget = QWidget()
        self.content_layout = QVBoxLayout(self.content_widget)
        self.content_layout.setContentsMargins(6, 6, 0, 2)
        self.content_layout.setSpacing(6)
        outer.addWidget(self.content_widget)

        self.content_widget.setVisible(False)
        self._update_title()

    def _on_toggled(self):
        self.content_widget.setVisible(self.toggle_button.isChecked())
        self._update_title()

    def _update_title(self):
        arrow = "\u25be" if self.toggle_button.isChecked() else "\u25b8"
        self.toggle_button.setText(f"{arrow} {self._title}")

    def addLayout(self, layout):
        self.content_layout.addLayout(layout)

    def addWidget(self, widget):
        self.content_layout.addWidget(widget)
