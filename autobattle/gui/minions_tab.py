"""The Minions tab: the card catalog and the user's own minions as cards (or, by a switch, as a table),
filterable, with add/edit/copy/delete (catalog minions are read-only; Copy makes an editable one).
The table always holds the selection and the filtered list; the cards are drawn from the same list."""

import copy
import tkinter as tk
from tkinter import ttk

from .. import vocabulary as V
from ..card_file import load_cards
from ..custom import load_scripts
from ..models import DataError, describe_effect
from ..replay_fight import card_ids_by_name
from .minion_cards_view import CardsView
from .minion_editor import MinionEditor
from .types_editor import TypesEditor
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
    compact: two rows instead of one, for a narrow column."""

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
        boxes = second
        if compact:   # a narrow column: the two checkboxes get their own row
            boxes = ttk.Frame(self)
            boxes.pack(fill="x", pady=(PAD, 0))
        ttk.Checkbutton(boxes, text="Show golden", variable=self.golden).pack(
            side="left", padx=0 if compact else PAD)
        ttk.Checkbutton(boxes, text="Show old copies", variable=self.copies).pack(
            side="left", padx=PAD if compact else 0)
        for var in (self.search, self.tier, self.kind, self.golden, self.copies):
            var.trace_add("write", lambda *_: on_change())
        self.refresh_types()

    def refresh_types(self):
        kinds = [ALL_TYPES] + self.library.types
        self.kind_box["values"] = kinds
        if self.kind.get() not in kinds:
            self.kind.set(ALL_TYPES)

    def matches(self):
        """Library minions passing the filter, by tier then name."""
        text = self.search.get().strip().lower()
        found = sorted(self.library.minions.values(), key=lambda m: (m.tier, m.name.lower()))
        if not self.golden.get():  # only catalog minions are hidden: the user's own always show
            found = [m for m in found if m.name not in self.library.catalog_golden]
        if not self.copies.get():  # older sets' copies of a Battlegrounds card
            found = [m for m in found if m.name not in self.library.catalog_copies]
        if text:
            found = [m for m in found if text in m.name.lower()]
        if self.tier.get() != ALL_TIERS:
            found = [m for m in found if m.tier == int(self.tier.get())]
        if self.kind.get() != ALL_TYPES:
            found = [m for m in found if self.kind.get() in m.types]
        return found


class MinionsTab(ttk.Frame):
    """on_change() tells the other tabs the library changed."""

    def __init__(self, parent, library, prompts, on_change=None, dialog=open_dialog, cards=load_cards, art=None):
        super().__init__(parent, padding=PAD)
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
        ttk.Label(switch, text="Show as").pack(side="left")
        for label in (CARDS, TABLE):
            ttk.Radiobutton(switch, text=label, value=label, variable=self.view,
                            command=self._show_view).pack(side="left", padx=(PAD, 0))
        buttons = ttk.Frame(self)   # packed before the table: the buttons never shrink away
        buttons.pack(side="bottom", fill="x")
        chosen = ttk.LabelFrame(buttons, text="Selected minion", padding=PAD)
        chosen.pack(side="left")
        button_row(chosen, [("Edit...", guarded(prompts, self.edit)),
                            ("Copy...", guarded(prompts, self.copy)),
                            ("Delete", guarded(prompts, self.delete))]).pack()
        everything = ttk.LabelFrame(buttons, text="All minions", padding=PAD)
        everything.pack(side="left", padx=PAD)
        button_row(everything, [("Add minion...", self.add),
                                ("Minion types...", self.edit_types),
                                ("Reload effect files", guarded(prompts, self.reload_scripts))]).pack()
        self.table_frame, self.table = make_table(self, COLUMNS)
        self.table.bind("<Double-1>", guarded(prompts, self.edit))
        self.table.bind("<<TreeviewSelect>>", lambda _: self._table_picked())
        self.cards_view = CardsView(self, self._info_of, self._pick, guarded(prompts, self._open), art=art)
        self.refresh()
        self._show_view()

    def _show_view(self):
        """Cards or table below the buttons; only the shown one is packed."""
        shown, hidden = ((self.cards_view, self.table_frame) if self.view.get() == CARDS
                         else (self.table_frame, self.cards_view))
        hidden.pack_forget()
        shown.pack(fill="both", expand=True, pady=PAD)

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

    def _table_picked(self):
        """The selection changed (a click, Back/Forward): the card view follows."""
        chosen = self.table.selection()
        self.cards_view.set_selected(chosen[0] if chosen else None, show=True)

    def _open(self):
        self.edit()

    def refresh(self):
        self.filter.refresh_types()
        keep = self.table.selection()[0] if self.table.selection() else None
        found = self.filter.matches()
        fill_table(self.table, [(m.name, minion_row(m, self.library)) for m in found], keep)
        kept = self.table.selection()[0] if self.table.selection() else None
        self.cards_view.set_items(found, kept, "No minions match." if self.library.minions else "No minions loaded.")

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
