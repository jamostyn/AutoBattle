"""The window, driven in code inside one never-shown window. No pop-ups appear:
FakePrompts answers questions and dialogs are built straight into the hidden window."""

import gc
import importlib.util
import json
import tempfile
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock
from pathlib import Path
from tkinter import ttk

from autobattle import vocabulary as V
from autobattle import copy_text, settings
from autobattle.gui import app, copyable
from autobattle.gui.app import build_app
from autobattle.gui.app_shell import AppShell, CLOSE_OVERLAY, OPEN_OVERLAY, ORDER_LABEL, SAVE_EVERY
from autobattle.gui.battle_tab import BattleTab
from autobattle.gui.effect_editor import EffectEditor
from autobattle.gui.minion_editor import MinionEditor
from autobattle.gui.minions_tab import MinionsTab
from autobattle.gui.types_editor import TypesEditor
from autobattle.gui.warbands_tab import WarbandsTab, describe_imported
from autobattle.custom import EXAMPLES_DIR, load_scripts
from autobattle.library import Library
from autobattle.models import DataError, Slot, Warband, validate_effect
from autobattle.gui.widgets import guarded

from .helpers import FakePrompts, find_button, hidden_root, like_the_real_overlay_opener, make_real, mk, wait_until


class WindowCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "library.json"
        self.library = Library.load(self.path)
        self.root = hidden_root()
        self.holder = ttk.Frame(self.root)  # everything a test makes lives here
        self.addCleanup(gc.collect)           # runs after the destroy below: the window's leftovers are freed
        self.addCleanup(self.holder.destroy)  # here, on the main thread, not by whichever thread GC picks
        self.opened = []  # (title, content) of every dialog a test opened

    def dialog(self, parent, title, make_content):
        """Stand-in for open_dialog: builds the content without a new window."""
        content = make_content(self.holder, lambda: None)
        self.opened.append((title, content))
        return content

    def saved(self):
        return Library.load(self.path)

    def seed(self, *minions, warbands=()):
        for minion in minions:
            self.library.put_minion(minion)
        for warband in warbands:
            self.library.put_warband(warband)
        self.library.save()


class MinionEditorTests(WindowCase):
    def test_new_minion_saves_every_field_to_the_file(self):
        """Catches: a form field read into the wrong minion field, or the file not being written."""
        self.seed(mk("Tok", 1, 1))
        saved = []
        form = MinionEditor(self.holder, self.library, FakePrompts(), on_saved=saved.append)
        form.name.set("Imp Wall")
        form.tier.set("3")
        form.attack.set("4")
        form.health.set("6")
        form.type_vars["Demon"].set(True)
        form.keyword_vars[V.TAUNT].set(True)
        form.keyword_vars[V.RESILIENT].set(True)
        form.add_effect({"trigger": V.DEATHRATTLE, "action": V.SUMMON, "minion": "Tok", "count": 1})
        form.save()
        wall = self.saved().minions["Imp Wall"]
        self.assertEqual((wall.tier, wall.attack, wall.health, wall.types, wall.keywords, len(wall.effects)),
                         (3, 4, 6, ["Demon"], [V.TAUNT, V.RESILIENT], 1))
        self.assertEqual([m.name for m in saved], ["Imp Wall"])

    def test_bad_number_shows_problem_and_saves_nothing(self):
        """Catches: typed letters crashing the window or saving a broken minion."""
        prompts = FakePrompts()
        form = MinionEditor(self.holder, self.library, prompts)
        form.name.set("Rat")
        form.attack.set("abc")
        find_button(form, "Save").invoke()
        self.assertIn("Attack must be a whole number", prompts.errors[0])
        self.assertNotIn("Rat", self.saved().minions)

    def test_editing_a_rename_keeps_warbands_working(self):
        """Catches: the form saving a renamed minion as a new one and leaving the old name in warbands."""
        self.seed(mk("Rat", 1, 1), warbands=[Warband("Left", 1, [Slot("Rat")])])
        form = MinionEditor(self.holder, self.library, FakePrompts(), self.library.minions["Rat"])
        form.name.set("Big Rat")
        form.save()
        library = self.saved()
        self.assertEqual(list(library.minions), ["Big Rat"])
        self.assertEqual(library.warbands["Left"].slots[0].minion, "Big Rat")

    def test_pool_checkbox_saved(self):
        """Catches: the 'in the shop pool' box not shown from or saved to the minion."""
        self.seed(replace(mk("Rat", 1, 1), pool=False), mk("Cat", 1, 1))
        form = MinionEditor(self.holder, self.library, FakePrompts(), self.library.minions["Rat"])
        self.assertFalse(form.pool.get())
        form = MinionEditor(self.holder, self.library, FakePrompts(), self.library.minions["Cat"])
        form.pool.set(False)  # unticked: no longer picked by random summons
        form.save()
        self.assertFalse(self.saved().minions["Cat"].pool)

    def test_remove_effect_removes_the_selected_one(self):
        """Catches: removing the wrong effect from the list."""
        form = MinionEditor(self.holder, self.library, FakePrompts())
        for amount in (1, 2):
            form.add_effect({"trigger": V.START_OF_COMBAT, "action": V.DAMAGE,
                             "target": V.ALL_ENEMIES, "amount": amount})
        form.effect_list.selection_set(0)
        form.remove_effect()
        self.assertEqual([e["amount"] for e in form.effects], [2])

    def test_add_effect_button_opens_effect_form_that_adds_to_list(self):
        """Catches: the effect form not passing its effect back to the minion form."""
        form = MinionEditor(self.holder, self.library, FakePrompts(), dialog=self.dialog)
        form.name.set("Loop")
        form.open_effect_dialog()
        title, effect_form = self.opened[0]
        effect_form.done()  # default: deathrattle, summon 1 of itself
        self.assertEqual((title, form.effects), ("Add effect", [
            {"trigger": V.DEATHRATTLE, "action": V.SUMMON, "minion": "Loop", "count": 1}]))


class EffectEditorTests(WindowCase):
    def test_buff_with_type_filter(self):
        """Catches: the shown labels not being turned back into stored words, or the type filter dropped."""
        form = EffectEditor(self.holder, self.library, FakePrompts())
        form.trigger.set(V.TRIGGERS[V.START_OF_COMBAT])
        form.action.set(V.ACTIONS[V.BUFF])
        form.show_details()
        form.target.set(V.TARGETS[V.BUFF][V.RANDOM_FRIEND])
        form.kind.set("Beast")
        form.attack.set("2")
        form.health.set("3")
        self.assertEqual(form.get_effect(), {
            "trigger": V.START_OF_COMBAT, "action": V.BUFF, "target": V.RANDOM_FRIEND,
            "type": "Beast", "attack": 2, "health": 3})

    def test_aura_form_saves_its_attack_health_type_and_group(self):
        """Catches: the aura's attack, health, type or counted group not read
        from the form, or a stored zero health added to an old-style aura."""
        form = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        form.trigger.set(V.TRIGGERS[V.ALWAYS])
        form.action.set(V.ACTIONS[V.AURA_ATTACK])
        form.show_details()
        form.aura_attack.set("3")
        form.kind.set(self.library.types[0])
        effect = form.get_effect()
        self.assertEqual((effect["attack"], effect["type"], "health" in effect), (3, self.library.types[0], False))
        form.aura_health.set("2")
        self.assertEqual(form.get_effect()["health"], 2)
        form.action.set(V.ACTIONS[V.AURA_PER_DEAD])
        form.show_details()
        form.group.set(self.library.types[0])
        effect = form.get_effect()
        self.assertEqual((effect["attack"], effect["health"], effect["group"]), (3, 2, self.library.types[0]))
        form.group.set("Any type")
        self.assertNotIn("group", form.get_effect())
        form.action.set(V.ACTIONS[V.AURA_PER_HERO_DAMAGE])
        form.show_details()
        form.aura_health.set("0")
        effect = form.get_effect()
        self.assertEqual((effect["attack"], effect["health"]), (3, 0))  # a zero health is kept
        validate_effect(effect)
        form.action.set(V.ACTIONS[V.AURA_HERO_LOW])
        form.show_details()
        form.hero_limit.set("15")
        effect = form.get_effect()
        self.assertEqual(effect["at_most"], 15)
        validate_effect(effect)

    def test_summon_form_keeps_the_no_room_effect(self):
        """Catches: the 'each that does not fit' effect lost when saving."""
        form = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        form.action.set(V.ACTIONS[V.SUMMON])
        form.show_details()
        form.summon.set("Me")
        form.count.set("2")
        given = {"trigger": V.DEATHRATTLE, "action": V.DAMAGE, "target": V.ALL_ENEMIES, "amount": 1}
        form.set_overflow(given)
        self.assertEqual(form.get_effect()[V.OVERFLOW], given)

    def test_form_makes_a_valid_effect_for_every_action(self):
        """Catches: the form saving a field the action does not take, or
        missing one it needs (vocabulary.ACTION_FIELDS), for any action."""
        self.library.put_minion(mk("Pup", 1, 1, types=["Beast"]))
        self.library.scripts = {"made_up": None}
        for action in V.ACTIONS:
            form = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
            if action in V.ALWAYS_ACTIONS:
                form.trigger.set(V.TRIGGERS[V.ALWAYS])
            form.action.set(V.ACTIONS[action])
            form.show_details()
            for var in (form.count, form.amount, form.attack, form.health):
                if not var.get().strip() or var.get().strip() == "0":
                    var.set("1")
            if action == V.SUMMON_COMBINED:
                form.parts.set("Pup, Me")
            if action == V.GRANT:
                form.set_granted({"trigger": V.DEATHRATTLE, "action": V.DAMAGE,
                                  "target": V.ALL_ENEMIES, "amount": 1})
            effect = form.get_effect()
            validate_effect(effect)
            required, optional = V.ACTION_FIELDS[action]
            self.assertLessEqual(required, set(effect), action)
            form.destroy()

    def test_form_removes_only_the_ticked_keywords(self):
        """Catches: the ticks not saved, or none ticked saved as an empty (refused) list."""
        form = EffectEditor(self.holder, self.library, FakePrompts())
        form.action.set(V.ACTIONS[V.REMOVE_KEYWORDS])
        form.show_details()
        self.assertNotIn(V.KEYWORD_LIST, form.get_effect())
        form.removed[V.REBORN].set(True)
        self.assertEqual(form.get_effect()[V.KEYWORD_LIST], [V.REBORN])

    def test_switching_action_resets_target_to_one_that_fits(self):
        """Catches: a buff target left in place after switching to damage (an unusable effect)."""
        form = EffectEditor(self.holder, self.library, FakePrompts())
        form.action.set(V.ACTIONS[V.BUFF])
        form.show_details()
        form.action.set(V.ACTIONS[V.DAMAGE])
        form.show_details()
        self.assertEqual(form.get_effect()["target"], V.ALL_ENEMIES)


class EffectEditorNewFieldTests(WindowCase):
    def form(self, trigger, action):
        form = EffectEditor(self.holder, self.library, FakePrompts())
        form.trigger.set(V.TRIGGERS[trigger])
        form.action.set(V.ACTIONS[action])
        form.show_details()
        return form

    def test_avenge_times_and_give_keyword(self):
        """Catches: the avenge count, times, or chosen keyword not reaching the stored effect."""
        form = self.form(V.AVENGE, V.GIVE_KEYWORD)
        form.avenge.set("4")
        form.times.set("2")
        form.target.set(V.FRIEND_TARGETS[V.ADJACENT_FRIENDS])
        form.keyword.set(V.display(V.REBORN))
        self.assertEqual(form.get_effect(), {
            "trigger": V.AVENGE, "action": V.GIVE_KEYWORD, "avenge": 4, "times": 2,
            "target": V.ADJACENT_FRIENDS, "keyword": V.REBORN})

    def test_custom_effect_lists_loaded_files_with_description(self):
        """Catches: the custom picker not offering loaded effect files or not showing what one does."""
        self.library.scripts = load_scripts([EXAMPLES_DIR])
        form = self.form(V.WHEN_ATTACKED, V.CUSTOM)  # first file (A-Z) is chosen for you
        self.assertEqual(form.get_effect(), {"trigger": V.WHEN_ATTACKED, "action": V.CUSTOM,
                                             "script": "gain_attackers_attack"})
        self.assertIn("attacker", form.script_note.get())

    def test_reload_effect_files_button(self):
        """Catches: reloading not replacing the loaded effect files."""
        prompts = FakePrompts()
        tab = MinionsTab(self.holder, self.library, prompts, dialog=self.dialog)
        tab.reload_scripts(loader=lambda: {"one": object()})
        self.assertEqual((list(self.library.scripts), prompts.infos), (["one"], ["1 effect file(s) loaded."]))


class MinionsTabTests(WindowCase):
    def make_tab(self, prompts=None):
        return MinionsTab(self.holder, self.library, prompts or FakePrompts(), dialog=self.dialog)

    def test_filters_by_search_tier_and_type(self):
        """Catches: a filter being ignored or hiding the wrong minions."""
        self.seed(mk("Alley Cat", 1, 1, types=["Beast"]), mk("Tabby", 1, 1, tier=2, types=["Beast"]),
                  mk("Bot", 1, 1, tier=2, types=["Mech"]))
        tab = self.make_tab()
        tab.filter.tier.set("2")
        self.assertEqual(tab.table.get_children(), ("Bot", "Tabby"))
        tab.filter.kind.set("Mech")
        self.assertEqual(tab.table.get_children(), ("Bot",))
        tab.filter.tier.set("All tiers")
        tab.filter.kind.set("All types")
        tab.filter.search.set("cat")
        self.assertEqual(tab.table.get_children(), ("Alley Cat",))

    def test_catalog_minions_are_listed_read_only_and_golden_is_a_checkbox(self):
        """Catches: the card catalog missing from the list, its golden copies shown by default or
        impossible to show, a catalog minion opening the editor, or Copy not making an editable one."""
        self.library.minions["Cat"] = mk("Cat", 2, 2)
        self.library.minions["Cat (golden)"] = mk("Cat (golden)", 4, 4)
        self.library.catalog = {"Cat", "Cat (golden)"}
        self.library.catalog_golden = {"Cat (golden)"}
        self.library.put_minion(mk("Own (golden)", 1, 1))   # a custom golden-looking name stays visible
        prompts = FakePrompts(texts=["Cat copy"])
        tab = self.make_tab(prompts)
        self.assertEqual(tab.table.get_children(), ("Cat", "Own (golden)"))
        tab.filter.golden.set(True)
        self.assertEqual(tab.table.item("Cat", "values")[0], "Catalog")
        self.assertIn("Cat (golden)", tab.table.get_children())
        tab.table.selection_set("Cat")
        guarded(prompts, tab.edit)()
        self.assertEqual((self.opened, len(prompts.errors)), ([], 1))
        tab.copy()
        self.assertEqual(self.saved().minions["Cat copy"].attack, 2)
        self.assertEqual(list(self.saved().minions), ["Own (golden)", "Cat copy"])

    def test_delete_in_use_shows_problem(self):
        """Catches: deleting a minion a warband needs, or crashing instead of explaining."""
        self.seed(mk("Rat", 1, 1), warbands=[Warband("Left", 1, [Slot("Rat")])])
        prompts = FakePrompts(confirms=[True])
        tab = self.make_tab(prompts)
        make_real(tab.table)         # else Tk 9 drops the selection event it sends to a never-shown table
        tab.table.selection_set("Rat")
        tab.update()                 # the selection event a click makes (it ungreys Delete)
        find_button(tab, "Delete").invoke()
        self.assertIn("still used by: warband 'Left'", prompts.errors[0])
        self.assertIn("Rat", self.saved().minions)

    def test_copy_and_delete(self):
        """Catches: copy not saved, or delete removing the wrong minion."""
        self.seed(mk("Rat", 2, 3))
        changes = []
        tab = MinionsTab(self.holder, self.library, FakePrompts(texts=["Rat 2"], confirms=[True]),
                         on_change=lambda: changes.append(1), dialog=self.dialog)
        tab.table.selection_set("Rat")
        tab.copy()
        tab.table.selection_set("Rat")
        tab.delete()
        self.assertEqual(list(self.saved().minions), ["Rat 2"])
        self.assertEqual((tab.table.get_children(), len(changes)), (("Rat 2",), 2))

    def test_edit_opens_form_for_selected_minion(self):
        """Catches: the edit form opening empty or for a different minion."""
        self.seed(mk("Ant", 1, 1), mk("Bee", 4, 5))
        tab = self.make_tab()
        tab.table.selection_set("Bee")
        tab.edit()
        title, form = self.opened[0]
        self.assertEqual((title, form.name.get(), form.attack.get()), ("Edit Bee", "Bee", "4"))

    def test_types_editor_adds_and_refuses_removing_used_type(self):
        """Catches: new types not saved, or a type in use being removed."""
        self.seed(mk("Cat", 1, 1, types=["Beast"]))
        prompts = FakePrompts()
        editor = TypesEditor(self.holder, self.library, prompts)
        editor.new_type.set("Naga")
        editor.add()
        editor.type_list.selection_set(self.library.types.index("Beast"))
        editor.type_list.event_generate("<<ListboxSelect>>")
        find_button(editor, "Remove selected").invoke()
        self.assertIn("Naga", self.saved().types)
        self.assertIn("Beast", self.saved().types)
        self.assertIn("Cannot remove type", prompts.errors[0])


class WarbandsTabTests(WindowCase):
    def test_build_a_warband_from_scratch(self):
        """Catches: add/move/set-stats/tier changes not reaching the saved warband, or landing on the wrong slot."""
        self.seed(mk("Ant", 1, 1), mk("Bee", 2, 2))
        tab = WarbandsTab(self.holder, self.library, FakePrompts(texts=["Mine"]))
        tab.new()
        for name in ("Ant", "Bee"):
            tab.picker.selection_set(name)
            tab.add_selected()
        tab.board.selection_set("1")
        tab.move(-1)
        tab.board.selection_set("1")
        tab.slot_attack.set("7")
        tab.slot_health.set("8")
        tab.set_stats()
        tab.tier.set("4")
        tab.set_tier()
        mine = self.saved().warbands["Mine"]
        self.assertEqual((mine.tier, mine.slots), (4, [Slot("Bee"), Slot("Ant", 7, 8)]))
        self.assertEqual(tab.board.item("1")["values"][2], "7/8")

    def test_board_full_is_refused(self):
        """Catches: a warband growing past the board size."""
        self.seed(mk("Ant", 1, 1), warbands=[Warband("Full", 1, [Slot("Ant")] * V.BOARD_SIZE)])
        prompts = FakePrompts()
        tab = WarbandsTab(self.holder, self.library, prompts)
        tab.picker.selection_set("Ant")
        [w for w in tab.picker.master.master.winfo_children() if w.winfo_class() == "TButton"][0].invoke()
        self.assertIn(f"at most {V.BOARD_SIZE}", prompts.errors[0])
        self.assertEqual(len(self.saved().warbands["Full"].slots), V.BOARD_SIZE)

    def test_rename_remove_and_delete(self):
        """Catches: rename leaving the old warband behind, remove taking the wrong slot, delete not saved."""
        self.seed(mk("Ant", 1, 1), mk("Bee", 1, 1),
                  warbands=[Warband("Old", 1, [Slot("Ant"), Slot("Bee")])])
        tab = WarbandsTab(self.holder, self.library, FakePrompts(texts=["New"], confirms=[True]))
        tab.rename()
        tab.board.selection_set("0")
        tab.remove()
        self.assertEqual({n: [s.minion for s in w.slots] for n, w in self.saved().warbands.items()},
                         {"New": ["Bee"]})
        tab.delete()
        self.assertEqual(self.saved().warbands, {})

    def test_reset_stats_goes_back_to_base(self):
        """Catches: reset leaving the buffed stats in place."""
        self.seed(mk("Ant", 1, 1), warbands=[Warband("W", 1, [Slot("Ant", 9, 9)])])
        tab = WarbandsTab(self.holder, self.library, FakePrompts())
        tab.board.selection_set("0")
        tab.reset_stats()
        self.assertEqual(self.saved().warbands["W"].slots, [Slot("Ant")])


class ImportedTextTests(unittest.TestCase):
    def test_hero_numbers_are_shown_when_known(self):
        """Catches: an imported hero's health and damage taken hidden from the warband tab."""
        self.assertIn("Hero health: 18 (armor not counted), damage taken this game: 12",
                      describe_imported(Warband("W", 1, hero_health=18, hero_damage=12)))
        self.assertEqual(describe_imported(Warband("W", 1)), "")


class BattleTabTests(WindowCase):
    def setUp(self):
        super().setUp()
        self.seed(mk("Rat", 1, 1), mk("Giant", 50, 50),
                  warbands=[Warband("Left", 1, [Slot("Rat")]), Warband("Right", 1, [Slot("Giant")])])
        self.prompts = FakePrompts()
        self.tab = BattleTab(self.holder, self.library, self.prompts)
        self.tab.side_a.set("Left")
        self.tab.side_b.set("Right")

    def test_win_odds_credits_the_stronger_warband(self):
        """Catches: odds shown for the wrong side, or the battle count ignored."""
        self.tab.runs.set("25")
        self.tab.win_odds()
        self.assertIn("25 battles", self.tab.text())
        self.assertIn("B (Right) wins:    100%", self.tab.text())

    def test_watch_one_shows_steps_and_result(self):
        """Catches: the play-by-play missing its steps or its result line."""
        self.tab.watch_one()
        self.assertIn(" attacks ", self.tab.text())
        self.assertIn("Result: B wins and deals 2 damage", self.tab.text())

    def test_player_cards_take_part(self):
        """Catches: the Battle tab leaving player cards out of win odds or the play-by-play."""
        from autobattle.models import PlayerCard
        self.library.put_player_card(PlayerCard("Blast", V.HERO_POWER, [
            {"trigger": V.START_OF_COMBAT, "action": V.DAMAGE, "target": V.ALL_ENEMIES, "amount": 99}]))
        self.library.warbands["Left"].extras.append(
            {"card": "", "kind": V.HERO_POWER, "values": [], "player_card": "Blast"})
        self.tab.runs.set("10")
        self.tab.win_odds()
        self.assertIn("A (Left) wins:    100%", self.tab.text())
        self.tab.watch_one()
        self.assertIn("Result: A wins", self.tab.text())

    def test_missing_pick_is_explained(self):
        """Catches: a crash when a warband is not picked."""
        self.tab.side_b.set("")
        [w for w in self.tab.winfo_children()[1].winfo_children() if w["text"] == "Win odds"][0].invoke()
        self.assertIn("Pick warband A and warband B", self.prompts.errors[0])


class AppTests(WindowCase):
    def test_new_warband_reaches_battle_tab_when_switching_tabs(self):
        """Catches: the Battle tab offering a stale list of warbands."""
        notebook = build_app(self.holder, self.library, FakePrompts(), builds_folder=self.path.parent,
                             replay_options={"logs": lambda: []},
                             tavern_options={"load": lambda: ([], {})})
        self.assertEqual([notebook.tab(t, "text") for t in notebook.tabs()],
                         ["Minions", "Player cards", "Warbands", "Battle", "Tavern", "Game versions", "Game replay"])
        self.seed(warbands=[Warband("Fresh")])
        battle = notebook.nametowidget(notebook.tabs()[3])
        make_real(notebook)       # else Tk 9 drops the tab-changed event it sends to a never-shown notebook
        notebook.select(battle)   # a real tab switch
        box = battle.pickers[0]   # a lone value comes back as one string, not a tuple
        shown = lambda: list(box.tk.splitlist(box["values"]))
        wait_until(notebook, lambda: shown() == ["Fresh"], seconds=5)   # Tk 9 delivers it a little later
        self.assertEqual(shown(), ["Fresh"])



class NavigationTests(WindowCase):
    """Back and Forward in the main window: buttons, shortcuts, what counts as a step."""

    def build(self, **replay):
        notebook = build_app(self.holder, self.library, FakePrompts(), builds_folder=self.path.parent,
                             replay_options={"logs": lambda: [], "games": self.path.parent, **replay},
                             tavern_options={"load": lambda: ([], {})})
        make_real(notebook)   # Tk 9 sends no tab-changed event to a never-shown notebook
        return notebook, notebook.navigator

    def tab(self, notebook, number):
        return notebook.nametowidget(notebook.tabs()[number])

    def enabled(self, button):
        return button.instate(["!disabled"])

    def test_buttons_start_greyed_and_follow_the_steps(self):
        # Catches: buttons that never grey, or tab changes the program makes itself filling the history.
        notebook, nav = self.build()
        self.assertEqual(nav.back_button["text"], "Back")
        self.assertEqual(nav.forward_button["text"], "Forward")
        self.assertEqual((self.enabled(nav.back_button), self.enabled(nav.forward_button)), (False, False))
        notebook.select(self.tab(notebook, 2))
        nav.note()
        self.assertEqual((self.enabled(nav.back_button), self.enabled(nav.forward_button)), (True, False))
        nav.back()
        self.holder.update()
        self.assertEqual(notebook.select(), notebook.tabs()[0])
        self.assertEqual((self.enabled(nav.back_button), self.enabled(nav.forward_button)), (False, True))
        nav.forward()
        self.holder.update()
        self.assertEqual(notebook.select(), notebook.tabs()[2])
        self.assertEqual(len(nav.history.places), 2)   # going back and forward added no step

    def test_a_new_place_after_back_drops_forward(self):
        notebook, nav = self.build()
        for number in (2, 3):
            notebook.select(self.tab(notebook, number))
            nav.note()
        nav.back()
        self.holder.update()
        notebook.select(self.tab(notebook, 5))
        nav.note()
        self.assertFalse(self.enabled(nav.forward_button))

    def test_a_picked_warband_is_part_of_the_place_and_a_deleted_one_is_skipped(self):
        # Catches: Back landing on a warband that no longer exists.
        self.seed(warbands=[Warband("A"), Warband("B")])
        notebook, nav = self.build()
        warbands = self.tab(notebook, 2)
        notebook.select(warbands)
        nav.note()
        warbands.names.selection_clear(0, "end")
        warbands.names.selection_set(1)
        warbands._choose_from_list()
        nav.note(grouped=True)
        self.assertEqual(nav.place_now()[1], "B")
        notebook.select(self.tab(notebook, 3))
        nav.note()
        self.library.delete_warband("B")
        warbands.refresh()
        nav.back()    # B is gone: the place before it (A) comes up
        self.holder.update()
        self.assertEqual(nav.place_now()[0], notebook.tabs()[2])
        self.assertEqual(nav.place_now()[1], "A")
        self.assertEqual(len(nav.history.places), 4)   # moving added and removed nothing

    def test_a_picked_minion_that_a_filter_hides_is_skipped(self):
        self.seed(mk("Alpha", 1, 1), mk("Beta", 1, 1))
        notebook, nav = self.build()
        minions = self.tab(notebook, 0)
        minions.table.selection_set("Alpha")
        nav.note(grouped=True)
        notebook.select(self.tab(notebook, 3))
        nav.note()
        minions.filter.search.set("Beta")   # Alpha is filtered out
        minions.refresh()
        self.assertFalse(nav.exists((notebook.tabs()[0], "Alpha")))
        nav.back()
        self.holder.update()
        self.assertEqual(nav.place_now()[0], notebook.tabs()[0])

    def test_shortcuts_are_bound_to_the_main_window_and_step(self):
        from autobattle import compat
        notebook, nav = self.build()
        back_key, forward_key = compat.navigation_keys()
        self.assertTrue(self.holder.bind(back_key))
        self.assertTrue(self.holder.bind(forward_key))
        notebook.select(self.tab(notebook, 4))
        nav.note()
        self.assertEqual(nav._key(nav.back)(None), "break")
        self.holder.update()
        self.assertEqual(notebook.select(), notebook.tabs()[0])
        self.assertEqual(nav._key(nav.forward)(None), "break")
        self.holder.update()
        self.assertEqual(notebook.select(), notebook.tabs()[4])

    def test_a_read_the_person_made_is_a_step_and_back_reads_the_old_log_again(self):
        # Catches: the program's own read filling the history, and a stuck "program is moving" flag.
        first, second = self.path.parent / "one.log", self.path.parent / "two.log"
        first.write_text("x")
        second.write_text("x")
        notebook, nav = self.build(read=lambda path: ([], None))
        replay = self.tab(notebook, 6)
        notebook.select(replay)
        nav.note()
        replay.read_log(first, background=False)
        replay.read_log(second, background=False)
        places = list(nav.history.places)
        self.assertEqual([p[1] for p in places[-2:]], [(str(first), None), (str(second), None)])
        nav.back()
        self.assertTrue(wait_until(self.holder, lambda: nav.history._quiet == 0))
        self.assertEqual(replay.read_path, first)
        self.assertEqual(nav.history.places, places)
        self.assertTrue(self.enabled(nav.forward_button))


class TavernTabTests(WindowCase):
    def test_list_restarts_grows_and_watches(self):
        """Catches: a restart that keeps old rows, a list that stops growing as it nears the bottom,
        or a click that does not mark the minion as watched."""
        from autobattle.gui.art_loader import ArtLoader
        from autobattle.gui.tavern_tab import TavernTab, cell_at
        from tests.test_tavern import CARDS, RULES
        tab = TavernTab(self.holder, FakePrompts(), load=lambda: (CARDS, RULES),
                        art=ArtLoader(folder=self.path.parent, fetch=lambda url: b"", threaded=False))
        tab.pack(fill="both", expand=True)
        self.assertTrue(wait_until(tab, lambda: tab.cards is not None), "the card list never loaded")
        self.assertGreaterEqual(tab.feed.count, 50)
        tab.seed.set("5")
        tab.restart()
        again = tab.feed.row(1)
        tab.restart()
        self.assertEqual(tab.feed.row(1), again)
        spot = cell_at(100, 10, tab.feed.count, tab.feed.slots)
        self.assertEqual(spot, (1, 0))
        self.assertIsNone(cell_at(5, 10, tab.feed.count, tab.feed.slots))

    def test_missing_rules_show_a_message_not_an_error(self):
        """Catches: a tab that raises in the background (or stays on "Loading") when the tavern rules
        are missing a tier, as on a fresh install before the card data is imported."""
        from autobattle.gui.art_loader import ArtLoader
        from autobattle.gui.tavern_tab import TavernTab
        from tests.test_tavern import CARDS
        tab = TavernTab(self.holder, FakePrompts(), load=lambda: (CARDS, {}),
                        art=ArtLoader(folder=self.path.parent, fetch=lambda url: b"", threaded=False))
        tab.pack(fill="both", expand=True)
        self.assertTrue(wait_until(tab, lambda: tab.load_problem is not None), "no message appeared")
        self.assertIn("no copy count", tab.status.get() + tab.odds_panel.status.get())
        self.assertIsNone(tab.cards)
        self.assertEqual(tab.odds_panel.rows, [])

    def test_odds_page_follows_the_boxes_and_fills_the_small_tables(self):
        """Catches: an Odds page that ignores the tier / cards-taken boxes, shows no minion row,
        or leaves the tier, turn and refresh tables empty for a picked minion."""
        from autobattle.gui.art_loader import ArtLoader
        from autobattle.gui.tavern_tab import TavernTab
        from tests.test_tavern import CARDS, GOLD_RULES
        tab = TavernTab(self.holder, FakePrompts(), load=lambda: (CARDS, GOLD_RULES),
                        art=ArtLoader(folder=self.path.parent, fetch=lambda url: b"", threaded=False))
        tab.pack(fill="both", expand=True)
        self.assertTrue(wait_until(tab, lambda: tab.cards is not None), "the card list never loaded")
        panel = tab.odds_panel
        tab.tier.set("2")
        tab.hidden.set("0")
        self.assertEqual(len(panel.table.get_children()), len(panel.rows))
        self.assertGreater(len(panel.rows), 0)
        before = {r.card_id: r.copies for r in panel.rows}
        tab.hidden.set("-1")
        self.assertEqual(panel.rows, [])                    # a bad box is a line of text, not a pop-up
        tab.hidden.set("0")
        panel.search.set("bravo")
        self.assertEqual(list(panel.table.get_children()), ["B1"])
        make_real(panel.table)    # else Tk 9 drops the selection event it sends to a never-shown table
        panel.table.selection_set("B1")
        wait_until(panel, lambda: panel.tier_table.get_children(), seconds=5)   # the selection event can arrive late
        self.assertEqual(len(panel.tier_table.get_children()), 6)
        self.assertEqual(len(panel.turn_table.get_children()), 10)
        self.assertEqual(len(panel.roll_table.get_children()), 5)
        self.assertIn("B1", before)


class ImportDialogTests(WindowCase):
    def make(self, prompts=None, cards=None, catalog=None):
        """The dialog on the made-up log. cards: a made-up card file's entries, or none.
        catalog: a made-up effect catalog's cards, or none."""
        from autobattle.gui.import_dialog import ImportDialog
        from tests.test_import import fake_log
        log = Path(self.path.parent, "Power.log")
        log.write_text(fake_log())
        card_file = Path(self.path.parent, "cards.json")
        if cards is not None:
            card_file.write_text(json.dumps(cards))
        catalog_file = Path(self.path.parent) / "card_effects.json"
        if catalog is not None:
            catalog_file.write_text(json.dumps({"cards": catalog}))
        self.imported = []
        dialog = ImportDialog(self.holder, self.library, prompts or FakePrompts(),
                              on_imported=self.imported.append, logs=[log], card_file=card_file,
                              catalog_file=catalog_file)
        dialog.read_now()
        dialog.table.selection_set("0")
        dialog._combat_chosen()
        return dialog

    def test_match_by_creating_then_import(self):
        """Catches: the dialog importing with unmatched cards, or not saving warbands."""
        prompts = FakePrompts()
        dialog = self.make(prompts)
        guarded(prompts, dialog.import_selected)()
        self.assertIn("Match every game card first", prompts.errors[0])
        self.assertIn("match cards by hand", dialog.status.get())
        for card in ("FAKE_1", "FAKE_2", "FAKE_3", "FAKE_9"):
            dialog.card_table.selection_set(card)
            dialog.match_selected()
        dialog.label.set("Test")
        dialog.import_selected()
        self.assertEqual(self.imported, [["Test (you)", "Test (opponent)"]])
        self.assertIn("Fake One", self.library.minions)
        self.assertIn("Test (opponent)", Library.load(self.path).warbands)

    def test_match_to_existing_minion(self):
        self.library.put_minion(mk("Mine", 1, 1))
        dialog = self.make()
        dialog.card_table.selection_set("FAKE_2")
        dialog.choice.set("Mine")
        dialog.match_selected()
        self.assertEqual(self.library.card_ids["FAKE_2"], "Mine")
        self.assertEqual(dialog.card_table.item("FAKE_2")["values"][2], "Mine")

    def test_card_file_matches_automatically(self):
        """Catches: the card file not used, or its names not reaching the import."""
        from tests.test_import import FAKE_CARDS
        dialog = self.make(cards=FAKE_CARDS)
        self.assertIn("Added 6 minion(s) and player card(s)", dialog.status.get())
        self.assertIn("0 got effects", dialog.status.get())
        self.assertEqual(dialog.card_table.item("FAKE_1")["values"][2], "Card One")

    def test_catalog_effects_arrive_with_import(self):
        """Catches: the import dialog not applying or not saving catalog effects."""
        from tests.test_import import FAKE_CARDS
        effect = {"trigger": V.DEATHRATTLE, "action": V.BUFF, "target": V.ALL_FRIENDS, "attack": 1, "health": 1}
        mark = {"trigger": V.START_OF_COMBAT, "action": V.DESTROY, "target": V.SELF}
        dialog = self.make(cards=FAKE_CARDS, catalog={"FAKE_1": [effect], "FAKE_MARK": [mark]})
        self.assertIn("2 got effects", dialog.status.get())
        self.assertEqual(Library.load(self.path).player_cards["Card Mark"].effects, [mark])
        self.assertEqual(Library.load(self.path).minions["Card One"].effects, [effect])
        self.assertEqual(dialog.card_table.item("FAKE_9")["values"][2], "NOT MATCHED")
        dialog.card_table.selection_set("FAKE_9")
        dialog.match_selected()
        dialog.import_selected()
        extras = self.library.warbands[self.imported[0][0]].extras
        self.assertEqual(extras[0]["name"], "Card Power")

    def test_warbands_tab_shows_imported_extras(self):
        """Catches: hand and player cards imported but invisible in the window."""
        self.library.put_minion(mk("Mine", 1, 1))
        self.library.put_warband(Warband("W", 1, [Slot("Mine")], hand=[Slot("Mine")],
                                         extras=[{"card": "X", "name": "Pow", "kind": "hero_power",
                                                  "values": [3, 0]}]))
        tab = WarbandsTab(self.holder, self.library, FakePrompts())
        self.assertIn("Hand (not simulated yet): Mine", tab.extras_text.get())
        self.assertEqual(tab.player_list.get(0),
                         "Hero power: Pow (3) - not in your library: ignored in battle")

    def test_warbands_tab_opens_it(self):
        tab = WarbandsTab(self.holder, self.library, FakePrompts(), dialog=self.dialog)
        tab.open_import()
        self.assertEqual(self.opened[0][0], "Import from game log")


class PlayerCardTests(WindowCase):
    def test_editor_offers_only_player_triggers_and_targets(self):
        """Catches: a player card form offering 'deathrattle' or 'this minion'."""
        editor = EffectEditor(self.holder, self.library, FakePrompts(), for_player=True)
        self.assertNotIn(V.TRIGGERS[V.DEATHRATTLE], editor.triggers.values())
        self.assertNotIn(V.SELF, editor.targets(V.BUFF))
        self.assertNotIn(V.FRIEND_TO_LEFT, editor.targets(V.BUFF))
        self.assertIn(V.HIGHEST_HEALTH_FRIEND, editor.targets(V.BUFF))
        self.assertIn(V.SELF, EffectEditor(self.holder, self.library, FakePrompts()).targets(V.BUFF))

    def test_counter_choice_is_saved_in_the_effect(self):
        """Catches: the 'also + counter' choice not reaching the stored effect."""
        editor = EffectEditor(self.holder, self.library, FakePrompts())
        editor.trigger.set(V.TRIGGERS[V.START_OF_COMBAT])
        editor.action.set(V.ACTIONS[V.BUFF])
        editor.show_details()
        editor.counter_vars["health"].set(V.COUNTERS[2])
        self.assertEqual(editor.get_effect()["counters"], {"health": 2})
        editor.counter_vars["health"].set("nothing")
        self.assertNotIn("counters", editor.get_effect())

    def test_tab_adds_edits_and_deletes(self):
        """Catches: the Player cards tab not saving, renaming or deleting."""
        from autobattle.gui.player_cards_tab import PlayerCardsTab
        changes = []
        tab = PlayerCardsTab(self.holder, self.library, FakePrompts(confirms=[True]),
                             on_change=lambda: changes.append(1), dialog=self.dialog)
        tab.add()
        editor = self.opened[-1][1]
        editor.name.set("Pow")
        editor.add_effect({"trigger": V.START_OF_COMBAT, "action": V.BUFF, "target": V.ALL_FRIENDS,
                           "attack": 1, "health": 1})
        editor.save()
        self.assertEqual(Library.load(self.path).player_cards["Pow"].kind, V.HERO_POWER)
        self.assertIn("+1/+1", tab.table.item("Pow")["values"][2])
        tab.table.selection_set("Pow")
        tab.edit()
        self.opened[-1][1].name.set("Power")
        self.opened[-1][1].save()
        tab.table.selection_set("Power")
        tab.delete()
        self.assertEqual((self.library.player_cards, len(changes)), ({}, 3))

    def test_warbands_tab_adds_and_removes_player_cards(self):
        """Catches: hand-made warbands unable to use player cards."""
        from autobattle.models import PlayerCard
        self.library.player_cards["Pow"] = PlayerCard("Pow", V.TRINKET, [
            {"trigger": V.START_OF_COMBAT, "action": V.BUFF, "target": V.ALL_FRIENDS,
             "attack": 1, "health": 1}])
        self.seed(warbands=[Warband("W")])
        tab = WarbandsTab(self.holder, self.library, FakePrompts())
        tab.add_player_card()
        self.assertEqual(self.library.warbands["W"].extras[0]["player_card"], "Pow")
        self.assertEqual(tab.player_list.get(0), "Trinket: Pow - 1 effect(s)")
        self.library.player_cards["Pow"].effects.clear()
        tab.refresh()
        self.assertEqual(tab.player_list.get(0), "Trinket: Pow - no effects yet")
        tab.player_list.selection_set(0)
        tab.remove_player_card()
        self.assertEqual(self.library.warbands["W"].extras, [])



class AttachedWindowTests(WindowCase):
    def test_attached_kind_gets_minion_choices_in_the_effect_form(self):
        """Catches: an attached card's form hiding deathrattle and 'this minion'."""
        from autobattle.gui.player_cards_tab import PlayerCardEditor
        editor = PlayerCardEditor(self.holder, self.library, FakePrompts(), dialog=self.dialog)
        editor.kind.set(V.PLAYER_CARD_KINDS[V.ATTACHED])
        editor.open_effect_dialog()
        self.assertIn(V.TRIGGERS[V.DEATHRATTLE], self.opened[-1][1].triggers.values())
        editor.kind.set(V.PLAYER_CARD_KINDS[V.TRINKET])
        editor.open_effect_dialog()
        self.assertNotIn(V.TRIGGERS[V.DEATHRATTLE], self.opened[-1][1].triggers.values())

    def test_warbands_tab_names_linked_attachments(self):
        """Catches: attached cards with effects invisible on the Warbands tab."""
        from autobattle.models import PlayerCard
        self.library.put_minion(mk("Host", 1, 1))
        self.library.put_player_card(PlayerCard("Charm", V.ATTACHED))
        self.library.put_warband(Warband("W", 1, [Slot("Host", attached=[
            {"card": "X", "name": "Charm", "count": 1, "values": [], "player_card": "Charm"},
            {"card": "Y", "count": 1, "values": []}])]))
        text = WarbandsTab(self.holder, self.library, FakePrompts()).extras_text.get()
        self.assertIn("Charm on Host", text)
        self.assertIn("buffs already in the stats: 1", text)



class PerCombatWindowTests(WindowCase):
    def test_form_saves_limit_and_friendly_type(self):
        """Catches: the 'Max/combat' or 'Only friendly' choice not reaching the stored effect."""
        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        editor.trigger.set(V.TRIGGERS[V.FRIEND_DIES])
        editor.show_details()
        editor.limit.set("1")
        editor.event_kind.set(self.library.types[0])
        effect = editor.get_effect()
        self.assertEqual((effect["limit"], effect["event_type"]), (1, self.library.types[0]))
        editor.trigger.set(V.TRIGGERS[V.HAS_SPACE])
        editor.show_details()
        self.assertNotIn("limit", editor.get_effect())
        self.assertNotIn("event_type", editor.get_effect())

    def test_form_saves_the_attack_a_mission_waits_for(self):
        """Catches: the 'At least' number not reaching the stored effect, or sticking on other triggers."""
        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        editor.trigger.set(V.TRIGGERS[V.REACHES_ATTACK])
        editor.show_details()
        editor.at_least.set("9")
        self.assertEqual(editor.get_effect()["at_least"], 9)
        editor.trigger.set(V.TRIGGERS[V.FRIEND_DIES])
        editor.show_details()
        self.assertNotIn("at_least", editor.get_effect())

    def test_form_saves_for_each_minion_with_no_room(self):
        """Catches: the 'for each minion with no room' box not reaching the stored effect, or sticking on other triggers."""
        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        editor.trigger.set(V.TRIGGERS[V.EXCESS_SUMMON])
        editor.show_details()
        self.assertNotIn(V.EACH_EXCESS, editor.get_effect())
        editor.each_excess.set(True)
        self.assertIs(editor.get_effect()[V.EACH_EXCESS], True)
        editor.trigger.set(V.TRIGGERS[V.FRIEND_DIES])
        editor.show_details()
        self.assertNotIn(V.EACH_EXCESS, editor.get_effect())

    def test_form_saves_buff_filters_aura_tier_and_hand_discard(self):
        """Catches: the keyword / odd-even tier / highest tier / discard choices not reaching the stored effect,
        or sticking when left on 'any'."""
        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        editor.action.set(V.ACTIONS[V.BUFF])
        editor.show_details()
        self.assertNotIn(V.WITH_KEYWORD, editor.get_effect())
        editor.with_keyword.set(V.KEYWORD_CHOICES[V.DIVINE_SHIELD])
        editor.tier_parity.set("odd")
        effect = editor.get_effect()
        self.assertEqual((effect[V.WITH_KEYWORD], effect[V.TIER_PARITY]), (V.DIVINE_SHIELD, "odd"))
        editor.trigger.set(V.TRIGGERS[V.ALWAYS])
        editor.action.set(V.ACTIONS[V.AURA_ATTACK])
        editor.show_details()
        editor.aura_attack.set("2")
        self.assertNotIn(V.MAX_TIER_FIELD, editor.get_effect())
        editor.aura_max_tier.set("3")
        self.assertEqual(editor.get_effect()[V.MAX_TIER_FIELD], 3)
        editor.trigger.set(V.TRIGGERS[V.DEATHRATTLE])
        editor.action.set(V.ACTIONS[V.SUMMON])
        editor.show_details()
        editor.discard_hand.set("2")
        editor.summon.set("Me")
        self.assertEqual(editor.get_effect()[V.DISCARD_HAND], 2)

    def test_type_used_by_an_event_filter_cannot_be_removed(self):
        """Catches: removing a type that an effect still counts on."""
        kind = self.library.types[0]
        self.library.put_minion(mk("Watcher", 1, 1, effects=[
            {"trigger": V.FRIEND_DIES, "action": V.SUMMON, "minion": "Watcher", "count": 1, "event_type": kind}]))
        with self.assertRaisesRegex(DataError, "Watcher"):
            self.library.remove_type(kind)



class VersionsTabTests(WindowCase):
    def setUp(self):
        super().setUp()
        self.folder = self.path.parent / "builds"
        self.fetched = []

    def tab(self):
        from autobattle.gui.versions_tab import VersionsTab
        self.prompts = FakePrompts()
        return VersionsTab(self.holder, self.library, self.prompts, folder=self.folder,
                           fetch=lambda url: self.fetched.append(url) or self.files[url.split("/")[-3]])

    def put_files(self, **by_build):
        import json as _json
        self.files = {b.strip("b"): _json.dumps(cards).encode() for b, cards in by_build.items()}

    def test_builds_from_warbands_can_be_downloaded_and_compared(self):
        """Catches: builds of imported warbands not listed, a download not saved, or the
        comparison ignoring 'only cards in my library'."""
        from autobattle.card_file import download_build
        mine = {"id": "FAKE_1", "name": "Mine", "type": "MINION", "techLevel": 1, "attack": 1, "health": 1}
        other = {"id": "FAKE_2", "name": "Other", "type": "MINION", "techLevel": 1, "attack": 1, "health": 1}
        self.put_files(b10=[mine, other], b11=[{**mine, "attack": 5}, {**other, "health": 7}])
        self.library.put_minion(mk("Mine", 1, 1))
        self.library.card_ids["FAKE_1"] = "Mine"
        self.library.put_warband(Warband("W", 1, [Slot("Mine")], build=11))
        tab = self.tab()
        download_build(10, self.folder, fetch=lambda url: self.files["10"])
        tab.refresh()
        self.assertEqual([tab.build_table.item(i, "values")[1] for i in tab.build_table.get_children()],
                         ["saved", "missing"])
        tab.build_table.selection_set("11")
        tab.download_selected(background=False)
        self.assertEqual((tab.older.get(), tab.newer.get()), ("10", "11"))
        self.assertEqual([c.name for c in tab.compare()], ["Mine"])
        tab.only_mine.set(False)
        self.assertEqual([c.name for c in tab.compare()], ["Mine", "Other"])
        self.assertIn("2 Battlegrounds card(s) differ", tab.status.get())

    def test_failed_download_is_explained(self):
        """Catches: a download error crashing the tab or passing silently."""
        self.put_files(b12=None)
        self.files["12"] = b"not json"
        self.library.put_minion(mk("Mine", 1, 1))
        self.library.put_warband(Warband("W", 1, [Slot("Mine")], build=12))
        tab = self.tab()
        tab.build_table.selection_set("12")
        tab.download_selected(background=False)
        self.assertIn("build 12", self.prompts.errors[0])

    def test_compare_needs_two_different_builds(self):
        """Catches: comparing a build with itself (an empty, misleading result)."""
        from autobattle.card_file import download_build
        tab = self.tab()
        with self.assertRaisesRegex(DataError, "two builds"):
            tab.compare()
        download_build(10, self.folder, fetch=lambda url: b'[{"id": "FAKE_1"}]')
        tab.refresh()
        with self.assertRaisesRegex(DataError, "two different builds"):
            tab.compare()

    def test_warbands_tab_shows_the_build(self):
        """Catches: an imported warband's game build hidden from the user."""
        self.library.put_minion(mk("Mine", 1, 1))
        self.library.put_warband(Warband("W", 1, [Slot("Mine")], build=99))
        self.assertIn("Game build: 99", WarbandsTab(self.holder, self.library, FakePrompts()).extras_text.get())



class GemWindowTests(WindowCase):
    def test_form_builds_both_gem_effects(self):
        """Catches: the form asking a gem play for damage, or losing a gem bonus's numbers."""
        editor = EffectEditor(self.holder, self.library, FakePrompts())
        editor.trigger.set(V.TRIGGERS[V.START_OF_COMBAT])
        editor.action.set(V.ACTIONS[V.PLAY_GEM])
        editor.show_details()
        editor.target.set(V.FRIEND_TARGETS[V.ALL_FRIENDS])
        labels = [w.cget("text") for w in editor.details.winfo_children() if isinstance(w, ttk.Label)]
        self.assertIn("Only type", labels)
        self.assertNotIn("Damage", labels)
        self.assertEqual(editor.get_effect(), {"trigger": V.START_OF_COMBAT, "action": V.PLAY_GEM,
                                               "target": V.ALL_FRIENDS})
        editor.action.set(V.ACTIONS[V.GEM_BONUS])
        editor.show_details()
        editor.attack.set("2")
        editor.health.set("0")
        editor.counter_vars["health"].set(V.COUNTERS[1])
        self.assertEqual(editor.get_effect(), {"trigger": V.START_OF_COMBAT, "action": V.GEM_BONUS,
                                               "attack": 2, "health": 0, "counters": {"health": 1}})

    def test_warbands_tab_shows_gem_size(self):
        self.library.put_minion(mk("Mine", 1, 1))
        self.library.put_warband(Warband("W", 1, [Slot("Mine")], gems=[2, 3]))
        self.assertIn("Gems give +3/+4 each", WarbandsTab(self.holder, self.library, FakePrompts()).extras_text.get())



class BonusKeywordWindowTests(WindowCase):
    def test_form_saves_switches_and_random_keyword(self):
        """Catches: the new choices on the form not reaching the stored effect."""
        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        editor.trigger.set(V.TRIGGERS[V.START_OF_COMBAT])
        editor.show_details()
        editor.keep_keywords.set(True)
        editor.per_type.set(True)
        effect = editor.get_effect()
        self.assertEqual((effect[V.KEEP_KEYWORDS], effect[V.PER_TYPE]), (True, True))
        editor.action.set(V.ACTIONS[V.GIVE_KEYWORD])
        editor.show_details()
        editor.target.set(V.FRIEND_TARGETS[V.SELF])
        editor.keyword.set(V.KEYWORD_CHOICES[V.RANDOM_BONUS_KEYWORD])
        editor.per_type.set(False)
        effect = editor.get_effect()
        self.assertEqual(effect["keyword"], V.RANDOM_BONUS_KEYWORD)
        self.assertNotIn(V.KEEP_KEYWORDS, effect)
        self.assertNotIn(V.PER_TYPE, effect)



from autobattle.gui.effect_editor import NO_COUNTER as NO_CHOICE


class GapWindowTests(WindowCase):
    def test_form_saves_summon_stats_and_own_stat(self):
        """Catches: summon stats or 'also + this minion's attack' not reaching the stored effect."""
        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        editor.trigger.set(V.TRIGGERS[V.DEATHRATTLE])
        editor.show_details()
        self.assertNotIn("attack", editor.get_effect())  # blank keeps the card's own
        boxes = {}
        for widget in editor.details.grid_slaves(column=0):
            if isinstance(widget, ttk.Label) and widget.cget("text") in ("Attack", "Health"):
                row = widget.grid_info()["row"]
                boxes[widget.cget("text")] = str(editor.details.grid_slaves(row=row, column=1)[0].cget("textvariable"))
        self.assertEqual(boxes, {"Attack": str(editor.summon_attack), "Health": str(editor.summon_health)})
        editor.summon_attack.set("1")
        editor.summon_health.set("1")
        editor.stat_vars["attack"].set(V.OWN_STATS["attack"])
        effect = editor.get_effect()
        self.assertEqual((effect["attack"], effect["health"], effect["plus_stat"]), (1, 1, {"attack": "attack"}))
        editor.action.set(V.ACTIONS[V.DAMAGE])
        editor.show_details()
        editor.target.set(V.DAMAGE_TARGETS[V.PREVIOUS_TARGETS])
        editor.amount.set("0")
        editor.stat_vars["attack"].set(NO_CHOICE)
        editor.stat_vars["amount"].set(V.OWN_STATS["attack"])
        effect = editor.get_effect()
        self.assertEqual((effect["target"], effect["plus_stat"]), (V.PREVIOUS_TARGETS, {"amount": "attack"}))



class AwakenWindowTests(WindowCase):
    def test_form_saves_except_summoned(self):
        """Catches: the 'own deaths don't count' box not reaching the stored effect."""
        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        editor.trigger.set(V.TRIGGERS[V.AVENGE])
        editor.show_details()
        editor.avenge.set("3")
        self.assertNotIn(V.EXCEPT_SUMMONED, editor.get_effect())
        editor.except_summoned.set(True)
        self.assertTrue(editor.get_effect()[V.EXCEPT_SUMMONED])
        self.assertNotIn(V.ONLY_ONE, editor.get_effect())
        editor.only_one.set(True)
        self.assertTrue(editor.get_effect()[V.ONLY_ONE])



class DestroyWindowTests(WindowCase):
    def test_form_saves_destroy_and_summon_dead(self):
        """Catches: the return box or the dead-summon count/type not reaching the stored effect."""
        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        editor.action.set(V.ACTIONS[V.DESTROY])
        editor.show_details()
        editor.target.set(V.TARGETS[V.DESTROY][V.SELF])
        self.assertNotIn(V.RETURN_COPY, editor.get_effect())
        editor.return_copy.set(True)
        self.assertEqual(editor.get_effect()["target"], V.SELF)
        self.assertTrue(editor.get_effect()[V.RETURN_COPY])
        editor.return_after_last.set(True)  # wins over the other box
        saved = editor.get_effect()
        self.assertTrue(saved[V.RETURN_AFTER_LAST])
        self.assertNotIn(V.RETURN_COPY, saved)
        editor.action.set(V.ACTIONS[V.SUMMON_DEAD])
        editor.show_details()
        editor.count.set("3")
        self.assertEqual(editor.get_effect(), {"trigger": editor.get_effect()["trigger"],
                                               "action": V.SUMMON_DEAD, "count": 3})
        editor.kind.set(self.library.types[0])
        self.assertEqual(editor.get_effect()["type"], self.library.types[0])

    def test_form_saves_event_trigger_filter(self):
        """Catches: 'only minions with this trigger' not reaching the stored effect."""
        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        editor.trigger.set(V.TRIGGERS[V.FRIEND_ATTACKS])
        editor.show_details()
        self.assertNotIn(V.EVENT_TRIGGER, editor.get_effect())
        editor.event_trigger.set(V.TRIGGERS[V.RALLY])
        self.assertEqual(editor.get_effect()[V.EVENT_TRIGGER], V.RALLY)

    def test_form_saves_game_bonus(self):
        """Catches: the group, numbers or 'already there' switch not reaching the stored
        effect, or a minion's form offering the player-only trigger."""
        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        self.assertNotIn(V.TRIGGERS[V.GAME_SO_FAR], editor.triggers.values())
        editor.action.set(V.ACTIONS[V.GAME_BUFF])
        editor.show_details()
        editor.group.set(self.library.types[0])
        editor.attack.set("5")
        editor.health.set("4")
        saved = editor.get_effect()
        self.assertEqual((saved["group"], saved["attack"], saved["health"]), (self.library.types[0], 5, 4))
        self.assertNotIn(V.POOL_ONLY, saved)
        editor.pool_only.set(True)
        self.assertTrue(editor.get_effect()[V.POOL_ONLY])
        self.assertIn("Me", editor.group_choices())
        editor.trigger.set(V.TRIGGERS[V.AVENGE])
        editor.show_details()
        self.assertNotIn(V.AVENGE_COUNTER, editor.get_effect())
        editor.avenge_counter.set(V.COUNTERS[1])
        self.assertEqual(editor.get_effect()[V.AVENGE_COUNTER], 1)

    def test_form_saves_a_given_effect(self):
        """Catches: the effect to give not reaching the stored effect, a grant saved
        with nothing to give, or the second form not opening through `dialog`."""
        opened = []

        def fake_dialog(parent, title, make):
            opened.append(title)
            inner = make(self.holder, lambda: None)
            inner.action.set(V.ACTIONS[V.SUMMON])
            inner.show_details()
            inner.summon.set("Me")
            inner.count.set("1")
            inner.done()

        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me", dialog=fake_dialog)
        editor.action.set(V.ACTIONS[V.GRANT])
        editor.show_details()
        editor.kind.set(self.library.types[0])
        with self.assertRaises(DataError):
            editor.get_effect()
        def widgets(w):
            yield w
            for child in w.winfo_children():
                yield from widgets(child)
        button = next(w for w in widgets(editor) if isinstance(w, ttk.Button)
                      and w.cget("text") == "Effect to give...")
        button.invoke()
        self.assertEqual(opened, ["Effect to give"])
        saved = editor.get_effect()
        self.assertEqual((saved["action"], saved["effect"]["action"], saved["effect"]["minion"], saved["type"]),
                         (V.GRANT, V.SUMMON, "Me", self.library.types[0]))
        self.assertIn("summon", editor.granted_note.get())

    def test_form_saves_random_summon(self):
        """Catches: the random summon's count or filters not reaching the stored effect."""
        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        editor.trigger.set(V.TRIGGERS[V.DEATHRATTLE])
        editor.action.set(V.ACTIONS[V.SUMMON_RANDOM])
        editor.show_details()
        editor.count.set("2")
        editor.with_deathrattle.set(True)
        saved = editor.get_effect()
        self.assertEqual((saved["count"], saved.get(V.WITH_DEATHRATTLE), saved.get(V.OWN_TIER)), (2, True, None))
        editor.own_tier.set(True)
        self.assertTrue(editor.get_effect()[V.OWN_TIER])
        validate_effect(saved)

    def test_form_saves_first_and_all_types(self):
        """Catches: the 'first' box or the all-types rule not reaching the stored effect, 'first' kept off Start of Combat."""
        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        editor.trigger.set(V.TRIGGERS[V.START_OF_COMBAT])
        editor.action.set(V.ACTIONS[V.DESTROY])
        editor.show_details()
        editor.first.set(True)
        saved = editor.get_effect()
        self.assertTrue(saved[V.FIRST])
        validate_effect(saved)
        editor.trigger.set(V.TRIGGERS[V.DEATHRATTLE])
        editor.show_details()
        self.assertNotIn(V.FIRST, editor.get_effect())
        editor.trigger.set(V.TRIGGERS[V.ALWAYS])
        editor.action.set(V.ACTIONS[V.ALL_TYPES])
        editor.show_details()
        self.assertEqual(editor.get_effect(), {"trigger": V.ALWAYS, "action": V.ALL_TYPES})

    def test_form_saves_attack_now_and_counter_growth(self):
        """Catches: 'they attack immediately' or the counter growth not reaching the stored effect."""
        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        editor.action.set(V.ACTIONS[V.SUMMON])
        editor.show_details()
        editor.summon.set("Me")
        self.assertNotIn(V.ATTACKS_NOW, editor.get_effect())
        editor.attacks_now.set(True)
        self.assertTrue(editor.get_effect()[V.ATTACKS_NOW])
        editor.action.set(V.ACTIONS[V.GROW_COUNTER])
        editor.show_details()
        editor.grown.set(V.COUNTERS[3])
        editor.amount.set("2")
        saved = editor.get_effect()
        self.assertEqual((saved["counter"], saved["amount"]), (3, 2))
        validate_effect(saved)

    def test_form_saves_get_count_and_type(self):
        """Catches: the 'get random' count or type not reaching the stored effect."""
        self.library.put_minion(mk("Pup", 1, 1, types=["Beast"]))
        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        editor.action.set(V.ACTIONS[V.GET_RANDOM])
        editor.show_details()
        editor.count.set("3")
        editor.kind.set("Beast")
        saved = editor.get_effect()
        self.assertEqual((saved["count"], saved["type"]), (3, "Beast"))

    def test_form_saves_plain_dead_copies(self):
        """Catches: the 'plain copies' box not reaching the stored effect."""
        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        editor.action.set(V.ACTIONS[V.SUMMON_DEAD])
        editor.show_details()
        self.assertNotIn(V.PLAIN, editor.get_effect())
        editor.plain.set(True)
        self.assertTrue(editor.get_effect()[V.PLAIN])

    def test_form_saves_copy_stats(self):
        """Catches: the copy's set stats not reaching the stored effect, or
        blank boxes saved as stats (blank: the original's own)."""
        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        editor.action.set(V.ACTIONS[V.SUMMON_COPY])
        editor.show_details()
        self.assertNotIn("attack", editor.get_effect())
        editor.summon_attack.set("3")
        editor.summon_health.set("3")
        saved = editor.get_effect()
        self.assertEqual((saved["attack"], saved["health"]), (3, 3))
        validate_effect(saved)

    def test_form_saves_spell_choices(self):
        """Catches: the tavern-spell switch or a new health number not reaching
        the stored effect, or a target's own stat offered where it can't work."""
        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        editor.action.set(V.ACTIONS[V.BUFF])
        editor.show_details()
        self.assertNotIn(V.TAVERN_SPELL, editor.get_effect())
        editor.tavern_spell.set(True)
        self.assertTrue(editor.get_effect()[V.TAVERN_SPELL])
        editor.action.set(V.ACTIONS[V.SET_HEALTH])
        editor.show_details()
        editor.amount.set("3")
        saved = editor.get_effect()
        self.assertEqual((saved["action"], saved["amount"]), (V.SET_HEALTH, 3))
        validate_effect(saved)

    def test_form_saves_summon_from_hand(self):
        """Catches: the hand pick, type or first bonus not reaching the stored effect,
        or a 0 bonus stored."""
        editor = EffectEditor(self.holder, self.library, FakePrompts(), own_name="Me")
        editor.action.set(V.ACTIONS[V.SUMMON_FROM_HAND])
        editor.show_details()
        editor.count.set("2")
        self.assertEqual(editor.get_effect(), {"trigger": editor.get_effect()["trigger"],
                                               "action": V.SUMMON_FROM_HAND, "count": 2,
                                               "pick": "highest_attack"})
        editor.pick.set(V.HAND_PICKS["random"])
        editor.kind.set(self.library.types[0])
        editor.hand_attack.set("7")
        saved = editor.get_effect()
        self.assertEqual((saved["pick"], saved["type"], saved["attack"]), ("random", self.library.types[0], 7))
        self.assertNotIn("health", saved)
        validate_effect(saved)


if __name__ == "__main__":
    unittest.main()


class BackgroundTests(unittest.TestCase):
    def wait(self, work):
        """Run work through in_background on the hidden window; (value, error)."""
        import time
        from autobattle.gui.widgets import in_background
        root, got = hidden_root(), []
        in_background(root, work, lambda value, error: got.append((value, error)))
        deadline = time.monotonic() + 5
        while not got and time.monotonic() < deadline:
            root.update()
            time.sleep(0.01)
        return got[0]

    def test_any_failure_comes_back_as_a_message(self):
        """Catches: an error that is not the app's own (disk full, network)
        lost in the thread, so a failed read or download looked like success."""
        def broken():
            raise OSError("disk full")
        value, error = self.wait(broken)
        self.assertIsNone(value)
        self.assertIsInstance(error, DataError)
        self.assertIn("disk full", str(error))
        self.assertEqual(self.wait(lambda: 5), (5, None))


class FakeOverlay:
    def __init__(self, on_close):
        self.is_open, self.on_close = True, on_close

    def close(self):
        self.is_open = False
        self.on_close()


class OverlayInTheAppTests(unittest.TestCase):
    """The app's own watch over the game, with a fake game and a fake overlay (nothing is shown)."""

    def setUp(self):
        import tkinter as tk
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = tk.Toplevel(hidden_root())
        self.top.withdraw()
        self.addCleanup(lambda: self.top.winfo_exists() and self.top.destroy())
        self.above = ttk.Frame(self.top)
        self.above.pack()
        self.game, self.made, self.saves = False, [], []
        self.preferences = settings.Settings(Path(folder.name) / "settings.json")

    def shell(self):
        def open_overlay(parent, on_close=None, **options):
            self.made.append(FakeOverlay(on_close))
            return self.made[-1]
        open_overlay = like_the_real_overlay_opener(open_overlay)
        return AppShell(self.top, FakePrompts(), self.above, backend=False, open_overlay=open_overlay,
                        missing_text=lambda: None, preferences=self.preferences, game_running=lambda: self.game,
                        saver=SimpleNamespace(save=lambda: self.saves.append(1)))

    @staticmethod
    def file_labels(shell):
        menu = shell.file_menu
        return [menu.entrycget(i, "label") for i in range(menu.index("end") + 1) if menu.type(i) != "separator"]

    def test_the_overlay_follows_the_game_and_the_menu_follows_the_overlay(self):
        """Catches: the game starting without the overlay, the overlay left after the game quit,
        or the menu entry saying Open while the overlay is already there."""
        shell = self.shell()
        shell.watch()
        self.assertEqual(self.made, [])
        self.game = True
        shell.watch()
        self.assertEqual(len(self.made), 1)
        self.assertEqual(self.file_labels(shell).count(CLOSE_OVERLAY), 1)   # the entry itself, wherever the menu puts it
        self.assertNotIn(OPEN_OVERLAY, self.file_labels(shell))
        self.game = False
        shell.watch()
        self.assertFalse(self.made[0].is_open)
        self.assertEqual(self.file_labels(shell).count(OPEN_OVERLAY), 1)
        self.assertNotIn(CLOSE_OVERLAY, self.file_labels(shell))
        shell.quit()

    def test_a_table_copy_says_copied_in_the_status_line_for_a_moment(self):
        """Catches: no sign that a table copy reached the clipboard, or "Copied" staying in the status line."""
        shell = self.shell()
        self.addCleanup(copyable.tell_copies_to, None)
        copyable._copied_note[0](copy_text.COPIED)            # what a finished table copy calls
        self.assertEqual(shell.status.cget("text"), copy_text.COPIED)
        shell.root.after_cancel(shell._copied_job)
        shell._copied_over()                                   # what runs NOTE_MS later
        self.assertEqual(shell.status.cget("text"), "")
        shell.quit()

    @unittest.skipUnless(importlib.util.find_spec(app.DEV_PART), "a released copy has no dev features")
    def test_dev_mode_adds_the_table_copy_format_and_released_mode_does_not(self):
        """Catches: the format choice reachable without --dev, put in the overlay group, not saved, or saved
        but not used by table copies."""
        from autobattle.gui.dev_only import table_format
        shell = self.shell()
        self.addCleanup(copyable.use_table_format, lambda: copy_text.DEFAULT_TABLE_FORMAT)
        self.assertNotIn(table_format.MENU_LABEL, self.file_labels(shell))
        self.assertTrue(app.add_dev_features(shell))
        menu = shell.file_menu
        types = [menu.type(i) for i in range(menu.index("end") + 1)]
        self.assertEqual(menu.entrycget(types.index("separator") - 1, "label"), table_format.MENU_LABEL)
        formats = menu.nametowidget(menu.entrycget(table_format.MENU_LABEL, "menu"))
        self.assertEqual([formats.entrycget(i, "label") for i in range(formats.index("end") + 1)],
                         [label for _, label in copy_text.TABLE_FORMATS])
        formats.invoke("Email (Gmail, Outlook)")
        self.assertEqual(settings.Settings(self.preferences.path).get(settings.TABLE_COPY_FORMAT), "email")
        self.assertEqual(copyable._table_format[0](), "email")
        shell.quit()

    def test_games_are_saved_every_few_minutes_even_with_the_overlay_off(self):
        """Catches: games saved only while the overlay is open (last night's games were never saved)."""
        self.preferences.set(settings.AUTO_OPEN_OVERLAY, False)
        shell = self.shell()
        for _ in range(SAVE_EVERY * 2):
            shell.watch()
        shell.quit()
        self.assertEqual(len(self.saves), 2)

    def test_a_problem_saving_games_is_shown_in_the_notice_line_and_goes_when_fixed(self):
        """Catches: a record that could not be upgraded (or saved) told only where nobody looks."""
        saver = SimpleNamespace(save=lambda: None, problem="")
        shell = AppShell(self.top, FakePrompts(), self.above, backend=False, missing_text=lambda: None,
                         game_running=lambda: False, preferences=self.preferences, saver=saver)
        saver.problem = "1 saved game was not upgraded to the new record format"
        shell.watch()
        self.assertIn("not upgraded", shell.notice.cget("text"))
        saver.problem = ""
        shell.watch()
        self.assertEqual(shell.notice.cget("text"), "")
        shell.quit()

    def test_saving_beside_a_changed_library_is_told_once_and_stays_on_screen(self):
        """Catches: a message at every save, or nothing on screen about where the minions now go."""
        shell = self.shell()
        shell.saved_aside(Path("other copy 1.json"))
        shell.saved_aside(Path("other copy 1.json"))
        self.top.update()
        self.assertEqual(len(shell.prompts.infos), 1)
        self.assertIn("other copy 1.json", shell.notice.cget("text"))
        shell.quit()

    def test_choose_data_folder_saves_it_and_offers_the_copy_once(self):
        """Catches: the menu item not saving the folder, copying without asking, overwriting, or
        asking again for the same folder."""
        from autobattle import data_folder
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        old, new, pointer = root / "old", root / "new", root / "pointer.json"
        (old / "logs" / "S1").mkdir(parents=True)
        (old / "logs" / "S1" / "Power.log").write_text("a")

        class Data:   # the real data_folder functions, aimed at temp places
            save_choice = staticmethod(lambda f: data_folder.save_choice(f, pointer))
            offer_due = staticmethod(lambda o, n: data_folder.offer_due(o, n, pointer))
            mark_offered = staticmethod(lambda n: data_folder.mark_offered(n, pointer))
            copy_over = staticmethod(data_folder.copy_over)
            resolve = staticmethod(lambda: (new, "saved choice"))
        prompts = FakePrompts(confirms=[True])
        shell = AppShell(self.top, prompts, self.above, backend=False, missing_text=lambda: None,
                         preferences=self.preferences, game_running=lambda: False,
                         pick_data_folder=lambda: str(new), data_folder_choice=Data)
        with mock.patch("autobattle.gui.app_shell.compat.user_data_folder", return_value=old):
            shell.data_folder_clicked()
            shell.data_folder_clicked()   # same folder again: saved again, no second offer
        self.assertEqual(data_folder.saved_folder(pointer), new)
        self.assertEqual((new / "logs" / "S1" / "Power.log").read_text(), "a")
        self.assertTrue((old / "logs" / "S1" / "Power.log").exists())
        self.assertEqual(prompts.confirms, [])
        self.assertIn("1 file(s) copied", prompts.infos[0])
        self.assertNotIn("copied", prompts.infos[1])
        shell.quit()

    def test_choose_test_copy_folder_saves_it_and_says_where(self):
        """Catches: the menu item missing, not saving the folder, or the pop-up not naming it."""
        from autobattle import export_folder
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        pointer = root / "pointer.json"

        class Folders:
            save_choice = staticmethod(lambda f: export_folder.save_choice(f, pointer))
        prompts = FakePrompts()
        shell = AppShell(self.top, prompts, self.above, backend=False, missing_text=lambda: None,
                         preferences=self.preferences, game_running=lambda: False,
                         pick_test_folder=lambda: str(root), test_folder_choice=Folders)
        shell.file_menu.invoke(shell.file_menu.index("Choose test-copy folder..."))
        self.assertEqual(export_folder.saved_folder(pointer), root)
        self.assertIn(str(root), prompts.infos[0])
        shell.quit()

    def test_reset_entries_are_disabled_until_set_and_clear_only_their_own_choice(self):
        """Catches: a reset usable with nothing set, wiping the other choice, or no confirmation naming the folder."""
        from autobattle import data_folder, export_folder
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        pointer = root / "pointer.json"

        class Data:
            saved_folder = staticmethod(lambda: data_folder.saved_folder(pointer))
            clear_choice = staticmethod(lambda: data_folder.clear_choice(pointer))

        class Folders:
            saved_folder = staticmethod(lambda: export_folder.saved_folder(pointer))
            clear_choice = staticmethod(lambda: export_folder.clear_choice(pointer))
            resolve = staticmethod(lambda: (root / "inbox", "project inbox"))
        prompts = FakePrompts()
        shell = AppShell(self.top, prompts, self.above, backend=False, missing_text=lambda: None,
                         preferences=self.preferences, game_running=lambda: False,
                         data_folder_choice=Data, test_folder_choice=Folders)

        def state(label):
            return shell.file_menu.entrycget(shell.file_menu.index(label), "state")
        shell.refresh_resets()
        self.assertEqual((state("Reset data folder to default"), state("Reset test-copy folder to default")),
                         ("disabled", "disabled"))
        data_folder.save_choice(root / "d", pointer)
        export_folder.save_choice(root, pointer)
        shell.refresh_resets()
        self.assertEqual((state("Reset data folder to default"), state("Reset test-copy folder to default")),
                         ("normal", "normal"))
        shell.test_reset_clicked()
        self.assertIn(str(root / "inbox"), prompts.infos[0])
        self.assertEqual((data_folder.saved_folder(pointer), export_folder.saved_folder(pointer)), (root / "d", None))
        shell.data_reset_clicked()
        self.assertIn("again", prompts.infos[1])   # "Close and open ... again"
        self.assertIsNone(data_folder.saved_folder(pointer))
        shell.test_reset_clicked()   # nothing set: still fine
        shell.quit()

    def test_skipped_card_effects_show_in_the_status_line_and_a_menu_never_a_pop_up(self):
        """Catches: a bad catalog entry blocking start-up with a pop-up, the status line or Help entry
        missing, or the entry shown when nothing was skipped."""
        shown = []
        shell = AppShell(self.top, FakePrompts(), self.above, backend=False, missing_text=lambda: None,
                         preferences=self.preferences, game_running=lambda: False,
                         card_problems=["Effect catalog, card X: bad.", "Effect catalog, card Y: bad."],
                         dialog=lambda parent, problems: shown.append(problems))
        self.assertIn("2 card data problems", shell.status.cget("text"))
        shell.help_menu.invoke(shell.help_menu.index("Card data problems..."))
        self.assertEqual(shown, [shell.card_problems])
        shell.quit()

    def test_card_data_lines_found_later_join_the_list_and_the_help_entry(self):
        """Catches: lines the overlay finds while running (stats the log corrects) not reaching the Help
        list or the status line, the Help entry missing when there were none at start, the note shown when
        nothing was skipped, or lines added twice."""
        shell = self.shell()
        self.assertEqual(shell.status.cget("text"), "")      # nothing skipped: blank status, no Help entry
        self.assertIsNone(shell.help_menu.index("end"))
        shell.add_card_problems(["Card A (X1): the game log says 4/6 tier 4, ...; using the log"])
        shell.add_card_problems(["Card A (X1): the game log says 4/6 tier 4, ...; using the log"])
        self.assertIn("1 card data problem ", shell.status.cget("text"))
        self.assertEqual(shell.help_menu.index("end"), 0)   # exactly one entry: the problems list
        self.assertEqual(shell.help_menu.entrycget(0, "label"), "Card data problems...")
        shell.quit()

    def test_best_order_setting_is_saved_and_the_overlay_is_told_how_to_ask_it(self):
        """Catches: a menu entry that does not save, or an overlay that cannot read the setting live."""
        asked = []
        shell = AppShell(self.top, FakePrompts(), self.above, backend=False, missing_text=lambda: None,
                         open_overlay=like_the_real_overlay_opener(
                             lambda parent, **options: asked.append(options["best_order_on"]) or FakeOverlay(lambda: None)),
                         preferences=self.preferences, game_running=lambda: False,
                         saver=SimpleNamespace(save=lambda: None))
        self.assertIn(ORDER_LABEL, self.file_labels(shell))
        shell.overlay_clicked()
        self.assertFalse(asked[0]())
        shell.show_order.set(True)
        shell.show_order_clicked()
        self.assertTrue(asked[0]())
        self.assertTrue(settings.Settings(self.preferences.path).get(settings.BEST_ORDER_IN_OVERLAY))
        shell.quit()

    def test_the_switch_is_saved_and_a_hand_closed_overlay_stays_closed(self):
        """Catches: the checkbox not stopping the auto-open or not being saved, and the overlay
        returning after the user closed it while the game runs."""
        self.game = True
        shell = self.shell()
        shell.watch()
        shell.overlay_clicked()          # the user closes it
        shell.watch()
        self.assertEqual(len(self.made), 1)
        shell.auto_open.set(False)
        shell.auto_open_clicked()
        self.assertFalse(settings.Settings(self.preferences.path).get(settings.AUTO_OPEN_OVERLAY))
        self.game = False
        shell.watch()
        self.game = True
        shell.watch()
        self.assertEqual(len(self.made), 1)
        shell.quit()


class FakeWindow:
    """A stand-in widget for in_background (no Tk): keeps its timers until destroyed;
    run_timers() fires the waiting ones, as the window's own loop would."""

    def __init__(self, root=None):
        self.root, self.timers, self.alive = root or self, [], True

    def _root(self):
        return self.root

    def after(self, ms, callback):
        if self.alive:
            self.timers.append(callback)

    def winfo_exists(self):
        return int(self.alive)

    def destroy(self):
        self.alive, self.timers = False, []   # Tk forgets a closed window's timers

    def run_timers(self):
        waiting, self.timers = self.timers, []
        for callback in waiting:
            callback()


class BackgroundWorkTests(unittest.TestCase):
    """in_background without a window."""

    def test_work_is_let_go_on_the_window_thread_after_the_window_closed(self):
        """Catches: the worker thread holding the last reference to the work (and the window objects it
        holds), so they are freed on that thread: Tk fails there ("main thread is not in main loop")."""
        import threading
        from autobattle.gui.widgets import in_background
        from .helpers import FreedOn
        freed, go, answers = [], threading.Event(), []

        def make_work(held):
            return lambda: go.wait(5) and held is not None
        root = FakeWindow()
        dialog = FakeWindow(root)
        worker = in_background(dialog, make_work(FreedOn(freed)), lambda *a: answers.append(a))
        dialog.destroy()          # the window closes while the work still runs
        go.set()
        worker.join(5)
        self.assertEqual(freed, [])                 # not freed by the worker
        while root.timers:
            root.run_timers()
        self.assertEqual(freed, [threading.main_thread()])
        self.assertEqual(answers, [])               # a closed window gets no answer
