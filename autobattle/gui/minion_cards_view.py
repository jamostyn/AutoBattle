"""The Minions tab's card view: every minion as a tile, the whole card picture with its details beside it
(card_face.py), in a grid where each tier starts a row (minion_cards.py), on ONE canvas that draws only
the rows in view, so a list of thousands scrolls as cheaply as a short one: a scroll draws only the rows
that came into view and forgets the ones that left (Tk moves the rest itself), and a picture that arrives
redraws only its own tile. Scrolling follows the fingers by pixels (finger_scroll.py). The tile size is
one of minion_cards.SIZES (`set_size`); the smaller the tile, the fewer details it shows, and the readout
under the cards then gives the selected minion's whole card as text.

Pictures come from the ArtLoader (a background thread), the whole saved card uncropped, at its own size
or shrunk by a whole-factor fraction; until one arrives its place says "Loading picture", and "No picture"
if it never does.
A row under the cards counts the minions whose picture could not be had, with "Retry now". A card whose
name or text had to be cut shows all of it when the pointer rests on it. Every card's text can be
copied: Cmd/Ctrl+C copies the selected card, right-click copies the card under the pointer.
This view only draws and reports clicks: the tab owns the minions and the selection.
"""

import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from .. import minion_cards as mc
from ..card_art import CARD
from ..card_face import tile_shapes
from ..page_timing import PageTimer
from .art_loader import ArtLoader, unavailable_note
from .copyable import SelectableText, copyable_canvas, set_text
from .finger_scroll import FingerScroll

ART_POLL_MS = 250
HOVER_MS = 600            # how long the pointer rests on a cut card before its full text shows
BACKGROUND = "#e9ebef"
GREY = "#5f6368"
LOADING, NO_PICTURE = "Loading picture", "No picture"
NO_PICTURE_YET = "Picture not available yet"   # the picture could not be had (offline, missing); asked for again
READOUT_HINT = "Click a minion to read its whole card here."


class CardsView(ttk.Frame):
    """items: Minion objects in order (by tier, then name). Faces and pictures are looked up through
    `info_of(minion)` -> (CardInfo or None, card id or None). on_select(name) on a click or key;
    on_open(name) on a double-click or Return."""

    def __init__(self, parent, info_of, on_select, on_open, art=None, size=mc.DEFAULT_SIZE, timer=None, readout=None,
                 on_details_hidden=None):
        super().__init__(parent)
        self.info_of, self.on_select, self.on_open = info_of, on_select, on_open
        self._art = art
        self.size = mc.clamp_size(size)
        self.readout, self.on_details_hidden = readout, on_details_hidden   # the tab's text area for the whole card
        self._details_hidden = None
        self.timer = timer or PageTimer()
        self._what = "opened"      # what the next first-screenful timing line says caused the drawing
        self._drawn_rows = set()   # row numbers whose shapes are on the canvas
        self._tile_keys = {}       # tile index -> its picture's (card id, kind), for the tiles on the canvas
        self._asked_at = {}        # picture key -> when a drawn tile first showed a placeholder for it
        self.items = []
        self.selected = None
        self.empty_text = "No minions match."
        self._faces = {}          # minion name -> (Face, card id)
        self._shapes = {}         # (name, width, height, selected, note) -> (shapes at 0, 0; whole)
        self._fonts = {}
        self._art_job = self._hover_job = self._tip = None
        self.grid_now = mc.grid(1, 1, [])
        self.canvas = tk.Canvas(self, highlightthickness=1, highlightbackground="#c8c8c8", takefocus=True,
                                width=300, height=mc.MIN_VIEW_H, background=BACKGROUND)
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self._scrolled)
        # Pictures that could not be had: one row under the cards, its room always kept (so the cards never
        # change size when it appears); it says something, with Retry now, only while there are any.
        self.art_row = ttk.Frame(self)
        self.retry_button = ttk.Button(self.art_row, text="Retry now", command=self.retry_pictures)
        self.art_note = tk.StringVar()
        self.art_label = SelectableText(self.art_row, textvariable=self.art_note)
        self.art_label.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.art_row.configure(height=self.retry_button.winfo_reqheight() + 2)
        self.art_row.pack_propagate(False)
        self.art_row.pack(side="bottom", fill="x", pady=(4, 0))
        self._retrying = False
        self.bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _: self._moved())
        self.canvas.bind("<Button-1>", self._clicked)
        self.canvas.bind("<Double-1>", self._double)
        self.scroller = FingerScroll(self.canvas)
        self.canvas.bind("<Key>", self._key)
        self.canvas.bind("<Motion>", self._pointer)
        self.canvas.bind("<Leave>", lambda _: self._hide_tip())
        self.canvas.bind("<FocusIn>", lambda _: self.canvas.configure(highlightbackground="#1a73e8"))
        self.canvas.bind("<FocusOut>", lambda _: self.canvas.configure(highlightbackground="#c8c8c8"))
        copyable_canvas(self.canvas, self._copy_text_at)
        self.bind("<Destroy>", self._on_destroy)
        self._art_job = self.after(ART_POLL_MS, self._art_poll)

    @property
    def art(self):
        if self._art is None:
            self._art = ArtLoader()
        return self._art

    # --- what to show -----------------------------------------------------------
    def set_items(self, items, selected=None, empty_text="No minions match."):
        self.timer.begin()
        self._what = "opened"
        self.items, self.selected, self.empty_text = list(items), selected, empty_text
        self._faces.clear()
        self._shapes.clear()
        looked_up = [self.info_of(minion) for minion in self.items]
        faces = mc.without_needless_notes([mc.face(m, info) for m, (info, _) in zip(self.items, looked_up)])
        self._faces = {m.name: (card, card_id) for m, card, (_, card_id) in zip(self.items, faces, looked_up)}
        self._moved()

    def set_selected(self, name, show=False):
        before, self.selected = self.selected, name
        if show and name is not None:
            self.show_index(self._index_of(name))
        for each in (before, name):   # only the two tiles whose look changed
            index = self._index_of(each) if each is not None else None
            if index is not None:
                self._redraw_tile(index)
        self._show_readout()

    def set_size(self, size):
        """Show the tiles at size number `size` (minion_cards.SIZES) at once, keeping the same minion in view
        (the selected one if it is on screen, else the first on screen). -> True if the size changed."""
        size = mc.clamp_size(size)
        if size == self.size:
            return False
        self.timer.begin()
        self._what = f"size {mc.size_name(size)}"
        anchor = self._anchor_index()
        self.size = size
        self._shapes.clear()
        self._moved(anchor=anchor)
        return True

    def _anchor_index(self):
        """The minion to keep in view when the grid changes: the selected one if shown, else the first shown."""
        if not self.items or not self.grid_now.rows:
            return None
        first, last = self.grid_now.visible_rows(self._top(), self._height())
        shown = [i for row in range(first, last + 1) for i in self.grid_now.rows[row][1]
                 if self.grid_now.origin(i)[1] + self.grid_now.card_h > self._top()]
        chosen = self._index_of(self.selected) if self.selected is not None else None
        return chosen if chosen in shown else (shown[0] if shown else None)

    def _show_readout(self):
        """The selected minion's whole card in the tab's readout, and whether the tab shows it (while the tiles
        leave details out)."""
        hidden = self.grid_now.level != "full"
        if hidden != self._details_hidden and self.on_details_hidden is not None:
            self._details_hidden = hidden
            self.on_details_hidden(hidden)
        if self.readout is not None:
            index = self._index_of(self.selected) if self.selected is not None else None
            set_text(self.readout, mc.readout_text(self.face_of(self.items[index])[0]) if index is not None
                     else READOUT_HINT)

    def _index_of(self, name):
        for number, minion in enumerate(self.items):
            if minion.name == name:
                return number
        return None

    def face_of(self, minion):
        """(Face, card id) of a listed minion (worked out when the list was set)."""
        return self._faces[minion.name]

    # --- grid and scrolling -------------------------------------------------------
    def _top(self):
        return self.canvas.canvasy(0)

    def _height(self):
        return max(self.canvas.winfo_height(), 1)

    def _moved(self, anchor=None):
        """The size, the list or the tile size changed: a new grid (`anchor`: the minion to keep in view)."""
        self.grid_now = mc.grid(self.canvas.winfo_width(), self._height(), [m.tier for m in self.items], self.size)
        self.canvas.configure(scrollregion=(0, 0, 1, max(self.grid_now.total_height(), 1)))
        drop = getattr(self.art, "drop_scaled", None)
        if drop is not None:
            drop(self.grid_now.picture[2:])   # pictures of the size just left would only take memory
        if anchor is not None and self.grid_now.place(anchor) is not None:
            self.canvas.yview_moveto(self.grid_now.place(anchor)[0] * self.grid_now.row_h
                                     / max(self.grid_now.total_height(), 1))
        self._show_readout()
        self._draw()

    def _scrolled(self, first, last):
        self.bar.set(first, last)
        self._hide_tip()
        started = time.perf_counter()
        self._refresh_rows()
        self.timer.scrolled(time.perf_counter() - started)

    def show_index(self, index):
        if index is None or self.grid_now.place(index) is None:
            return
        top = self.grid_now.top_to_show(index, self._top(), self._height())
        self.canvas.yview_moveto(top / max(self.grid_now.total_height(), 1))

    # --- mouse and keys -----------------------------------------------------------
    def _at(self, x, y):
        return self.grid_now.index_at(self.canvas.canvasx(x), self.canvas.canvasy(y))

    def _clicked(self, event):
        self.canvas.focus_set()
        self._hide_tip()
        index = self._at(event.x, event.y)
        if index is not None:
            self.on_select(self.items[index].name)

    def _double(self, event):
        index = self._at(event.x, event.y)
        if index is not None:
            self.on_open(self.items[index].name)

    def _key(self, event):
        if event.keysym == "Return":
            if self.selected is not None:
                self.on_open(self.selected)
            return
        rows = max(1, self._height() // self.grid_now.row_h)
        index = self.grid_now.move(self._index_of(self.selected), event.keysym, rows)
        if index is not None and self.items[index].name != self.selected:
            self.on_select(self.items[index].name)
            self.show_index(index)

    def _copy_text_at(self, x, y):
        """What Copy gives: the card at x, y of the scrolled area, or (x None) the selected card."""
        if x is None:
            index = self._index_of(self.selected) if self.selected is not None else None
        else:
            index = self.grid_now.index_at(x, y)
        return mc.copy_text(self.face_of(self.items[index])[0]) if index is not None else ""

    # --- the full text of a cut card on hover -------------------------------------------
    def _pointer(self, event):
        index = self._at(event.x, event.y)
        shown = getattr(self._tip, "index", None)
        if index == shown:
            return
        self._hide_tip()
        if index is not None and not self._card(self.items[index])[1]:
            self._hover_job = self.after(HOVER_MS, lambda: self._show_tip(index, event.x_root, event.y_root))

    def _show_tip(self, index, x, y):
        self._hover_job = None
        tip = self._tip = tk.Toplevel(self)
        tip.index = index
        tip.wm_overrideredirect(True)
        tip.geometry(f"+{x + 16}+{y + 16}")
        SelectableText(tip, text=mc.copy_text(self.face_of(self.items[index])[0]), wraplength=320,
                       background="#fffbe6").pack(padx=8, pady=6)
        tip.configure(background="#fffbe6")

    def _hide_tip(self):
        if self._hover_job is not None:
            self.after_cancel(self._hover_job)
            self._hover_job = None
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None

    # --- pictures ---------------------------------------------------------------------
    def _art_poll(self):
        if self.art.collect(self):
            self._pictures_arrived()
        self._show_art_note()
        self._art_job = self.after(ART_POLL_MS, self._art_poll)

    def _pictures_arrived(self):
        """Pictures came in (or failed, or are due to be asked for again): redraw only the tiles showing them."""
        arrived = getattr(self.art, "arrived", None)
        if arrived is None:
            self._draw()
            return
        keys = set(arrived)
        arrived.clear()
        now = time.monotonic()
        for key in keys:
            if key in self._asked_at:
                self.timer.picture_waited(now - self._asked_at.pop(key))
        for index in [i for i, key in self._tile_keys.items() if key in keys]:
            self._redraw_tile(index)

    def _show_art_note(self):
        """The missing-pictures row: its text set only when it changes, shown only while there is one."""
        if self._retrying:
            if self.art.pending:
                return
            self._retrying = False
            self.retry_button.state(["!disabled"])
        text = unavailable_note(self.art.failed)
        if text == self.art_note.get():
            return
        self.art_note.set(text)
        if text and not self.retry_button.winfo_manager():
            self.retry_button.pack(side="right", before=self.art_label)
        elif not text:
            self.retry_button.pack_forget()

    def retry_pictures(self):
        """Ask again now for every picture that failed; the row says so until the answers are in."""
        self.art.retry_now()
        self._retrying = True
        self.retry_button.state(["disabled"])
        self.art_note.set("Trying now...")
        self._draw()   # drawing asks for the pictures again

    def _on_destroy(self, event):
        if event.widget is self:
            self.timer.flush()
            self._hide_tip()
            if self._art_job is not None:
                self.after_cancel(self._art_job)
            if self._art is not None:
                self._art.stop()

    # --- drawing --------------------------------------------------------------------
    def font(self, size, bold):
        key = (int(size), bool(bold))
        if key not in self._fonts:
            self._fonts[key] = tkfont.Font(root=self, size=-key[0], weight="bold" if bold else "normal")
        return self._fonts[key]

    def measure(self, text, size, bold=False):
        return self.font(size, bold).measure(text)

    def _note(self, card_id):
        if not card_id:
            return NO_PICTURE
        if (card_id, CARD) in getattr(self.art, "failed", {}):
            return NO_PICTURE_YET
        return LOADING

    def _card(self, minion):
        """(shapes at 0, 0, whole) of a minion's card at the grid's size; measured once per size and state."""
        face, card_id = self.face_of(minion)
        grid, chosen = self.grid_now, minion.name == self.selected
        key = (minion.name, grid.card_w, grid.card_h, chosen, self._note(card_id), grid.level)
        if key not in self._shapes:
            self._shapes[key] = tile_shapes(face, 0, 0, grid.card_w, grid.card_h, grid.picture, self.measure,
                                            card_id or "", key[4], chosen, grid.level)
        return self._shapes[key]

    def _draw(self):
        """Everything again (a new list or size): clear the canvas and draw the rows in view."""
        canvas = self.canvas
        canvas.delete("all")
        self._drawn_rows.clear()
        self._tile_keys.clear()
        width = max(canvas.winfo_width(), 1)
        if not self.items:
            canvas.create_text(width // 2, self._top() + self._height() // 2, text=self.empty_text, fill=GREY,
                               font=self.font(15, True))
            return
        first, last = self.grid_now.visible_rows(self._top(), self._height())
        for row in range(first, last + 1):
            self._draw_row(row)
        self._only_the_drawn_pictures()
        self.timer.finished_first_screen(self._what, len(self._tile_keys))

    def _refresh_rows(self):
        """A scroll: draw the rows that came into view and forget the rows that left; the rest stays."""
        if not self.items:
            return
        first, last = self.grid_now.visible_rows(self._top(), self._height())
        wanted = set(range(first, last + 1))
        for row in self._drawn_rows - wanted:
            self.canvas.delete(f"row{row}")
            for index in self.grid_now.rows[row][1] if row < len(self.grid_now.rows) else ():
                self._tile_keys.pop(index, None)
        arriving = wanted - self._drawn_rows
        self._drawn_rows &= wanted
        for row in sorted(arriving):
            self._draw_row(row)
        if arriving:
            self._only_the_drawn_pictures()

    def _draw_row(self, row):
        grid = self.grid_now
        width = max(self.canvas.winfo_width(), 1)
        self._drawn_rows.add(row)
        for shape in grid.band_shapes(row, width):
            self.paint(shape, 0, 0, (f"row{row}",))
        for index in grid.rows[row][1]:
            self._draw_tile(index, row)

    def _draw_tile(self, index, row):
        x, y = self.grid_now.origin(index)
        card_id = self.face_of(self.items[index])[1]
        if card_id:
            self._tile_keys[index] = (card_id, CARD)
        for shape in self._card(self.items[index])[0]:
            self.paint(shape, x, y, (f"row{row}", f"tile{index}"))

    def _redraw_tile(self, index):
        """One tile again (its picture arrived or its selection changed), if it is on the canvas."""
        place = self.grid_now.place(index)
        if place is None or place[0] not in self._drawn_rows:
            return
        self.canvas.delete(f"tile{index}")
        self._draw_tile(index, place[0])

    def _only_the_drawn_pictures(self):
        """Pictures on screen go first and the ones scrolled past are not downloaded at all (the loader's queue)."""
        only = getattr(self.art, "only_wanted", None)
        if only is not None:
            self.timer.asks_dropped(only(set(self._tile_keys.values())))

    def paint(self, shape, dx, dy, tags=()):
        """Draw one card_face.Shape moved by dx, dy, with the canvas tags `tags` (its row and tile)."""
        canvas = self.canvas
        coords = [value + (dx if n % 2 == 0 else dy) for n, value in enumerate(shape.coords)]
        if shape.kind == "rect":
            canvas.create_rectangle(coords, fill=shape.fill, outline=shape.outline, width=shape.width, tags=tags)
        elif shape.kind == "oval":
            canvas.create_oval(coords, fill=shape.fill, outline=shape.outline, width=shape.width, tags=tags)
        elif shape.kind == "text":
            canvas.create_text(*coords, text=shape.text, fill=shape.fill, anchor=shape.anchor,
                               font=self.font(shape.size, shape.bold), tags=tags)
        elif shape.kind == "art":
            x0, y0, x1, y1 = coords
            picture = self._picture(shape) if shape.card_id else None
            if picture is not None:
                canvas.create_image(x0, y0, anchor="nw", image=picture, tags=tags)
            else:
                self._asked_at.setdefault((shape.card_id, CARD), time.monotonic())
                canvas.create_rectangle(coords, fill=shape.fill, outline="#bbbbbb", tags=tags)
                canvas.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=shape.text, fill="#888888",
                                   font=self.font(shape.size, False), justify="center", width=x1 - x0 - 8, tags=tags)

    def _picture(self, shape):
        """The tile's picture at its size (timed when it had to be made: a read of the saved file)."""
        made = (shape.card_id, CARD, "scale", tuple(shape.scale)) not in getattr(self.art, "scaled", ())
        started = time.perf_counter()
        picture = self.art.image(shape.card_id, CARD, self, scale=shape.scale)
        if picture is not None and made:
            self.timer.picture_made(time.perf_counter() - started)
        return picture
