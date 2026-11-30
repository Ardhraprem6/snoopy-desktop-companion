"""
reminders.py

Comic-strip speech-bubble overlay widget anchored above Snoopy's head
(never stealing focus from active windows) and the lightweight Task &
Reminder Manager dialog for water intervals and custom reminders.
"""

from __future__ import annotations

import datetime
import time
from typing import Callable

from PyQt6.QtCore import Qt, QPointF, QRect, QRectF, QTime, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPalette, QPen, QPolygonF
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from pet_data import (
    CustomReminder,
    PetState,
    format_duration_minutes,
    hours_minutes_to_total,
)


class SpeechBubbleWidget(QWidget):
    """
    Non-intrusive comic-strip speech bubble anchored above Snoopy's head.
    Uses WA_ShowWithoutActivating + WindowDoesNotAcceptFocus so active windows
    never lose keyboard focus when a reminder appears.
    """

    water_confirmed = pyqtSignal()
    water_snoozed = pyqtSignal(int)
    task_done = pyqtSignal(str)
    task_snoozed = pyqtSignal(str, int)
    fetch_throw_left = pyqtSignal()
    fetch_throw_right = pyqtSignal()
    fetch_exit = pyqtSignal()
    dismissed = pyqtSignal()

    TAIL_HEIGHT = 14
    MARGIN = 8

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._kind: str = "toast"  # "water" | "task" | "toast"
        self._reminder_id: str = ""
        self._tail_offset_x: int = 120
        self._auto_hide_timer = QTimer(self)
        self._auto_hide_timer.setSingleShot(True)
        self._auto_hide_timer.timeout.connect(self._on_auto_hide)

        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(
            self.MARGIN + 10,
            self.MARGIN + 8,
            self.MARGIN + 10,
            self.MARGIN + self.TAIL_HEIGHT + 8,
        )
        outer.setSpacing(6)

        self.header_label = QLabel("")
        header_font = QFont("Segoe UI", 8, QFont.Weight.Bold)
        self.header_label.setFont(header_font)
        self.header_label.setStyleSheet("color: #D92B2B; background: transparent;")
        outer.addWidget(self.header_label)

        self.message_label = QLabel("")
        msg_font = QFont("Comic Sans MS", 10, QFont.Weight.Bold)
        self.message_label.setFont(msg_font)
        self.message_label.setWordWrap(True)
        self.message_label.setMaximumWidth(240)
        self.message_label.setStyleSheet("color: #18181A; background: transparent;")
        outer.addWidget(self.message_label)

        self.btn_row = QHBoxLayout()
        self.btn_row.setSpacing(6)

        self.primary_btn = QPushButton("Drank Water ✓")
        self.primary_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.primary_btn.setStyleSheet(
            """
            QPushButton {
                background-color: #1D8FE1;
                color: #FFFFFF;
                border: 2px solid #161618;
                border-radius: 8px;
                padding: 4px 10px;
                font-family: 'Segoe UI';
                font-size: 9pt;
                font-weight: 700;
            }
            QPushButton:hover { background-color: #1576BF; }
            """
        )
        self.primary_btn.clicked.connect(self._on_primary_clicked)

        self.secondary_btn = QPushButton("Snooze")
        self.secondary_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.secondary_btn.setStyleSheet(
            """
            QPushButton {
                background-color: #F4F4F6;
                color: #222226;
                border: 2px solid #161618;
                border-radius: 8px;
                padding: 4px 8px;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #E2E4EA; }
            """
        )
        self.secondary_btn.clicked.connect(self._on_secondary_clicked)

        self.tertiary_btn = QPushButton("Exit Fetch")
        self.tertiary_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tertiary_btn.setStyleSheet(
            """
            QPushButton {
                background-color: #D92B2B;
                color: #FFFFFF;
                border: 2px solid #161618;
                border-radius: 8px;
                padding: 4px 8px;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                font-weight: 700;
            }
            QPushButton:hover { background-color: #B81F1F; }
            """
        )
        self.tertiary_btn.clicked.connect(self._on_tertiary_clicked)
        self.tertiary_btn.hide()

        self.btn_row.addWidget(self.primary_btn)
        self.btn_row.addWidget(self.secondary_btn)
        self.btn_row.addWidget(self.tertiary_btn)
        outer.addLayout(self.btn_row)

    @property
    def active_kind(self) -> str:
        return self._kind if self.isVisible() else ""

    @property
    def active_reminder_id(self) -> str:
        return self._reminder_id if self.isVisible() else ""

    def show_water_reminder(self) -> None:
        self._auto_hide_timer.stop()
        self._kind = "water"
        self._reminder_id = ""
        self.header_label.setText("HYDRATION CHECK")
        self.header_label.show()
        self.message_label.setText("Time to drink water! 💧")
        self.primary_btn.setText("Drank Water ✓")
        self.primary_btn.setStyleSheet(
            """
            QPushButton {
                background-color: #1D8FE1;
                color: #FFFFFF;
                border: 2px solid #161618;
                border-radius: 8px;
                padding: 4px 10px;
                font-family: 'Segoe UI';
                font-size: 9pt;
                font-weight: 700;
            }
            QPushButton:hover { background-color: #1576BF; }
            """
        )
        self.secondary_btn.setText("Snooze 10m")
        self.primary_btn.show()
        self.secondary_btn.show()
        self.tertiary_btn.hide()
        self._fit_to_content()
        self.show()
        self.raise_()

    def show_task_reminder(self, reminder: CustomReminder) -> None:
        self._auto_hide_timer.stop()
        self._kind = "task"
        self._reminder_id = reminder.id
        self.header_label.setText("REMINDER FROM SNOOPY")
        self.header_label.show()
        self.message_label.setText(reminder.title)
        self.primary_btn.setText("Done ✓")
        self.primary_btn.setStyleSheet(
            """
            QPushButton {
                background-color: #D92B2B;
                color: #FFFFFF;
                border: 2px solid #161618;
                border-radius: 8px;
                padding: 4px 10px;
                font-family: 'Segoe UI';
                font-size: 9pt;
                font-weight: 700;
            }
            QPushButton:hover { background-color: #B81F1F; }
            """
        )
        self.secondary_btn.setText("Snooze 5m")
        self.primary_btn.show()
        self.secondary_btn.show()
        self.tertiary_btn.hide()
        self._fit_to_content()
        self.show()
        self.raise_()

    def show_fetch_controls(self, message: str = "Click the taskbar to throw, or pick a side!") -> None:
        self._auto_hide_timer.stop()
        self._kind = "fetch"
        self._reminder_id = ""
        self.header_label.setText("PLAY FETCH 🎾")
        self.header_label.show()
        self.message_label.setText(message)
        self.primary_btn.setText("Throw Left")
        self.primary_btn.setStyleSheet(
            """
            QPushButton {
                background-color: #2B8A3E;
                color: #FFFFFF;
                border: 2px solid #161618;
                border-radius: 8px;
                padding: 4px 8px;
                font-family: 'Segoe UI';
                font-size: 8.5pt;
                font-weight: 700;
            }
            QPushButton:hover { background-color: #237032; }
            """
        )
        self.secondary_btn.setText("Throw Right")
        self.tertiary_btn.setText("Exit")
        self.primary_btn.show()
        self.secondary_btn.show()
        self.tertiary_btn.show()
        self._fit_to_content()
        self.show()
        self.raise_()

    def show_toast(self, text: str, duration_ms: int = 3200, header: str = "") -> None:
        """Displays a short auto-closing comic bubble without action buttons."""
        # Don't clobber an active actionable reminder
        if self.isVisible() and self._kind in ("water", "task"):
            return
        self._auto_hide_timer.stop()
        self._kind = "toast"
        self._reminder_id = ""
        if header:
            self.header_label.setText(header)
            self.header_label.show()
        else:
            self.header_label.hide()
        self.message_label.setText(text)
        self.primary_btn.hide()
        self.secondary_btn.hide()
        self.tertiary_btn.hide()
        self._fit_to_content()
        self.show()
        self.raise_()
        self._auto_hide_timer.start(duration_ms)

    def _fit_to_content(self) -> None:
        if self.layout() is not None:
            self.layout().activate()
        self.setFixedSize(self.sizeHint())

    def anchor_above(self, pet_rect: QRect, screen_bounds: QRect) -> None:
        """Positions the speech bubble directly above Snoopy without clipping off-screen."""
        if not self.isVisible():
            return
        self._fit_to_content()
        bw, bh = self.width(), self.height()
        pet_center_x = pet_rect.center().x()
        x = pet_center_x - bw // 2
        x = max(screen_bounds.left() + 6, min(x, screen_bounds.right() - bw - 6))
        y = max(screen_bounds.top() + 6, pet_rect.top() - bh + 12)

        # Keep tail pointing toward Snoopy even near screen edges
        self._tail_offset_x = max(28, min(bw - 28, pet_center_x - x))
        self.move(x, y)
        self.update()

    def _on_primary_clicked(self) -> None:
        kind = self._kind
        rid = self._reminder_id
        self.hide()
        if kind == "water":
            self.water_confirmed.emit()
        elif kind == "task" and rid:
            self.task_done.emit(rid)
        elif kind == "fetch":
            self.fetch_throw_left.emit()

    def _on_secondary_clicked(self) -> None:
        kind = self._kind
        rid = self._reminder_id
        self.hide()
        if kind == "water":
            self.water_snoozed.emit(10)
        elif kind == "task" and rid:
            self.task_snoozed.emit(rid, 5)
        elif kind == "fetch":
            self.fetch_throw_right.emit()

    def _on_tertiary_clicked(self) -> None:
        self.hide()
        self.fetch_exit.emit()

    def _on_auto_hide(self) -> None:
        if self._kind == "toast":
            self.hide()
            self.dismissed.emit()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect()
        bubble_rect = QRectF(
            self.MARGIN,
            self.MARGIN,
            rect.width() - self.MARGIN * 2,
            rect.height() - self.MARGIN * 2 - self.TAIL_HEIGHT,
        )

        # Build unified rounded rect + comic speech tail polygon
        bubble_path = QPainterPath()
        bubble_path.addRoundedRect(bubble_rect, 14, 14)

        tx = float(self._tail_offset_x)
        by = bubble_rect.bottom()
        tail = QPolygonF(
            [
                QPointF(tx - 10.0, by - 2.0),
                QPointF(tx, by + self.TAIL_HEIGHT),
                QPointF(tx + 10.0, by - 2.0),
            ]
        )
        tail_path = QPainterPath()
        tail_path.addPolygon(tail)
        unified = bubble_path.united(tail_path)

        # Soft comic drop shadow
        shadow_path = unified.translated(2.5, 3.0)
        painter.fillPath(shadow_path, QColor(0, 0, 0, 48))

        # Crisp white fill + black Peanuts ink outline
        painter.fillPath(unified, QColor(255, 255, 255, 250))
        pen = QPen(QColor(22, 22, 26), 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPath(unified)


class ReminderManagerDialog(QDialog):
    """
    Clean, lightweight Task & Reminder Manager dialog accessible from Snoopy's
    right-click menu. Supports hydration interval config, sound toggle, and
    custom recurring or one-off reminders.
    """

    def __init__(
        self,
        state: PetState,
        on_save: Callable[[], None],
        on_test_water: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.state = state
        self.on_save = on_save
        self.on_test_water = on_test_water

        self.setWindowTitle("Snoopy's Task & Reminder Manager")
        self.setMinimumWidth(520)
        self.setStyleSheet(
            """
            QDialog {
                background-color: #FAFAFC;
                color: #0F172A;
                font-family: 'Segoe UI';
            }
            QLabel { color: #0F172A; }
            QLineEdit, QSpinBox, QTimeEdit, QComboBox, QListWidget {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 5px 8px;
                color: #0F172A;
                selection-background-color: #DBEAFE;
                selection-color: #0F172A;
            }
            QLineEdit:focus, QSpinBox:focus, QTimeEdit:focus, QComboBox:focus {
                border: 1.5px solid #D92B2B;
            }
            QComboBox {
                background-color: #FFFFFF;
                color: #0F172A;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 5px 28px 5px 8px;
            }
            QComboBox:hover {
                border-color: #94A3B8;
            }
            QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 24px;
                border-left: 1px solid #CBD5E1;
                border-top-right-radius: 6px;
                border-bottom-right-radius: 6px;
                background-color: #F8FAFC;
            }
            QComboBox::down-arrow {
                width: 0px;
                height: 0px;
                border-left: 5px solid transparent;
                border-right: 5px solid transparent;
                border-top: 6px solid #0F172A;
            }
            QComboBox QAbstractItemView {
                background-color: #FFFFFF;
                color: #0F172A;
                border: 1px solid #CBD5E1;
                outline: 0;
                selection-background-color: #DBEAFE;
                selection-color: #0F172A;
            }
            QComboBox QAbstractItemView::item {
                background-color: #FFFFFF;
                color: #0F172A;
                padding: 6px 10px;
                min-height: 22px;
            }
            QComboBox QAbstractItemView::item:hover {
                background-color: #E2E8F0;
                color: #0F172A;
            }
            QComboBox QAbstractItemView::item:selected {
                background-color: #DBEAFE;
                color: #0F172A;
            }
            QListWidget::item {
                color: #0F172A;
                padding: 4px 6px;
            }
            QListWidget::item:selected {
                background-color: #DBEAFE;
                color: #0F172A;
            }
            QPushButton {
                border: 1.5px solid #18181A;
                border-radius: 6px;
                padding: 6px 12px;
                font-weight: 600;
                background-color: #FFFFFF;
                color: #18181A;
            }
            QPushButton:hover { background-color: #EFEFF4; }
            QPushButton#accentBtn {
                background-color: #D92B2B;
                color: #FFFFFF;
            }
            QPushButton#accentBtn:hover { background-color: #B81F1F; }
            """
        )

        self._build_ui()
        self._apply_high_contrast_palette()
        self._refresh_list()

    def _apply_high_contrast_palette(self) -> None:
        """Forces crisp dark-on-white palette colors even under Windows dark mode."""
        pal = QPalette()
        dark_text = QColor("#0F172A")
        white_bg = QColor("#FFFFFF")
        sel_bg = QColor("#DBEAFE")
        for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
            pal.setColor(role, dark_text)
        for role in (QPalette.ColorRole.Base, QPalette.ColorRole.Window, QPalette.ColorRole.Button):
            pal.setColor(role, white_bg)
        pal.setColor(QPalette.ColorRole.Highlight, sel_bg)
        pal.setColor(QPalette.ColorRole.HighlightedText, dark_text)

        for widget in (
            self.kind_combo,
            self.kind_combo.view(),
            self.water_hours_spin,
            self.water_mins_spin,
            self.hours_spin,
            self.interval_spin,
            self.time_edit,
            self.title_input,
            self.list_widget,
        ):
            widget.setPalette(pal)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.setContentsMargins(16, 16, 16, 16)

        # Title banner
        title = QLabel("🐾 Hydration & Custom Reminders")
        title.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        root.addWidget(title)

        # Water settings card
        water_box = QFrame()
        water_box.setStyleSheet(
            "QFrame { background: #EEF7FD; border: 1.5px solid #B6DCF5; border-radius: 8px; }"
        )
        water_layout = QHBoxLayout(water_box)
        water_layout.setContentsMargins(12, 10, 12, 10)

        w_label = QLabel("💧 Drink Water every:")
        w_label.setStyleSheet("border: none; background: transparent; color: #1E293B; font-weight: 600;")

        init_w_hrs, init_w_mins = divmod(max(1, self.state.water_interval_minutes), 60)
        self.water_hours_spin = QSpinBox()
        self.water_hours_spin.setRange(0, 24)
        self.water_hours_spin.setSuffix(" hr")
        self.water_hours_spin.setValue(init_w_hrs)

        self.water_mins_spin = QSpinBox()
        self.water_mins_spin.setRange(0, 59)
        self.water_mins_spin.setSuffix(" min")
        self.water_mins_spin.setValue(init_w_mins)

        self.sound_chk = QCheckBox("Chime")
        self.sound_chk.setChecked(self.state.sound_enabled)
        self.sound_chk.setStyleSheet(
            """
            QCheckBox {
                color: #1E293B;
                background: transparent;
                font-weight: 600;
                spacing: 6px;
            }
            QCheckBox::indicator {
                width: 15px;
                height: 15px;
                border: 1.5px solid #475569;
                border-radius: 3px;
                background: #FFFFFF;
            }
            QCheckBox::indicator:checked {
                background: #1D8FE1;
                border-color: #1576BF;
            }
            """
        )

        test_water_btn = QPushButton("Test Bubble")
        test_water_btn.clicked.connect(self._handle_test_water)

        water_layout.addWidget(w_label)
        water_layout.addWidget(self.water_hours_spin)
        water_layout.addWidget(self.water_mins_spin)
        water_layout.addStretch()
        water_layout.addWidget(self.sound_chk)
        water_layout.addWidget(test_water_btn)
        root.addWidget(water_box)

        # Add custom reminder section
        add_label = QLabel("Add Custom Task / Break Reminder:")
        add_label.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        root.addWidget(add_label)

        self.title_input = QLineEdit()
        self.title_input.setPlaceholderText("e.g., Stretch break, Submit assignment, Take a 5-min walk...")
        root.addWidget(self.title_input)

        # Quick preset chips
        chip_row = QHBoxLayout()
        chip_row.setSpacing(6)
        for preset in ("Stretch break", "Take a 5-min walk", "Rest eyes (20-20-20)", "Posture check"):
            chip = QPushButton(f"+ {preset}")
            chip.setStyleSheet(
                "QPushButton { font-size: 8.5pt; padding: 3px 8px; border: 1px solid #C8CCD4; background: #FFF; }"
                "QPushButton:hover { background: #F0F2F6; }"
            )
            chip.clicked.connect(lambda _checked=False, p=preset: self.title_input.setText(p))
            chip_row.addWidget(chip)
        chip_row.addStretch()
        root.addLayout(chip_row)

        # Schedule controls
        sched_row = QHBoxLayout()
        self.kind_combo = QComboBox()
        popup_view = QListView(self.kind_combo)
        popup_view.setStyleSheet(
            """
            QListView {
                background-color: #FFFFFF;
                color: #0F172A;
                border: 1px solid #CBD5E1;
                outline: 0;
                selection-background-color: #DBEAFE;
                selection-color: #0F172A;
            }
            QListView::item {
                background-color: #FFFFFF;
                color: #0F172A;
                padding: 6px 10px;
                min-height: 22px;
            }
            QListView::item:hover {
                background-color: #E2E8F0;
                color: #0F172A;
            }
            QListView::item:selected {
                background-color: #DBEAFE;
                color: #0F172A;
            }
            """
        )
        self.kind_combo.setView(popup_view)
        self.kind_combo.addItem("Every N hours", "hours")
        self.kind_combo.addItem("Every N minutes", "minutes")
        self.kind_combo.addItem("Every H hrs M mins", "hm")
        self.kind_combo.addItem("At specific time (One-off)", "once")
        self.kind_combo.setCurrentIndex(1)  # Default: Every N minutes
        self.kind_combo.currentIndexChanged.connect(self._on_kind_changed)

        self.hours_spin = QSpinBox()
        self.hours_spin.setRange(0, 48)
        self.hours_spin.setValue(1)
        self.hours_spin.setSuffix(" hr")
        self.hours_spin.hide()

        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(1, 720)
        self.interval_spin.setValue(45)
        self.interval_spin.setSuffix(" min")

        self.time_edit = QTimeEdit()
        self.time_edit.setDisplayFormat("hh:mm AP")
        soon = QTime.currentTime().addSecs(1800)
        self.time_edit.setTime(soon)
        self.time_edit.hide()

        add_btn = QPushButton("Add Reminder")
        add_btn.setObjectName("accentBtn")
        add_btn.clicked.connect(self._add_reminder)

        sched_row.addWidget(self.kind_combo)
        sched_row.addWidget(self.hours_spin)
        sched_row.addWidget(self.interval_spin)
        sched_row.addWidget(self.time_edit)
        sched_row.addStretch()
        sched_row.addWidget(add_btn)
        root.addLayout(sched_row)

        # Existing reminders list
        list_label = QLabel("Scheduled Reminders:")
        list_label.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        root.addWidget(list_label)

        self.list_widget = QListWidget()
        self.list_widget.setMinimumHeight(160)
        root.addWidget(self.list_widget)

        # List action buttons
        action_row = QHBoxLayout()
        toggle_btn = QPushButton("Toggle On/Off")
        toggle_btn.clicked.connect(self._toggle_selected)
        delete_btn = QPushButton("Delete Selected")
        delete_btn.clicked.connect(self._delete_selected)

        save_close_btn = QPushButton("Save && Close")
        save_close_btn.setObjectName("accentBtn")
        save_close_btn.clicked.connect(self._save_and_close)

        action_row.addWidget(toggle_btn)
        action_row.addWidget(delete_btn)
        action_row.addStretch()
        action_row.addWidget(save_close_btn)
        root.addLayout(action_row)

    def _on_kind_changed(self) -> None:
        kind = self.kind_combo.currentData()
        self.time_edit.setVisible(kind == "once")
        if kind == "hours":
            self.hours_spin.setRange(1, 48)
            if self.hours_spin.value() < 1:
                self.hours_spin.setValue(1)
            self.hours_spin.show()
            self.interval_spin.hide()
        elif kind == "minutes":
            self.interval_spin.setRange(1, 720)
            if self.interval_spin.value() < 1:
                self.interval_spin.setValue(45)
            self.hours_spin.hide()
            self.interval_spin.show()
        elif kind == "hm":
            self.hours_spin.setRange(0, 48)
            self.interval_spin.setRange(0, 59)
            if self.interval_spin.value() > 59:
                self.interval_spin.setValue(30)
            self.hours_spin.show()
            self.interval_spin.show()
        else:  # once
            self.hours_spin.hide()
            self.interval_spin.hide()

    def _add_reminder(self) -> None:
        title = self.title_input.text().strip()
        if not title:
            self.title_input.setFocus()
            return
        kind = self.kind_combo.currentData()
        if kind == "once":
            qtime = self.time_edit.time()
            now_dt = datetime.datetime.now()
            target_dt = now_dt.replace(hour=qtime.hour(), minute=qtime.minute(), second=0, microsecond=0)
            if target_dt <= now_dt:
                target_dt += datetime.timedelta(days=1)
            self.state.add_reminder(title=title, kind="once", due_at=target_dt.timestamp())
        else:
            if kind == "hours":
                total_mins = hours_minutes_to_total(self.hours_spin.value(), 0)
            elif kind == "minutes":
                total_mins = hours_minutes_to_total(0, self.interval_spin.value())
            else:
                total_mins = hours_minutes_to_total(self.hours_spin.value(), self.interval_spin.value())
            self.state.add_reminder(
                title=title,
                kind="interval",
                interval_minutes=total_mins,
            )
        self.title_input.clear()
        self.on_save()
        self._refresh_list()

    def _refresh_list(self) -> None:
        self.list_widget.clear()
        now = time.time()
        for r in self.state.reminders:
            status = "ON" if r.enabled else "OFF"
            if r.kind == "interval":
                sched = f"Every {format_duration_minutes(r.interval_minutes)}"
            else:
                dt = datetime.datetime.fromtimestamp(r.due_at)
                sched = f"Once @ {dt.strftime('%I:%M %p')}"
            mins_left = max(0, int((r.due_at - now + 59) // 60)) if r.due_at > now else 0
            due_str = f"in {format_duration_minutes(mins_left)}" if r.enabled else "paused"
            item = QListWidgetItem(f"[{status}] {r.title}  —  {sched} ({due_str})")
            item.setData(Qt.ItemDataRole.UserRole, r.id)
            self.list_widget.addItem(item)

    def _selected_id(self) -> str | None:
        item = self.list_widget.currentItem()
        if not item:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _toggle_selected(self) -> None:
        rid = self._selected_id()
        if not rid:
            return
        for r in self.state.reminders:
            if r.id == rid:
                r.enabled = not r.enabled
                if r.enabled and r.due_at < time.time() and r.kind == "interval":
                    r.due_at = time.time() + r.interval_minutes * 60.0
                break
        self.on_save()
        self._refresh_list()

    def _delete_selected(self) -> None:
        rid = self._selected_id()
        if not rid:
            return
        self.state.delete_reminder(rid)
        self.on_save()
        self._refresh_list()

    def _handle_test_water(self) -> None:
        self._apply_settings()
        if self.on_test_water:
            self.on_test_water()

    def _apply_settings(self) -> None:
        total_water = hours_minutes_to_total(
            self.water_hours_spin.value(), self.water_mins_spin.value()
        )
        hrs, mins = divmod(total_water, 60)
        self.water_hours_spin.setValue(hrs)
        self.water_mins_spin.setValue(mins)
        self.state.water_interval_minutes = total_water
        self.state.sound_enabled = self.sound_chk.isChecked()
        self.on_save()

    def _save_and_close(self) -> None:
        self._apply_settings()
        self.accept()
