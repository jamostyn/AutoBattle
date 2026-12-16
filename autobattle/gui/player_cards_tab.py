"""The Player cards tab: hero powers, trinkets and other cards a player owns,
and the form for one card's effects."""

import copy
import tkinter as tk
from tkinter import ttk

from .. import vocabulary as V
from ..models import DataError, PlayerCard, describe_effect
from .copyable import copyable_list
from .effect_editor import EffectEditor, key_for
from .widgets import PAD, button_row, fill_table, guarded, make_table, open_dialog, selected_id

COLUMNS = [("kind", "Kind", 130), ("name", "Name", 200), ("effects", "Effects in combat", 300)]


def card_row(card):
    effects = "; ".join(describe_effect(e) for e in card.effects) or "none yet (does nothing in battle)"
    return V.PLAYER_CARD_KINDS[card.kind], card.name, effects


class PlayerCardEditor(ttk.Frame):
    """card=None makes a new one. on_saved(card) runs after a save."""

    def __init__(self, parent, library, prompts, card=None, on_saved=None, on_close=None,
                 dialog=open_dialog):
        super().__init__(parent)
        self.library, self.prompts, self.dialog = library, prompts, dialog
        self.old_name = card.name if card else None
        self.on_saved = on_saved or (lambda c: None)
        self.on_close = on_close or (lambda: None)
        base = card or PlayerCard(name="", kind=V.HERO_POWER)
        self.name = tk.StringVar(value=base.name)
        self.kind = tk.StringVar(value=V.PLAYER_CARD_KINDS[base.kind])
        self.effects = copy.deepcopy(base.effects)
        self._layout()

    def _layout(self):
        ttk.Label(self, text="Name").grid(row=0, column=0, sticky="w")
        ttk.Entry(self, textvariable=self.name, width=36).grid(row=0, column=1, sticky="w")
        ttk.Label(self, text="Kind").grid(row=1, column=0, sticky="w", pady=PAD)
        ttk.Combobox(self, textvariable=self.kind, values=list(V.PLAYER_CARD_KINDS.values()),
                     state="readonly", width=34).grid(row=1, column=1, sticky="w")
        box = ttk.LabelFrame(self, text="Effects in combat", padding=PAD)
        box.grid(row=2, column=0, columnspan=2, sticky="nsew")
        self.effect_list = tk.Listbox(box, height=4, width=50, exportselection=False)
        copyable_list(self.effect_list)
        self.effect_list.pack(fill="both", expand=True)
        button_row(box, [("Add effect...", self.open_effect_dialog),
                         ("Remove selected", guarded(self.prompts, self.remove_effect))]
                   ).pack(anchor="w", pady=(PAD, 0))
        button_row(self, [("Save", guarded(self.prompts, self.save)), ("Cancel", self.on_close)]
                   ).grid(row=3, column=0, columnspan=2, sticky="e", pady=(PAD, 0))
        self.show_effects()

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
        # An attached card acts as its minion, so it gets the full minion choices.
        attached = key_for(V.PLAYER_CARD_KINDS, self.kind.get()) == V.ATTACHED
        self.dialog(self, "Add effect", lambda window, close: EffectEditor(
            window, self.library, self.prompts, on_done=self.add_effect, on_close=close,
            for_player=not attached))

    def collect(self):
        return PlayerCard(name=self.name.get().strip(),
                          kind=key_for(V.PLAYER_CARD_KINDS, self.kind.get()),
                          effects=copy.deepcopy(self.effects))

    def save(self):
        card = self.collect()
        self.library.put_player_card(card, old_name=self.old_name)
        self.library.save()
        self.old_name = card.name
        self.on_saved(card)
        self.on_close()


class PlayerCardsTab(ttk.Frame):
    """on_change() tells the other tabs the library changed."""

    def __init__(self, parent, library, prompts, on_change=None, dialog=open_dialog):
        super().__init__(parent, padding=PAD)
        self.library, self.prompts, self.dialog = library, prompts, dialog
        self.on_change = on_change or (lambda: None)
        ttk.Label(self, text="Cards a player owns that are not minions, and cards attached to "
                             "minions. Only their effects below take part in battles.",
                  foreground="gray", wraplength=600, justify="left").pack(anchor="w")
        button_row(self, [("Add player card...", self.add), ("Edit...", guarded(prompts, self.edit)),
                          ("Delete", guarded(prompts, self.delete))]).pack(side="bottom", anchor="w")
        frame, self.table = make_table(self, COLUMNS)   # after the buttons: they never shrink away
        frame.pack(fill="both", expand=True, pady=PAD)
        self.table.bind("<Double-1>", guarded(prompts, self.edit))
        self.refresh()

    def refresh(self):
        cards = sorted(self.library.player_cards.values(), key=lambda c: (c.kind, c.name.lower()))
        keep = self.table.selection()[0] if self.table.selection() else None
        fill_table(self.table, [(c.name, card_row(c)) for c in cards], keep)

    def selected(self):
        return self.library.player_cards[selected_id(self.table, "a player card")]

    def _changed(self, *_):
        self.refresh()
        self.on_change()

    def _editor(self, title, card):
        self.dialog(self, title, lambda window, close: PlayerCardEditor(
            window, self.library, self.prompts, card, on_saved=self._changed, on_close=close,
            dialog=self.dialog))

    def add(self):
        self._editor("New player card", None)

    def edit(self):
        card = self.selected()
        self._editor(f"Edit {card.name}", card)

    def delete(self):
        card = self.selected()
        if self.prompts.confirm(f"Delete {card.name}?"):
            self.library.delete_player_card(card.name)
            self.library.save()
            self._changed()
