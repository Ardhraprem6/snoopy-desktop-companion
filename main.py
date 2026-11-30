
"""
main.py

Standalone Windows 11 Desktop Companion featuring Snoopy from Peanuts.
Supports 175x175 transparent overlay animations, Cursor Following mode,
Play Fetch mini-game, classic Floor Belly-Flop Sleep, Peanuts Music Jukebox
with synchronized Happy Dance, Pink Flower & animated physics Balloons props,
system-load awareness, and on-demand Tray / Hotkey (Ctrl+Alt+S) / Taskbar
Shortcut toggling with automatic pop-on-screen hydration & task reminders.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import math
import os
import random
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import psutil
from PyQt6.QtCore import (
    QAbstractNativeEventFilter,
    QPoint,
    QPointF,
    QRect,
    QTimer,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QFont,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

import generate_sprites
from pet_data import (
    FOOD_ITEMS,
    CustomReminder,
    PetState,
    format_duration_minutes,
    load_pet_state,
    save_pet_state,
    xp_for_next_level,
)
from reminders import ReminderManagerDialog, SpeechBubbleWidget

try:
    import winsound
except ImportError:  # pragma: no cover
    winsound = None

BASE_DIR = Path(__file__).resolve().parent
ASSET_DIR = BASE_DIR / "assets"
IPC_SERVER_NAME = "SnoopyDesktopCompanionIPC"

SPRITE_SIZE = 175
PARTICLE_HEADROOM = 142
SPRITE_SIDE_PAD = 22
WINDOW_WIDTH = SPRITE_SIZE + SPRITE_SIDE_PAD * 2  # 219px
WINDOW_HEIGHT = SPRITE_SIZE + PARTICLE_HEADROOM   # 317px

GRAVITY = 2100.0        # px/s^2
WALK_SPEED = 98.0       # px/s
RUN_SPEED = 275.0       # px/s during Play Fetch
ALERT_WALK_SPEED = 145.0
CURSOR_STOP_DIST = 64.0

MUSIC_TRACKS: tuple[tuple[str, str, str], ...] = (
    ("linus_lucy", '"Linus & Lucy" (Classic Peanuts Dance Theme)', "music_linus_lucy.wav"),
    ("skating", '"Skating" (Winter Waltz)', "music_skating.wav"),
    ("joe_cool", '"Joe Cool" (Snoopy\'s Jazz Groove)', "music_joe_cool.wav"),
)

HOTKEY_ID = 1
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
VK_S = 0x53
WM_HOTKEY = 0x0312


class HotkeyEventFilter(QAbstractNativeEventFilter):
    """Captures Windows WM_HOTKEY messages (Ctrl+Alt+S) even while Snoopy is hidden."""

    def __init__(self, callback) -> None:
        super().__init__()
        self._callback = callback

    def nativeEventFilter(self, event_type, message):  # noqa: N802
        if event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            msg = ctypes.wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                self._callback()
                return True, 0
        return False, 0


@dataclass
class Particle:
    """Floating visual particle (hearts, Zzz, sparkles, XP popups)."""

    text: str
    x: float
    y: float
    vx: float
    vy: float
    color: QColor
    life: float
    max_life: float
    font_size: int = 13


class FetchBallWidget(QWidget):
    """
    Draggable, transparent 42x42px red/yellow tennis ball widget for Play Fetch.
    Supports click-lift-throw mouse velocity tracking and 2D projectile/bounce physics.
    """

    BALL_SIZE = 42
    thrown = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFixedSize(self.BALL_SIZE, self.BALL_SIZE)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("Drag & throw me anywhere!")

        self.bx: float = 0.0
        self.by: float = 0.0
        self.floor_y: float = 0.0
        self.vx: float = 0.0
        self.vy: float = 0.0
        self.spin_deg: float = 0.0

        self.being_dragged: bool = False
        self.awaiting_pickup: bool = False
        self.thrown_at: float = 0.0
        self._drag_offset: QPoint = QPoint()
        self._vel_samples: list[tuple[float, float, float]] = []

    def place_resting(self, x: float, floor_y: float) -> None:
        """Places the ball resting stationary on the taskbar floor."""
        self.floor_y = floor_y
        self.bx = x
        self.by = floor_y
        self.vx = 0.0
        self.vy = 0.0
        self.being_dragged = False
        self.awaiting_pickup = False
        self.move(int(self.bx), int(self.by))
        self.show()
        self.raise_()
        self.update()

    def launch(self, start_x: float, start_y: float, floor_y: float, vx: float, vy: float) -> None:
        """Launches the ball with 2D projectile velocity."""
        self.floor_y = floor_y
        self.bx = start_x
        self.by = start_y
        self.vx = vx
        self.vy = vy
        self.being_dragged = False
        self.awaiting_pickup = True
        self.thrown_at = time.monotonic()
        self.move(int(self.bx), int(self.by))
        self.show()
        self.raise_()
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.being_dragged = True
            self.awaiting_pickup = False
            self.vx = 0.0
            self.vy = 0.0
            gpos = event.globalPosition().toPoint()
            self._drag_offset = gpos - self.pos()
            self._vel_samples = [(time.monotonic(), float(self.bx), float(self.by))]
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self.being_dragged and (event.buttons() & Qt.MouseButton.LeftButton):
            now = time.monotonic()
            new_pos = event.globalPosition().toPoint() - self._drag_offset
            self.bx = float(new_pos.x())
            self.by = float(new_pos.y())
            self.move(int(self.bx), int(self.by))
            self._vel_samples.append((now, self.bx, self.by))
            cutoff = now - 0.12
            self._vel_samples = [s for s in self._vel_samples if s[0] >= cutoff]
            self.update()
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.being_dragged:
            self.being_dragged = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)

            vx, vy = 0.0, 0.0
            now = time.monotonic()
            recent = [s for s in self._vel_samples if (now - s[0]) <= 0.12]
            if len(recent) >= 2:
                t0, x0, y0 = recent[0]
                t1, x1, y1 = recent[-1]
                dt = max(0.016, t1 - t0)
                vx = max(-1850.0, min(1850.0, (x1 - x0) / dt))
                vy = max(-1850.0, min(950.0, (y1 - y0) / dt))
            if abs(vx) < 40.0 and abs(vy) < 40.0:
                # Gentle toss if dropped softly
                vx = random.choice([-180.0, 180.0])
                vy = -260.0

            self.vx = vx
            self.vy = vy
            self.awaiting_pickup = True
            self.thrown_at = now
            self.thrown.emit()
            event.accept()

    def step(self, dt: float, min_x: float, max_x: float, floor_y: float) -> None:
        if not self.isVisible() or self.being_dragged:
            return
        self.floor_y = floor_y
        self.vy += 1550.0 * dt
        self.vx *= 0.996
        self.bx += self.vx * dt
        self.by += self.vy * dt
        self.spin_deg += self.vx * dt * 1.1

        if self.bx <= min_x:
            self.bx = min_x
            self.vx = abs(self.vx) * 0.72
        elif self.bx >= max_x:
            self.bx = max_x
            self.vx = -abs(self.vx) * 0.72

        if self.by >= self.floor_y:
            self.by = self.floor_y
            if abs(self.vy) > 95.0:
                self.vy = -abs(self.vy) * 0.58
                self.vx *= 0.80
            else:
                self.vy = 0.0
                self.vx *= 0.90
                if abs(self.vx) < 6.0:
                    self.vx = 0.0

        self.move(int(self.bx), int(self.by))
        self.update()

    @property
    def center_x(self) -> float:
        return self.bx + self.BALL_SIZE * 0.5

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Ground shadow when near taskbar
        air_gap = max(0.0, self.floor_y - self.by)
        if air_gap < 90:
            shadow_alpha = max(18, int(95 * (1.0 - air_gap / 90.0)))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, shadow_alpha))
            p.drawEllipse(7, self.BALL_SIZE - 7, self.BALL_SIZE - 14, 6)

        # Bright 42x42 red & yellow tennis ball
        r = 15.0
        cx, cy = self.BALL_SIZE / 2.0, self.BALL_SIZE / 2.0 - 1.0
        p.save()
        p.translate(cx, cy)
        p.rotate(self.spin_deg)
        p.setPen(QPen(QColor(22, 22, 26), 2.4))
        p.setBrush(QColor(250, 214, 52))
        p.drawEllipse(QPointF(0, 0), r, r)
        p.setBrush(QColor(228, 52, 48))
        p.drawChord(int(-r), int(-r), int(r * 2), int(r * 2), -45 * 16, 180 * 16)
        # Classic tennis seam & highlight
        p.setPen(QPen(QColor(255, 255, 255, 220), 2.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(int(-r + 3), int(-r + 3), int(r * 2 - 6), int(r * 2 - 6), 25 * 16, 100 * 16)
        p.restore()


class SnoopyCompanion(QWidget):
    """Main transparent desktop overlay widget for Snoopy."""

    BALLOON_COLORS = [
        QColor(230, 57, 70),   # Red
        QColor(255, 209, 102), # Yellow
        QColor(58, 134, 255),  # Blue
        QColor(255, 112, 166), # Pink
        QColor(67, 170, 139),  # Green
    ]

    def __init__(self, start_visible: bool = False) -> None:
        super().__init__()

        self._ensure_assets()
        self.sprites = self._load_sprites()
        self.state: PetState = load_pet_state()

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(WINDOW_WIDTH, WINDOW_HEIGHT)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        # Animation & physics state
        self.anim_state: str = "idle"
        self.facing_right: bool = True
        self.frame_idx: int = 0
        self.frame_elapsed: float = 0.0
        self.state_timer: float = 0.0
        self.idle_duration: float = random.uniform(2.5, 5.5)
        self.walk_target_x: float | None = None

        # Active prop (None | "flower" | "balloons") & music jukebox state
        self.active_prop: str | None = None
        self.current_music_track: str | None = None
        self._music_note_accum: float = 0.0
        self._dance_base_x: float | None = None
        self._dance_t: float = 0.0

        # Play Fetch mini-game state
        self.fetch_mode: bool = False
        self.fetch_phase: str = ""  # "wait" | "chase" | "return"
        self.fetch_home_x: float = 0.0
        self.fetch_ball = FetchBallWidget()
        self.fetch_ball.thrown.connect(self._on_ball_thrown)

        self.pos_x: float = 0.0
        self.pos_y: float = 0.0
        self.vy: float = 0.0

        # Interaction / dragging
        self._dragging: bool = False
        self._drag_moved: bool = False
        self._drag_press_global: QPoint = QPoint()
        self._drag_offset: QPoint = QPoint()

        # Reminders, auto-reveal & system awareness
        self.bubble = SpeechBubbleWidget()
        self.bubble.water_confirmed.connect(self._on_water_confirmed)
        self.bubble.water_snoozed.connect(self._on_water_snoozed)
        self.bubble.task_done.connect(self._on_task_done)
        self.bubble.task_snoozed.connect(self._on_task_snoozed)

        self._pending_task_reminder: CustomReminder | None = None
        self._water_snooze_until: float = 0.0
        self._auto_revealed_for_alert: bool = False
        self._auto_hide_timer = QTimer(self)
        self._auto_hide_timer.setSingleShot(True)
        self._auto_hide_timer.timeout.connect(self._on_auto_hide_after_alert)

        self._high_load: bool = False
        self._cpu_pct: float = 0.0
        self._ram_pct: float = 0.0
        self._last_load_toast_ts: float = 0.0
        self._zzz_spawn_accum: float = 0.0
        self._particles: list[Particle] = []
        self._manager_dialog: ReminderManagerDialog | None = None
        self._balloon_t: float = 0.0

        # Initial taskbar position
        self._snap_to_taskbar(center=True, screen=self._active_screen())
        self._update_tooltip()

        # System tray icon + IPC toggle server + global hotkey
        self._setup_tray()
        self._setup_ipc()
        self._register_global_hotkey()

        # 30 FPS physics & animation loop
        self._last_tick = time.monotonic()
        self.tick_timer = QTimer(self)
        self.tick_timer.timeout.connect(self._on_tick)
        self.tick_timer.start(33)

        # 1-second Tamagotchi decay + background reminder check loop (runs even when hidden)
        self.care_timer = QTimer(self)
        self.care_timer.timeout.connect(self._on_care_tick)
        self.care_timer.start(1000)

        # 3-second psutil CPU/RAM check
        psutil.cpu_percent(interval=None)
        self.sys_timer = QTimer(self)
        self.sys_timer.timeout.connect(self._on_system_tick)
        self.sys_timer.start(3000)

        # Periodic save every 30 seconds
        self.save_timer = QTimer(self)
        self.save_timer.timeout.connect(lambda: save_pet_state(self.state))
        self.save_timer.start(30000)

        if start_visible:
            self.show_snoopy()
        else:
            self.hide()
            self.tray.showMessage(
                "Snoopy Desktop Companion",
                "Snoopy is waiting in the system tray! Left-click the tray icon or press Ctrl+Alt+S to toggle.",
                QSystemTrayIcon.MessageIcon.Information,
                3000,
            )

    # ------------------------------------------------------------------
    # Assets, Tray, IPC & Global Hotkey
    # ------------------------------------------------------------------
    def _ensure_assets(self) -> None:
        required = [
            "idle_0.png",
            "walk_right_0.png",
            "walk_left_0.png",
            "run_right_0.png",
            "run_left_0.png",
            "fetch_carry_right_0.png",
            "fetch_carry_left_0.png",
            "eat_0.png",
            "sleep_floor_0.png",
            "pink_flower_right_0.png",
            "pink_flower_left_0.png",
            "balloons_hold_right_0.png",
            "balloons_hold_left_0.png",
            "water_alert_0.png",
            "happy_0.png",
            "sweat_0.png",
            "drag_0.png",
            "icon.png",
            "icon.ico",
            "snoopy_chime.wav",
            "music_linus_lucy.wav",
            "music_skating.wav",
            "music_joe_cool.wav",
        ]
        # Regenerate if any required sprite is missing OR not yet 175x175
        needs_regen = not all((ASSET_DIR / name).exists() for name in required)
        if not needs_regen:
            sample = QPixmap(str(ASSET_DIR / "idle_0.png"))
            if sample.isNull() or sample.width() != SPRITE_SIZE:
                needs_regen = True
        if needs_regen:
            generate_sprites.generate_all_assets(force=True)

    def _load_sprites(self) -> dict[str, list[QPixmap]]:
        groups = {
            "idle": 3,
            "walk_right": 4,
            "walk_left": 4,
            "run_right": 4,
            "run_left": 4,
            "fetch_carry_right": 4,
            "fetch_carry_left": 4,
            "eat": 3,
            "sleep_floor": 3,
            "pink_flower_right": 4,
            "pink_flower_left": 4,
            "balloons_hold_right": 3,
            "balloons_hold_left": 3,
            "water_alert": 3,
            "happy": 4,
            "sweat": 2,
            "drag": 2,
        }
        loaded: dict[str, list[QPixmap]] = {}
        for name, count in groups.items():
            frames: list[QPixmap] = []
            for idx in range(count):
                path = ASSET_DIR / f"{name}_{idx}.png"
                if path.exists():
                    frames.append(QPixmap(str(path)))
            if not frames:
                fallback = QPixmap(SPRITE_SIZE, SPRITE_SIZE)
                fallback.fill(Qt.GlobalColor.transparent)
                frames.append(fallback)
            loaded[name] = frames
        return loaded

    def _setup_tray(self) -> None:
        icon_path = ASSET_DIR / "icon.png"
        tray_icon = QIcon(str(icon_path)) if icon_path.exists() else QIcon()
        self.tray = QSystemTrayIcon(tray_icon, self)
        self.tray.setToolTip("Snoopy Desktop Companion (Click to Show/Hide)")
        self.tray.activated.connect(self._on_tray_activated)
        self.tray_menu = QMenu()
        self.tray.setContextMenu(self.tray_menu)
        self._populate_menu(self.tray_menu)
        self.tray.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_visibility()
        elif reason == QSystemTrayIcon.ActivationReason.Context:
            self._populate_menu(self.tray_menu)

    def _setup_ipc(self) -> None:
        QLocalServer.removeServer(IPC_SERVER_NAME)
        self.ipc_server = QLocalServer(self)
        self.ipc_server.newConnection.connect(self._on_ipc_connection)
        self.ipc_server.listen(IPC_SERVER_NAME)

    def _on_ipc_connection(self) -> None:
        conn = self.ipc_server.nextPendingConnection()
        if not conn:
            return
        conn.readyRead.connect(lambda c=conn: self._handle_ipc_message(c))

    def _handle_ipc_message(self, conn: QLocalSocket) -> None:
        msg = bytes(conn.readAll()).decode("utf-8", errors="ignore").strip().upper()
        conn.disconnectFromServer()
        if msg == "SHOW":
            self.show_snoopy()
        elif msg == "HIDE":
            self.hide_snoopy()
        else:
            self.toggle_visibility()

    def _register_global_hotkey(self) -> None:
        try:
            hwnd = int(self.winId())
            user32 = ctypes.windll.user32
            user32.UnregisterHotKey(hwnd, HOTKEY_ID)
            user32.RegisterHotKey(hwnd, HOTKEY_ID, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_S)
            self._hotkey_filter = HotkeyEventFilter(self.toggle_visibility)
            QApplication.instance().installNativeEventFilter(self._hotkey_filter)
        except Exception:
            self._hotkey_filter = None

    def _unregister_global_hotkey(self) -> None:
        try:
            ctypes.windll.user32.UnregisterHotKey(int(self.winId()), HOTKEY_ID)
        except Exception:
            pass

    def _play_chime(self) -> None:
        if not self.state.sound_enabled or winsound is None:
            return
        chime_path = ASSET_DIR / "snoopy_chime.wav"
        if not chime_path.exists():
            chime_path = ASSET_DIR / "chime.wav"
        if chime_path.exists():
            try:
                winsound.PlaySound(
                    str(chime_path),
                    winsound.SND_FILENAME | winsound.SND_ASYNC,
                )
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Show / Hide & Geometry Helpers
    # ------------------------------------------------------------------
    def _active_screen(self):
        screen = QApplication.screenAt(QCursor.pos())
        if screen is None:
            screen = QApplication.primaryScreen()
        return screen

    def _screen_avail(self) -> QRect:
        screen = QApplication.screenAt(QPoint(int(self.pos_x + WINDOW_WIDTH / 2), int(self.pos_y + WINDOW_HEIGHT / 2)))
        if screen is None:
            screen = self._active_screen()
        return screen.availableGeometry()

    def _floor_y(self, avail: QRect | None = None) -> float:
        avail = avail or self._screen_avail()
        return float(avail.y() + avail.height() - WINDOW_HEIGHT + 12)

    def _snap_to_taskbar(self, center: bool = False, screen=None) -> None:
        avail = screen.availableGeometry() if screen is not None else self._screen_avail()
        if center:
            self.pos_x = float(avail.x() + (avail.width() - WINDOW_WIDTH) // 2)
        else:
            self.pos_x = max(
                float(avail.x()),
                min(self.pos_x, float(avail.x() + avail.width() - WINDOW_WIDTH)),
            )
        self.pos_y = self._floor_y(avail)
        self.vy = 0.0
        self.move(int(self.pos_x), int(self.pos_y))
        self._anchor_bubble()

    def show_snoopy(self, for_alert: bool = False) -> None:
        self._auto_hide_timer.stop()
        if not for_alert:
            self._auto_revealed_for_alert = False
        screen = self._active_screen()
        if not self.isVisible():
            self._snap_to_taskbar(center=True, screen=screen)
        self.show()
        self.raise_()
        if not for_alert:
            self._show_toast(f"Woof! Lv.{self.state.level} Snoopy is here!", duration_ms=2200, header="PEANUTS")

    def hide_snoopy(self) -> None:
        self._auto_hide_timer.stop()
        self._auto_revealed_for_alert = False
        self.stop_music(silent=True)
        if self.fetch_mode:
            self.exit_fetch_mode(silent=True)
        self.bubble.hide()
        self.hide()

    def toggle_visibility(self) -> None:
        if self.isVisible():
            self.hide_snoopy()
        else:
            self.show_snoopy(for_alert=False)

    def _on_auto_hide_after_alert(self) -> None:
        if self._auto_revealed_for_alert and self.bubble.active_kind not in ("water", "task", "fetch"):
            self.hide_snoopy()

    def _snoopy_head_rect(self) -> QRect:
        # Leave extra room above head when balloons are floating
        head_top = int(self.pos_y + (22 if self.active_prop == "balloons" else PARTICLE_HEADROOM + 22))
        return QRect(
            int(self.pos_x + SPRITE_SIDE_PAD),
            head_top,
            SPRITE_SIZE,
            SPRITE_SIZE,
        )

    def _anchor_bubble(self) -> None:
        if self.bubble.isVisible() and self.isVisible():
            self.bubble.anchor_above(self._snoopy_head_rect(), self._screen_avail())

    # ------------------------------------------------------------------
    # Main Animation & Physics Tick (30 FPS)
    # ------------------------------------------------------------------
    def _on_tick(self) -> None:
        now = time.monotonic()
        dt = min(0.08, max(0.001, now - self._last_tick))
        self._last_tick = now
        self._balloon_t += dt

        if not self.isVisible():
            return

        avail = self._screen_avail()
        floor_y = self._floor_y(avail)
        min_x = float(avail.x() + 4)
        max_x = float(avail.x() + avail.width() - WINDOW_WIDTH - 4)

        # Update floating particles
        alive_particles: list[Particle] = []
        for p in self._particles:
            p.life += dt
            if p.life < p.max_life:
                p.x += p.vx * dt
                p.y += p.vy * dt
                alive_particles.append(p)
        self._particles = alive_particles

        # Update fetch ball physics if visible
        ball_floor = float(avail.y() + avail.height() - FetchBallWidget.BALL_SIZE - 4)
        if self.fetch_ball.isVisible():
            self.fetch_ball.step(
                dt,
                min_x=float(avail.x() + 6),
                max_x=float(avail.x() + avail.width() - FetchBallWidget.BALL_SIZE - 6),
                floor_y=ball_floor,
            )

        # Gravity when dropped mid-air
        if not self._dragging and self.pos_y < floor_y - 0.5:
            self.vy += GRAVITY * dt
            self.pos_y += self.vy * dt
            if self.pos_y >= floor_y:
                self.pos_y = floor_y
                self.vy = 0.0
                if self.anim_state == "fall":
                    if self.current_music_track is not None:
                        self._dance_base_x = self.pos_x
                        self._set_state("happy", duration=999999.0)
                    else:
                        self._set_state("happy", duration=0.9)
                    self._spawn_particles("♥", count=3, color=QColor(220, 42, 42))

        self.state_timer += dt

        # Play Fetch mini-game state machine
        if self.fetch_mode and self.fetch_phase in ("chase", "return"):
            self._tick_fetch(dt, min_x, max_x)

        elif self.anim_state in ("idle", "walk"):
            if self._pending_task_reminder is not None and self.walk_target_x is not None:
                self._step_walk_toward(self.walk_target_x, ALERT_WALK_SPEED, dt, on_arrive=self._present_pending_task_reminder)
            elif self.fetch_mode and self.fetch_phase == "wait":
                # Keep Snoopy attentively facing the ball while waiting for a throw
                if self.fetch_ball.isVisible():
                    dx_ball = self.fetch_ball.center_x - (self.pos_x + WINDOW_WIDTH * 0.5)
                    if abs(dx_ball) > 12.0:
                        self.facing_right = dx_ball > 0
                if self.anim_state != "idle":
                    self._set_state("idle", duration=9999.0)
            elif self.state.follow_cursor and self.bubble.active_kind not in ("water", "task", "fetch"):
                self._tick_cursor_follow(dt, min_x, max_x)
            else:
                self._tick_autonomous_roam(dt, min_x, max_x)

        elif self.anim_state == "sweat":
            if not self._high_load and self.state_timer >= 2.0:
                self._set_state("idle")

        elif self.anim_state in ("eat", "happy"):
            if self.anim_state == "happy" and self.current_music_track is not None:
                self._dance_t += dt
                if self._dance_base_x is not None:
                    sway = math.sin(self._dance_t * 5.2) * 10.0
                    self.pos_x = max(min_x, min(max_x, self._dance_base_x + sway))
                self._music_note_accum += dt
                if self._music_note_accum >= 0.55:
                    self._music_note_accum = 0.0
                    self._particles.append(
                        Particle(
                            text=random.choice(["♪", "♫", "♪"]),
                            x=WINDOW_WIDTH * 0.5 + random.uniform(-34, 34),
                            y=PARTICLE_HEADROOM + random.uniform(10, 26),
                            vx=random.uniform(-16, 16),
                            vy=random.uniform(-44, -28),
                            color=random.choice(
                                [
                                    QColor(28, 28, 34),
                                    QColor(218, 38, 34),
                                    QColor(29, 143, 225),
                                ]
                            ),
                            life=0.0,
                            max_life=1.35,
                            font_size=14,
                        )
                    )
            elif self.state_timer >= self.idle_duration:
                if self.fetch_mode:
                    self._enter_fetch_wait()
                else:
                    self._set_state("idle")

        elif self.anim_state == "sleep_floor":
            self._zzz_spawn_accum += dt
            if self._zzz_spawn_accum >= 1.15:
                self._zzz_spawn_accum = 0.0
                self._particles.append(
                    Particle(
                        text=random.choice(["Z", "z", "Zzz"]),
                        x=WINDOW_WIDTH * 0.65 + random.uniform(-8, 10),
                        y=PARTICLE_HEADROOM + 110,
                        vx=random.uniform(6, 15),
                        vy=-28.0,
                        color=QColor(48, 86, 145),
                        life=0.0,
                        max_life=1.7,
                        font_size=12,
                    )
                )

        # Clamp X inside current screen
        self.pos_x = max(min_x, min(self.pos_x, max_x))
        self.move(int(self.pos_x), int(self.pos_y))
        self._anchor_bubble()

        # Advance sprite animation frame
        fps = self._current_fps()
        self.frame_elapsed += dt
        if self.frame_elapsed >= (1.0 / fps):
            self.frame_elapsed = 0.0
            frames = self._current_frames()
            self.frame_idx = (self.frame_idx + 1) % len(frames)

        self.update()

    def _tick_cursor_follow(self, dt: float, min_x: float, max_x: float) -> None:
        if self._high_load and self.anim_state == "idle" and self.state_timer > 1.2:
            self._set_state("sweat")
            return

        cursor = QCursor.pos()
        snoopy_cx = self.pos_x + WINDOW_WIDTH * 0.5
        dx = cursor.x() - snoopy_cx

        if abs(dx) > CURSOR_STOP_DIST + 10.0:
            target_x = cursor.x() - (CURSOR_STOP_DIST if dx > 0 else -CURSOR_STOP_DIST) - WINDOW_WIDTH * 0.5
            target_x = max(min_x, min(max_x, target_x))
            if abs(target_x - self.pos_x) > 8.0:
                if self.anim_state != "walk":
                    self._set_state("walk", duration=9999.0)
                self.facing_right = target_x > self.pos_x
                step = WALK_SPEED * dt
                if abs(target_x - self.pos_x) <= step:
                    self.pos_x = target_x
                    self._set_state("idle")
                else:
                    self.pos_x += (1.0 if self.facing_right else -1.0) * step
                return

        if abs(dx) > 18.0:
            self.facing_right = dx > 0
        if self.anim_state == "walk":
            self._set_state("idle")

    def _tick_autonomous_roam(self, dt: float, min_x: float, max_x: float) -> None:
        if self.anim_state == "idle":
            if self._high_load and self.state_timer > 1.2:
                self._set_state("sweat")
            elif self.state_timer >= self.idle_duration and self.bubble.active_kind not in ("water", "task", "fetch"):
                self._start_random_walk(min_x, max_x)
        elif self.anim_state == "walk":
            if self.walk_target_x is not None:
                self._step_walk_toward(self.walk_target_x, WALK_SPEED, dt, on_arrive=lambda: self._set_state("idle"))
            else:
                direction = 1.0 if self.facing_right else -1.0
                self.pos_x += direction * WALK_SPEED * dt
                if self.pos_x <= min_x:
                    self.pos_x = min_x
                    self.facing_right = True
                elif self.pos_x >= max_x:
                    self.pos_x = max_x
                    self.facing_right = False
                if self.state_timer >= self.idle_duration:
                    self._set_state("idle")

    def _step_walk_toward(self, target_x: float, speed: float, dt: float, on_arrive) -> None:
        dx = target_x - self.pos_x
        if abs(dx) <= max(5.0, speed * dt):
            self.pos_x = target_x
            self.walk_target_x = None
            on_arrive()
        else:
            self.facing_right = dx > 0
            self.pos_x += (1.0 if self.facing_right else -1.0) * speed * dt

    def _current_fps(self) -> float:
        return {
            "idle": 2.6,
            "walk": 7.5,
            "run": 11.0,
            "fetch_carry": 11.0,
            "eat": 5.0,
            "sleep_floor": 1.6,
            "water_alert": 3.0,
            "happy": 8.0,
            "sweat": 4.5,
            "drag": 6.0,
            "fall": 6.0,
        }.get(self.anim_state, 3.0)

    def _current_frames(self) -> list[QPixmap]:
        key = self.anim_state
        side = "right" if self.facing_right else "left"
        if key == "walk":
            key = f"walk_{side}"
        elif key == "run":
            key = f"run_{side}"
        elif key == "fetch_carry":
            key = f"fetch_carry_{side}"
        elif key == "fall":
            key = "drag"
        elif key == "idle" and self.active_prop == "flower":
            key = f"pink_flower_{side}"
        elif key == "idle" and self.active_prop == "balloons":
            key = f"balloons_hold_{side}"
        return self.sprites.get(key, self.sprites["idle"])

    def _set_state(self, new_state: str, duration: float | None = None) -> None:
        self.anim_state = new_state
        self.frame_idx = 0
        self.frame_elapsed = 0.0
        self.state_timer = 0.0
        if duration is not None:
            self.idle_duration = duration
        elif new_state == "idle":
            self.idle_duration = random.uniform(2.5, 6.0)
        elif new_state == "walk":
            self.idle_duration = random.uniform(2.2, 5.0)

    def _start_random_walk(self, min_x: float, max_x: float) -> None:
        span = max_x - min_x
        if span <= 40:
            self._set_state("idle")
            return
        offset = random.uniform(110, 320) * random.choice([-1, 1])
        self.walk_target_x = max(min_x, min(max_x, self.pos_x + offset))
        self.facing_right = self.walk_target_x >= self.pos_x
        self._set_state("walk")

    # ------------------------------------------------------------------
    # Play Fetch Mini-Game (Drag-and-Throw Ball Physics)
    # ------------------------------------------------------------------
    def _ball_floor_y(self, avail: QRect | None = None) -> float:
        avail = avail or self._screen_avail()
        return float(avail.y() + avail.height() - FetchBallWidget.BALL_SIZE - 4)

    def _ball_rest_x_beside_snoopy(self, avail: QRect | None = None) -> float:
        avail = avail or self._screen_avail()
        offset = WINDOW_WIDTH - 24 if self.facing_right else -FetchBallWidget.BALL_SIZE + 24
        return max(
            float(avail.x() + 12),
            min(float(avail.x() + avail.width() - FetchBallWidget.BALL_SIZE - 12), self.pos_x + offset),
        )

    def start_fetch_mode(self) -> None:
        if not self.isVisible():
            self.show_snoopy()
        self._auto_hide_timer.stop()
        self._auto_revealed_for_alert = False
        self.stop_music(silent=True, to_idle=False)
        self.wake_up(silent=True)
        self.fetch_mode = True
        self.fetch_phase = "wait"
        self.fetch_home_x = self.pos_x
        self._set_state("idle", duration=9999.0)

        avail = self._screen_avail()
        self.fetch_ball.place_resting(self._ball_rest_x_beside_snoopy(avail), self._ball_floor_y(avail))
        self._show_toast("Grab & throw the ball anywhere!", duration_ms=2800, header="PLAY FETCH 🎾")

    def _on_ball_thrown(self) -> None:
        if not self.fetch_mode:
            return
        self.bubble.hide()
        self.fetch_home_x = self.pos_x
        self.fetch_phase = "chase"
        self.facing_right = self.fetch_ball.center_x >= (self.pos_x + WINDOW_WIDTH * 0.5)
        self._set_state("run", duration=30.0)

    def _tick_fetch(self, dt: float, min_x: float, max_x: float) -> None:
        avail = self._screen_avail()
        ball_floor = self._ball_floor_y(avail)

        if self.fetch_phase == "chase":
            if self.fetch_ball.being_dragged:
                # Watch the ball attentively while user holds it
                self.facing_right = self.fetch_ball.center_x >= (self.pos_x + WINDOW_WIDTH * 0.5)
                if self.anim_state != "idle":
                    self._set_state("idle", duration=9999.0)
                return

            if self.anim_state != "run":
                self._set_state("run", duration=30.0)

            target_x = max(min_x, min(max_x, self.fetch_ball.center_x - WINDOW_WIDTH * 0.5))
            dx = target_x - self.pos_x
            ball_near_ground = self.fetch_ball.by >= ball_floor - 38.0
            if abs(dx) <= max(16.0, RUN_SPEED * dt) and ball_near_ground:
                self.pos_x = target_x
                self.fetch_ball.hide()
                self.fetch_ball.awaiting_pickup = False
                self.fetch_phase = "return"
                self._set_state("fetch_carry", duration=30.0)
            elif abs(dx) > 6.0:
                self.facing_right = dx > 0
                step = min(abs(dx), RUN_SPEED * dt)
                self.pos_x += (1.0 if self.facing_right else -1.0) * step
            else:
                self.facing_right = self.fetch_ball.center_x >= (self.pos_x + WINDOW_WIDTH * 0.5)

        elif self.fetch_phase == "return":
            dx = self.fetch_home_x - self.pos_x
            if abs(dx) <= max(10.0, RUN_SPEED * dt):
                self.pos_x = self.fetch_home_x
                self.fetch_phase = "celebrate"
                # Drop the ball cleanly resting next to Snoopy for the next throw
                self.fetch_ball.place_resting(self._ball_rest_x_beside_snoopy(avail), ball_floor)
                leveled = self.state.complete_fetch()
                save_pet_state(self.state)
                self._set_state("happy", duration=1.3)
                self._spawn_particles("♥", count=4, color=QColor(220, 42, 42))
                self._spawn_particles("+15 Happy  +10 XP", count=1, color=QColor(35, 130, 60))
                if leveled:
                    self._celebrate_level_up()
                self._update_tooltip()
            else:
                self.facing_right = dx > 0
                self.pos_x += (1.0 if self.facing_right else -1.0) * RUN_SPEED * dt

    def _enter_fetch_wait(self) -> None:
        self.fetch_phase = "wait"
        self._set_state("idle", duration=9999.0)
        if not self.fetch_ball.isVisible():
            avail = self._screen_avail()
            self.fetch_ball.place_resting(self._ball_rest_x_beside_snoopy(avail), self._ball_floor_y(avail))
        self.raise_()
        self.fetch_ball.raise_()

    def exit_fetch_mode(self, silent: bool = False) -> None:
        self.fetch_mode = False
        self.fetch_phase = ""
        self.fetch_ball.hide()
        if self.anim_state in ("run", "fetch_carry"):
            self._set_state("idle")
        if not silent and self.isVisible():
            self._show_toast("Good game! 🎾", duration_ms=2000)

    # ------------------------------------------------------------------
    # Tamagotchi Care & Background Reminder Loop (1s)
    # ------------------------------------------------------------------
    def _on_care_tick(self) -> None:
        now = time.time()
        is_sleeping = self.anim_state == "sleep_floor"
        self.state.apply_elapsed_decay(now=now, sleeping=is_sleeping)
        self._update_tooltip()

        if self._dragging or self.anim_state == "fall" or self.fetch_mode:
            return
        if self.bubble.active_kind in ("water", "task") or self._pending_task_reminder is not None:
            return

        # 1. Check custom task reminders
        due_tasks = self.state.get_due_reminders(now=now)
        if due_tasks:
            self._trigger_task_reminder(due_tasks[0])
            return

        # 2. Check hydration reminder (fires even while Snoopy is hidden!)
        if not is_sleeping and now >= self._water_snooze_until and self.state.is_water_due(now=now):
            self._trigger_water_reminder()

    def _on_system_tick(self) -> None:
        cpu = psutil.cpu_percent(interval=None)
        ram = psutil.virtual_memory().percent
        self._cpu_pct = cpu
        self._ram_pct = ram
        overloaded = cpu > 80.0 or ram > 80.0
        self._high_load = overloaded
        self._update_tooltip()

        now = time.time()
        if self.isVisible() and overloaded and (now - self._last_load_toast_ts) > 120:
            self._last_load_toast_ts = now
            if self.anim_state in ("idle", "walk") and not self.bubble.isVisible() and not self.fetch_mode:
                self._set_state("sweat")
                self._show_toast("Laptop working hard! 💦", duration_ms=3400, header="SYSTEM LOAD")

    def _update_tooltip(self) -> None:
        mins_water = max(1, (self.state.next_water_seconds() + 59) // 60)
        lines = [
            f"Snoopy • Lv.{self.state.level} ({self.state.mood})",
            f"Hunger: {int(self.state.hunger)}% | Thirst: {int(self.state.thirst)}%",
            f"Energy: {int(self.state.energy)}% | Happy: {int(self.state.happiness)}%",
            f"Next water check: ~{format_duration_minutes(mins_water)}",
        ]
        if self._high_load:
            lines.insert(0, f"Laptop working hard! (CPU {int(self._cpu_pct)}% / RAM {int(self._ram_pct)}%)")
        self.setToolTip("\n".join(lines))
        if hasattr(self, "tray"):
            state_txt = "Visible" if self.isVisible() else "Hidden in Tray"
            self.tray.setToolTip(f"Snoopy Lv.{self.state.level} ({state_txt}) — Click to Toggle")

    # ------------------------------------------------------------------
    # Actions, Sleep Modes, Props & Reminders
    # ------------------------------------------------------------------
    def _spawn_particles(self, text: str, count: int = 4, color: QColor | None = None) -> None:
        col = color or QColor(220, 42, 42)
        for _ in range(count):
            self._particles.append(
                Particle(
                    text=text,
                    x=WINDOW_WIDTH * 0.5 + random.uniform(-28, 28),
                    y=PARTICLE_HEADROOM + random.uniform(8, 28),
                    vx=random.uniform(-18, 18),
                    vy=random.uniform(-46, -28),
                    color=col,
                    life=0.0,
                    max_life=1.25,
                    font_size=13,
                )
            )

    def _show_toast(self, text: str, duration_ms: int = 3000, header: str = "") -> None:
        if not self.isVisible():
            return
        self.bubble.show_toast(text, duration_ms=duration_ms, header=header)
        self._anchor_bubble()

    def _trigger_water_reminder(self) -> None:
        if not self.isVisible():
            self._auto_revealed_for_alert = True
            self.show_snoopy(for_alert=True)
        self.stop_music(silent=True, to_idle=False)
        self.wake_up(silent=True)
        self.walk_target_x = None
        self.facing_right = True
        self._set_state("water_alert", duration=9999.0)
        self.bubble.show_water_reminder()
        self._anchor_bubble()
        self._play_chime()

    def _trigger_task_reminder(self, reminder: CustomReminder) -> None:
        if not self.isVisible():
            self._auto_revealed_for_alert = True
            self.show_snoopy(for_alert=True)
        self.stop_music(silent=True, to_idle=False)
        self.wake_up(silent=True)
        self._pending_task_reminder = reminder
        avail = self._screen_avail()
        center_x = float(avail.x() + (avail.width() - WINDOW_WIDTH) // 2)
        if abs(self.pos_x - center_x) <= 16:
            self.pos_x = center_x
            self._present_pending_task_reminder()
        else:
            self.walk_target_x = center_x
            self.facing_right = center_x >= self.pos_x
            self._set_state("walk", duration=30.0)

    def _present_pending_task_reminder(self) -> None:
        reminder = self._pending_task_reminder
        self._pending_task_reminder = None
        if reminder is None:
            return
        self._set_state("idle", duration=9999.0)
        self.bubble.show_task_reminder(reminder)
        self._anchor_bubble()
        self._play_chime()

    def _on_water_confirmed(self) -> None:
        leveled = self.state.give_water()
        save_pet_state(self.state)
        self._set_state("happy", duration=2.8)
        self._spawn_particles("💧", count=4, color=QColor(29, 143, 225))
        if leveled:
            self._celebrate_level_up()
        else:
            self._show_toast("Refreshing! Hydration timer reset.", duration_ms=2800, header="GOOD HABIT")
        self._update_tooltip()
        if self._auto_revealed_for_alert:
            self._auto_hide_timer.start(3000)

    def _on_water_snoozed(self, minutes: int) -> None:
        self._water_snooze_until = time.time() + minutes * 60.0
        self._set_state("idle")
        self._show_toast(f"Okay! I'll remind you in {minutes}m.", duration_ms=2400)
        if self._auto_revealed_for_alert:
            self._auto_hide_timer.start(2600)

    def _on_task_done(self, reminder_id: str) -> None:
        self.state.complete_reminder(reminder_id)
        leveled = self.state.gain_xp(15)
        save_pet_state(self.state)
        self._set_state("happy", duration=2.4)
        self._spawn_particles("★", count=4, color=QColor(235, 175, 20))
        if leveled:
            self._celebrate_level_up()
        else:
            self._show_toast("Nice work! +15 XP", duration_ms=2500)
        if self._auto_revealed_for_alert:
            self._auto_hide_timer.start(2800)

    def _on_task_snoozed(self, reminder_id: str, minutes: int) -> None:
        self.state.snooze_reminder(reminder_id, minutes=minutes)
        save_pet_state(self.state)
        self._set_state("idle")
        self._show_toast(f"Snoozed for {minutes}m!", duration_ms=2200)
        if self._auto_revealed_for_alert:
            self._auto_hide_timer.start(2500)

    def _celebrate_level_up(self) -> None:
        self._spawn_particles("★", count=6, color=QColor(245, 180, 20))
        self._show_toast(f"Level Up! Snoopy is now Lv.{self.state.level}!", duration_ms=3400, header="LEVEL UP!")
        self._play_chime()

    def feed_snoopy(self, food_key: str) -> None:
        self._auto_revealed_for_alert = False
        self._auto_hide_timer.stop()
        self.stop_music(silent=True, to_idle=False)
        if self.fetch_mode:
            self.exit_fetch_mode(silent=True)
        self._pending_task_reminder = None
        self.walk_target_x = None
        label, leveled = self.state.feed(food_key)
        save_pet_state(self.state)
        self._set_state("eat", duration=3.0)
        self._spawn_particles("♥", count=3, color=QColor(220, 42, 42))
        if leveled:
            self._celebrate_level_up()
        else:
            self._show_toast(f"Yum! {label}!", duration_ms=2600)
        self._update_tooltip()

    def give_water_now(self) -> None:
        self._auto_revealed_for_alert = False
        self._auto_hide_timer.stop()
        self._water_snooze_until = 0.0
        if self.bubble.active_kind == "water":
            self.bubble.hide()
        self._on_water_confirmed()

    def play_dance(self) -> None:
        self._auto_revealed_for_alert = False
        self._auto_hide_timer.stop()
        self.stop_music(silent=True, to_idle=False)
        if self.fetch_mode:
            self.exit_fetch_mode(silent=True)
        leveled = self.state.play_dance()
        save_pet_state(self.state)
        self._set_state("happy", duration=3.4)
        self._spawn_particles("♪", count=5, color=QColor(30, 30, 36))
        if leveled:
            self._celebrate_level_up()
        else:
            self._show_toast("Happy Dance! ♪", duration_ms=2400)
        self._update_tooltip()

    def play_music(self, track_key: str) -> None:
        """Plays a looping Peanuts-inspired WAV track and starts synchronized Happy Dance."""
        track_info = next((item for item in MUSIC_TRACKS if item[0] == track_key), None)
        if track_info is None:
            return
        _key, display_name, filename = track_info
        track_path = ASSET_DIR / filename
        if not track_path.exists():
            generate_sprites.generate_peanuts_music_tracks(ASSET_DIR, force=True)
        if not track_path.exists():
            return

        if not self.isVisible():
            self.show_snoopy(for_alert=True)
        self._auto_revealed_for_alert = False
        self._auto_hide_timer.stop()
        self.wake_up(silent=True)
        if self.fetch_mode:
            self.exit_fetch_mode(silent=True)
        self.walk_target_x = None

        if winsound is not None:
            try:
                winsound.PlaySound(
                    str(track_path),
                    winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_LOOP,
                )
            except Exception:
                pass

        self.current_music_track = track_key
        self._music_note_accum = 0.0
        self._dance_t = 0.0
        self._dance_base_x = self.pos_x
        self._set_state("happy", duration=999999.0)

        leveled = self.state.play_music_dance()
        save_pet_state(self.state)
        self._spawn_particles("♪", count=3, color=QColor(30, 30, 36))
        self._spawn_particles("♫", count=2, color=QColor(218, 38, 34))
        self._spawn_particles("+10 Happy", count=1, color=QColor(35, 130, 60))
        if leveled:
            self._celebrate_level_up()
        else:
            self._show_toast(f"Now Playing: {display_name} ♪", duration_ms=2600, header="PEANUTS JUKEBOX")
        self._update_tooltip()

    def stop_music(self, silent: bool = False, to_idle: bool = True) -> None:
        """Stops looping jukebox audio and optionally returns Snoopy to idle."""
        was_playing = self.current_music_track is not None
        if winsound is not None and was_playing:
            try:
                winsound.PlaySound(None, 0)
            except Exception:
                pass
        self.current_music_track = None
        self._music_note_accum = 0.0
        self._dance_base_x = None
        if to_idle and self.anim_state == "happy":
            self._set_state("idle")
        if not silent and was_playing and self.isVisible():
            self._show_toast("Music stopped ♪", duration_ms=1800)

    def start_sleep(self) -> None:
        self._auto_revealed_for_alert = False
        self._auto_hide_timer.stop()
        self.stop_music(silent=True, to_idle=False)
        if self.fetch_mode:
            self.exit_fetch_mode(silent=True)
        self.walk_target_x = None
        self._set_state("sleep_floor", duration=999999.0)
        self._show_toast("Belly-flop nap on the taskbar... Zzz", duration_ms=2400)

    def wake_up(self, silent: bool = False) -> None:
        if self.anim_state == "sleep_floor":
            self._set_state("idle")
            if not silent:
                self._show_toast("*yawn* Good morning!", duration_ms=2200)

    def set_prop(self, prop: str | None) -> None:
        self._auto_revealed_for_alert = False
        self._auto_hide_timer.stop()
        self.stop_music(silent=True, to_idle=False)
        if self.fetch_mode:
            self.exit_fetch_mode(silent=True)
        self.wake_up(silent=True)
        self.active_prop = prop
        self._set_state("idle")
        if prop == "flower":
            self._show_toast("A pink flower for you! 🌸", duration_ms=2400)
        elif prop == "balloons":
            self._show_toast("Look at these colorful balloons! 🎈", duration_ms=2400)
        else:
            self._show_toast("All tucked away!", duration_ms=1800)

    def toggle_follow_cursor(self) -> None:
        self.state.follow_cursor = not self.state.follow_cursor
        save_pet_state(self.state)
        self._show_toast(
            "Cursor Follow ON 🖱️" if self.state.follow_cursor else "Autonomous Roam ON 🐾",
            duration_ms=2000,
        )

    def toggle_sound(self) -> None:
        self.state.sound_enabled = not self.state.sound_enabled
        save_pet_state(self.state)

    def open_reminder_manager(self) -> None:
        if self._manager_dialog is not None and self._manager_dialog.isVisible():
            self._manager_dialog.raise_()
            self._manager_dialog.activateWindow()
            return
        self._manager_dialog = ReminderManagerDialog(
            state=self.state,
            on_save=lambda: save_pet_state(self.state),
            on_test_water=self._trigger_water_reminder,
            parent=None,
        )
        self._manager_dialog.show()
        self._manager_dialog.raise_()
        self._manager_dialog.activateWindow()

    # ------------------------------------------------------------------
    # Mouse Interactions & Context Menu
    # ------------------------------------------------------------------
    def mousePressEvent(self, event) -> None:  # noqa: N802
        self._auto_revealed_for_alert = False
        self._auto_hide_timer.stop()
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_moved = False
            self._drag_press_global = event.globalPosition().toPoint()
            self._drag_offset = self._drag_press_global - self.pos()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
        elif event.button() == Qt.MouseButton.RightButton:
            self._show_context_menu(event.globalPosition().toPoint())
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._dragging and (event.buttons() & Qt.MouseButton.LeftButton):
            gpos = event.globalPosition().toPoint()
            if (gpos - self._drag_press_global).manhattanLength() >= 6:
                if not self._drag_moved:
                    self._drag_moved = True
                    self.walk_target_x = None
                    if self.fetch_mode:
                        self.exit_fetch_mode(silent=True)
                    self._set_state("drag", duration=9999.0)
                new_pos = gpos - self._drag_offset
                self.pos_x = float(new_pos.x())
                self.pos_y = float(new_pos.y())
                self.vy = 0.0
                self.move(int(self.pos_x), int(self.pos_y))
                self._anchor_bubble()
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if self._drag_moved:
                floor_y = self._floor_y()
                if self.pos_y < floor_y - 2:
                    self._set_state("fall", duration=9999.0)
                else:
                    self.pos_y = floor_y
                    if self.current_music_track is not None:
                        self._dance_base_x = self.pos_x
                        self._set_state("happy", duration=999999.0)
                    else:
                        self._set_state("idle")
            else:
                # Left-click wakes Snoopy if sleeping, otherwise pets Snoopy!
                if self.anim_state == "sleep_floor":
                    self.wake_up()
                    return
                leveled = self.state.pet()
                save_pet_state(self.state)
                if self.anim_state != "water_alert" and not self.fetch_mode:
                    if self.current_music_track is not None:
                        self._set_state("happy", duration=999999.0)
                    else:
                        self._set_state("happy", duration=2.0)
                self._spawn_particles("♥", count=5, color=QColor(220, 42, 42))
                self._spawn_particles("+10 XP", count=1, color=QColor(35, 130, 60))
                if leveled:
                    self._celebrate_level_up()
                self._update_tooltip()
            event.accept()

    def _populate_menu(self, menu: QMenu) -> None:
        menu.clear()
        next_xp = xp_for_next_level(self.state.level)
        mins_water = max(1, (self.state.next_water_seconds() + 59) // 60)

        header = QAction(f"🐾 Snoopy  •  Lv.{self.state.level} ({self.state.xp}/{next_xp} XP)", menu)
        header.setEnabled(False)
        status_line1 = QAction(
            f"Hunger: {int(self.state.hunger)}%   |   Thirst: {int(self.state.thirst)}%",
            menu,
        )
        status_line1.setEnabled(False)
        status_line2 = QAction(
            f"Mood: {self.state.mood}   |   💧 Water in {format_duration_minutes(mins_water)}",
            menu,
        )
        status_line2.setEnabled(False)

        menu.addAction(header)
        menu.addAction(status_line1)
        menu.addAction(status_line2)
        menu.addSeparator()

        # Feed submenu
        feed_menu = menu.addMenu("🍖 Feed Snoopy")
        for key, item in FOOD_ITEMS.items():
            act = QAction(f"{item['label']} (+{item['hunger']} Hunger)", feed_menu)
            act.triggered.connect(lambda _checked=False, k=key: self.feed_snoopy(k))
            feed_menu.addAction(act)

        water_act = QAction("💧 Give Water (Reset Timer)", menu)
        water_act.triggered.connect(self.give_water_now)
        menu.addAction(water_act)

        dance_act = QAction("💃 Happy Dance", menu)
        dance_act.triggered.connect(self.play_dance)
        menu.addAction(dance_act)

        # Peanuts Music Jukebox submenu
        music_menu = menu.addMenu("🎵 Play Snoopy Music")
        for key, display_name, _filename in MUSIC_TRACKS:
            track_act = QAction(display_name.replace("&", "&&"), music_menu)
            track_act.setCheckable(True)
            track_act.setChecked(self.current_music_track == key)
            track_act.triggered.connect(lambda _checked=False, k=key: self.play_music(k))
            music_menu.addAction(track_act)

        music_menu.addSeparator()
        stop_music_act = QAction("⏹ Stop Music", music_menu)
        stop_music_act.setEnabled(self.current_music_track is not None)
        stop_music_act.triggered.connect(lambda: self.stop_music())
        music_menu.addAction(stop_music_act)

        if self.current_music_track is not None:
            stop_top_act = QAction("⏹ Stop Music", menu)
            stop_top_act.triggered.connect(lambda: self.stop_music())
            menu.addAction(stop_top_act)

        if self.fetch_mode:
            fetch_act = QAction("🎾 Stop Playing Fetch", menu)
            fetch_act.triggered.connect(lambda: self.exit_fetch_mode())
        else:
            fetch_act = QAction("🎾 Play Fetch", menu)
            fetch_act.triggered.connect(self.start_fetch_mode)
        menu.addAction(fetch_act)

        # Direct Floor Sleep toggle
        if self.anim_state == "sleep_floor":
            sleep_act = QAction("☀️ Wake Up", menu)
            sleep_act.triggered.connect(lambda: self.wake_up())
        else:
            sleep_act = QAction("💤 Sleep", menu)
            sleep_act.triggered.connect(self.start_sleep)
        menu.addAction(sleep_act)

        # Props & Celebrations submenu
        prop_menu = menu.addMenu("🌸 Props & Celebrations")
        flower_act = QAction("🌸 Hold Pink Flower", prop_menu)
        flower_act.setCheckable(True)
        flower_act.setChecked(self.active_prop == "flower")
        flower_act.triggered.connect(lambda: self.set_prop("flower"))
        prop_menu.addAction(flower_act)

        balloons_act = QAction("🎈 Hold Colorful Balloons (Animated)", prop_menu)
        balloons_act.setCheckable(True)
        balloons_act.setChecked(self.active_prop == "balloons")
        balloons_act.triggered.connect(lambda: self.set_prop("balloons"))
        prop_menu.addAction(balloons_act)

        clear_prop_act = QAction("🙌 Put Away Prop", prop_menu)
        clear_prop_act.setEnabled(self.active_prop is not None)
        clear_prop_act.triggered.connect(lambda: self.set_prop(None))
        prop_menu.addAction(clear_prop_act)

        menu.addSeparator()

        follow_act = QAction("🖱️ Follow Cursor", menu)
        follow_act.setCheckable(True)
        follow_act.setChecked(self.state.follow_cursor)
        follow_act.triggered.connect(self.toggle_follow_cursor)
        menu.addAction(follow_act)

        mgr_act = QAction("📋 Task & Reminder Manager...", menu)
        mgr_act.triggered.connect(self.open_reminder_manager)
        menu.addAction(mgr_act)

        sound_act = QAction("🔊 Notification Chime", menu)
        sound_act.setCheckable(True)
        sound_act.setChecked(self.state.sound_enabled)
        sound_act.triggered.connect(self.toggle_sound)
        menu.addAction(sound_act)

        snap_act = QAction("📍 Return to Taskbar", menu)
        snap_act.triggered.connect(lambda: self._snap_to_taskbar(center=True, screen=self._active_screen()))
        menu.addAction(snap_act)

        vis_label = "🙈 Hide Snoopy (Ctrl+Alt+S)" if self.isVisible() else "👀 Show Snoopy (Ctrl+Alt+S)"
        vis_act = QAction(vis_label, menu)
        vis_act.triggered.connect(self.toggle_visibility)
        menu.addAction(vis_act)

        menu.addSeparator()
        quit_act = QAction("❌ Exit Snoopy", menu)
        quit_act.triggered.connect(self._quit_app)
        menu.addAction(quit_act)

    def _show_context_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        self._populate_menu(menu)
        menu.exec(global_pos)

    def _quit_app(self) -> None:
        self.stop_music(silent=True)
        save_pet_state(self.state)
        self._unregister_global_hotkey()
        self.fetch_ball.close()
        self.bubble.close()
        self.tray.hide()
        QApplication.quit()

    # ------------------------------------------------------------------
    # Painting (175x175 Sprite + Animated Balloons + Floating Particles)
    # ------------------------------------------------------------------
    def _draw_animated_balloons(self, painter: QPainter) -> None:
        """
        Draws 5 colorful floating balloons with smooth sine-wave wind sway,
        vertical bobbing, glossy highlights, and curving strings anchored to
        Snoopy's raised paw.
        """
        hand_x = float(SPRITE_SIDE_PAD + (104 if self.facing_right else 71))
        hand_y = float(PARTICLE_HEADROOM + 106)
        t = self._balloon_t

        offsets = [
            (-42.0, 38.0, 0.0),
            (-20.0, 26.0, 1.1),
            (2.0, 34.0, 2.2),
            (24.0, 24.0, 3.3),
            (44.0, 40.0, 4.4),
        ]

        painter.save()
        for idx, (ox, base_y, phase) in enumerate(offsets):
            sway_x = math.sin(t * 2.1 + phase) * 8.5 + math.sin(t * 0.9 + idx) * 3.5
            bob_y = math.cos(t * 2.5 + phase) * 4.5
            bx = hand_x + ox + sway_x
            by = base_y + bob_y

            # Elastic curved string in breeze
            ctrl_x = (hand_x + bx) * 0.5 + math.sin(t * 2.4 + phase) * 6.0
            ctrl_y = (hand_y + by) * 0.5 + 8.0
            path = QPainterPath()
            path.moveTo(hand_x, hand_y)
            path.quadTo(ctrl_x, ctrl_y, bx, by + 16.0)
            painter.setPen(QPen(QColor(42, 42, 48, 210), 1.6))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)

            # Balloon knot + oval body
            col = self.BALLOON_COLORS[idx % len(self.BALLOON_COLORS)]
            painter.setPen(QPen(QColor(22, 22, 26), 2.0))
            painter.setBrush(col)
            painter.drawEllipse(QPointF(bx, by), 13.5, 16.5)

            # Glossy highlight
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 165))
            painter.drawEllipse(QPointF(bx - 4.5, by - 5.5), 3.2, 5.2)
        painter.restore()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        frames = self._current_frames()
        pix = frames[self.frame_idx % len(frames)]
        painter.drawPixmap(SPRITE_SIDE_PAD, PARTICLE_HEADROOM, pix)

        if self.active_prop == "balloons" and self.anim_state in ("idle", "walk"):
            self._draw_animated_balloons(painter)

        # Floating particles above Snoopy
        for p in self._particles:
            alpha = max(0, min(255, int(255 * (1.0 - p.life / p.max_life))))
            col = QColor(p.color.red(), p.color.green(), p.color.blue(), alpha)
            painter.setPen(col)
            painter.setFont(QFont("Segoe UI", p.font_size, QFont.Weight.Bold))
            painter.drawText(int(p.x) - 18, int(p.y), p.text)


def _send_ipc_command(cmd: str) -> bool:
    """Attempts to notify an already-running Snoopy instance via QLocalSocket."""
    sock = QLocalSocket()
    sock.connectToServer(IPC_SERVER_NAME)
    if not sock.waitForConnected(350):
        return False
    sock.write(cmd.encode("utf-8"))
    sock.waitForBytesWritten(350)
    sock.disconnectFromServer()
    return True


def main() -> None:
    os.chdir(BASE_DIR)
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Snoopy Desktop Companion")

    args = set(sys.argv[1:])
    if "--toggle" in args:
        if _send_ipc_command("TOGGLE"):
            sys.exit(0)
        # Not running yet -> start and show immediately
        pet = SnoopyCompanion(start_visible=True)
        sys.exit(app.exec())

    if "--show" in args:
        if _send_ipc_command("SHOW"):
            sys.exit(0)
        pet = SnoopyCompanion(start_visible=True)
        sys.exit(app.exec())

    # Default launch: if already running, toggle visibility; otherwise start hidden in tray
    if _send_ipc_command("TOGGLE"):
        sys.exit(0)

    pet = SnoopyCompanion(start_visible=False)
    _ = pet
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
