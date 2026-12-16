"""The Warbands tab: list of warbands, the chosen board, and minions to add to it."""

import copy
import tkinter as tk
from tkinter import ttk

from .. import vocabulary as V
from ..models import DataError, Slot, Warband
from .copyable import SelectableText, copyable_list
from .import_dialog import ImportDialog
from .minions_tab import MinionFilter
from .window_fit import mirror_text
from .widgets import (PAD, button_row, fill_table, guarded, make_table, number_box,
                      open_dialog, read_int, selected_id)

BOARD_COLUMNS = [("pos", "#", 30), ("name", "Name", 150), ("stats", "Atk/HP", 70),
                 ("keywords", "Keywords", 180)]
PICK_COLUMNS = [("tier", "Tier", 40), ("name", "Name", 150), ("stats", "Atk/HP", 70)]


def counters(entry):
    """' (3, 1)' for an entry's counters, trailing zeros left out; '' if none."""
    values = list(entry.get("values", []))
    while values and values[-1] == 0:
        values.pop()
    return f" ({', '.join(map(str, values))})" if values else ""


def describe_player_card(entry, library):
    """One line for a warband's player card entry, saying whether it is simulated."""
    kind = V.PLAYER_CARD_KINDS.get(entry["kind"], entry["kind"])
    linked = library.player_cards.get(entry.get("player_card"))
    if linked is None:
        state = "not in your library: ignored in battle"
    elif not linked.effects:
        state = "no effects yet"
    else:
        state = f"{len(linked.effects)} effect(s)"
    return f"{kind}: {entry.get('name') or entry['card']}{counters(entry)} - {state}"


def describe_imported(warband):
    """Plain lines for the hand and attached cards board import added. Empty if none."""
    lines = []
    if warband.build is not None:
        lines.append(f"Game build: {warband.build} (compare builds on the Game versions tab)")
    if warband.gems:
        lines.append(f"Gems give +{V.GEM_BASE[0] + warband.gems[0]}/+{V.GEM_BASE[1] + warband.gems[1]} each")
    if warband.spell_bonus:
        lines.append(f"Tavern spells give an extra +{warband.spell_bonus[0]}/+{warband.spell_bonus[1]}")
    if warband.hero_health is not None:
        lines.append(f"Hero health: {warband.hero_health} (armor not counted), damage taken this game: {warband.hero_damage or 0}")
    if warband.hand:
        lines.append("Hand (not simulated yet): " + ", ".join(slot.minion for slot in warband.hand))
    entries = [(slot.minion, e) for slot in warband.every_slot() for e in slot.attached or []]
    linked = [f"{e.get('name') or e['card']} on {minion}" for minion, e in entries if e.get("player_card")]
    if linked:
        lines.append("Attached, with effects from Player cards: " + ", ".join(linked))
    buffs = len(entries) - len(linked)
    if buffs:
        lines.append(f"Attached buffs already in the stats: {buffs}")
    if not lines:
        return ""
    return "Imported:\n" + "\n".join(lines)


class WarbandsTab(ttk.Frame):
    def __init__(self, parent, library, prompts, dialog=open_dialog):
        super().__init__(parent, padding=PAD)
        self.library, self.prompts, self.dialog = library, prompts, dialog
        self.current_name = None
        self.tier = tk.StringVar()
        self.slot_attack = tk.StringVar()
        self.slot_health = tk.StringVar()
        self.count_label = tk.StringVar()
        self.extras_text = tk.StringVar()  # imported hand and attached cards
        g = lambda action: guarded(prompts, action)
        self._warband_list(g).pack(side="left", fill="y")
        self._board(g).pack(side="left", fill="both", expand=True, padx=PAD)
        side = ttk.Frame(self)   # minions and player cards to add, one above the other (keeps the tab short)
        side.pack(side="left", fill="y")
        self._player_cards(side, g).pack(side="bottom", fill="x", pady=(PAD, 0))
        self._picker(side, g).pack(fill="both", expand=True)
        self.refresh()

    # --- Layout -------------------------------------------------------------
    def _warband_list(self, g):
        box = ttk.LabelFrame(self, text="Warbands", padding=PAD)
        for label, action in reversed([("New...", self.new), ("Copy...", self.copy),
                                       ("Rename...", self.rename), ("Delete", self.delete),
                                       ("Import from game...", self.open_import)]):
            # buttons first, from the bottom up: they stay when the list shrinks
            ttk.Button(box, text=label, command=g(action)).pack(side="bottom", fill="x", pady=(PAD, 0))
        self.names = tk.Listbox(box, width=22, height=5, exportselection=False)
        copyable_list(self.names)
        self.names.pack(fill="both", expand=True)
        self.names.bind("<<ListboxSelect>>", lambda _: self._choose_from_list())
        return box

    def _board(self, g):
        box = ttk.LabelFrame(self, text="Board (left to right)", padding=PAD)
        top = ttk.Frame(box)
        top.pack(fill="x")
        ttk.Label(top, text="Player tier").pack(side="left")
        tier_box = number_box(top, self.tier, V.MIN_TIER, V.MAX_TIER, width=4, command=g(self.set_tier))
        tier_box.pack(side="left", padx=PAD)
        tier_box.bind("<Return>", g(self.set_tier))
        SelectableText(top, textvariable=self.count_label).pack(side="right")
        # Everything under the board is packed from the bottom up, before the board: when the window is
        # short the board shrinks (it scrolls), the controls stay.
        stats = ttk.LabelFrame(box, text="Selected minion's stats in this warband", padding=PAD)
        stats.pack(side="bottom", fill="x", pady=(PAD, 0))
        ttk.Label(stats, text="Attack").pack(side="left")
        number_box(stats, self.slot_attack, 0, V.MAX_STAT).pack(side="left", padx=PAD)
        ttk.Label(stats, text="Health").pack(side="left")
        number_box(stats, self.slot_health, 1, V.MAX_STAT).pack(side="left", padx=PAD)
        ttk.Button(stats, text="Set", command=g(self.set_stats)).pack(side="left")
        ttk.Button(stats, text="Reset to base", command=g(self.reset_stats)).pack(side="left", padx=PAD)
        mirror_text(box, self.extras_text, height=4, width=40).pack(side="bottom", fill="x", pady=(PAD, 0))
        button_row(box, [("Move left", g(lambda: self.move(-1))),
                         ("Move right", g(lambda: self.move(1))),
                         ("Remove", g(self.remove))]).pack(side="bottom", anchor="w")
        frame, self.board = make_table(box, BOARD_COLUMNS, height=5)
        frame.pack(fill="both", expand=True, pady=PAD)
        self.board.bind("<<TreeviewSelect>>", lambda _: self._show_slot_stats())
        return box

    def _player_cards(self, parent, g):
        box = ttk.LabelFrame(parent, text="Player cards (hero power, trinkets, ...)", padding=PAD)
        self.player_list = tk.Listbox(box, height=3, exportselection=False)
        copyable_list(self.player_list)
        self.player_list.pack(fill="x")
        row = ttk.Frame(box)
        row.pack(fill="x", pady=(PAD, 0))
        self.player_choice = tk.StringVar()
        self.player_box = ttk.Combobox(row, textvariable=self.player_choice, state="readonly", width=26)
        self.player_box.pack(fill="x")
        button_row(row, [("Add", g(self.add_player_card)),
                         ("Remove selected", g(self.remove_player_card))]).pack(anchor="w", pady=(PAD, 0))
        return box

    def _picker(self, parent, g):
        box = ttk.LabelFrame(parent, text="Add minions", padding=PAD)
        self.filter = MinionFilter(box, self.library, self._fill_picker, compact=True)
        self.filter.pack(fill="x")
        ttk.Button(box, text="Add to board", command=g(self.add_selected)).pack(side="bottom", anchor="w")
        frame, self.picker = make_table(box, PICK_COLUMNS, height=4)
        frame.pack(fill="both", expand=True, pady=PAD)
        self.picker.bind("<Double-1>", g(self.add_selected))
        return box

    # --- Showing ------------------------------------------------------------
    def refresh(self):
        """Redraw everything from the library (called after any change)."""
        names = sorted(self.library.warbands, key=str.lower)
        if self.current_name not in self.library.warbands:
            self.current_name = names[0] if names else None
        self.names.delete(0, "end")
        for name in names:
            self.names.insert("end", name)
        if self.current_name:
            spot = names.index(self.current_name)
            self.names.selection_set(spot)
            self.names.see(spot)
        self.filter.refresh_types()
        self._fill_picker()
        self._show_board()

    def _choose_from_list(self):
        chosen = self.names.curselection()
        if chosen:
            self.current_name = self.names.get(chosen[0])
            self._show_board()

    def _fill_picker(self):
        fill_table(self.picker, [(m.name, (m.tier, m.name, f"{m.attack}/{m.health}"))
                                 for m in self.filter.matches()])

    def _show_board(self, keep=None):
        warband = self.library.warbands.get(self.current_name)
        slots = warband.slots if warband else []
        rows = []
        for position, slot in enumerate(slots):
            minion = self.library.minions[slot.minion]
            attack, health = self._stats(slot)
            keywords = minion.keywords if slot.keywords is None else slot.keywords
            rows.append((str(position), (position + 1, minion.name, f"{attack}/{health}",
                                         ", ".join(V.display(k) for k in keywords))))
        fill_table(self.board, rows, None if keep is None else str(keep))
        self.tier.set(str(warband.tier) if warband else "")
        self.count_label.set(f"{len(slots)}/{V.BOARD_SIZE} minions" if warband else "No warband chosen")
        self.extras_text.set(describe_imported(warband) if warband else "")
        self.player_list.delete(0, "end")
        for entry in warband.extras if warband else []:
            self.player_list.insert("end", describe_player_card(entry, self.library))
        names = sorted(self.library.player_cards, key=str.lower)
        self.player_box["values"] = names
        if self.player_choice.get() not in names:
            self.player_choice.set(names[0] if names else "")
        self._show_slot_stats()

    def _stats(self, slot):
        minion = self.library.minions[slot.minion]
        return (minion.attack if slot.attack is None else slot.attack,
                minion.health if slot.health is None else slot.health)

    def _show_slot_stats(self):
        chosen = self.board.selection()
        warband = self.library.warbands.get(self.current_name)
        if not chosen or not warband:
            self.slot_attack.set("")
            self.slot_health.set("")
            return
        attack, health = self._stats(warband.slots[int(chosen[0])])
        self.slot_attack.set(str(attack))
        self.slot_health.set(str(health))

    # --- Changing -----------------------------------------------------------
    def current(self):
        if self.current_name not in self.library.warbands:
            raise DataError("Create or select a warband first.")
        return self.library.warbands[self.current_name]

    def selected_slot(self):
        return int(selected_id(self.board, "a minion on the board"))

    def _change(self, mutate, keep=None):
        """Apply mutate() to a copy of the warband, check it, save, redraw."""
        old = self.current()
        changed = copy.deepcopy(old)
        mutate(changed)
        self.library.put_warband(changed, old_name=old.name)
        self.library.save()
        self.current_name = changed.name
        self.refresh()
        self._show_board(keep)

    def new(self):
        name = self.prompts.text("New warband", "Name:")
        if name:
            self.library.put_warband(Warband(name.strip()))
            self.library.save()
            self.current_name = name.strip()
            self.refresh()

    def copy(self):
        old = self.current()
        name = self.prompts.text("Copy warband", "Name for the copy:", f"{old.name} copy")
        if name:
            clone = copy.deepcopy(old)
            clone.name = name.strip()
            self.library.put_warband(clone)
            self.library.save()
            self.current_name = clone.name
            self.refresh()

    def rename(self):
        name = self.prompts.text("Rename warband", "New name:", self.current().name)
        if name:
            self._change(lambda w: setattr(w, "name", name.strip()))

    def delete(self):
        warband = self.current()
        if self.prompts.confirm(f"Delete {warband.name}?"):
            self.library.delete_warband(warband.name)
            self.library.save()
            self.refresh()

    def set_tier(self):
        tier = read_int(self.tier, "Player tier")
        self._change(lambda w: setattr(w, "tier", tier))

    def add_selected(self):
        name = selected_id(self.picker, "a minion to add")
        self._change(lambda w: w.slots.append(Slot(name)), keep=len(self.current().slots))

    def remove(self):
        spot = self.selected_slot()
        self._change(lambda w: w.slots.pop(spot))

    def move(self, step):
        spot = self.selected_slot()
        goal = spot + step
        if not 0 <= goal < len(self.current().slots):
            return

        def swap(w):
            w.slots[spot], w.slots[goal] = w.slots[goal], w.slots[spot]
        self._change(swap, keep=goal)

    def set_stats(self):
        spot = self.selected_slot()
        attack = read_int(self.slot_attack, "Attack")
        health = read_int(self.slot_health, "Health")

        def apply(w):
            w.slots[spot].attack, w.slots[spot].health = attack, health
        self._change(apply, keep=spot)

    def reset_stats(self):
        spot = self.selected_slot()

        def apply(w):
            w.slots[spot].attack = w.slots[spot].health = w.slots[spot].keywords = None
        self._change(apply, keep=spot)

    def add_player_card(self):
        name = self.player_choice.get()
        if name not in self.library.player_cards:
            raise DataError("Make a player card first (Player cards tab).")
        card = self.library.player_cards[name]
        entry = {"card": "", "name": name, "kind": card.kind, "values": [], "player_card": name}
        self._change(lambda w: w.extras.append(entry))

    def remove_player_card(self):
        chosen = self.player_list.curselection()
        if not chosen:
            raise DataError("Select a player card in the list first.")
        self._change(lambda w: w.extras.pop(chosen[0]))

    def open_import(self):
        def imported(names):
            self.current_name = names[0]
            self.refresh()
        self.dialog(self, "Import from game log", lambda window, close: ImportDialog(
            window, self.library, self.prompts, on_imported=imported, on_close=close))
