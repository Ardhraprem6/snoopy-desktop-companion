# 🐾 Snoopy Desktop Companion (Windows 11)

An interactive, transparent floating desktop Tamagotchi built with Python and PyQt6. Snoopy runs silently in your Windows System Tray and pops onto any active screen on demand—or automatically when it's time to drink water or take a break.

## ✨ Features

- **On-Demand Pop-Up & System Tray Mode:** Runs quietly in the background without cluttering your screen; summon or hide Snoopy anytime from the Windows taskbar/tray or via global shortcut (`Ctrl + Alt + S`).
- **Cursor Tracking & Desktop Physics:** Walks left and right along your Windows taskbar following your mouse cursor, reacts to petting (left-click with floating hearts & XP), and falls with gravity if picked up and dropped.
- **Interactive Drag-and-Throw Fetch:** Spawn a bouncy ball on the taskbar, lift it with your mouse, and fling it to either side of your screen for Snoopy to chase and retrieve.
- **Tamagotchi Care & Props:**
  - Feed Snoopy, give water, and level up (`save_data.json` persistence).
  - **Sleep Mode:** Classic floor belly-flop nap with animated floating `Zzz` particles.
  - **Props:** Hold a swaying pink flower or a bunch of animated floating colorful balloons.
- **Peanuts Music Jukebox:** Play synthesized Peanuts-inspired melodies (*Linus & Lucy*, *Skating*, *Joe Cool*) while Snoopy dances with floating musical notes (`♪ ♫`).
- **Hydration & Custom Task Reminders:** Non-focus-stealing comic speech bubbles with an audible Snoopy chime/bark alert, configurable in hours and minutes.
- **System Load Awareness:** Monitors live CPU/RAM usage via `psutil` and triggers a sweating animation when your laptop is under heavy load (>80%).

## 🛠️ Tech Stack

- **Language:** Python 3
- **GUI & Overlay:** PyQt6 (`FramelessWindowHint`, `WindowStaysOnTopHint`, `WA_TranslucentBackground`, `QSystemTrayIcon`)
- **Graphics & Audio Synthesis:** Pillow (`PIL`), `wave`, `winsound`
- **System & Input:** `psutil`, `pynput`

## 🚀 Getting Started

1. **Clone the repository:**
   ```bash
   git clone [https://github.com/YOUR_USERNAME/snoopy-desktop-companion.git](https://github.com/YOUR_USERNAME/snoopy-desktop-companion.git)
   cd snoopy-desktop-companion
