# WallDeck

A lightweight wallpaper switcher for Linux with **image widgets that belong to each wallpaper**, inspired by macOS desktop widgets. Change the wallpaper and its widgets change with it.

![WallDeck desktop](screenshots/desktop.png)

## Features

- Visual wallpaper picker
- A separate widget layout for every wallpaper, saved automatically
- 13 shapes: `rounded`, `rect`, `square`, `circle`, `ellipse`, `triangle`, `diamond`, `pentagon`, `hexagon`, `octagon`, `star`, `heart`, `blob`
- Drag to move, drag a corner to resize
- Adjustable corner radius
- Soft shadow, with zoom and shine on hover
- A single Python file

## Requirements

Python 3.8+, GTK 3, PyGObject, pycairo and (for Wayland) gtk-layer-shell.

**Arch and Arch based**

```bash
sudo pacman -S --needed python-gobject python-cairo gtk3 gtk-layer-shell
```

**Debian / Ubuntu**

```bash
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-gtklayershell-0.1
```

**Fedora**

```bash
sudo dnf install python3-gobject python3-cairo gtk3 gtk-layer-shell
```

For `.webp` images you may also need your distro's `webp-pixbuf-loader` package.

## Installation

```bash
git clone https://github.com/karanrajverma3339/wall-deck.git ~/walldeck
mkdir -p ~/Pictures/Wallpapers
```

Copy some wallpapers into `~/Pictures/Wallpapers`, then run:

```bash
python3 ~/walldeck/walldeck.py
```

The background process starts automatically and the picker opens.

## Usage

| Command | What it does |
|---|---|
| `walldeck.py` | Open or close the picker |
| `walldeck.py add IMAGE [SHAPE]` | Add a widget to the current wallpaper |
| `walldeck.py set IMAGE` | Set a wallpaper |
| `walldeck.py daemon` | Run in the foreground (autostart, debugging) |
| `walldeck.py quit` | Stop WallDeck |

Run each with `python3`. You can also add a widget with the **+ Add widget** button in the picker (shown once a wallpaper is set).

### Mouse controls

| Action | Result |
|---|---|
| Hover | Zoom and shine |
| Drag from the middle | Move |
| Drag from a corner | Resize |
| Right click | Next shape |
| Ctrl + scroll (`rounded`) | Change corner radius |
| Middle click | Delete the widget |

## Hyprland keybind

The examples assume the repo is in `~/walldeck`. If `SUPER + W` is already in use (as on Ryoku), these lines replace that binding.

`hyprland.conf`:

```ini
unbind = SUPER, W
bind = SUPER, W, exec, python3 ~/walldeck/walldeck.py
exec-once = python3 ~/walldeck/walldeck.py daemon
```

`hyprland.lua`:

```lua
hl.unbind("SUPER + W")
hl.bind("SUPER + W", hl.dsp.exec_cmd("python3 ~/walldeck/walldeck.py"))
hl.on("hyprland.start", function()
    hl.exec_cmd("python3 ~/walldeck/walldeck.py daemon")
end)
```

## How it works

```
walldeck.py (command) ──► Unix socket ──► daemon
                                           ├── wallpaper layer (all monitors)
                                           ├── widget layer (one transparent window)
                                           ├── picker
                                           └── config.json
```

- **Command and daemon:** a command sends a short JSON message to the running daemon, starting it first if needed.
- **Layers:** on Wayland compositors with `layer-shell`, the wallpaper sits on the background layer and the widgets just above it, below normal windows.
- **Widgets:** all widgets are drawn with Cairo on one transparent window. Clicks outside them pass through.
- **Saving:** layouts are stored per wallpaper path in `~/.config/walldeck/config.json`. To use a different wallpaper folder, edit `wallpaper_dir` there while WallDeck is stopped.
- **GNOME and KDE:** the wallpaper is set through the desktop's own tools.

## Compatibility

| Environment | Status |
|---|---|
| Hyprland | Used on Ryoku Linux |
| Sway | Tested in a headless session |
| X11 | Tested in a virtual display without a window manager |
| KDE Plasma | Untested |
| GNOME | Untested (uses XWayland on Wayland) |

## Known limitations

- Widgets appear only on the primary monitor
- Restart WallDeck after connecting or disconnecting a monitor
- Widgets show still images only
- Renaming or moving a wallpaper file loses the link to its widgets

## Troubleshooting

If WallDeck was started by a command, check `~/.config/walldeck/daemon.log`. To see errors live:

```bash
python3 walldeck.py quit
python3 walldeck.py daemon
```

## Roadmap

- Snap and alignment guides
- Wallpaper crossfade
- Slideshow, clock and calendar widgets
- Multi-monitor widgets
