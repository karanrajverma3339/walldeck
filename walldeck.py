#!/usr/bin/env python3
"""WallDeck: a wallpaper switcher with per-wallpaper image widgets."""
import json
import math
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "walldeck" / "config.json"
SOCKET = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / f"walldeck-{os.getuid()}.sock"
EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
SHAPES = ["rounded", "rect", "square", "circle", "ellipse", "triangle", "diamond",
          "pentagon", "hexagon", "octagon", "star", "heart", "blob"]
USAGE = """usage: walldeck.py                    open the wallpaper picker
       walldeck.py add IMAGE [SHAPE]  add a widget to the current wallpaper
       walldeck.py set IMAGE          set a wallpaper
       walldeck.py daemon             run in the foreground (autostart, debugging)
       walldeck.py quit"""
LOG = CONFIG.parent / "daemon.log"
CORNER = 40    # size of the resize zone in each corner
PAD = 32       # room around a widget for its shadow


def send(message):
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(str(SOCKET))
        s.sendall(json.dumps(message).encode())


def start_daemon():
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("w") as log:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "daemon"],
                         stdout=log, stderr=log, start_new_session=True)


def client(args):
    if args[0] in ("add", "set"):
        if len(args) < 2 or not Path(args[1]).expanduser().is_file():
            sys.exit("give the path of an existing image")
        args[1] = str(Path(args[1]).expanduser().resolve())
    try:
        return send(args)
    except OSError:
        if args[0] == "quit":
            return
    start_daemon()    # not running yet: start it, then try again
    for _ in range(50):
        time.sleep(0.1)
        try:
            return send(args)
        except OSError:
            pass
    sys.exit(f"could not start, see {LOG}")


# Client commands exit here, so they stay fast and never load GTK.
if __name__ == "__main__":
    args = sys.argv[1:] or ["picker"]
    if args[0] not in ("daemon", "picker", "add", "set", "quit"):
        sys.exit(USAGE)
    if args[0] != "daemon":
        client(args)
        sys.exit(0)

# GNOME on Wayland has no layer-shell, so go through XWayland there.
if "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
    os.environ["GDK_BACKEND"] = "x11"

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk

try:
    gi.require_version("GtkLayerShell", "0.1")
    from gi.repository import GtkLayerShell
    LAYER = GtkLayerShell.is_supported()
except (ValueError, ImportError):
    LAYER = False


def load_config():
    data = {"wallpaper_dir": "~/Pictures/Wallpapers", "current": None, "widgets": {}}
    try:
        data.update(json.loads(CONFIG.read_text()))
    except FileNotFoundError:
        pass
    return data


def save_config(data):
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(CONFIG)


def shape_path(cr, shape, w, h, radius):
    cr.new_path()
    cx, cy = w / 2, h / 2
    if shape in ("rect", "square"):
        cr.rectangle(0, 0, w, h)
    elif shape == "rounded":
        r = max(0, min(radius, w / 2, h / 2))
        for x, y, start in ((w - r, r, -90), (w - r, h - r, 0), (r, h - r, 90), (r, r, 180)):
            cr.arc(x, y, r, math.radians(start), math.radians(start + 90))
    elif shape in ("circle", "ellipse"):
        cr.save()
        cr.translate(cx, cy)
        cr.scale(cx, cy)
        cr.arc(0, 0, 1, 0, 2 * math.pi)
        cr.restore()
    elif shape == "heart":
        cr.move_to(cx, h * 0.25)
        cr.curve_to(w * 0.65, -h * 0.05, w * 1.1, h * 0.25, w * 0.9, h * 0.55)
        cr.curve_to(w * 0.78, h * 0.72, w * 0.6, h * 0.85, cx, h)
        cr.curve_to(w * 0.4, h * 0.85, w * 0.22, h * 0.72, w * 0.1, h * 0.55)
        cr.curve_to(-w * 0.1, h * 0.25, w * 0.35, -h * 0.05, cx, h * 0.25)
    else:
        if shape == "blob":
            radii = [1 + 0.1 * math.sin(3 * i * math.pi / 36) - 0.1 for i in range(72)]
        elif shape == "star":
            radii = [1 if i % 2 == 0 else 0.45 for i in range(10)]
        else:
            sides = {"triangle": 3, "diamond": 4, "pentagon": 5, "hexagon": 6, "octagon": 8}[shape]
            radii = [1] * sides
        for i, r in enumerate(radii):
            a = 2 * math.pi * i / len(radii) - math.pi / 2
            cr.line_to(cx + cx * r * math.cos(a), cy + cy * r * math.sin(a))
    cr.close_path()


def cover(cr, pixbuf, w, h):
    """Paint the image so it fills w x h without stretching (centre crop)."""
    scale = max(w / pixbuf.get_width(), h / pixbuf.get_height())
    cr.save()
    cr.translate((w - pixbuf.get_width() * scale) / 2, (h - pixbuf.get_height() * scale) / 2)
    cr.scale(scale, scale)
    Gdk.cairo_set_source_pixbuf(cr, pixbuf, 0, 0)
    cr.paint()
    cr.restore()


def load_image(path, limit):
    try:
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, limit, limit, True)
        return pixbuf.apply_embedded_orientation()
    except GLib.Error as error:
        print(f"cannot load {path}: {error.message}", file=sys.stderr)
        return None


def desktop_window(monitor):
    """A transparent window that sits behind normal windows."""
    win = Gtk.Window()
    win.set_app_paintable(True)
    visual = win.get_screen().get_rgba_visual()
    if visual:
        win.set_visual(visual)
    if LAYER:
        GtkLayerShell.init_for_window(win)
        GtkLayerShell.set_layer(win, GtkLayerShell.Layer.BOTTOM)
        GtkLayerShell.set_monitor(win, monitor)
        GtkLayerShell.set_exclusive_zone(win, -1)
    else:
        win.set_decorated(False)
        win.set_skip_taskbar_hint(True)
        win.set_skip_pager_hint(True)
        win.set_keep_below(True)
        win.set_accept_focus(False)
        win.stick()
    return win


class Widget:
    """One picture: where it is, how it looks and how far its hover effect has got."""

    def __init__(self, spec):
        self.spec = spec
        self.lift, self.target, self.shine = 0.0, 0.0, 1.0
        self.cache_key = None
        self.pixbuf = load_image(spec["image"], 1600)

    def size(self):
        w, h = self.spec["w"], self.spec["h"]
        return (w, w) if self.spec["shape"] in ("square", "circle") else (w, h)

    def contains(self, x, y):
        w, h = self.size()
        return 0 <= x - self.spec["x"] <= w and 0 <= y - self.spec["y"] <= h

    def path(self, cr):
        shape_path(cr, self.spec["shape"], *self.size(), self.spec.get("radius", 28))

    def render_cache(self):
        """Prepare the picture and its shadow once, so moving and hovering stay fast."""
        w, h = self.size()
        key = (w, h, self.spec["shape"], self.spec.get("radius", 28))
        if key == self.cache_key:
            return
        self.cache_key = key
        # A shadow drawn small and stretched back up comes out soft.
        self.shadow = cairo.ImageSurface(cairo.FORMAT_ARGB32, (w + 2 * PAD) // 8 + 1,
                                         (h + 2 * PAD) // 8 + 1)
        cr = cairo.Context(self.shadow)
        cr.scale(1 / 8, 1 / 8)
        cr.translate(PAD, PAD)
        self.path(cr)
        cr.set_source_rgb(0, 0, 0)
        cr.fill()
        self.picture = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        cr = cairo.Context(self.picture)
        if self.pixbuf:
            cover(cr, self.pixbuf, w, h)
        else:
            cr.set_source_rgb(0.4, 0.1, 0.1)
            cr.paint()

    def draw(self, cr):
        self.render_cache()
        w, h = self.size()
        cr.save()
        cr.translate(self.spec["x"], self.spec["y"])
        cr.save()    # shadow, a little deeper on hover
        cr.translate(-PAD, -PAD + 8 + 4 * self.lift)
        cr.scale(8, 8)
        cr.set_source_surface(self.shadow, 0, 0)
        cr.paint_with_alpha(0.32 + 0.16 * self.lift)
        cr.restore()
        self.path(cr)
        cr.clip()
        cr.save()    # the picture zooms inside its shape
        zoom = 1 + 0.08 * self.lift
        cr.translate(w / 2, h / 2)
        cr.scale(zoom, zoom)
        cr.translate(-w / 2, -h / 2)
        cr.set_source_surface(self.picture, 0, 0)
        cr.paint()
        cr.restore()
        if self.shine < 1.0:
            x = -w + 3 * w * self.shine
            light = cairo.LinearGradient(x, 0, x + w * 0.6, h * 0.35)
            for stop, alpha in ((0, 0), (0.5, 0.38), (1, 0)):
                light.add_color_stop_rgba(stop, 1, 1, 1, alpha)
            light.set_extend(cairo.EXTEND_NONE)
            cr.set_source(light)
            cr.paint()
        cr.restore()


class Canvas:
    """One transparent screen-sized window that holds every widget.

    The window never moves, so dragging is just redrawing. Clicks outside the
    widgets pass through it."""

    def __init__(self, app):
        self.app, self.drag, self.hovered, self.timer = app, None, None, None
        self.screen = app.monitor.get_geometry()
        self.win = desktop_window(app.monitor)
        if LAYER:
            GtkLayerShell.set_namespace(self.win, "walldeck")
            for edge in (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.BOTTOM,
                         GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT):
                GtkLayerShell.set_anchor(self.win, edge, True)
        else:
            self.win.set_type_hint(Gdk.WindowTypeHint.UTILITY)
            self.win.set_default_size(self.screen.width, self.screen.height)
            self.win.move(self.screen.x, self.screen.y)
        area = self.area = Gtk.DrawingArea()
        area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                        | Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.SCROLL_MASK
                        | Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        area.connect("draw", self.on_draw)
        area.connect("button-press-event", self.on_press)
        area.connect("button-release-event", self.on_release)
        area.connect("motion-notify-event", self.on_motion)
        area.connect("enter-notify-event", self.on_motion)
        area.connect("scroll-event", self.on_scroll)
        area.connect("leave-notify-event", lambda *_: self.drag or self.set_hovered(None))
        self.win.add(area)
        self.win.realize()

    def refresh(self):
        """Call after widgets are added, removed or changed."""
        if not self.app.widgets:
            self.win.hide()
            return
        region = cairo.Region()
        mask = cairo.ImageSurface(cairo.FORMAT_ARGB32, self.screen.width, self.screen.height)
        cr = cairo.Context(mask)
        for widget in self.app.widgets:
            x, y = widget.spec["x"], widget.spec["y"]
            region.union(cairo.RectangleInt(x, y, *widget.size()))
            cr.save()
            cr.translate(x, y)
            widget.path(cr)
            cr.fill()
            cr.restore()
        self.win.input_shape_combine_region(region)
        if not LAYER and not self.win.get_screen().is_composited():    # no transparency
            self.win.shape_combine_region(Gdk.cairo_region_create_from_surface(mask))
        self.win.show_all()
        self.win.queue_draw()

    def dirty(self, widget):
        w, h = widget.size()
        self.area.queue_draw_area(widget.spec["x"] - PAD, widget.spec["y"] - PAD,
                                  w + 2 * PAD, h + 2 * PAD + 16)

    def on_draw(self, _area, cr):
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        for widget in self.app.widgets:
            widget.draw(cr)

    def widget_at(self, x, y):
        return next((w for w in reversed(self.app.widgets) if w.contains(x, y)), None)

    def set_hovered(self, widget):
        if widget is self.hovered:
            return
        if self.hovered:
            self.hovered.target = 0.0
        self.hovered = widget
        if widget:
            widget.target, widget.shine = 1.0, 0.0    # sweep the light across once
        if self.timer is None:
            self.timer = GLib.timeout_add(16, self.animate)

    def animate(self):
        busy = False
        for widget in self.app.widgets:
            if widget.lift == widget.target and widget.shine >= 1.0:
                continue
            widget.lift += (widget.target - widget.lift) * 0.18    # ease out
            widget.shine = min(1.0, widget.shine + 0.028)
            if abs(widget.lift - widget.target) < 0.005:
                widget.lift = widget.target
            self.dirty(widget)
            busy = True
        if not busy:
            self.timer = None
        return busy

    def corner_at(self, widget, x, y):
        """Which resize corner is at this point: (-1 or 1, -1 or 1), else None."""
        w, h = widget.size()
        x, y = x - widget.spec["x"], y - widget.spec["y"]
        zone = min(CORNER, w // 3, h // 3)
        horizontal = -1 if x < zone else 1 if x > w - zone else 0
        vertical = -1 if y < zone else 1 if y > h - zone else 0
        return (horizontal, vertical) if horizontal and vertical else None

    def set_cursor(self, name):
        self.area.get_window().set_cursor(Gdk.Cursor.new_from_name(self.area.get_display(), name))

    def next_shape(self, widget):
        index = SHAPES.index(widget.spec["shape"])
        widget.spec["shape"] = SHAPES[(index + 1) % len(SHAPES)]
        self.app.save()
        self.refresh()

    def on_press(self, _area, event):
        widget = self.widget_at(event.x, event.y)
        if not widget or event.type != Gdk.EventType.BUTTON_PRESS:
            return
        if event.button == 1:
            corner = self.corner_at(widget, event.x, event.y)
            start = (widget.spec["x"], widget.spec["y"], *widget.size())
            self.drag = (widget, corner, (event.x, event.y), start)
            widget.shine = 1.0
            if corner is None:
                self.set_cursor("grabbing")
        elif event.button == 2:
            self.app.remove(widget)
        elif event.button == 3:
            self.next_shape(widget)

    def on_motion(self, _area, event):
        if not self.drag:
            widget = self.widget_at(event.x, event.y)
            self.set_hovered(widget)
            names = {(-1, -1): "nw-resize", (1, -1): "ne-resize",
                     (-1, 1): "sw-resize", (1, 1): "se-resize"}
            corner = self.corner_at(widget, event.x, event.y) if widget else None
            self.set_cursor(names.get(corner, "grab" if widget else "default"))
            return
        widget, corner, (px, py), (x, y, w, h) = self.drag
        dx, dy = event.x - px, event.y - py
        self.dirty(widget)    # where it was
        if corner is None:
            widget.spec["x"], widget.spec["y"] = max(0, round(x + dx)), max(0, round(y + dy))
        else:
            sx, sy = corner
            new_w, new_h = max(80, round(w + sx * dx)), max(80, round(h + sy * dy))
            if widget.spec["shape"] in ("square", "circle"):
                new_w = new_h = max(new_w, new_h)
            # The opposite corner stays where it is.
            widget.spec["w"], widget.spec["h"] = new_w, new_h
            widget.spec["x"] = x if sx > 0 else max(0, x + w - new_w)
            widget.spec["y"] = y if sy > 0 else max(0, y + h - new_h)
        if not LAYER and not self.win.get_screen().is_composited():
            self.refresh()
        self.dirty(widget)    # where it is now

    def on_release(self, _area, _event):
        if self.drag:
            self.drag = None
            self.app.save()
            self.refresh()

    def on_scroll(self, _area, event):
        widget = self.widget_at(event.x, event.y)
        if not widget or event.direction not in (Gdk.ScrollDirection.UP, Gdk.ScrollDirection.DOWN):
            return
        step = 1 if event.direction == Gdk.ScrollDirection.UP else -1
        if event.state & Gdk.ModifierType.CONTROL_MASK:    # corner radius
            widget.spec["radius"] = max(0, widget.spec.get("radius", 28) + step * 6)
            self.app.save()
            self.refresh()


class App:
    def __init__(self):
        self.data = load_config()
        display = Gdk.Display.get_default()
        self.monitor = display.get_primary_monitor() or display.get_monitor(0)
        self.widgets, self.backgrounds, self.picker = [], [], None
        self.canvas = Canvas(self)
        self.desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
        self.apply_wallpaper()

    def save(self):
        save_config(self.data)

    def specs(self):
        return self.data["widgets"].setdefault(self.data["current"] or "", [])

    def apply_wallpaper(self):
        path = self.data["current"]
        if path and Path(path).is_file():
            self.draw_wallpaper(path)
        self.canvas.drag = self.canvas.hovered = None
        self.widgets = [Widget(spec) for spec in self.specs()]
        self.canvas.refresh()

    def draw_wallpaper(self, path):
        # GNOME and KDE paint their own desktop, so ask them to change it.
        if "GNOME" in self.desktop and shutil.which("gsettings"):
            for key in ("picture-uri", "picture-uri-dark"):
                subprocess.run(["gsettings", "set", "org.gnome.desktop.background", key, Path(path).as_uri()])
            return
        if "KDE" in self.desktop and shutil.which("plasma-apply-wallpaperimage"):
            subprocess.run(["plasma-apply-wallpaperimage", path])
            return
        if not self.backgrounds:
            display = Gdk.Display.get_default()
            for i in range(display.get_n_monitors()):
                self.backgrounds.append(self.make_background(display.get_monitor(i)))
        for bg in self.backgrounds:
            bg["pixbuf"] = load_image(path, 3840)
            bg["win"].queue_draw()

    def make_background(self, monitor):
        area, geo = Gtk.DrawingArea(), monitor.get_geometry()
        win = desktop_window(monitor)
        if LAYER:    # below the widgets, which live on the BOTTOM layer
            GtkLayerShell.set_layer(win, GtkLayerShell.Layer.BACKGROUND)
        bg = {"win": win, "pixbuf": None}
        if LAYER:
            for edge in (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.BOTTOM,
                         GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT):
                GtkLayerShell.set_anchor(win, edge, True)
        else:
            win.set_type_hint(Gdk.WindowTypeHint.DESKTOP)
            win.set_default_size(geo.width, geo.height)
            win.move(geo.x, geo.y)

        def draw(_area, cr):
            if bg["pixbuf"]:
                cover(cr, bg["pixbuf"], area.get_allocated_width(), area.get_allocated_height())

        area.connect("draw", draw)
        win.add(area)
        win.show_all()
        return bg

    def set_wallpaper(self, path):
        self.data["current"] = path
        self.apply_wallpaper()
        self.save()

    def add(self, image, shape="rounded"):
        if shape not in SHAPES:
            print(f"unknown shape '{shape}', choose from: {', '.join(SHAPES)}", file=sys.stderr)
            return
        offset = 40 * len(self.specs())
        spec = {"image": image, "shape": shape, "x": 100 + offset, "y": 100 + offset,
                "w": 320, "h": 220, "radius": 28}
        self.specs().append(spec)
        self.widgets.append(Widget(spec))
        self.save()
        self.canvas.refresh()

    def remove(self, widget):
        self.specs().remove(widget.spec)
        self.widgets.remove(widget)
        self.canvas.hovered = None
        self.save()
        self.canvas.refresh()

    def choose_widget_image(self):
        dialog = Gtk.FileChooserDialog(title="choose the picture for the widgets",
                                       action=Gtk.FileChooserAction.OPEN)
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Add", Gtk.ResponseType.OK)
        images = Gtk.FileFilter()
        images.add_pixbuf_formats()
        dialog.set_filter(images)
        dialog.set_current_folder(str(Path.home() / "Pictures"))

        def done(_dialog, response):
            path = dialog.get_filename()
            dialog.destroy()
            if response == Gtk.ResponseType.OK and path:
                self.add(path)

        dialog.connect("response", done)
        dialog.show_all()

    def open_picker(self):
        if self.picker:    # pressing the shortcut again closes it
            self.picker.destroy()
            return
        folder = Path(self.data["wallpaper_dir"]).expanduser()
        folder.mkdir(parents=True, exist_ok=True)
        win = Gtk.Window(title="WallDeck")
        win.set_default_size(960, 560)
        win.set_size_request(960, 560)
        if LAYER:
            GtkLayerShell.init_for_window(win)
            GtkLayerShell.set_layer(win, GtkLayerShell.Layer.OVERLAY)
            GtkLayerShell.set_keyboard_mode(win, GtkLayerShell.KeyboardMode.EXCLUSIVE)
        else:
            win.set_position(Gtk.WindowPosition.CENTER)
            win.set_keep_above(True)
        flow = Gtk.FlowBox(max_children_per_line=4, min_children_per_line=4,
                           valign=Gtk.Align.START, activate_on_single_click=True)
        paths = sorted(p for p in folder.iterdir() if p.suffix.lower() in EXTS)
        for path in paths:
            pixbuf = load_image(str(path), 220)
            if pixbuf:
                image = Gtk.Image.new_from_pixbuf(pixbuf)
                image.path = str(path)
                flow.add(image)
        if not flow.get_children():
            flow.add(Gtk.Label(label=f"Put some images in {folder}"))

        def chosen(_flow, child):
            path = getattr(child.get_child(), "path", None)
            win.destroy()
            if path:
                self.set_wallpaper(path)

        def key(_win, event):
            if event.keyval == Gdk.KEY_Escape:
                win.destroy()

        flow.connect("child-activated", chosen)
        win.connect("key-press-event", key)
        win.connect("destroy", lambda *_: setattr(self, "picker", None))
        scroll = Gtk.ScrolledWindow()
        scroll.add(flow)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.pack_start(scroll, True, True, 0)
        if self.data["current"]:
            button = Gtk.Button(label="+ Add widget")

            def add_widget(_button):
                win.destroy()
                self.choose_widget_image()

            button.connect("clicked", add_widget)
            box.pack_start(button, False, False, 0)
        win.add(box)
        self.picker = win
        win.show_all()
        win.present()
        if flow.get_children():
            flow.get_children()[0].grab_focus()

    def handle(self, message):
        command, *rest = message
        if command == "picker":
            self.open_picker()
        elif command == "add":
            self.add(*rest[:2])
        elif command == "set":
            self.set_wallpaper(rest[0])
        elif command == "quit":
            Gtk.main_quit()


def main():
    try:
        send(["ping"])
        sys.exit("daemon is already running")
    except OSError:
        SOCKET.unlink(missing_ok=True)
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(SOCKET))
    server.listen()
    app = App()

    def incoming(*_):
        conn, _addr = server.accept()
        with conn:
            conn.settimeout(1)
            try:
                app.handle(json.loads(conn.makefile("rb").read()))
            except Exception as error:    # one bad command must not stop the daemon
                print(f"command failed: {error}", file=sys.stderr)
        return True

    GLib.io_add_watch(server.fileno(), GLib.IO_IN, incoming)
    try:
        Gtk.main()
    except KeyboardInterrupt:
        pass
    finally:
        SOCKET.unlink(missing_ok=True)


if __name__ == "__main__":
    main()