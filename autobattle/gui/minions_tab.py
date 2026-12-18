"""The Minions tab: the card catalog and the user's own minions as cards (or, by a switch, as a table),
filterable, with add/edit/copy/delete (catalog minions are read-only; Copy makes an editable one).
The table always holds the selection and the filtered list; the cards are drawn from the same list."""

import copy
import tkinter as tk
from tkinter import ttk

from .. import compat, settings, vocabulary as V
from .. import minion_cards as mc
from ..card_file import load_cards
from ..minion_cards import listed
from ..custom import load_scripts
from ..models import DataError, describe_effect
from ..replay_fight import card_ids_by_name
from .minion_cards_view import CardsView
from .minion_editor import MinionEditor
from .types_editor import TypesEditor
from .copyable import read_only_text
from .widgets import PAD, button_row, fill_table, guarded, make_table, open_dialog, selected_id

ALL_TIERS = "All tiers"
ALL_TYPES = "All types"
CATALOG, CUSTOM = "Catalog", "Custom"
CARDS, TABLE = "Cards", "Table"
COLUMNS = [("source", "Source", 60), ("tier", "Tier", 40), ("name", "Name", 160), ("stats", "Atk/HP", 60),
           ("types", "Types", 100), ("keywords", "Keywords", 140), ("effects", "Effects", 220)]


def minion_row(minion, library=None):
    source = CATALOG if library is not None and minion.name in library.catalog else CUSTOM
    return (source, minion.tier, minion.name, f"{minion.attack}/{minion.health}",
            ", ".join(minion.types), ", ".join(V.display(k) for k in minion.keywords),
            "; ".join(describe_effect(e) for e in minion.effects))


class MinionFilter(ttk.Frame):
    """Search box + tier + type pickers. on_change() runs on every change.
    compact: two rows instead of one, for a narrow column (without the old-copies box)."""

    def __init__(self, parent, library, on_change, compact=False):
        super().__init__(parent)
        self.library = library
        self.search = tk.StringVar()
        self.tier = tk.StringVar(value=ALL_TIERS)
        self.kind = tk.StringVar(value=ALL_TYPES)
        self.golden = tk.BooleanVar(value=False)
        self.copies = tk.BooleanVar(value=False)
        first, second = ttk.Frame(self), ttk.Frame(self) if compact else None
        first.pack(fill="x")
        if compact:
            second.pack(fill="x", pady=(PAD, 0))
        else:
            second = first
        ttk.Label(first, text="Search").pack(side="left")
        ttk.Entry(first, textvariable=self.search, width=14 if compact else 18).pack(side="left", padx=PAD)
        tiers = [ALL_TIERS] + [str(t) for t in range(V.MIN_TIER, V.MAX_TIER + 1)]
        ttk.Combobox(first, textvariable=self.tier, values=tiers, state="readonly",
                     width=8).pack(side="left", padx=0 if compact else PAD)
        self.kind_box = ttk.Combobox(second, textvariable=self.kind, state="readonly", width=12)
        self.kind_box.pack(side="left")
        ttk.Checkbutton(second, text="Show golden", variable=self.golden).pack(side="left", padx=PAD)
        if not compact:   # a narrow column (the warband picker) keeps its old two rows: copies stay hidden there
            ttk.Checkbutton(second, text="Show old copies", variable=self.copies).pack(side="left")
        for var in (self.search, self.tier, self.kind, self.golden, self.copies):
            var.trace_add("write", lambda *_: on_change())
        self.refresh_types()

    def refresh_types(self):
        kinds = [ALL_TYPES] + self.library.types
        self.kind_box["values"] = kinds
        if self.kind.get() not in kinds:
            self.kind.set(ALL_TYPES)

    def matches(self):
        """Library minions passing the filter, by tier then name (minion_cards.listed)."""
        return listed(self.library, self.search.get(),
                      None if self.tier.get() == ALL_TIERS else int(self.tier.get()),
                      None if self.kind.get() == ALL_TYPES else self.kind.get(),
                      self.golden.get(), self.copies.get())


class MinionsTab(ttk.Frame):
    """on_change() tells the other tabs the library changed."""

    def __init__(self, parent, library, prompts, on_change=None, dialog=open_dialog, cards=load_cards, art=None,
                 preferences=None):
        super().__init__(parent, padding=PAD)
        self.preferences = preferences   # the saved choices (the tile size); none: not remembered
        self.library, self.prompts, self.dialog = library, prompts, dialog
        self.on_change = on_change or (lambda: None)
        self._cards_loader, self._cards, self._card_ids = cards, None, None
        top = ttk.Frame(self)
        top.pack(fill="x")
        self.filter = MinionFilter(top, library, self.refresh)
        self.filter.pack(side="left")
        self.view = tk.StringVar(value=CARDS)
        switch = ttk.Frame(top)
        switch.pack(side="right")
        buttons = ttk.Frame(self)   # packed before the table: the buttons never shrink away
        buttons.pack(side="bottom", fill="x")
        chosen = ttk.LabelFrame(buttons, text="Selected minion", padding=PAD)
        chosen.pack(side="left")
        row = button_row(chosen, [("Edit...", guarded(prompts, self.edit)),
                                  ("Copy...", guarded(prompts, self.copy)),
                                  ("Delete", guarded(prompts, self.delete))])
        row.pack()
        self.chosen_buttons = row.winfo_children()   # usable only while a minion is selected
        everything = ttk.LabelFrame(buttons, text="All minions", padding=PAD)
        everything.pack(side="left", padx=PAD)
        button_row(everything, [("Add minion...", self.add),
                                ("Minion types...", self.edit_types),
                                ("Reload effect files", guarded(prompts, self.reload_scripts))]).pack()
        # Tile size (Cards only), in the button row (the filter row has no room to spare on a small screen): a
        # slider and Cmd/Ctrl +, - and 0 like a browser; remembered between runs.
        size = mc.clamp_size(preferences.get(settings.MINION_SIZE) if preferences else mc.DEFAULT_SIZE)
        self.size_frame = ttk.LabelFrame(buttons, text="Card size", padding=PAD)
        self.size_var, self.size_name = tk.IntVar(value=size), tk.StringVar(value=mc.size_name(size))
        self.size_scale = ttk.Scale(self.size_frame, from_=0, to=len(mc.SIZES) - 1, orient="horizontal", length=70,
                                    command=self._scale_moved)
        self.size_scale.set(size)
        self.size_scale.pack(side="left", padx=(0, PAD))
        ttk.Label(self.size_frame, textvariable=self.size_name, width=10).pack(side="left")
        # The selected minion's whole card as text, right of the buttons: shown while the tiles leave details out.
        # It asks for almost no width (width=1) and takes whatever the row has left: the window's smallest width
        # then never depends on how wide this Tk draws text, only the buttons and the slider set it.
        self.readout_frame = ttk.LabelFrame(buttons, text="Selected card", padding=PAD)
        self.readout = read_only_text(self.readout_frame, height=3, width=1, wrap="word", borderwidth=0,
                                      highlightthickness=0)
        self.readout.pack(fill="both", expand=True)
        self.table_frame, self.table = make_table(self, COLUMNS)
        self.table.bind("<Double-1>", guarded(prompts, self.edit))
        self.table.bind("<<TreeviewSelect>>", lambda _: self._table_picked())
        self.cards_view = CardsView(self, self._info_of, self._pick, guarded(prompts, self._open), art=art,
                                    size=size, readout=self.readout, on_details_hidden=self._readout_wanted)
        self.refresh()
        self._show_view()
        for name, step in (("in", 1), ("out", -1)):
            for sequence in compat.zoom_keys()[name]:
                self.winfo_toplevel().bind(sequence, lambda _, by=step: self._zoom_key(by), add="+")
        for sequence in compat.zoom_keys()["reset"]:
            self.winfo_toplevel().bind(sequence, lambda _: self._zoom_key(None), add="+")

    def _readout_wanted(self, wanted):
        """The cards leave details out (or not): show (or hide) the readout in the button row."""
        if wanted and self.view.get() == CARDS:
            self.readout_frame.pack(side="left", fill="x", expand=True, padx=PAD)
        else:
            self.readout_frame.pack_forget()

    # --- tile size ---------------------------------------------------------------
    def set_size(self, size):
        """Make the cards this size now (a number in minion_cards.SIZES), move the slider to it and remember it."""
        size = mc.clamp_size(size)
        self.size_var.set(size)
        self.size_name.set(mc.size_name(size))
        if round(float(self.size_scale.get())) != size:
            self.size_scale.set(size)
        if self.cards_view.set_size(size) and self.preferences is not None:
            self.preferences.set(settings.MINION_SIZE, size)

    def _scale_moved(self, value):
        """The slider moved: snap to a size that exists and use it."""
        if hasattr(self, "cards_view"):
            self.set_size(round(float(value)))

    def _zoom_key(self, step):
        """Cmd/Ctrl + (bigger), - (smaller), 0 (back to the default); only on the Cards page, and not while a box
        for typing has the keys. -> "break" when it was used (so nothing else also acts on the key)."""
        if not self.winfo_exists() or not self.cards_view.winfo_ismapped():
            return None
        try:
            typing = self.focus_get() is not None and self.focus_get().winfo_class() in (
                "Entry", "TEntry", "TCombobox", "Spinbox")
        except KeyError:   # Tk's own pop-down list has no Python widget
            typing = False
        if typing:
            return None
        self.set_size(mc.DEFAULT_SIZE if step is None else self.size_var.get() + step)
        return "break"

    def _show_view(self):
        """Cards or table below the buttons; only the shown one is packed."""
        shown, hidden = ((self.cards_view, self.table_frame) if self.view.get() == CARDS
                         else (self.table_frame, self.cards_view))
        hidden.pack_forget()
        shown.pack(fill="both", expand=True, pady=PAD)
        if self.view.get() == CARDS:
            self.size_frame.pack(side="right")
            self._readout_wanted(self.cards_view.grid_now.level != "full")
        else:
            self.size_frame.pack_forget()
            self.readout_frame.pack_forget()

    # --- the cards' side ---------------------------------------------------------
    def _info_of(self, minion):
        """(the minion's card in the card file, its card id) for the card view; (None, None) for your own
        minions. The card file is read once, the first time a catalog minion is drawn."""
        if minion.name not in self.library.catalog:
            return None, None
        if self._cards is None:
            try:
                self._cards = self._cards_loader() or {}
            except DataError:
                self._cards = {}
            self._card_ids = card_ids_by_name(self.library, self._cards)
        card_id = self._card_ids.get(minion.name)
        return self._cards.get(card_id), card_id

    def _pick(self, name):
        """A card was clicked (or reached by a key): the table holds the selection."""
        if self.table.exists(name):
            self.table.selection_set(name)
            self.table.see(name)
        self.cards_view.set_selected(name)
        self._buttons_follow()

    def _table_picked(self):
        """The selection changed (a click, Back/Forward): the card view and the buttons follow."""
        chosen = self.table.selection()
        self.cards_view.set_selected(chosen[0] if chosen else None, show=True)
        self._buttons_follow()

    def _buttons_follow(self):
        state = ["!disabled"] if self.table.selection() else ["disabled"]
        for button in self.chosen_buttons:
            button.state(state)

    def _open(self):
        self.edit()

    def refresh(self):
        self.filter.refresh_types()
        keep = self.table.selection()[0] if self.table.selection() else None
        found = self.filter.matches()
        fill_table(self.table, [(m.name, minion_row(m, self.library)) for m in found], keep)
        kept = self.table.selection()[0] if self.table.selection() else None
        self.cards_view.set_items(found, kept, "No minions match." if self.library.minions else "No minions loaded.")
        self._buttons_follow()

    def selected(self):
        return self.library.minions[selected_id(self.table, "a minion")]

    def _changed(self, *_):
        self.refresh()
        self.on_change()

    def _editor(self, title, minion):
        self.dialog(self, title, lambda window, close: MinionEditor(
            window, self.library, self.prompts, minion, on_saved=self._changed,
            on_close=close, dialog=self.dialog))

    def add(self):
        self._editor("New minion", None)

    def edit(self):
        minion = self.selected()
        self.library.refuse_catalog(minion.name)
        self._editor(f"Edit {minion.name}", minion)

    def copy(self):
        original = self.selected()
        name = self.prompts.text("Copy minion", "Name for the copy:", f"{original.name} copy")
        if not name:
            return
        clone = copy.deepcopy(original)
        clone.name = name.strip()
        self.library.put_minion(clone)
        self.library.save()
        self._changed()

    def delete(self):
        minion = self.selected()
        if self.prompts.confirm(f"Delete {minion.name}?"):
            self.library.delete_minion(minion.name)
            self.library.save()
            self._changed()

    def reload_scripts(self, loader=load_scripts):
        """Pick up effect files added or changed while the window is open."""
        self.library.scripts = loader()
        self.prompts.info(f"{len(self.library.scripts)} effect file(s) loaded.")

    def edit_types(self):
        self.dialog(self, "Minion types", lambda window, close: TypesEditor(
            window, self.library, self.prompts, on_change=self._changed, on_close=close))
