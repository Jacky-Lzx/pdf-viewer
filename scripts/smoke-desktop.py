#!/usr/bin/env python3
"""Exercise the real Linux desktop app. Run under xvfb-run, with libXtst installed."""
import ctypes
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time


def wait_for(predicate, description, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError(f"Timed out: {description}")


def assert_stays(predicate, description, duration=0.3):
    """Observe an invariant throughout an interval, including transient failures."""
    deadline = time.monotonic() + duration
    while True:
        assert predicate(), description
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.05, remaining))


class ScreenFrame:
    """One immutable X11 image; all locator probes read the same frame."""
    def __init__(self, x11, image, bounds):
        self.x11, self.image, self.bounds = x11, image, bounds

    def pixel(self, position):
        if self.image is None:
            raise RuntimeError("Screen frame has been released")
        left, top, width, height = self.bounds
        x, y = position
        if not (left <= x < left + width and top <= y < top + height):
            raise ValueError(f"Pixel {position} is outside captured bounds {self.bounds}")
        color = self.x11.XGetPixel(self.image, x - left, y - top)
        return ((color >> 16) & 255, (color >> 8) & 255, color & 255)

    def bands(self, xs, predicate, min_height=1, max_height=None):
        """Find contiguous vertical bands shared by the supplied probe columns."""
        xs = tuple(xs)
        if not xs:
            raise ValueError("A band locator needs at least one probe column")
        _, top, _, height = self.bounds
        start = None
        bands = []
        for y in range(top, top + height + 1):
            matches = y < top + height and all(predicate(self.pixel((x, y))) for x in xs)
            if matches and start is None:
                start = y
            elif not matches and start is not None:
                if y - start >= min_height and (max_height is None or y - start <= max_height):
                    bands.append((start, y))
                start = None
        return bands

    def colors(self):
        left, top, width, height = self.bounds
        return tuple(self.pixel((x, y)) for y in range(top, top + height)
                     for x in range(left, left + width))


class WindowAttributes(ctypes.Structure):
    _fields_ = [
        (name, ctypes.c_int) for name in ("x", "y", "width", "height", "border_width", "depth")
    ] + [
        ("visual", ctypes.c_void_p), ("root", ctypes.c_ulong),
        ("window_class", ctypes.c_int), ("bit_gravity", ctypes.c_int),
        ("win_gravity", ctypes.c_int), ("backing_store", ctypes.c_int),
        ("backing_planes", ctypes.c_ulong), ("backing_pixel", ctypes.c_ulong),
        ("save_under", ctypes.c_int), ("colormap", ctypes.c_ulong),
        ("map_installed", ctypes.c_int), ("map_state", ctypes.c_int),
        ("all_event_masks", ctypes.c_long), ("your_event_mask", ctypes.c_long),
        ("do_not_propagate_mask", ctypes.c_long), ("override_redirect", ctypes.c_int),
        ("screen", ctypes.c_void_p),
    ]


class Keyboard:
    def __init__(self):
        self.x11 = ctypes.CDLL("libX11.so.6")
        self.xtst = ctypes.CDLL("libXtst.so.6")
        self.x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self.x11.XOpenDisplay.restype = ctypes.c_void_p
        self.display = self.x11.XOpenDisplay(None)
        if not self.display:
            raise RuntimeError("No X11 display. Run with python3 scripts/with-xvfb.py COMMAND.")
        self.x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        self.x11.XDefaultRootWindow.restype = ctypes.c_ulong
        self.x11.XQueryTree.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)), ctypes.POINTER(ctypes.c_uint)]
        self.x11.XFetchName.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_char_p)]
        self.x11.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(WindowAttributes)]
        self.x11.XSetInputFocus.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        self.x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.x11.XKeysymToKeycode.restype = ctypes.c_uint
        self.x11.XFlush.argtypes = [ctypes.c_void_p]
        self.x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.x11.XResizeWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_uint, ctypes.c_uint]
        self.x11.XGetImage.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_int]
        self.x11.XGetImage.restype = ctypes.c_void_p
        self.x11.XGetPixel.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
        self.x11.XGetPixel.restype = ctypes.c_ulong
        self.x11.XDestroyImage.argtypes = [ctypes.c_void_p]
        self.x11.XCreateGC.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
        self.x11.XCreateGC.restype = ctypes.c_void_p
        self.x11.XFreeGC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self.x11.XSetForeground.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
        self.x11.XFillRectangle.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p,
                                          ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint]
        self.x11.XClearArea.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_uint, ctypes.c_uint, ctypes.c_int]
        self.x11.XFree.argtypes = [ctypes.c_void_p]
        self.x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        self.xtst.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]

    def focus(self, title="pagewing-smoke.pdf"):
        root, parent = ctypes.c_ulong(), ctypes.c_ulong()
        children, count = ctypes.POINTER(ctypes.c_ulong)(), ctypes.c_uint()
        self.x11.XQueryTree(self.display, self.x11.XDefaultRootWindow(self.display), ctypes.byref(root), ctypes.byref(parent), ctypes.byref(children), ctypes.byref(count))
        found = None
        try:
            for i in range(count.value):
                name = ctypes.c_char_p()
                if self.x11.XFetchName(self.display, children[i], ctypes.byref(name)) and name.value:
                    if title.encode("utf-8") in name.value:
                        attributes = WindowAttributes()
                        if self.x11.XGetWindowAttributes(self.display, children[i], ctypes.byref(attributes)) and attributes.map_state == 2:
                            found = children[i]
                    self.x11.XFree(name)
        finally:
            if children:
                self.x11.XFree(children)
        if found:
            self.x11.XSetInputFocus(self.display, found, 1, 0)
            self.x11.XFlush(self.display)
        return found

    def key(self, symbol, shift=False, ctrl=False, delay=0.08, alt=False):
        if isinstance(symbol, str):
            symbol = ord(symbol)
        shift_code = self.x11.XKeysymToKeycode(self.display, 0xFFE1)
        ctrl_code = self.x11.XKeysymToKeycode(self.display, 0xFFE3)
        alt_code = self.x11.XKeysymToKeycode(self.display, 0xFFE9)
        code = self.x11.XKeysymToKeycode(self.display, symbol)
        if ctrl:
            self.xtst.XTestFakeKeyEvent(self.display, ctrl_code, 1, 0)
        if alt:
            self.xtst.XTestFakeKeyEvent(self.display, alt_code, 1, 0)
        if shift:
            self.xtst.XTestFakeKeyEvent(self.display, shift_code, 1, 0)
        self.xtst.XTestFakeKeyEvent(self.display, code, 1, 0)
        self.xtst.XTestFakeKeyEvent(self.display, code, 0, 0)
        if shift:
            self.xtst.XTestFakeKeyEvent(self.display, shift_code, 0, 0)
        if ctrl:
            self.xtst.XTestFakeKeyEvent(self.display, ctrl_code, 0, 0)
        if alt:
            self.xtst.XTestFakeKeyEvent(self.display, alt_code, 0, 0)
        self.x11.XFlush(self.display)
        time.sleep(delay)

    def click(self, position, button=1):
        self.xtst.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
        self.xtst.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        self.xtst.XTestFakeMotionEvent(self.display, -1, *position, 0)
        self.xtst.XTestFakeButtonEvent(self.display, button, 1, 0)
        self.xtst.XTestFakeButtonEvent(self.display, button, 0, 0)
        self.x11.XFlush(self.display)
        time.sleep(0.15)

    def park_pointer(self):
        """Keep hover tooltips out of visual locators on the isolated display."""
        attributes = WindowAttributes()
        root = self.x11.XDefaultRootWindow(self.display)
        if not self.x11.XGetWindowAttributes(self.display, root, ctypes.byref(attributes)):
            raise RuntimeError("Cannot read the test display's geometry")
        self.xtst.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
        self.xtst.XTestFakeMotionEvent(self.display, -1, attributes.width - 1, attributes.height - 1, 0)
        self.x11.XFlush(self.display)

    def drag(self, start, end):
        self.xtst.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
        self.xtst.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        self.xtst.XTestFakeMotionEvent(self.display, -1, *start, 0)
        self.xtst.XTestFakeButtonEvent(self.display, 1, 1, 0)
        self.x11.XFlush(self.display)
        time.sleep(0.1)
        for step in range(1, 11):
            x, y = [round(a + (b - a) * step / 10) for a, b in zip(start, end)]
            self.xtst.XTestFakeMotionEvent(self.display, -1, x, y, 0)
            self.x11.XFlush(self.display)
            time.sleep(0.03)
        self.xtst.XTestFakeButtonEvent(self.display, 1, 0, 0)
        self.x11.XFlush(self.display)
        time.sleep(0.1)

    def wheel(self, position, ctrl=False, down=False, steps=1, alt=False):
        self.xtst.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
        self.xtst.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        ctrl_code = self.x11.XKeysymToKeycode(self.display, 0xFFE3)
        alt_code = self.x11.XKeysymToKeycode(self.display, 0xFFE9)
        self.xtst.XTestFakeMotionEvent(self.display, -1, *position, 0)
        if ctrl:
            self.xtst.XTestFakeKeyEvent(self.display, ctrl_code, 1, 0)
        if alt:
            self.xtst.XTestFakeKeyEvent(self.display, alt_code, 1, 0)
        button = 5 if down else 4
        for _ in range(steps):
            self.xtst.XTestFakeButtonEvent(self.display, button, 1, 0)
            self.xtst.XTestFakeButtonEvent(self.display, button, 0, 0)
        if ctrl:
            self.xtst.XTestFakeKeyEvent(self.display, ctrl_code, 0, 0)
        if alt:
            self.xtst.XTestFakeKeyEvent(self.display, alt_code, 0, 0)
        self.x11.XFlush(self.display)
        time.sleep(0.2)

    def pixel(self, position):
        with self.frame((*position, 1, 1)) as frame:
            return frame.pixel(position)

    @contextmanager
    def frame(self, bounds):
        """Capture a root-relative (left, top, width, height) region once."""
        if bounds[2] <= 0 or bounds[3] <= 0:
            raise ValueError(f"Empty capture bounds: {bounds}")
        image = self.x11.XGetImage(self.display, self.x11.XDefaultRootWindow(self.display), *bounds, ctypes.c_ulong(-1).value, 2)
        if not image:
            raise RuntimeError(f"Cannot read desktop pixels in {bounds}")
        frame = ScreenFrame(self.x11, image, bounds)
        try:
            yield frame
        finally:
            frame.image = None
            self.x11.XDestroyImage(image)

    def resize(self, window, width, height):
        """Wait for X11 geometry; callers still wait for the relevant UI state."""
        self.x11.XResizeWindow(self.display, window, width, height)
        self.x11.XSync(self.display, False)

        wait_for(lambda: self.size(window) == (width, height), f"window resized to {width}x{height}")

    def size(self, window):
        attributes = WindowAttributes()
        if not self.x11.XGetWindowAttributes(self.display, window, ctypes.byref(attributes)):
            raise RuntimeError("Cannot read the test window's geometry")
        return attributes.width, attributes.height

    def resize_reader(self, window, width, height):
        """Resize a reader with visible controls and wait for its footer to repaint.

        Invalidate the unchanged NORMAL label and request an Expose event after
        ConfigureNotify. Its restoration acknowledges client paint, including
        width-only resizes where the label would otherwise stay in place.
        """
        def footer(at_height):
            with self.frame((8, at_height - 28, 48, 20)) as frame:
                colors = frame.colors()
                return colors if len(set(colors)) > 1 else None

        previous = wait_for(lambda: footer(self.size(window)[1]), "visible reader status label")
        self.resize(window, width, height)
        gc = self.x11.XCreateGC(self.display, window, 0, None)
        try:
            # Fill explicitly: a GL window may have no X11 background to clear.
            self.x11.XSetForeground(self.display, gc, 0)
            self.x11.XFillRectangle(self.display, window, gc, 8, height - 28, 48, 20)
            self.x11.XClearArea(self.display, window, 8, height - 28, 48, 20, True)
            self.x11.XSync(self.display, False)
        finally:
            self.x11.XFreeGC(self.display, gc)
        wait_for(lambda: footer(height) == previous, "reader status label repainted after resizing")

    def input_position(self, bounds):
        """Find a text field's filled band in a region covering its right end and margin."""
        left, top, width, height = bounds
        probe = left + width - 20
        with self.frame(bounds) as frame:
            background = frame.pixel((left + width - 1, top))
            bands = frame.bands([probe], lambda color: color != background,
                                min_height=14, max_height=28)
            if bands:
                first, end = bands[0]
                return probe, (first + end - 1) // 2
        return None

    def focus_input(self, bounds, description):
        point = wait_for(lambda: self.input_position(bounds), description)
        self.click(point)

        def focused():
            with self.frame(bounds) as frame:
                x, y = point
                for row in range(max(bounds[1], y - 14), min(bounds[1] + bounds[3], y + 15)):
                    red, green, blue = frame.pixel((x, row))
                    if green > red + 8 and green > blue + 6:
                        return True
            return False

        wait_for(focused, f"{description} receives keyboard focus")
        return point

    def clipboard(self):
        x11 = self.x11
        x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        x11.XInternAtom.restype = ctypes.c_ulong
        x11.XCreateSimpleWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_ulong]
        x11.XCreateSimpleWindow.restype = ctypes.c_ulong
        x11.XConvertSelection.argtypes = [ctypes.c_void_p] + [ctypes.c_ulong] * 5
        x11.XGetSelectionOwner.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XGetSelectionOwner.restype = ctypes.c_ulong
        x11.XGetWindowProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long, ctypes.c_int, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_void_p)]
        x11.XDestroyWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        window = x11.XCreateSimpleWindow(self.display, x11.XDefaultRootWindow(self.display), 0, 0, 1, 1, 0, 0, 0)
        atom = lambda name: x11.XInternAtom(self.display, name, 0)
        property_atom = atom(b"PAGEWING_SMOKE_CLIPBOARD")
        try:
            clipboard = atom(b"CLIPBOARD")
            # A burst can reach this client before the reader has copied text.
            # Converting an unowned selection fails once; it is never retried
            # automatically when the application claims the clipboard later.
            wait_for(lambda: x11.XGetSelectionOwner(self.display, clipboard), "clipboard owner")
            x11.XConvertSelection(self.display, clipboard, atom(b"UTF8_STRING"), property_atom, window, 0)
            x11.XFlush(self.display)
            def read():
                actual, count, remaining = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_ulong()
                format_bits, data = ctypes.c_int(), ctypes.c_void_p()
                x11.XGetWindowProperty(self.display, window, property_atom, 0, 65536, 0, 0, ctypes.byref(actual), ctypes.byref(format_bits), ctypes.byref(count), ctypes.byref(remaining), ctypes.byref(data))
                try:
                    if actual.value and format_bits.value == 8 and data.value:
                        return ctypes.string_at(data, count.value).decode("utf-8")
                finally:
                    if data.value:
                        x11.XFree(data)
                return None
            return wait_for(read, "selected text in clipboard")
        finally:
            x11.XDestroyWindow(self.display, window)


def run(binary):
    with tempfile.TemporaryDirectory(prefix="pagewing-smoke-") as directory:
        root = Path(directory)
        fixture = Path(__file__).resolve().parent.parent / "assets/pagewing-guide.pdf"
        document = root / "阅读指南-pagewing-smoke.pdf"
        shutil.copyfile(fixture, document)
        environment = dict(os.environ, XDG_CONFIG_HOME=str(root / "config"), XDG_DATA_HOME=str(root / "data"), LIBGL_ALWAYS_SOFTWARE="1")
        config_path = root / "config/pagewing/library.json"
        keyboard = Keyboard()
        log = open(root / "application.log", "w+")
        application = None

        def saved(predicate):
            try:
                config = json.loads(config_path.read_text())
                return predicate(config, config["recent"][0])
            except (OSError, ValueError, KeyError, IndexError):
                return False

        def expect(predicate, description):
            wait_for(lambda: saved(predicate), description)

        def launch():
            process = subprocess.Popen([str(binary), str(document)], env=environment, stdout=log, stderr=log)
            def ready():
                status = process.poll()
                if status is not None:
                    raise AssertionError(f"Reader exited before its window appeared: {status}")
                return keyboard.focus()

            try:
                # This is the shard's first GUI launch. Allow cold software-GL
                # initialization on a busy runner more time than UI actions.
                wait_for(ready, "reader window", timeout=60)
            except BaseException:
                # The caller cannot own the process until launch returns.
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                raise
            return process

        try:
            application = launch()
            expect(lambda _, book: book["page"] == 0, "initial page")
            keyboard.key("v"); time.sleep(0.3)
            keyboard.drag((374, 290), (570, 290)); keyboard.key("y")
            selected = keyboard.clipboard()
            assert selected == "A native PDF reader, written in Rust.", repr(selected)
            keyboard.key("r"); time.sleep(0.3)
            keyboard.drag((768, 135), (768, 424)); keyboard.key("c", ctrl=True)
            selected = keyboard.clipboard()
            assert selected == "A native PDF reader, written in Rust.", repr(selected)
            keyboard.key(0xFF1B); keyboard.key("r", shift=True)
            keyboard.key("+", shift=True)
            expect(lambda _, book: 0.49 < book["offset"][1] < 0.51, "keyboard zoom preserves the reading center")
            keyboard.key("p")
            keyboard.wheel((590, 650), alt=True)
            expect(lambda _, book: 0.80 < book["offset"][1] < 0.86, "Alt+wheel zoom preserves the pointer position")
            keyboard.key("p")
            keyboard.key("w")
            for _ in range(8): keyboard.key("+", shift=True, delay=0.015)
            for letter in "jjjkkkjjk": keyboard.key("]" if letter == "j" else "[", delay=0.015)
            keyboard.key("g"); keyboard.key("g"); keyboard.key("p")
            expect(lambda _, book: book["page"] == 0 and book["fit"] == "Page", "rapid zoom and page changes settle on the latest view")
            keyboard.key("f"); keyboard.key("a")
            expect(lambda _, book: book["page"] == 1, "keyboard link hints")
            keyboard.key("g"); keyboard.key("g")
            expect(lambda _, book: book["page"] == 0, "return from internal link")
            keyboard.key("3"); keyboard.key("]")
            expect(lambda _, book: book["page"] == 3, "counted bracket page navigation")
            keyboard.key("2"); keyboard.key("[")
            expect(lambda _, book: book["page"] == 1, "counted backward page navigation")
            keyboard.key("2"); keyboard.key("j", shift=True)
            expect(lambda _, book: book["page"] == 3, "counted J page navigation")
            keyboard.key("h", shift=True)
            expect(lambda _, book: book["page"] == 1, "H restores the previous view")
            keyboard.key("l", shift=True)
            expect(lambda _, book: book["page"] == 3, "L restores the next view")
            keyboard.key("k", shift=True)
            expect(lambda _, book: book["page"] == 2, "K turns back one page")
            keyboard.key(0xFF55)
            expect(lambda _, book: book["page"] == 1, "PageUp turns back one page")
            keyboard.key("g"); keyboard.key("g")
            keyboard.key(":", shift=True); keyboard.key("i"); keyboard.key("i"); keyboard.key(0xFF0D)
            expect(lambda _, book: book["page"] == 1, "Roman PDF page label")
            keyboard.key(":", shift=True); keyboard.key("="); keyboard.key("1"); keyboard.key(0xFF0D)
            expect(lambda _, book: book["page"] == 2, "explicit numeric PDF label")
            keyboard.key(":", shift=True); keyboard.key("a", shift=True); keyboard.key("-"); keyboard.key("2"); keyboard.key(0xFF0D)
            expect(lambda _, book: book["page"] == 5, "prefixed PDF page label")
            keyboard.key("3"); keyboard.key("g", shift=True)
            expect(lambda _, book: book["page"] == 2, "3G navigation")
            keyboard.key("b")
            expect(lambda _, book: 2 in book["bookmarks"], "saved bookmark")
            keyboard.key("2"); keyboard.key("p"); keyboard.key("j", shift=True)
            expect(lambda _, book: book["page"] == 3, "non-movement commands discard their count prefix")
            keyboard.key(0xFF55)
            keyboard.key("w"); keyboard.key("+", shift=True)
            keyboard.key("5"); keyboard.key("h")
            keyboard.key("2"); keyboard.key("l")
            expect(lambda _, book: 0.50 < book["offset"][0] < 0.56, "counted horizontal scrolling")
            keyboard.key("1"); keyboard.key("0"); keyboard.key("0"); keyboard.key("k")
            keyboard.key("2"); keyboard.key(0x20)
            expect(lambda _, book: book["offset"][1] > 0.98, "counted screen scrolling")
            keyboard.key("1"); keyboard.key("0"); keyboard.key("0"); keyboard.key("k")
            keyboard.key("2"); keyboard.key("j")
            keyboard.key("m"); keyboard.key("a")
            expect(lambda _, book: book["marks"].get("a", {}).get("page") == 2 and book["marks"]["a"]["offset"][1] > 0, "named position with scroll offset")
            keyboard.key("g", shift=True); keyboard.key("r"); keyboard.key("p")
            keyboard.key("'"); keyboard.key("a")
            expect(lambda _, book: book["page"] == 2 and book["rotation"] == 0 and isinstance(book["fit"], dict) and book["offset"][1] > 0, "mark restores page, zoom, rotation and scroll")
            updated_document = document.read_bytes().replace(b"little", b"gentle")
            document.write_bytes(updated_document)
            keyboard.key("r", ctrl=True)
            time.sleep(0.3)
            keyboard.key("m"); keyboard.key("q")
            expect(lambda _, book: book["marks"].get("q", {}).get("page") == 2 and book["marks"]["q"]["offset"][1] > 0, "reload preserves reading position and marks")
            keyboard.key("/"); keyboard.key("a", ctrl=True)
            for letter in "gentle": keyboard.key(letter)
            keyboard.key(0xFF0D)
            expect(lambda _, book: book["page"] == 0, "reload exposes updated document text")
            keyboard.key(0xFF1B)
            document.write_bytes(b"incomplete update")
            keyboard.key("r", ctrl=True); time.sleep(0.3)
            keyboard.key("j", shift=True); keyboard.key("y")
            assert "NAVIGATION" in keyboard.clipboard(), "failed reload should preserve the previous PDF"
            document.write_bytes(updated_document)
            keyboard.key("r", ctrl=True); time.sleep(0.3)
            keyboard.key("'"); keyboard.key("a")
            expect(lambda _, book: book["page"] == 2 and book["offset"][1] > 0, "reload recovers after an incomplete file update")
            keyboard.key("g", shift=True)
            expect(lambda _, book: book["page"] == 5, "last page before document shrinks")
            kids = b"/Kids [5 0 R 7 0 R 9 0 R 11 0 R 13 0 R 15 0 R]"
            shortened = updated_document.replace(kids, b"/Kids [5 0 R 7 0 R 9 0 R 11 0 R]".ljust(len(kids), b" "), 1).replace(b"/Count 6", b"/Count 4", 1)
            document.write_bytes(shortened)
            keyboard.key("r", ctrl=True)
            expect(lambda _, book: book["page"] == 3, "reload clamps the page when the PDF shrinks")
            keyboard.key("y")
            assert "SEARCH AND BOOKMARKS" in keyboard.clipboard(), "expected the last remaining page"
            document.write_bytes(updated_document)
            keyboard.key("r", ctrl=True); time.sleep(0.3)
            keyboard.key("'"); keyboard.key("a")
            expect(lambda _, book: book["page"] == 2 and book["offset"][1] > 0, "valid marks survive document resizing")
            keyboard.key("p")
            keyboard.key("g"); keyboard.key("g")
            expect(lambda _, book: book["page"] == 0, "gg navigation")
            keyboard.key("g", shift=True)
            expect(lambda _, book: book["page"] == 5, "G navigation")
            keyboard.key("r")
            expect(lambda _, book: book["rotation"] == 1, "page rotation")
            keyboard.key("d"); keyboard.key("i")
            expect(lambda config, _: config["dark"] and config["night"], "reading themes")
            keyboard.key("w"); keyboard.key("+", shift=True)
            keyboard.key("/")
            keyboard.key("a", ctrl=True)
            for letter in "native":
                keyboard.key(letter)
            keyboard.key(0xFF0D)
            expect(lambda _, book: book["page"] == 0 and book["rotation"] == 1 and book["offset"][0] > 0, "rotated zoomed search scrolls to the match without stealing typing focus")
            keyboard.key(0xFF1B)
            keyboard.key(":", shift=True); keyboard.key("4"); keyboard.key(0xFF0D)
            expect(lambda _, book: book["page"] == 3, "go to page dialog")
            keyboard.key(0xFF09)
            expect(lambda config, _: config["sidebar"], "document outline sidebar")
            keyboard.key("j", shift=True)
            expect(lambda _, book: book["page"] == 4, "Vim navigation after sidebar focus")
            keyboard.key(0xFF55)
            expect(lambda _, book: book["page"] == 3, "return before session restore")
            application.terminate(); application.wait(timeout=5)
            application = launch()
            time.sleep(0.5)
            keyboard.key("j", shift=True)
            expect(lambda _, book: book["page"] == 4 and 2 in book["bookmarks"] and book["rotation"] == 1, "reading progress restored on restart")
            keyboard.key("'"); keyboard.key("a")
            expect(lambda _, book: book["page"] == 2 and book["rotation"] == 0 and book["offset"][1] > 0, "named position persisted after restart")
            application.terminate(); application.wait(timeout=5)
            application = launch()
            time.sleep(0.5)
            keyboard.key("m"); keyboard.key("z")
            expect(lambda _, book: book["marks"].get("z", {}).get("offset", [0, 0])[1] > 0, "page scroll restored on restart")
            print("PASS: native Vim navigation, links, text selection, clipboard, bookmarks, marks, zoom anchors, reload and recovery, PDF labels, search, sidebar and session restore")
        except Exception:
            log.flush(); log.seek(0)
            print(log.read(), file=sys.stderr)
            if config_path.exists():
                print(config_path.read_text(), file=sys.stderr)
            raise
        finally:
            if application and application.poll() is None:
                application.terminate(); application.wait(timeout=5)
            keyboard.x11.XCloseDisplay(keyboard.display)
            log.close()


if __name__ == "__main__":
    run(Path(sys.argv[1] if len(sys.argv) > 1 else "target/release/pagewing").resolve())
