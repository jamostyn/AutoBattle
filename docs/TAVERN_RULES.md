# Tavern rules

The rules the shop-odds engine (`autobattle/tavern.py`) assumes, each with a source and a state.
Written 2026-12-10. No card names here (CLAUDE.md "Hard rules").

States:
- **CHECKED (possible)**: real games in `inbox/` (two game files, 8 games (some are fragments), 175 shops, 891 shown minions; `python3 -m tools.shop_check`) show it can happen. BINDING: real games only confirm what is POSSIBLE, never probabilities (KNOWLEDGE.md).
- **UNCHECKED**: from a web source or an assumption; nothing in the logs can test it.
- **CONFLICT**: sources disagree.

Patch-dependent numbers live in the private `data/tavern_rules.json` (format: DATA_FORMATS.md), never in `autobattle/`.
The minion list (tier, types, pool flag, Duos-only flag) comes from the private card file `data/cards/cards.json`.

Sources:
- W1 `https://hearthstone.wiki.gg/wiki/Battlegrounds` and W2 `https://hearthstone.wiki.gg/wiki/Battlegrounds/Recruit` (Hearthstone Wiki). W2 says the copy counts are from a March 2020 post and were confirmed by a Blizzard developer on 2024-03-10 ("Those numbers are correct").
- P28 Patch 28.2 notes, `https://hearthstone.blizzard.com/news/24008697/28-2-patch-notes` (tavern spells).
- P34 Patch 34.2 notes, `https://hearthstone.blizzard.com/news/24244423/` (Anomalies and Buddies leave the tavern in Season 12; a card-pool-size-per-tier line).
- P30 Patch 30.2 / 33.6.2 notes (search results only; Tier 7 and Anomalies from Season 5; Tier 7 pool adjusted).
- L the project's own log check (`tools/shop_check.py`), over `inbox/` (read only).
- F a forum post and a guide site giving other numbers (see CONFLICT below), found by web search; not opened.

## 1. The shared pool

| # | Rule | Value | Source | State |
|---|---|---|---|---|
| 1.1 | Copies of each minion in the shared pool, by tier 1-7 | 15, 15, 13, 11, 9, 7, 5 | W2 (developer-confirmed 2024) | UNCHECKED. CONFLICT: F gives 16 at tier 1; other sites 18 at tier 1 and 6 at tier 6. The game's log cannot show the pool. Which patch each applies to is unknown. |
| 1.2 | One pool shared by all players in the lobby | yes | W1, W2 | UNCHECKED |
| 1.3 | A golden minion counts as 3 copies | yes | W2 | UNCHECKED |
| 1.4 | A card is out of the pool while it is in ANY player's shop, hand or board; it returns when sold (a golden returns its 3 copies plus magnetized ones) | stated for sells | W2 | UNCHECKED. Nothing found on dead players' cards; the engine takes known removals as input and never assumes a return. |
| 1.5 | A player's death returns their cards | not stated by any source | none | UNCHECKED, not modelled |
| 1.6 | Minions gained by Discover leave the pool | yes | W2 | UNCHECKED |
| 1.7 | A refresh puts the old shop back, then draws again | assumed | none | UNCHECKED (assumption in the model) |
| 1.8 | A shop is `slots` copies drawn at random without replacement, every remaining copy equally likely (so a tier with more different minions shows its minions more) | assumed | none | UNCHECKED (assumption in the model) |
| 1.9 | Triple: three copies of a minion (shop, hand or board) become one golden; the golden is 3 copies out of the pool | yes | W1, W2 | UNCHECKED |
| 1.10 | A golden minion never shows in the shop | none of the 891 shown minions was golden | L | CHECKED (possible) |

## 2. The shop

| # | Rule | Value | Source | State |
|---|---|---|---|---|
| 2.1 | Minions a shop offers by tavern tier 1..6 | 3, 4, 4, 5, 5, 6 ("starts at 3, +1 at tiers 2, 4, 6") | W2 | CHECKED (possible): the solo game and Duos games 1 and 2 show exactly these sizes at every tier. The other sizes seen are in 2.2. |
| 2.2 | Other sizes the logs showed | tier 4 solo, size 3 or 5 with tier 5-6 minions in it; Duos games 5-7 (tiers 3-5) show size 6 at tiers 3-5 | L | The first looks like a Triple reward's Discover (3 minions of the next tier, drawn in the same place the shop is). The second is unexplained (an effect or a rule; those games start mid-game, so their tier may also be read wrongly). UNCHECKED; the engine takes `--slots` to override. |
| 2.3 | Tier 7 shop size | not stated | W2 | UNCHECKED, no tier 7 in the rules file |
| 2.4 | Which minion tiers can appear at your tavern tier | all tiers at or below it, never above | W2 | CHECKED (possible): in the logs every shop minion was at or below the tavern tier except the case in 2.2 (Discover, tier 4 solo) |
| 2.5 | Exceptions to 2.4: a Triple reward discovers from the next tier; Tier 7 may appear when upgrading to 6 | stated | W2 | UNCHECKED, not modelled |
| 2.6 | Refresh costs 1 coin and can repeat while coins last | yes | W2 | UNCHECKED (rules file `refresh_cost`) |
| 2.7 | Freezing keeps the shop for the next turn (5 free toggles per phase); new minions fill only the missing slots | yes | W2 | UNCHECKED. A frozen shop is not modelled: pass the smaller number of open slots as `--slots`, and the frozen cards as `--removed`. |
| 2.8 | The logs also showed 2 minion kinds (12 shows, both Duos) that the card file does not flag as pool minions | observed | L | Probably generated into the shop by an effect. UNCHECKED, not modelled. |

## 3. The lobby's types

| # | Rule | Value | Source | State |
|---|---|---|---|---|
| 3.1 | A lobby has 5 minion types; the rest are out of the pool | 5 | task statement (owner); no web source found (W1 says nothing) | CHECKED (possible): in all 8 games read, the single-type minions in each game's shops were exactly 5 kinds in 7 of the 8 games, never more; the eighth is a 1-shop fragment (2 kinds). |
| 3.2 | Neutral minions (no type) are always in | yes | W1 ("General" column) | CHECKED (possible): neutral minions showed in every game, 1 to 45 times |
| 3.3 | A minion of every type counts for every type | yes | card file | UNCHECKED |
| 3.4 | A dual-type minion is in when ANY of its types is in the lobby | assumed | none | CHECKED (possible): dual-type minions showed up with only one of their two types among the lobby's 5, in 4 games; none showed with neither. (Does not rule out a rule in which dual minions are rarer.) |
| 3.5 | The 5-type rule is the same in Duos | same | L | CHECKED (possible): Duos games show 5 single types |
| 3.6 | A lobby's types are not written in the log | none found | L | The engine takes `--types`; from the log they could be read from the shop's single-type minions once at least 5 kinds were seen. Not built (live hookup). |

## 4. Spells in the shop

| # | Rule | Value | Source | State |
|---|---|---|---|---|
| 4.1 | One extra dedicated spell slot beside the minions ("one additional dedicated Tavern spell space"); it replaces a minion slot when a full board would exceed it | stated | P28 | UNCHECKED |
| 4.2 | Shops showed 1 spell almost always (173 of 175 shops), 2 or 3 spells twice | observed | L | CHECKED (possible): 0 to 3 spells at once happened |
| 4.3 | Spell copies by tier 1..6 | 5, 7, 9, 11, 9 (W2) or 7 (P28), 7 | P28, W2 | CONFLICT at tier 5 (7 vs 9). Spells have their own pool, separate from minions. NOT modelled: the engine covers minions only (part 1). |

## 5. Duos

| # | Rule | Value | Source | State |
|---|---|---|---|---|
| 5.1 | Duos-only minions exist in the card file (28 flagged) and appear only in Duos | yes | card file; L | CHECKED (possible): they showed 92 times in Duos shops and never in the solo game |
| 5.2 | Duos pool differences beyond that (shared pool across teams, teammate passing, copy counts) | not found | W1 only says Duos cards are outside the main numbers | UNCHECKED; `--duos` adds the Duos-only minions with the solo copy counts |

## 6. Anomalies, trinkets, hero powers

| # | Rule | Source | State |
|---|---|---|---|
| 6.1 | Some anomalies change the pool or shop size (one multiplies the copies of one type 5x and neutrals 2x; one makes the shop always 7) | P30 search result | UNCHECKED, not modelled |
| 6.2 | Anomalies and Buddies leave the tavern from Season 12 | P34 | UNCHECKED |
| 6.3 | The logs of both inbox files carry no anomaly marker the project reads | L | not checked further |
| 6.4 | Trinkets, hero powers and minions that add a shop slot, freeze, or add minions | none | UNCHECKED; the Duos size-6 shops in 2.2 might be one |

## 7. Maths (what the engine does with the above)

- Shop of `n` slots from `N` copies, a target of `c` copies: P(at least one) = 1 - C(N-c, n) / C(N, n) (exact, hypergeometric). Expected copies per shop = n c / N.
- `R` refreshes with nothing hidden: refreshes are independent (1.7), P = 1 - (1-p)^R, exact.
- Others' boards and hands are unknown. The engine takes `hidden` copies out of the pool uniformly at random, once, kept for every refresh: exact mixture over how many of the target's copies were taken. Result: one refresh is unchanged (a uniformly random removal does not change one shop's odds); several refreshes get LOWER odds than "nothing hidden", because the same hidden set stays out. Real players hold cards of the types and tiers they play, not uniform ones: that is not modelled.
- Monte Carlo (`simulate`, seeded) plays the same model out; it is used to cross-check the formulas in the tests.
- Part 3 (`tavern_odds.py`): the table gives, for every minion in the pool, P(next refresh), P(at least once in N refreshes) and the expected refreshes until first seen, all from the same exact formulas. Expected refreshes with nothing hidden = 1 / p (the next refresh is number 1); with hidden copies it is the weighted mean over the hidden mixture, and "never" when hidden copies can take every copy. "By refresh number" is the cumulative chance by refresh k = 1..N (`odds_by_roll`).
- Not in part 1: buying between refreshes, frozen shops, spells, Discover, the golden and triple chances.

## 8. Assumptions for "by turn" (part 3)
The by-turn table (one minion, turn 1, 2, ...) needs a player's gold and tavern tier each turn. The game does not give them to the simulator; these are ASSUMPTIONS, shown on the Odds page and settable there (and with `--tiers` / `--refresh-gold` on the command line). None is checked against a real game.

| # | Assumption | Default | Where | State |
|---|---|---|---|---|
| 8.1 | Gold by turn: 3 on turn 1, +1 per turn, at most 10 | `gold` in `data/tavern_rules.json` | W2 (general knowledge of the mode) | UNCHECKED; the logs were not read for it |
| 8.2 | Gold spent on refreshes each turn | ALL of the turn's gold (so this is the most optimistic case: buying minions and levelling cost gold too); settable per turn, the last value repeats, capped at the turn's gold | Odds page "Gold on refreshes", `--refresh-gold` | ASSUMPTION |
| 8.3 | A refresh costs `refresh_cost` (1) gold | 1 | rules file (2.6) | UNCHECKED |
| 8.4 | Each turn also has the free shop shown at the start of the turn, so shops seen = 1 + refreshes | yes | model | ASSUMPTION |
| 8.5 | Tavern tier by turn | 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, then 6 (`assumed_tier_by_turn`); settable, the last value repeats | Odds page "Tier by turn", `--tiers` | ASSUMPTION (a typical pace, not a rule; levelling costs gold, which 8.2 ignores) |
| 8.6 | Nothing is bought or frozen, so the pool stays the same through a turn; across turns the shops are treated as independent (the "cards taken" copies are redrawn each turn, not kept) | yes | model | ASSUMPTION; with 0 cards taken it is exact under the model |
| 8.7 | "By end of turn" = chance of at least one sighting from turn 1 to the end of that turn, with the tier and pool of each turn; before the minion's own tier it cannot appear | yes | model | derived |

