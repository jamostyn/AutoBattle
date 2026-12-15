# Combat rules the engine follows

Contents: Turn order - An attack - Keywords - Deaths - When effects fire -
What effects do - Result - Known gaps

These are the common rules of the autobattler genre as written from memory,
not checked against any game's live behaviour. Where a real game differs,
fix the rule here and in `autobattle/combat.py` (flow, timing) or
`autobattle/actions.py` (what effects do) together.

## Turn order
- Each side holds up to 7 minions, left to right. A summon of more than the room places what fits. The summoning effect's own "each that doesn't fit" part (`overflow`) runs once per extra minion; "would summon an excess minion" effects of other minions fire ONCE per summoning effect that had any extra (log, R56/R57: 39 two-minion summons with no room set such minions off 39-40 times, and their health grew by 39 gains, not 78), or once per extra minion when the effect says so (`each_excess`). Safety cap: one effect and everything it sets off may run at most 1,000 summoning effects (100 until R57; the owner raised it; since R57 chains this deep really run, they no longer stop at Python's own depth limit) (each counts once, however many minions it asks for); the rest are cut whole (no minions, no "doesn't fit" parts), the battle result is flagged `capped` and the Battle tab / replay results print a WARNING line (the overlay's odds line does not show it). A real chain can be longer: one logged first attack had about 130 summoning effects with no room.
- "Start of combat" effects run first (sides in random order; on each side the
  player cards first, then minions left to right).
- The side with more minions attacks first. Equal sizes: coin flip.
- Sides alternate turns. On its turn a side's next minion in line attacks;
  the line runs left to right and wraps around. Minions with 0 attack are skipped.
- Who is next when the board changes (checked: 5 logged fights):
  - after a minion attacks and lives, the turn belongs to the spot right of
    it; if that minion dies later, minions summoned in its place attack next;
  - if the next minion in line dies, minions summoned in its place attack
    next; once that death is handled, the minion now in that spot keeps the
    turn, and minions summoned just to its left go before it.
- The battle ends when a side is empty, or nobody left has any attack (tie).
- Safety stop: after 2000 turns the battle is scored a tie.

## An attack
- Target: a random enemy with taunt if any, otherwise a random enemy.
  Stealthed enemies cannot be picked unless every enemy is stealthed.
- Attacker and target damage each other at the same time. Cleave neighbours
  take damage but do not hit back.
- Windfury: the minion attacks twice in its turn (if it survives the first).

## Keywords
See `autobattle/vocabulary.py` for the list and wording. Details:
- Divine shield blocks one hit of any size, including poison.
- Poisonous kills anything it damages, when attacking or when hit.
- Venomous does the same once, then is gone.
- Base stats of a card (R57, owner's request: "take from the log"): when the game log creates new copies of a card
  (in the shop or hand, not copies of another minion) at least twice in one game, all with the same attack,
  health and tier, and these differ from the card file, a fight of that game uses the log's values for every
  minion made from the card during the fight (reborn, summons, copies made from the card) and for its tier.
  Minions on the board already come from the log. The difference is listed in Help > Card data problems.
- Reborn: returns in the same position as a fresh copy of the library minion
  (base stats, not buffed ones) with 1 health and no reborn, plus its
  side's "this game" bonuses (see What effects do).
- Stealth ends when the minion attacks.
- Resilient (added to the game in patch 37.2, Dec 2026): when this minion is
  attacked it takes half the attacker's damage, rounded up (9 -> 5).
  Sources: Blizzard's patch notes say "takes half damage when attacked
  (rounded up)"; a guide (theclick.gg) says it does not apply when the
  resilient minion is the attacker. Checked in the owner's logs (2026-12-09):
  halved 14 of 14 times when attacked, 2 of 2 for effect damage during
  another minion's attack, 0 of 5 for the hit it takes back while attacking.
  So it halves every hit except that one. "Resilient twice" halves each
  hit twice (rounded up each time): a golden resilient minion did this on
  both hits seen (45 -> 23 -> 12). Set it per card in the effect catalog. NOT confirmed (never seen): cleave
  splash and effect damage outside an attack, also halved here; a halved
  hit still pops divine shield and still kills when poisonous/venomous.

## Deaths
- Dead minions are removed one at a time: the attacking side first, left to right.
- For each death, in order: its deathrattles (in listed order), reborn,
  friends' "after a friendly minion dies" effects (left to right), then
  avenge counts. All of that finishes before the next death is handled.
- Summons appear where the dead minion stood (other effects: just right of
  the minion whose effect it is), with base stats. Repeated summons line up
  left to right. Summons that do not fit are lost.

## When effects fire
The timing below is my best reading of how autobattlers usually behave. It
was not checked against a real game; fix it here and in `combat.py` together.
A minion's effects only fire while it is alive on the board, except
deathrattle.

| Trigger | Fires | "The minion that set it off" |
|---|---|---|
| Start of combat | Once, before the first attack. Sides in random order. First both sides' player cards, each side with its minions' effects marked `first` (a hero power acting through a card on a minion) and the deaths they cause; then both sides' minions left to right, then hands (logs: in 13 of 13 fights only hero powers, hidden rules and such deaths came before the other side's hero power; a `first` kill's deathrattles ran before any minion's Start of Combat, 2 fights). Only minions there from the start run theirs (log: one brought back meanwhile did not) | none |
| Start of combat, if this is in your hand | Right after its side's start-of-combat effects (assumed after the board's), hand left to right. Only for minions in the hand; never on the board. What it summons goes on the right end (log: 4 of 5) | none |
| Deathrattle | When this dies (see Deaths) | none |
| Battlecry | Only when another effect sets it off ("trigger the battlecries of adjacent minions"). Write only what it does in a fight; targeted battlecries pick at random (assumed). Logged set-offs (5 of 5) were "get a card" battlecries, which do nothing in a fight | none |
| Whenever this attacks | After the target is chosen, before damage | the target |
| After any minion dies | After each death's friendly-death and avenge effects; the dead minion's side first, each left to right | the dead minion |
| Rally | Right after "whenever this attacks", before damage (seen in logs before damage in 164 of 167 attacks; order against "whenever this attacks" unchecked) | the target |
| Whenever another friendly minion attacks | Right after the attacker's own "whenever this attacks" and Rally, before damage | the attacker |
| Whenever this is attacked | After "whenever this attacks" and Rally, before damage | the attacker |
| After this attacks | After the hit and the deaths it caused; skipped if this died | the target |
| Whenever this takes damage | After a hit or effect finishes, if this is still alive. A divine shield block is not damage | the damage source (none for effect damage) |
| After this kills a minion | After the hit's deaths, if the target died. Amount: the damage past what killed it | the target (already gone; "next to it" means next to where it stood) |
| After a friendly minion kills an enemy | Right after that minion's own "after this kills", only for kills by attacking, only if it survived | the killer |
| After another friendly minion deals damage | After the hit or effect finishes (with the damage and shield events), for each hit that really did damage: not for a hit a divine shield absorbed, not for effect damage. Includes the hit a defender deals back. The dealer itself does not hear it ("another") | the minion that dealt it |
| After a friendly minion attacks | After its own "after this attacks", the attacker included (even if it died: effects that need it alive then do nothing); once per swing | the attacker |
| After you trigger a battlecry | After a battlecry set off in combat (by "trigger battlecries") finishes; once per minion per run, so each extra run from "battlecries trigger twice" counts again. Battlecries never run in combat otherwise | the minion whose battlecry ran |
| After a gem is played on a friendly minion | After the gem's stats are added, for the receiving minion. A gem played by an effect run by this trigger does not set it off again. Use `limit` for "3 times per combat". A card that counts only gems the PLAYER plays does nothing here (log: such a card was set off 0 times by four rounds of combat gems) | the minion that got the gem |
| Once this reaches N Attack (a mission) | When a buff, gem or "this game" buff takes this minion's Attack from below N to N or more (a big jump counts; being past N already does not). Use `limit` 1 for "once". An effect run by it does not set it off again | none |
| Whenever this gains stats | After a buff, gem or "this game" buff gives this minion Attack and/or Health (auras and summon-time stats do not count). The effect may add what was gained (`gained_attack`, `gained_health`) | none |
| After this, attacked, kills its attacker | After the hit's deaths, if this survived. "Whenever this kills a minion" = this and "after this kills" (from card wording, no log) | the attacker (already gone) |
| Whenever a card is added to your hand | Once per card, after it is added, for that side's minions and player cards (log: 1 of 1, one run for the one card a hand with 9 took, not for the second). A card got by an effect of this trigger does not set it off again | none |
| Overkill | Like "kills", only when the hit took the target below 0 health. Only when this attacks, never when it is attacked | the target |
| After a friendly minion dies | See Deaths | the dead minion (already gone, so it cannot be buffed) |
| Avenge (X) | After X friendly minions die; the count then restarts. X may come from a counter ("mission: 7 left"; log: fired mid-combat at 7 left) | the last dead minion |
| When this is summoned | Right after it is placed (and its "this game" bonuses added), before its friends hear of it | none |
| After a friendly minion is summoned | Right after it is placed (reborn counts) | the new minion |
| After a friendly minion loses divine shield | After the hit or effect finishes; includes this minion's own shield | the minion that lost it |
| After a friendly divine shield blocks damage | Right after the one above. Amount: the hit it blocked, after resilient halving (log: the gain matched the blocked hit 4 of 4) | the minion that lost it |
| Whenever you would summon a minion with no room | Once per summoning effect that had extras (or once per extra with `each_excess`), after the ones that fit are placed and heard of | the first extra minion (each one with `each_excess`) |
| Once you have space (each combat) | Once per combat, the first time deaths have settled with fewer than 7 minions on its side (right after start of combat if there is room already). Player cards first, then minions left to right. A summon of several that fills the board owes the rest: it runs again at the next space for those only (log: 1 of 1) | none |

Per combat: any effect may have a limit ("at most N times each combat";
1 means "the first time each combat"). Each minion, player card and copy of
an attached card counts its own runs; a reborn minion starts afresh. The
"friendly minion" triggers (`EVENT_TYPE_TRIGGERS` in vocabulary.py) may
count only one minion type; for avenge, other deaths do not count toward X.

- If "whenever this attacks / is attacked" effects kill either minion, the
  hit does not happen.
- Damage and shield events from one hit or one effect wait until that hit or
  effect finishes, then fire in the order they happened.
- Safety stop: more than 5000 effect runs in one battle means effects keep
  setting each other off; the battle is scored a tie.
- However deep a chain goes (each effect set off inside the last), it runs to its end in the same
  order; only the two limits above stop it (it used to stop at about 140 nested steps).

## What effects do
- The actions are listed in `vocabulary.ACTIONS`; the basics are summon,
  +attack/+health, give a keyword, deal damage, or run a custom effect file
  (docs/CUSTOM_EFFECTS.md). Any effect can repeat ("times").
- Counters: a card can carry up to three numbers that grow during a game
  (import reads them from the log). +attack/+health, damage and summon stats
  can add the owner's counter 1, 2 or 3 to their number. A counter the owner lacks counts as 0.
  Summoned minions start with none.
- "The minion your player card wakes" (buff only): raises the stats a
  player card's counter-based avenge summon wakes with (its counters), and
  buffs that minion too if it is on the board. Matches the logs: "give the
  woken minion +2/+1" changes the hidden rule's counters 2/3 and the awake minion.
  With no such player card it does nothing.
- Buffs can also target all other minions on both sides.
- Destroy: the target dies whatever its health (deathrattles, avenge and
  so on run as for any death). With "an exact copy comes back", a copy with
  the stats, keywords and attached cards it had comes back where it stood
  once its side has space, before that side's "once you have space" effects.
  Space made by the first of a windfury minion's two swings is used only after
  the second, or when the attacker can't swing again (log: 1 of 1, 2026-12-13).
  With "after your last minion dies", the copies instead wait until their
  side has no minion left, then all come back together in their old places.
  "The 3 leftmost friendly minions" is a target (fewer if the board is short).
- Targets added in step 4: "the minion that killed this" (the minion whose
  hit killed it; none if an effect did), "a random minion next to the one
  that set it off, or where it stood", and "a friendly minion of each type"
  (each minion counts once; types with the fewest minions choose first, so
  a minion of two types does not use up a type's only minion).
- Hand minions never fight and nothing on the board touches them. A number
  may add the hand's total attack or health ("gain the stats of all the
  minions in your hand"; log: the gain equalled the hand's total, 42/42).
- "Summon copies of minions in your hand": the highest-attack ones (ties:
  leftmost) or random ones, optionally one type. Any +attack/+health goes on
  the hand minion first, so the copy has it and the hand keeps it. Copies
  carry the hand minion's stats, keywords and attached effects; the hand is
  otherwise unchanged (log: a new minion appears, the hand card stays).
  Also by highest health, or only the minions this card itself got. A hand
  minion already summoned this combat is not picked again (log: 1 of 1).
- "Give this minion's stats split among minions": one point at a time,
  each to a random target, attack first, then health (log: one awakening
  of a 1/1 gave +1 attack and +1 health to two different minions). The
  owner keeps its stats.
- "Get random minions": shop-pool minions (as for random summons) go to
  the right end of the hand, up to 10; nothing more once it is full.
- "Get other cards" (`get_cards`: coins, spells and the like) puts nothing in the simulated hand, which holds minions
  only; it sets off "whenever a card is added to your hand". How many cards a hand already holds is not known, so a
  full hand (10) does not stop it as it does in the game.
- "The left-most minion in your hand" is a target for +attack/+health only.
- The opponent's hand is only partly known from the log, so effects that
  read or summon from it can pick a different minion than the game did.
- "Summon a copy": an exact copy of each target (stats, keywords,
  counters, attached effects) goes just right of its original (log: 4 of
  4; ties for "highest" go to the leftmost). Set stats replace the copy's.
  It does not get this game's type bonuses (it keeps the original's stats).
- "Whenever a friendly minion gains a bonus keyword" fires only when a
  give-keyword effect adds one it lacked (not for keywords a minion is
  summoned with).
- "Whenever a friendly minion gains Attack" (`friend_gains_attack`) fires
  for each friendly minion that gets more Attack from a buff (also double
  attack), a gem or a "this game" buff, after the change. Auras and
  summon-time stats do not count. An effect run by this trigger does not
  set it off again (no loop). Unchecked against logs.
- Stats words added in R19 (all unchecked against logs): half each target's own attack (rounded down; buff only),
  what this minion just gained (`gained_attack` / `gained_health`, for "whenever this gains stats"), and the Deity's
  stats (`deity_attack` / `deity_health`: the hidden rule's counters 2 and 3; 0 if the side has no such rule).
- "Has all minion types" (`all_types`, an always-on rule, usually on a card attached to the minion): it counts as every
  type the fight's cards have or name. A reborn or summoned-back copy is made from its card and loses it; an exact
  copy keeps it. (log: a gem effect for one type reached such a minion, 1 fight.) "Your spells that target friendly
  minions cast twice" does not double gems played by a minion in combat (log: 6 per minion, as without it).
- "Your battlecries trigger twice" (`extra_battlecries`, count = extra runs) works like the deathrattle one: the
  biggest count among living minions and player cards applies. Player cards (a spell's enchantment) may also own
  "your deathrattles trigger extra times". "The rightmost other friendly minion with a battlecry" only knows
  battlecries that have an effect in the catalog (a battlecry that does nothing in a fight is not one here).
- "Set off a neighbour's deathrattle" (R57; targets `random_adjacent_deathrattle_friend` and
  `adjacent_deathrattle_friends` with `trigger_deathrattles`): a dying minion's neighbours are the two that
  stood next to it. Only neighbours with a deathrattle count, never a copy of the owner's own card. The random
  one is picked once per death; the extra runs ("deathrattles trigger extra times") set off that same one, and
  each set-off deathrattle runs its own extra times too (log, one real game: 7 deaths, 2-3 runs each, every
  run the same neighbour; left and right both picked across deaths; 3 runs x 3 = 9 set-offs of one neighbour).
- A summon may need hand cards ("discard your N right-most cards to summon"): with fewer than N cards in the
  hand nothing happens, else the right-most N leave the hand first. The hand here holds minions only.
- Buff filters (`with_keyword`, `tier_parity` "odd" / "even"): the buff reaches only friendly minions that have the
  keyword now / whose card tier is odd or even; any target rule works inside them. An aura may name `max_tier`
  (minions of that tier or lower; a golden minion counts by its own card's tier).
- "After you trigger a deathrattle" fires once per minion whose
  deathrattles were set off (each extra run from "deathrattles trigger
  twice" counts again), after those deathrattles finish, as a death or
  as "set off its deathrattle".
- "When a friendly minion is attacked" fires for that side's minions and
  player cards (e.g. a secret, which acts once: `limit` 1), after the
  attacked minion's own "whenever this is attacked".
- A player card the log shows as still locked ("unlocks on turn 7",
  tag LOCK_VISUAL 1) is not imported: it does nothing that combat.
- "Attacks immediately": an extra attack out of turn, left to right; a
  windfury minion swings twice (log: 1 of 1). The normal attack order is
  unchanged, so the minion still gets its own turn. Skipped for a minion
  that is gone or has 0 attack. A summon can make its newcomers do this.
- "Improve this" (`grow_counter`): the card's counter grows for the rest of
  the combat, so later effects that add that counter give more.
- "Summon random minions from the shop pool": each pick is random among the
  library minions marked in the pool (never golden copies), optionally one
  type, only ones with a deathrattle, or only the side's tavern tier;
  repeats allowed; nothing if none fit. The pool is the library minions;
  when the card file is present, importing a combat first adds every shop
  pool minion from it, so picks can be any of them.
- "Summon a minion made of two random parts": the parts are a list of
  minions. Each one made takes one random part's card and adds another
  random part's attack, health, keywords and effects (log: 2 of 2). It is
  its own card: reborn brings back the made minion. Optionally a copy also
  goes to the hand. It has both parts' types and gets the side's "this
  game" bonuses for them when placed (log: 1 of 1; the hand copy does not
  until played). A minion on a logged board made this way (two part
  card numbers in the log) is imported as the same combination.
- "Summon the first friendly minions that died this combat": in the order
  they died, optionally one type, each with the highest attack and the
  highest max health (health plus damage taken) it had this combat; a player
  card's woken minion is skipped. A number may add the owner's highest
  attack or max health the same way ("give this minion's maximum stats"):
  the game's numbers matched these in 6 of 8 logged cases.
- A summon marked "only one" is skipped while a minion of that name is on
  its side (a reawakening god: never two on one logged board, 0 of 3,486).
  An avenge summon marked so does not count deaths while it is there, so
  its count starts over when it dies (log: the game's counter stood still
  while the god was out and went back to full when it died).
- "The same minion(s) as this card's effect before": the minions the owner's
  previous targeted effect hit, or its previous summon placed, still alive.
  Lets "summon two, give them +X" and "give a random Dragon +2/+2 and divine
  shield" hit the same minions.
- A number can add the owner's own attack or health ("damage equal to this
  minion's attack"); a dead owner counts its last stats, a player card 0.
- A summon can set the newcomers' attack/health (counters and own stats may
  add to them); health is at least 1.
- `logged_amount`: the game log shows many cards' current per-trigger amount in their counters
  (seen equal to the card's numbers in real games, 25 cards). With the switch, a minion carrying logged
  counters uses them instead of the card data's number, so card data from before a patch can't under-count
  (one real fight: 31/34/35 with a card's old +5/+5, 45/32/23 with its +6/+6); a minion
  without logged counters (summoned in the fight, built by hand) uses the number.
- Bonus keywords (`vocabulary.BONUS_KEYWORDS`, a guess at the game's list;
  resilient added after a log showed it as a random bonus keyword, 1 of 1):
  "a random bonus keyword" picks one the target lacks (none if it has all);
  "remove keywords" takes the ones it names, or all bonus keywords if it names none (resilient goes
  also from a minion that halves twice); a summon can pass on its
  owner's bonus keywords. "Once for each of your minion types" repeats an
  effect once per distinct type among that side's living minions (a minion
  of several types counts each), times its "times".
- Gems: each side has a gem size, +1/+1 plus that player's bonus this game
  (import reads it from the log). "Play a gem" gives each target the current
  size, then sets off its "whenever a gem is played on this" effects. A gem
  played by such an effect does not set them off again (so two such minions
  cannot pass gems forever; a guess, unchecked against the game). "Make gems
  give more" raises the size for the rest of the combat, for that side only.
- "This game" bonuses: each side keeps a total +attack/+health per group (a
  minion type, a minion name, where a golden copy counts as its plain card, or
  "every minion", with or without a type).
  "Give your Beasts +5/+5 this game" buffs that side's matching minions on
  the board and in the hand now, and adds to the total. A minion summoned
  from its card later in the combat, or coming back with reborn, gets the
  total when placed; copies (of a dead minion, of a hand minion, a returning
  destroyed minion) keep their own stats. A total earned before this combat
  is read from the player's log enchantments ("before combat" trigger,
  player cards only): it goes into the total but not onto the minions there,
  whose logged stats already include it.
- Target words and their meaning: `FRIEND_TARGETS` and `DAMAGE_TARGETS` in
  `autobattle/vocabulary.py`. Random picks only choose living minions;
  "the most/least attack/health" rules pick the leftmost on a tie. "To the
  left/right of this" means the neighbour on that side now (after a
  deathrattle owner leaves, the minions that closed the gap). "Next to the
  minion that set it off" looks on whichever side that minion stands, and
  finds nothing once it has left the board. A lone minion is picked once by
  "leftmost and rightmost".
- "Set off deathrattles" runs the targets' deathrattles (own and given ones)
  while they stay on the board; their summons appear to their right. Each
  run counts toward that effect's per-combat limit. "The leftmost/rightmost
  other friendly minion with a deathrattle" never picks the effect's owner.
- A +attack/+health effect marked as a tavern spell (`tavern_spell`) also
  gives that player's tavern spell bonus this game, read from the log like
  the gem bonus (a minion that "casts" a spell in combat). A tavern spell
  played before combat that acts at its start is a player card of kind
  "spell" (the log keeps it as a secret). A "this game" bonus can be marked so too (log: a cast +2/+2 read
  +4/+4 with a +2/+2 spell bonus, 1 of 1). `spell_bonus` raises the bonus for the rest of the combat, for that
  side only (log: +2 at once, each time a shield was lost).
- "Set health to N" makes N the target's health and max health (damage
  forgotten). "Double its attack": +attack with the target's own attack
  added (`plus_stat` `target_attack`, +attack/+health only), read per target.
- "Your deathrattles trigger an extra time" (trigger "while this is on the
  board", action `extra_deathrattles` with a count) repeats each friendly
  deathrattle, whether the minion died or its deathrattle was set off.
  With several such minions the biggest count applies; they are not added
  (an assumption: no log had two).
- "Transform into a copy of the minion to the left": an exact copy of that
  minion as it is at that moment (stats, keywords, effects), in the same
  place; not a summon. Its own start-of-combat effects do not run (log:
  1 of 1: it copied a minion that had just buffed itself, 15/15 with a shield).
- "Copy your two left-most deathrattles": the deathrattles of the first two
  other friendly deathrattle minions, left to right, except copies of the
  same card (from the card text; no log yet).
- A divine shield given to a minion that already has one can be made to
  take N more hits: each of those hits does nothing (no damage, the shield
  stays, nothing that waits for a lost shield fires); the hit after them
  breaks it (log: 1 of 1).
- Auras (trigger "while this is on the board"; code `autobattle/auras.py`).
  A warband's stats are as the game shows them, auras included, so auras
  present at the start add nothing. After that, every time a side's board
  or its list of dead changes, each minion's aura stats are brought up to
  date: a newcomer gets them, and all lose them when the giver leaves the
  board (and get them back if it comes back). A copy (and a destroyed
  minion that returns) starts without them and gets them from the board.
  - `aura_attack`: "Your other minions (optionally of one type) have
    +X Attack and/or +Y Health". A player card (trinket, quest reward) may
    own one: it counts for every minion of that side.
    Checked: 1 logged fight (attack, minion-owned). Health, player-owned and
    per-death auras are from the card texts only, unchecked against logs.
  - Health: moves only for a living minion and never below 1 (an aura
    leaving does not kill; damage already taken stays taken).
  - `aura_per_dead`: "This minion has +X/+Y for each friendly minion (of
    a type or name; a golden copy counts as its card) that died this
    combat." Only this combat's deaths count: earlier ones are already in
    the logged stats (a "this game" total from a player enchantment goes in
    through a `game_so_far` "this game" bonus for later-placed minions).
    Enemy deaths never count; a minion placed later has the deaths so far.
  - `aura_per_hero_damage`: "This minion has +X/+Y for each damage your
    hero has taken this game" (the warband's `hero_damage`; unknown = 0).
  - `aura_hero_low`: "This minion has +X/+Y while your hero has `at_most`
    health or less" (the warband's `hero_health`, armor not counted;
    unknown health never counts as low). The hero's health does not change
    during a fight. Both from the card texts only: unchecked against logs
    (e.g. whether damage the armor absorbed counts as damage taken).
  - Other hero-health cards (after your hero takes damage, rewinds, fatal
    damage rules) act after the fight or in the tavern: not simulated.
- "Give an effect" adds a whole effect (e.g. "Deathrattle: summon X") to the
  targets for the rest of the combat. A reborn copy does not keep it.
  "Gain its deathrattle" (after a friendly minion dies) copies the dead
  minion's deathrattles, own and given, onto the owner.
- +attack/+health, give-a-keyword and give-an-effect can be limited to one
  minion type.
- Effect damage respects divine shield, is never poisonous, and is halved
  by resilient.

## Player cards
- Hero powers, trinkets, anomalies, quest rewards, hidden rules, spells
  played before combat and player enchantments a warband holds take part only if linked to a library player
  card (`extras[].player_card`); unlinked ones are ignored.
- Their triggers: `PLAYER_TRIGGERS` in `autobattle/vocabulary.py` (start of
  combat, the "friendly minion" events, once you have space, and "before
  combat: this game's bonus so far", which runs as the battle is set up). They
  fire after that side's minions for "friendly minion" events, and before
  them at start of combat. Not checked against the game.
- Their summons appear at the right end of the board, except an avenge
  summon, which appears where the last counted minion died (the hidden
  rule's awakened minion lands there in 16 of 33 measured cases, at the
  right end in 8). They have no position, so "this minion" and "next to
  this one" are not offered.
- An avenge summon may leave its own summons out of the count ("reawakens
  after 3 friendly deaths, not counting itself").
- Kind "attached to a minion" is different: a card attached to a minion
  (magnetized card, enchantment) linked from a slot's `attached` list adds
  its effects to that minion, once per identical copy, using any trigger or
  target, after the minion's own effects. Its numbers use the attached
  card's counters. A reborn copy comes back without them.

## Result
- Winner deals: its player tier + the tier of each surviving minion, at most the fight's damage limit.
- The limit is the game's own number, read from the log as it stands when the fight starts (`Combat.damage_cap`). In
  four real games (108 fights, 2026-12-09 to 12-13): solo 5 in fights 1-3, 10 in fights 4-7, 15 from fight 8; Duos 15
  from the first fight; switched off late in the game (what decides when: not found). No fight dealt more than its
  limit, 32 dealt exactly that. It is never worked out from the turn: without a log (Battle tab) there is no limit.
- Both boards empty, or a stalled battle: tie, 0 damage. A side that starts empty is fought like any other (effects
  at the start of the fight can still put minions there), so its 100% is worked out, never assumed.
- A battle stopped by a program error (a bug, not a rule) is never scored: it is counted apart and
  the results say how many.

## Duos (team fights) - checked on one real game, 2026-12-10
`autobattle/duos.py` chains ordinary battles (the Battle itself is unchanged); each rule is ONE switch there.
CHECKED = seen in the owner's first real Duos log (13 fights; evidence = tag names, no personal content):
- CHECKED: each team's first board fights the other team's first board. Evidence: `BACON_CURRENT_COMBAT_PLAYER_ID`
  on your player and on the opposing player(s) names the board of each side; a pair is set at the start, a
  side's value changes when its board is wiped and the teammate's board enters (13 of 13 fights).
- CHECKED: a wiped board is replaced by its team's second board, which fights the enemy minions still standing;
  their damage is kept. Both boards wiped together: both second boards enter (fight 1 of the game).
- CHECKED: it ends when a team has no minions and no board left; the winning team's active hero makes ONE hero
  attack (`ATTACKING` on a HERO entity); no hero attack = tie (0 damage). The damage is applied to both teammates.
- CHECKED: winner damage = the attacking hero's ATK = that board's hero tier + the tier of each surviving minion
  (hero tier 5 + two tier-5 minions = 15; tier 4 + 2 + 1 + 1 = 8).
- CHECKED `FIRST_ATTACKER = "fuller"`: at every start and every board change the fuller board attacked first
  (38 of 38 cases); equal sizes went either way (a coin).
- CHECKED `SURVIVORS_ATTACK_FROM_LEFT = False`: when a board joins, the surviving side carries on with the minion
  after its last attacker (4 cases where restarting from the left would have differed).
- UNCHECKED `SURVIVORS_START_AGAIN = False`: survivors' start-of-combat effects do not fire again; the log has no
  marker for them.
- What carries from one fight to the next: the survivors' Side (minions with their damage, counters, attached
  effects, dead list, player cards, hand, tier, gem and spell bonuses). What does not: the per-fight
  records of the Battle (cards got into the hand, summoned-from-hand marks, last targets, destroyed
  minions waiting to return).
Log import (`game_log.DuosCombat`, CHECKED):
- Teams: your player tags (in the Player block at CREATE_GAME, later `TAG_CHANGE Entity=<your name>`):
  `BACON_DUO_TEAMMATE_PLAYER_ID` (your teammate), `NEXT_OPPONENT_PLAYER_ID` (the opponent whose board fights first),
  `NEXT_OPPONENT_TEAMMATE_PLAYER_ID` (the other opponent). Values are player numbers 1-8 = the hero tag `PLAYER_ID`.
  The controller is NOT the player: you and your teammate's boards share one controller, the two opponents' the other.
- All four boards are present at each combat start, as board copies (`FULL_ENTITY` hero with `PLAYER_ID`, `ZONE=SETASIDE`,
  `CONTROLLER` = you, then hero power/trinkets, hand cards marked by a `TB_BaconShopBadsongE` enchantment, board minions; your own
  board last as copies of your minions with `COPIED_FROM_ENTITY_ID`). Board = the copies without the hand mark (at most 7).
- Order: your side by `BACON_DUO_PLAYER_FIGHTS_FIRST_NEXT_COMBAT` (1 you first, 0 your teammate; 13 of 13 fights); the opposing
  side: `NEXT_OPPONENT_PLAYER_ID`'s board first, its teammate second (13 of 13).
- After a reconnect the game's dump leaves out a 0 tag, so your own "fights first" flag can be missing (CHECKED, 6 of
  6 such combats): then the flag on your own hero entity is used, and if that is missing too, your teammate's hero
  saying 1 means the teammate fights first. The flag is read from the real hero (lowest entity id with that
  `PLAYER_ID`), not from a board copy's hero. Nothing says: order unknown, both orders weighed equally.
  Against the real first pair (`BACON_CURRENT_COMBAT_PLAYER_ID`) the order read this way matched in 50 of 50 combats.
- Hidden items (CHECKED on the same game, about 70 combat starts): the board copies lack other players' player-level
  buffs (shown only as blank placeholder entities in that player's group) and carry stale counters of "improved by
  each X played" minions. The real fight entities (`COPIED_FROM_ENTITY_ID` = the copy) have the real stats and counters
  when they are created. Rule: when a board's real entities exist, take their attack, health (HEALTH minus DAMAGE)
  and counters (`TAG_SCRIPT_DATA_NUM_*`) at the first top-level block after the board tags change (the first pair:
  just before start of combat; a later board: when it enters, that tag change comes at the end of the entering
  spell). Taken at that moment the real values differ from the copies ONLY by the hidden items: of 970 board-minion
  rows 836 were equal, 124 differed in attack/health (child enchants of a player buff, "wherever this is" auras), 10 in
  a counter; start-of-combat results come later and are not taken (our simulator runs those itself; copying them
  double counted: one combat 38% to 88%). The player enchants that appear on no minion (parent enchants with
  `ATTACHED` a Player, `COPIED_FROM` a placeholder in that player's group) are added to that board's player cards so
  summons made later get the bonus. Before the fight no player's buff is visible except your own, and your own copies
  already include it, so no buff is added before the fight.
- A board not yet fully written: no Duos fight is recorded; retried at each later action and, if never read, kept flagged
  `teams_unread` (the overlay shows "Duos teams not read from the log", never solo odds).
- Not read: gems and spell bonuses of the other three players (the copies carry none; default 0).

## Known gaps (not modelled)
A hand minion's own effects other than "if this is in your hand" are
ignored. In one logged combat the opponent's board was empty except for the
copy a hand minion summoned; the log reader then counts that copy as on the
board, so the battle adds a second one. Attached cards
without a linked library card are ignored (their buffs are already in the
imported stats). Golden minions are separate minions (board import creates them from
the card file). Not modelled: player card effects beyond the triggers
above, auras that depend on the hero's health, on the turn or on a tavern
condition, magnetic, "cleave"-style effects from cards rather than the
keyword. Most of these can be written as custom effect files.
