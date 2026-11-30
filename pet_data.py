"""
pet_data.py

JSON persistence and Tamagotchi state model for the Snoopy Desktop Companion.
Tracks Hunger, Thirst (Hydration), Energy, Happiness, XP, Level, hydration
interval settings, sound preference, and custom task/break reminders.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

SAVE_FILE = Path(__file__).resolve().parent / "save_data.json"

FOOD_ITEMS: dict[str, dict[str, int | str]] = {
    "dog_bowl": {"label": "Dog Bowl", "hunger": 28, "happiness": 8, "xp": 15},
    "pizza": {"label": "Pepperoni Pizza", "hunger": 36, "happiness": 14, "xp": 20},
    "root_beer": {"label": "Root Beer & Cookie", "hunger": 18, "thirst": 15, "happiness": 16, "xp": 18},
}


def clamp_stat(value: float) -> float:
    """Clamps a Tamagotchi stat cleanly between 0.0 and 100.0."""
    return max(0.0, min(100.0, float(value)))


def xp_for_next_level(level: int) -> int:
    """XP threshold required to advance from `level` to `level + 1`."""
    return 100 + max(0, level - 1) * 50


def hours_minutes_to_total(hours: int, minutes: int) -> int:
    """Converts hours and minutes into total minutes (at least 1 minute)."""
    return max(1, int(hours) * 60 + int(minutes))


def format_duration_minutes(total_minutes: int) -> str:
    """Formats a duration in minutes into a human-readable 'X hr Y min' string."""
    total = max(0, int(total_minutes))
    hrs, mins = divmod(total, 60)
    parts: list[str] = []
    if hrs > 0:
        parts.append(f"{hrs} hr" if hrs == 1 else f"{hrs} hrs")
    if mins > 0 or not parts:
        parts.append(f"{mins} min")
    return " ".join(parts)


@dataclass
class CustomReminder:
    """Represents a user-configured recurring interval or one-off reminder."""

    id: str
    title: str
    kind: str = "interval"  # "interval" or "once"
    interval_minutes: int = 60
    due_at: float = 0.0
    enabled: bool = True

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "CustomReminder":
        return cls(
            id=str(raw.get("id") or uuid.uuid4().hex[:10]),
            title=str(raw.get("title") or "Break reminder").strip() or "Break reminder",
            kind="once" if raw.get("kind") == "once" else "interval",
            interval_minutes=max(1, int(raw.get("interval_minutes", 60))),
            due_at=float(raw.get("due_at", time.time() + 3600)),
            enabled=bool(raw.get("enabled", True)),
        )


@dataclass
class PetState:
    """Persistent Tamagotchi state for Snoopy."""

    hunger: float = 85.0
    thirst: float = 85.0
    energy: float = 90.0
    happiness: float = 88.0
    xp: int = 0
    level: int = 1
    water_interval_minutes: int = 45
    last_water_ts: float = field(default_factory=time.time)
    sound_enabled: bool = True
    follow_cursor: bool = True
    last_updated_ts: float = field(default_factory=time.time)
    reminders: list[CustomReminder] = field(default_factory=list)

    def apply_elapsed_decay(self, now: float | None = None, sleeping: bool = False) -> None:
        """
        Applies gradual stat decay over elapsed seconds.
        Offline gaps are capped at 6 hours so Snoopy stays recoverable.
        """
        now = time.time() if now is None else now
        elapsed = max(0.0, now - self.last_updated_ts)
        self.last_updated_ts = now
        if elapsed <= 0:
            return

        # Cap offline decay at 6 hours
        effective_minutes = min(elapsed, 6 * 3600) / 60.0

        if sleeping:
            self.energy = clamp_stat(self.energy + effective_minutes * 1.8)
            self.hunger = clamp_stat(self.hunger - effective_minutes * 0.12)
            self.thirst = clamp_stat(self.thirst - effective_minutes * 0.14)
            self.happiness = clamp_stat(self.happiness + effective_minutes * 0.08)
        else:
            self.hunger = clamp_stat(self.hunger - effective_minutes * 0.28)
            self.thirst = clamp_stat(self.thirst - effective_minutes * 0.35)
            self.energy = clamp_stat(self.energy - effective_minutes * 0.22)
            # Happiness gently slips if needs are low
            need_penalty = 0.0
            if self.hunger < 30 or self.thirst < 30 or self.energy < 25:
                need_penalty = 0.35
            self.happiness = clamp_stat(self.happiness - effective_minutes * (0.15 + need_penalty))

    def gain_xp(self, amount: int) -> bool:
        """Adds XP and returns True if Snoopy leveled up."""
        self.xp += max(0, int(amount))
        leveled_up = False
        while self.xp >= xp_for_next_level(self.level):
            self.xp -= xp_for_next_level(self.level)
            self.level += 1
            leveled_up = True
        return leveled_up

    def feed(self, food_key: str = "dog_bowl") -> tuple[str, bool]:
        """Feeds Snoopy with one of FOOD_ITEMS. Returns (label, leveled_up)."""
        item = FOOD_ITEMS.get(food_key, FOOD_ITEMS["dog_bowl"])
        self.hunger = clamp_stat(self.hunger + int(item.get("hunger", 25)))
        if "thirst" in item:
            self.thirst = clamp_stat(self.thirst + int(item["thirst"]))
        self.happiness = clamp_stat(self.happiness + int(item.get("happiness", 8)))
        leveled_up = self.gain_xp(int(item.get("xp", 15)))
        return str(item["label"]), leveled_up

    def give_water(self, now: float | None = None) -> bool:
        """Restores Thirst and resets the hydration reminder timer."""
        now = time.time() if now is None else now
        self.thirst = clamp_stat(self.thirst + 38.0)
        self.happiness = clamp_stat(self.happiness + 6.0)
        self.last_water_ts = now
        return self.gain_xp(15)

    def pet(self) -> bool:
        """Pets Snoopy for a quick happiness & XP boost."""
        self.happiness = clamp_stat(self.happiness + 8.0)
        return self.gain_xp(10)

    def play_dance(self) -> bool:
        """Triggers Snoopy's happy dance play boost."""
        self.happiness = clamp_stat(self.happiness + 18.0)
        self.energy = clamp_stat(self.energy - 6.0)
        return self.gain_xp(20)

    def play_music_dance(self) -> bool:
        """Awards +10 Happiness (and XP) when dancing to a Snoopy music track."""
        self.happiness = clamp_stat(self.happiness + 10.0)
        return self.gain_xp(10)

    def complete_fetch(self) -> bool:
        """Applies rewards for completing a Play Fetch round (+15 Happiness, +10 XP)."""
        self.happiness = clamp_stat(self.happiness + 15.0)
        self.energy = clamp_stat(self.energy - 3.0)
        return self.gain_xp(10)

    def is_water_due(self, now: float | None = None) -> bool:
        """Returns True if the configured hydration interval has elapsed."""
        now = time.time() if now is None else now
        return (now - self.last_water_ts) >= max(1, self.water_interval_minutes) * 60.0

    def next_water_seconds(self, now: float | None = None) -> int:
        """Seconds remaining until the next water reminder."""
        now = time.time() if now is None else now
        remaining = max(1, self.water_interval_minutes) * 60.0 - (now - self.last_water_ts)
        return max(0, int(remaining))

    def get_due_reminders(self, now: float | None = None) -> list[CustomReminder]:
        """Returns enabled custom reminders whose due_at <= now."""
        now = time.time() if now is None else now
        return [r for r in self.reminders if r.enabled and r.due_at <= now]

    def add_reminder(
        self,
        title: str,
        kind: str = "interval",
        interval_minutes: int = 60,
        due_at: float | None = None,
    ) -> CustomReminder:
        now = time.time()
        clean_title = title.strip() or "Break reminder"
        clean_interval = max(1, int(interval_minutes))
        if due_at is None:
            due_at = now + clean_interval * 60.0
        reminder = CustomReminder(
            id=uuid.uuid4().hex[:10],
            title=clean_title,
            kind="once" if kind == "once" else "interval",
            interval_minutes=clean_interval,
            due_at=float(due_at),
            enabled=True,
        )
        self.reminders.append(reminder)
        return reminder

    def complete_reminder(self, reminder_id: str, now: float | None = None) -> None:
        """Dismisses/completes a reminder (reschedules intervals, disables one-offs)."""
        now = time.time() if now is None else now
        for r in self.reminders:
            if r.id == reminder_id:
                if r.kind == "interval":
                    r.due_at = now + max(1, r.interval_minutes) * 60.0
                else:
                    r.enabled = False
                break

    def snooze_reminder(self, reminder_id: str, minutes: int = 5, now: float | None = None) -> None:
        """Snoozes a reminder by `minutes` minutes."""
        now = time.time() if now is None else now
        for r in self.reminders:
            if r.id == reminder_id:
                r.due_at = now + max(1, minutes) * 60.0
                r.enabled = True
                break

    def delete_reminder(self, reminder_id: str) -> None:
        self.reminders = [r for r in self.reminders if r.id != reminder_id]

    @property
    def mood(self) -> str:
        if self.thirst < 25:
            return "Thirsty"
        if self.hunger < 25:
            return "Hungry"
        if self.energy < 25:
            return "Sleepy"
        if self.happiness >= 85 and self.hunger >= 60 and self.thirst >= 60:
            return "Ecstatic"
        if self.happiness >= 60:
            return "Happy"
        if self.happiness >= 35:
            return "Content"
        return "Grumpy"

    def to_dict(self) -> dict[str, Any]:
        return {
            "hunger": round(self.hunger, 2),
            "thirst": round(self.thirst, 2),
            "energy": round(self.energy, 2),
            "happiness": round(self.happiness, 2),
            "xp": int(self.xp),
            "level": int(self.level),
            "water_interval_minutes": int(self.water_interval_minutes),
            "last_water_ts": float(self.last_water_ts),
            "sound_enabled": bool(self.sound_enabled),
            "follow_cursor": bool(self.follow_cursor),
            "last_updated_ts": float(self.last_updated_ts),
            "reminders": [asdict(r) for r in self.reminders],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PetState":
        reminders = [CustomReminder.from_dict(r) for r in data.get("reminders", []) if isinstance(r, dict)]
        return cls(
            hunger=clamp_stat(data.get("hunger", 85.0)),
            thirst=clamp_stat(data.get("thirst", 85.0)),
            energy=clamp_stat(data.get("energy", 90.0)),
            happiness=clamp_stat(data.get("happiness", 88.0)),
            xp=max(0, int(data.get("xp", 0))),
            level=max(1, int(data.get("level", 1))),
            water_interval_minutes=max(1, int(data.get("water_interval_minutes", 45))),
            last_water_ts=float(data.get("last_water_ts", time.time())),
            sound_enabled=bool(data.get("sound_enabled", True)),
            follow_cursor=bool(data.get("follow_cursor", True)),
            last_updated_ts=float(data.get("last_updated_ts", time.time())),
            reminders=reminders,
        )


def load_pet_state(path: Path = SAVE_FILE) -> PetState:
    """Loads PetState from JSON, returning a fresh default state if missing/corrupt."""
    if not path.exists():
        state = PetState()
        save_pet_state(state, path)
        return state
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("Invalid save_data root")
        state = PetState.from_dict(raw)
        state.apply_elapsed_decay()
        return state
    except Exception:
        return PetState()


def save_pet_state(state: PetState, path: Path = SAVE_FILE) -> None:
    """Atomically writes PetState to JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state.to_dict(), indent=2), encoding="utf-8")
    tmp.replace(path)
