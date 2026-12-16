"""The Minions tab's card view: every minion as a card shaped like the game's (card_face.py) in a grid of
whole rows, one row per tier start (minion_cards.py), on ONE canvas that draws only the rows in view, so
a list of thousands scrolls as cheaply as a short one. Scrolling moves by whole rows.

Pictures come from the ArtLoader (a background thread), cut to the card's art oval (card_art.PORTRAIT)
and scaled to it; until one arrives the oval says "Loading picture", and "No picture" if it never does.
A row under the cards counts the minions whose picture could not be had, with "Retry now". A card whose
name or text had to be cut shows all of it when the pointer rests on it. Every card's text can be
copied: Cmd/Ctrl+C copies the selected card, right-click copies the card under the pointer.
This view only draws and reports clicks: the tab owns the minions and the selection.
"""

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from .. import minion_cards as mc
from ..card_art import CARD, PORTRAIT
from ..card_face import card_shapes
from .art_loader import ArtLoader, unavailable_note
from .copyable import SelectableText, copyable_canvas

ART_POLL_MS = 250
HOVER_MS = 600            # how long the pointer rests on a cut card before its full text shows
BACKGROUND = "#e9ebef"
GREY = "#5f6368"
LOADING, NO_PICTURE = "Loading picture", "No picture"


class CardsView(ttk.Frame):
    """items: Minion objects in order (by tier, then name). Faces and pictures are looked up through
    `info_of(minion)` -> (CardInfo or None, card id or None). on_select(name) on a click or key;
    on_open(name) on a double-click or Return."""

    def __init__(self, parent, info_of, on_select, on_open, art=None):
        super().__init__(parent)
        self.info_of, self.on_select, self.on_open = info_of, on_select, on_open
        self._art = art
        self.items = []
        self.selected = None
        self.empty_text = "No minions match."
        self._faces = {}          # minion name -> (Face, card id)
        self._shapes = {}         # (name, width, height, selected, note) -> (shapes at 0, 0; whole)
        self._fonts = {}
        self._art_job = self._hover_job = self._tip = None
        self._scroll_left = 0.0
        self.grid_now = mc.grid(1, 1, [])
        self.canvas = tk.Canvas(self, highlightthickness=1, highlightbackground="#c8c8c8", takefocus=True,
                                width=mc.MIN_H, height=mc.MIN_H + mc.BAND + mc.GAP, background=BACKGROUND)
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
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Button-4>", self._wheel)
        self.canvas.bind("<Button-5>", self._wheel)
        try:
            self.canvas.bind("<TouchpadScroll>", self._touchpad)   # Tk 9: a trackpad's two-finger scroll
        except tk.TclError:
            pass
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
        self.items, self.selected, self.empty_text = list(items), selected, empty_text
        self._faces.clear()
        self._shapes.clear()
        looked_up = [self.info_of(minion) for minion in self.items]
        faces = mc.without_needless_notes([mc.face(m, info) for m, (info, _) in zip(self.items, looked_up)])
        self._faces = {m.name: (card, card_id) for m, card, (_, card_id) in zip(self.items, faces, looked_up)}
        self._moved()

    def set_selected(self, name, show=False):
        self.selected = name
        if show and name is not None:
            self.show_index(self._index_of(name))
        self._draw()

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

    def _moved(self):
        """The size or the list changed: a new grid, scrolled by whole rows."""
        self.grid_now = mc.grid(self.canvas.winfo_width(), self._height(), [m.tier for m in self.items])
        self.canvas.configure(scrollregion=(0, 0, 1, max(self.grid_now.total_height(), 1)),
                              yscrollincrement=self.grid_now.row_h)
        self._draw()

    def _scrolled(self, first, last):
        self.bar.set(first, last)
        self._hide_tip()
        self._draw()

    def _scroll_rows(self, amount):
        """Add `amount` rows (may be a fraction) to the scroll; whole rows move."""
        self._scroll_left += amount
        whole = int(self._scroll_left)
        if whole:
            self._scroll_left -= whole
            self.canvas.yview_scroll(whole, "units")

    def _wheel(self, event):
        if event.num in (4, 5):
            self._scroll_rows(-1 if event.num == 4 else 1)
            return
        notches = event.delta / 120 if abs(event.delta) >= 120 else event.delta   # Windows and Tk 9: 120 a notch
        self._scroll_rows(-notches)

    def _touchpad(self, event):
        dy = event.delta & 0xFFFF
        dy = dy - 0x10000 if dy >= 0x8000 else dy
        self._scroll_rows(-dy / max(1, self.grid_now.row_h * 0.6))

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
            self._draw()
        self._show_art_note()
        self._art_job = self.after(ART_POLL_MS, self._art_poll)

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
        if not card_id or (card_id, CARD) in getattr(self.art, "failed", {}):
            return NO_PICTURE
        return LOADING

    def _card(self, minion):
        """(shapes at 0, 0, whole) of a minion's card at the grid's size; measured once per size and state."""
        face, card_id = self.face_of(minion)
        grid, chosen = self.grid_now, minion.name == self.selected
        key = (minion.name, grid.card_w, grid.card_h, chosen, self._note(card_id))
        if key not in self._shapes:
            self._shapes[key] = card_shapes(face, 0, 0, grid.card_w, grid.card_h, self.measure, card_id or "",
                                            key[4], chosen)
        return self._shapes[key]

    def _draw(self):
        canvas = self.canvas
        canvas.delete("all")
        width = max(canvas.winfo_width(), 1)
        if not self.items:
            canvas.create_text(width // 2, self._top() + self._height() // 2, text=self.empty_text, fill=GREY,
                               font=self.font(15, True))
            return
        grid = self.grid_now
        first, last = grid.visible_rows(self._top(), self._height())
        for row in range(first, last + 1):
            for shape in grid.band_shapes(row, width):
                self.paint(shape, 0, 0)
            for index in grid.rows[row][1]:
                x, y = grid.origin(index)
                for shape in self._card(self.items[index])[0]:
                    self.paint(shape, x, y)

    def paint(self, shape, dx, dy):
        """Draw one card_face.Shape moved by dx, dy."""
        canvas = self.canvas
        coords = [value + (dx if n % 2 == 0 else dy) for n, value in enumerate(shape.coords)]
        if shape.kind == "poly":
            canvas.create_polygon(coords, fill=shape.fill, outline=shape.outline, width=shape.width)
        elif shape.kind == "oval":
            canvas.create_oval(coords, fill=shape.fill, outline=shape.outline, width=shape.width)
        elif shape.kind == "text":
            canvas.create_text(*coords, text=shape.text, fill=shape.fill, anchor=shape.anchor, justify="center",
                               font=self.font(shape.size, shape.bold))
        elif shape.kind == "art":
            x0, y0, x1, y1 = coords
            picture = (self.art.image(shape.card_id, CARD, self, height=round(y1 - y0), crop=PORTRAIT)
                       if shape.card_id else None)
            if picture is not None:
                canvas.create_image((x0 + x1) / 2, (y0 + y1) / 2, image=picture)
            else:
                canvas.create_oval(coords, fill=shape.fill, outline="")
                canvas.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=shape.text, fill="#c8ccd4",
                                   font=self.font(shape.size, False), justify="center", width=x1 - x0 - 8)
