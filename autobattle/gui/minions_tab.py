"""The Minions tab: a filterable table of the card catalog and the user's own minions, with
add/edit/copy/delete (catalog minions are read-only; Copy makes an editable one)."""

import copy
import tkinter as tk
from tkinter import ttk

from .. import vocabulary as V
from ..custom import load_scripts
from ..models import describe_effect
from .minion_editor import MinionEditor
from .types_editor import TypesEditor
from .widgets import PAD, button_row, fill_table, guarded, make_table, open_dialog, selected_id

ALL_TIERS = "All tiers"
ALL_TYPES = "All types"
CATALOG, CUSTOM = "Catalog", "Custom"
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
        for var in (self.search, self.tier, self.kind, self.golden):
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
        if text:
            found = [m for m in found if text in m.name.lower()]
        if self.tier.get() != ALL_TIERS:
            found = [m for m in found if m.tier == int(self.tier.get())]
        if self.kind.get() != ALL_TYPES:
            found = [m for m in found if self.kind.get() in m.types]
        return found


class MinionsTab(ttk.Frame):
    """on_change() tells the other tabs the library changed."""

    def __init__(self, parent, library, prompts, on_change=None, dialog=open_dialog):
        super().__init__(parent, padding=PAD)
        self.library, self.prompts, self.dialog = library, prompts, dialog
        self.on_change = on_change or (lambda: None)
        self.filter = MinionFilter(self, library, self.refresh)
        self.filter.pack(fill="x")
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
        frame, self.table = make_table(self, COLUMNS)
        frame.pack(fill="both", expand=True, pady=PAD)
        self.table.bind("<Double-1>", guarded(prompts, self.edit))
        self.refresh()

    def refresh(self):
        self.filter.refresh_types()
        keep = self.table.selection()[0] if self.table.selection() else None
        fill_table(self.table, [(m.name, minion_row(m, self.library)) for m in self.filter.matches()], keep)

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
