"""The form for creating or changing one minion."""

import copy
import tkinter as tk
from tkinter import ttk

from .. import vocabulary as V
from ..models import DataError, Minion, describe_effect
from .copyable import copyable_list
from .effect_editor import EffectEditor
from .widgets import PAD, button_row, guarded, number_box, open_dialog, read_int

TYPES_PER_ROW = 3


class MinionEditor(ttk.Frame):
    """minion=None makes a new one. on_saved(minion) runs after each save;
    on_close() closes the window."""

    def __init__(self, parent, library, prompts, minion=None, on_saved=None, on_close=None,
                 dialog=open_dialog):
        super().__init__(parent)
        self.library, self.prompts, self.dialog = library, prompts, dialog
        self.old_name = minion.name if minion else None
        self.on_saved = on_saved or (lambda m: None)
        self.on_close = on_close or (lambda: None)
        base = minion or Minion(name="", tier=V.MIN_TIER, attack=1, health=1)
        self.name = tk.StringVar(value=base.name)
        self.tier = tk.StringVar(value=str(base.tier))
        self.attack = tk.StringVar(value=str(base.attack))
        self.health = tk.StringVar(value=str(base.health))
        self.type_vars = {t: tk.BooleanVar(value=t in base.types) for t in library.types}
        self.keyword_vars = {k: tk.BooleanVar(value=k in base.keywords) for k in V.KEYWORDS}
        self.pool = tk.BooleanVar(value=base.pool)
        self.effects = copy.deepcopy(base.effects)
        self._layout()

    # --- Layout -------------------------------------------------------------
    def _layout(self):
        button_row(self, [("Save", guarded(self.prompts, self.save)),
                          ("Cancel", self.on_close)]).pack(side="bottom", anchor="e", pady=(PAD, 0))
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, PAD))
        body.columnconfigure(0, weight=1)
        self._basics(left).pack(fill="x")
        self._types(left).pack(fill="x", pady=PAD)
        self._effects(left).pack(fill="both", expand=True)
        self._keywords(body).grid(row=0, column=1, sticky="nsew")

    def _basics(self, parent):
        box = ttk.LabelFrame(parent, text="Basics", padding=PAD)
        ttk.Label(box, text="Name").grid(row=0, column=0, sticky="w")
        name = ttk.Entry(box, textvariable=self.name, width=28)
        name.grid(row=0, column=1, columnspan=5, sticky="we", pady=(0, PAD))
        name.focus_set()
        for column, (label, var, low) in enumerate(
                [("Tier", self.tier, V.MIN_TIER), ("Attack", self.attack, 0), ("Health", self.health, 1)]):
            high = V.MAX_TIER if var is self.tier else V.MAX_STAT
            ttk.Label(box, text=label).grid(row=1, column=column * 2, sticky="w")
            number_box(box, var, low, high, width=5).grid(row=1, column=column * 2 + 1,
                                                          sticky="w", padx=(0, PAD))
        ttk.Checkbutton(box, text="In the shop pool (random summons may pick it)",
                        variable=self.pool).grid(row=2, column=0, columnspan=6, sticky="w", pady=(PAD, 0))
        return box

    def _types(self, parent):
        box = ttk.LabelFrame(parent, text="Types", padding=PAD)
        for spot, (kind, var) in enumerate(self.type_vars.items()):
            ttk.Checkbutton(box, text=kind, variable=var).grid(
                row=spot // TYPES_PER_ROW, column=spot % TYPES_PER_ROW, sticky="w", padx=(0, PAD))
        if not self.type_vars:
            ttk.Label(box, text="No types yet (Minions tab > Minion types).").grid()
        return box

    def _keywords(self, parent):
        box = ttk.LabelFrame(parent, text="Keywords", padding=PAD)
        for row, (key, var) in enumerate(self.keyword_vars.items()):
            ttk.Checkbutton(box, text=V.display(key), variable=var).grid(row=row, column=0, sticky="w")
            ttk.Label(box, text=V.KEYWORDS[key], foreground="gray").grid(
                row=row, column=1, sticky="w", padx=(PAD, 0))
        return box

    def _effects(self, parent):
        box = ttk.LabelFrame(parent, text="Effects", padding=PAD)
        self.effect_list = tk.Listbox(box, height=3, width=40, exportselection=False)
        copyable_list(self.effect_list)
        self.effect_list.pack(fill="both", expand=True)
        button_row(box, [("Add effect...", self.open_effect_dialog),
                         ("Remove selected", guarded(self.prompts, self.remove_effect))]
                   ).pack(anchor="w", pady=(PAD, 0))
        self.show_effects()
        return box

    # --- Effects ------------------------------------------------------------
    def show_effects(self):
        self.effect_list.delete(0, "end")
        for effect in self.effects:
            self.effect_list.insert("end", describe_effect(effect))

    def add_effect(self, effect):
        self.effects.append(effect)
        self.show_effects()

    def remove_effect(self):
        chosen = self.effect_list.curselection()
        if not chosen:
            raise DataError("Select an effect first.")
        del self.effects[chosen[0]]
        self.show_effects()

    def open_effect_dialog(self):
        self.dialog(self, "Add effect", lambda window, close: EffectEditor(
            window, self.library, self.prompts, own_name=self.name.get(),
            on_done=self.add_effect, on_close=close))

    # --- Saving -------------------------------------------------------------
    def collect(self):
        """The minion as the form currently describes it."""
        return Minion(
            name=self.name.get().strip(),
            tier=read_int(self.tier, "Tier"),
            attack=read_int(self.attack, "Attack"),
            health=read_int(self.health, "Health"),
            types=[t for t, var in self.type_vars.items() if var.get()],
            keywords=[k for k, var in self.keyword_vars.items() if var.get()],
            effects=copy.deepcopy(self.effects),
            pool=self.pool.get(),
        )

    def save(self):
        minion = self.collect()
        self.library.put_minion(minion, old_name=self.old_name)
        self.library.save()
        self.old_name = minion.name
        self.on_saved(minion)
        self.on_close()
