"""The Minions tab's card view: every minion as a card (picture, name, tier, types, rules text,
keywords, attack and health) on ONE canvas that draws only the cards in view, so a list of
thousands scrolls as cheaply as a short one. Sizes and text fitting: `minion_cards.py` (no window).

Pictures come from the ArtLoader (a background thread), cut to the card's art oval
(card_art.PORTRAIT); until one arrives, or if it never does, the card shows a grey tile with the name,
and a row under the cards counts the minions whose picture could not be had, with "Retry now". This view only draws and reports clicks: the tab owns
the minions and the selection.
"""

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from .. import minion_cards as mc
from ..card_art import CARD, PORTRAIT
from .art_loader import ArtLoader, unavailable_note

ART_POLL_MS = 250
ART_NOTE_WRAP = 420   # pixels the missing-pictures note wraps at: a fixed wrap keeps the row's height steady
TILE_FILL = "#e8e8e8"
CARD_FILL, CARD_LINE = "#ffffff", "#c8c8c8"
SELECT_FILL, SELECT_LINE = "#eaf2ff", "#1a73e8"
ATTACK_FILL, HEALTH_FILL = "#f2b01e", "#d93025"
GREY = "#666666"


class CardsView(ttk.Frame):
    """items: Minion objects in order. faces and pictures are looked up through `info_of(minion)`
    -> (CardInfo or None, card id or None). on_select(name) on a click or key; on_open(name) on a
    double-click or Return."""

    def __init__(self, parent, info_of, on_select, on_open, art=None):
        super().__init__(parent)
        self.info_of, self.on_select, self.on_open = info_of, on_select, on_open
        self._art = art
        self.items = []
        self.selected = None
        self.empty_text = "No minions match."
        self._lines = {}          # minion name -> its fitted text (cut by measuring once)
        self._art_job = None
        self.canvas = tk.Canvas(self, highlightthickness=1, highlightbackground=CARD_LINE, takefocus=True,
                                width=mc.CELL_W, height=mc.CELL_H, yscrollincrement=mc.UNIT_PX,
                                background="#f4f4f4")
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self._scrolled)
        # Pictures that could not be had: one row under the cards, shown only while there are any.
        self.art_row = ttk.Frame(self)
        self.art_note = tk.StringVar()
        self.retry_button = ttk.Button(self.art_row, text="Retry now", command=self.retry_pictures)
        self.retry_button.pack(side="right", anchor="n")
        ttk.Label(self.art_row, textvariable=self.art_note, wraplength=ART_NOTE_WRAP).pack(
            side="left", fill="x", expand=True)
        self._retrying = False
        self.bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.fonts = {
            "name": tkfont.Font(root=self, size=-14, weight="bold"),
            "small": tkfont.Font(root=self, size=-12),
            "bold": tkfont.Font(root=self, size=-12, weight="bold"),
            "number": tkfont.Font(root=self, size=-16, weight="bold"),
            "tiny": tkfont.Font(root=self, size=-11),
        }
        self.canvas.bind("<Configure>", lambda _: self._moved())
        self.canvas.bind("<Button-1>", self._clicked)
        self.canvas.bind("<Double-1>", self._double)
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Button-4>", self._wheel)
        self.canvas.bind("<Button-5>", self._wheel)
        self.canvas.bind("<Key>", self._key)
        self.canvas.bind("<FocusIn>", lambda _: self.canvas.configure(highlightbackground=SELECT_LINE))
        self.canvas.bind("<FocusOut>", lambda _: self.canvas.configure(highlightbackground=CARD_LINE))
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
        self._lines.clear()
        self._resize()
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

    # --- grid and scrolling -------------------------------------------------------
    def _cols(self):
        return mc.columns(self.canvas.winfo_width())

    def _top(self):
        return self.canvas.canvasy(0)

    def _height(self):
        return max(self.canvas.winfo_height(), mc.CELL_H)

    def _resize(self):
        total = mc.total_height(len(self.items), self._cols())
        self.canvas.configure(scrollregion=(0, 0, 1, max(total, 1)))

    def _moved(self):
        self._resize()
        self._draw()

    def _scrolled(self, first, last):
        self.bar.set(first, last)
        self._draw()

    def _wheel(self, event):
        step = -1 if (event.num == 4 or event.delta > 0) else 1
        self.canvas.yview_scroll(step * mc.WHEEL_UNITS, "units")

    def show_index(self, index):
        if index is None:
            return
        top = mc.top_to_show(index, self._top(), self._height(), self._cols())
        total = max(mc.total_height(len(self.items), self._cols()), 1)
        self.canvas.yview_moveto(top / total)

    # --- mouse and keys -----------------------------------------------------------
    def _at(self, event):
        return mc.index_at(self.canvas.canvasx(event.x), self.canvas.canvasy(event.y), self._cols(), len(self.items))

    def _clicked(self, event):
        self.canvas.focus_set()
        index = self._at(event)
        if index is not None:
            self.on_select(self.items[index].name)

    def _double(self, event):
        index = self._at(event)
        if index is not None:
            self.on_open(self.items[index].name)

    def _key(self, event):
        if event.keysym == "Return":
            if self.selected is not None:
                self.on_open(self.selected)
            return
        rows = max(1, self._height() // mc.CELL_H)
        index = mc.move(self._index_of(self.selected), event.keysym, self._cols(), len(self.items), rows)
        if index is not None and self.items[index].name != self.selected:
            self.on_select(self.items[index].name)
            self.show_index(index)

    # --- drawing --------------------------------------------------------------------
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
        if text and not self.art_row.winfo_manager():
            self.art_row.pack(side="bottom", fill="x", pady=(4, 0), before=self.bar)
        elif not text:
            self.art_row.pack_forget()

    def retry_pictures(self):
        """Ask again now for every picture that failed; the row says so until the answers are in."""
        self.art.retry_now()
        self._retrying = True
        self.retry_button.state(["disabled"])
        self.art_note.set("Trying now...")
        self._draw()   # drawing asks for the pictures again

    def _on_destroy(self, event):
        if event.widget is self:
            if self._art_job is not None:
                self.after_cancel(self._art_job)
            if self._art is not None:
                self._art.stop()

    def _draw(self):
        canvas = self.canvas
        canvas.delete("all")
        width = max(canvas.winfo_width(), mc.CELL_W)
        if not self.items:
            canvas.create_text(width // 2, self._top() + self._height() // 2, text=self.empty_text, fill=GREY,
                               font=self.fonts["name"])
            return
        cols = self._cols()
        first, last = mc.visible_range(self._top(), self._height(), cols, len(self.items))
        for index in range(first, last + 1):
            x, y = mc.cell_origin(index, cols)
            self._draw_card(self.items[index], x, y)

    def _fitted(self, minion):
        """The card's face with every line cut to fit; measured once per minion until the list changes."""
        found = self._lines.get(minion.name)
        if found is None:
            info, card_id = self.info_of(minion)
            face = mc.face(minion, info)
            width = mc.TEXT_RIGHT - mc.TEXT_X
            measure = self.fonts["small"].measure
            found = (face, card_id,
                     mc.clip(face.name, self.fonts["name"].measure, width - 30),
                     mc.clip(face.types, measure, width) if face.types else "",
                     mc.wrap(face.text, measure, width, mc.TEXT_LINES),
                     mc.clip(face.keywords, self.fonts["bold"].measure, 172) if face.keywords else "",
                     mc.wrap(face.name, self.fonts["tiny"].measure, mc.PICTURE_BOX[2] - 8, 3))
            self._lines[minion.name] = found
        return found

    def _draw_card(self, minion, x, y):
        canvas, fonts = self.canvas, self.fonts
        face, card_id, name, types, text, keywords, tile_name = self._fitted(minion)
        chosen = minion.name == self.selected
        canvas.create_rectangle(x, y, x + mc.CARD_W, y + mc.CARD_H, fill=SELECT_FILL if chosen else CARD_FILL,
                                outline=SELECT_LINE if chosen else CARD_LINE, width=3 if chosen else 1)
        px, py, pw, ph = mc.PICTURE_BOX
        picture = self.art.image(card_id, CARD, self, height=ph, crop=PORTRAIT) if card_id else None
        if picture is not None:
            canvas.create_image(x + px + pw // 2, y + py, anchor="n", image=picture)
        else:
            canvas.create_rectangle(x + px, y + py, x + px + pw, y + py + ph, fill=TILE_FILL, outline="#bbbbbb")
            canvas.create_text(x + px + pw // 2, y + py + ph // 2, text="\n".join(tile_name), justify="center",
                               fill=GREY, font=fonts["tiny"])
        canvas.create_text(x + mc.TEXT_X, y + 8, anchor="nw", text=name, font=fonts["name"])
        centre = (x + mc.CARD_W - 20, y + 20)
        canvas.create_oval(centre[0] - 12, centre[1] - 12, centre[0] + 12, centre[1] + 12,
                           fill=mc.tier_colour(face.tier), outline="")
        canvas.create_text(*centre, text=str(face.tier), fill="white", font=fonts["bold"])
        if types:
            canvas.create_text(x + mc.TEXT_X, y + 28, anchor="nw", text=types, fill=GREY, font=fonts["small"])
        for number, line in enumerate(text):
            canvas.create_text(x + mc.TEXT_X, y + mc.TEXT_TOP + number * 15, anchor="nw", text=line, font=fonts["small"])
        if keywords:
            canvas.create_text(x + 44, y + mc.KEYWORD_Y, anchor="nw", text=keywords, font=fonts["bold"])
        by = y + mc.BADGE_Y + 3
        canvas.create_oval(x + 8, by - 14, x + 36, by + 14, fill=ATTACK_FILL, outline="")
        canvas.create_text(x + 22, by, text=str(face.attack), font=fonts["number"])
        canvas.create_rectangle(x + mc.CARD_W - 36, by - 14, x + mc.CARD_W - 8, by + 14, fill=HEALTH_FILL, outline="")
        canvas.create_text(x + mc.CARD_W - 22, by, text=str(face.health), fill="white", font=fonts["number"])
