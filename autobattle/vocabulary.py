"""The one home for every word and limit the simulator understands.

Menus, validation and the combat engine all read from here, so adding a
keyword or action starts in this file (see docs/CHANGE_PROTOCOL.md).
"""

# --- Limits -----------------------------------------------------------------
BOARD_SIZE = 7      # most minions one side can hold; summons past this are lost
MAX_SUMMON = 100    # most minions one summon effect may ask for; the board caps what is placed
MAX_CHAIN_SUMMONS = 1000  # most summoning effects (each one call that places minions, however many) in one
                         # chain: an effect plus everything it sets off in combat; more are cut and flagged
MIN_TIER = 1        # lowest minion / player tier
MAX_TIER = 7        # highest minion / player tier
HAND_SIZE = 10      # most minions a warband's hand can hold
MAX_STAT = 99999    # upper bound accepted for attack and health
MAX_TURNS = 2000    # safety stop: a battle still running after this many turns
                    # is an endless loop (e.g. a 0-attack minion that keeps
                    # re-summoning itself) and is scored as a tie

# Starter list of minion types for a brand-new library. The live list is
# stored in the library file and edited in the window.
DEFAULT_TYPES = ["Beast", "Demon", "Dragon", "Elemental", "Mech", "Pirate", "Undead"]

# --- Keywords ---------------------------------------------------------------
TAUNT = "taunt"
DIVINE_SHIELD = "divine_shield"
POISONOUS = "poisonous"
VENOMOUS = "venomous"
WINDFURY = "windfury"
REBORN = "reborn"
CLEAVE = "cleave"
STEALTH = "stealth"
RESILIENT = "resilient"
RESILIENT_TWICE = "resilient_twice"

KEYWORDS = {
    TAUNT: "Enemies must attack this minion before others.",
    DIVINE_SHIELD: "Ignores the first damage it takes.",
    POISONOUS: "Destroys any minion it damages.",
    VENOMOUS: "Destroys the first minion it damages, then loses this.",
    WINDFURY: "Attacks twice each turn.",
    REBORN: "The first time it dies, it returns with 1 health.",
    CLEAVE: "Also damages the minions next to its target.",
    STEALTH: "Cannot be attacked until it has attacked.",
    RESILIENT: "Takes half damage (rounded up), except while attacking.",
    RESILIENT_TWICE: "Like resilient, but halves each hit twice (e.g. 45 -> 23 -> 12).",
}

# Keywords a "random bonus keyword" can give, and that "remove bonus keywords"
# takes away. A guess at the game's list; not checked against it.
BONUS_KEYWORDS = (TAUNT, DIVINE_SHIELD, WINDFURY, VENOMOUS, REBORN, STEALTH, RESILIENT)  # resilient: log 1 of 1
RANDOM_BONUS_KEYWORD = "random_bonus_keyword"  # a give-keyword choice, not a keyword
KEYWORD_CHOICES = {**{k: k.replace("_", " ").capitalize() for k in KEYWORDS},
                   RANDOM_BONUS_KEYWORD: "A random bonus keyword it lacks"}

# --- Effect limits ----------------------------------------------------------
MAX_TIMES = 20          # most repeats one effect may ask for ("do this 3 times")
MAX_AVENGE = 20         # largest X in "Avenge (X)"
MAX_EFFECT_RUNS = 5000  # safety stop: effects that keep setting each other off
                        # past this many runs in one battle end it as a tie

# --- Effects: when they fire ------------------------------------------------
# Exact timing of each is in docs/COMBAT_RULES.md.
START_OF_COMBAT = "start_of_combat"
DEATHRATTLE = "deathrattle"
# Battlecries happen in the shop; in combat one runs only when an effect sets
# it off (trigger_battlecries). Write only what it does in a fight.
BATTLECRY = "battlecry"
ON_ATTACK = "on_attack"
WHEN_ATTACKED = "when_attacked"
AFTER_ATTACK = "after_attack"
WHEN_DAMAGED = "when_damaged"
KILLS = "kills"
OVERKILL = "overkill"
FRIEND_DIES = "friend_dies"
AVENGE = "avenge"
FRIEND_SUMMONED = "friend_summoned"
FRIEND_LOSES_SHIELD = "friend_loses_shield"
HAS_SPACE = "has_space"
GEM_PLAYED = "gem_played"
RALLY = "rally"
ALWAYS = "always"  # an always-on rule while the minion is on the board; never "runs"
ANY_DIES = "any_dies"
IN_HAND_START = "in_hand_start"  # fires for minions in the hand, never on the board
FRIEND_ATTACKS = "friend_attacks"
FRIEND_ATTACKED = "friend_attacked"  # a friendly minion is attacked (e.g. a secret)
FRIEND_GAINS_KEYWORD = "friend_gains_keyword"  # a friendly minion gains a bonus keyword it lacked
FRIEND_GAINS_ATTACK = "friend_gains_attack"  # a friendly minion gains Attack from a buff or gem (not from auras)
FRIEND_DEATHRATTLE = "friend_deathrattle"  # after a friendly minion's deathrattle is set off (once per minion per run)
FRIEND_KILLS = "friend_kills"
FRIEND_DEALS_DAMAGE = "friend_deals_damage"  # a friendly minion deals damage (not its own shield-blocked hits, not effect damage)
FRIEND_AFTER_ATTACK = "friend_after_attack"  # after a friendly minion's attack is over (the attacker itself included)
FRIEND_BATTLECRY = "friend_battlecry"  # after you trigger a battlecry (once per minion per run, like FRIEND_DEATHRATTLE)
FRIEND_GEM_PLAYED = "friend_gem_played"  # after a gem is played on a friendly minion (not by an effect run by this trigger)
REACHES_ATTACK = "reaches_attack"  # this minion's Attack rises to the effect's "at_least" (a mission: crossing it once)
GAINS_STATS = "gains_stats"        # this minion gains Attack and/or Health from a buff, gem or "this game" buff
KILLS_ATTACKER = "kills_attacker"  # this minion, attacked, killed its attacker and survived
CARD_TO_HAND = "card_to_hand"      # a card comes to its side's hand (once per card; not by an effect this trigger ran)
SHIELD_BLOCKS = "shield_blocks"
EXCESS_SUMMON = "excess_summon"
SUMMONED = "summoned"
# Player cards only: runs once as the battle is set up, before anything else
# (a "this game" bonus earned in earlier turns, read from the log).
GAME_SO_FAR = "game_so_far"

TRIGGERS = {
    START_OF_COMBAT: "Start of combat",
    DEATHRATTLE: "Deathrattle",
    BATTLECRY: "Battlecry (in combat only when set off by another effect)",
    ON_ATTACK: "Whenever this attacks",
    RALLY: "Rally (when this attacks, before the hit)",
    WHEN_ATTACKED: "Whenever this is attacked",
    AFTER_ATTACK: "After this attacks",
    WHEN_DAMAGED: "Whenever this takes damage",
    KILLS: "After this kills a minion",
    KILLS_ATTACKER: "After this, attacked, kills its attacker",
    OVERKILL: "Overkill",
    FRIEND_DIES: "After a friendly minion dies",
    AVENGE: "Avenge (X)",
    FRIEND_SUMMONED: "After a friendly minion is summoned",
    FRIEND_LOSES_SHIELD: "After a friendly minion loses divine shield",
    HAS_SPACE: "Once you have space (each combat)",
    ANY_DIES: "After any minion dies (either side)",
    GEM_PLAYED: "Whenever a gem is played on this",
    IN_HAND_START: "Start of combat, if this is in your hand",
    FRIEND_ATTACKS: "Whenever another friendly minion attacks",
    FRIEND_ATTACKED: "When a friendly minion is attacked",
    FRIEND_GAINS_KEYWORD: "Whenever a friendly minion gains a bonus keyword",
    FRIEND_GAINS_ATTACK: "Whenever a friendly minion gains Attack",
    FRIEND_DEATHRATTLE: "After you trigger a deathrattle",
    FRIEND_KILLS: "After a friendly minion kills an enemy (by attacking)",
    FRIEND_DEALS_DAMAGE: "After another friendly minion deals damage",
    FRIEND_AFTER_ATTACK: "After a friendly minion attacks",
    FRIEND_BATTLECRY: "After you trigger a battlecry",
    FRIEND_GEM_PLAYED: "After a gem is played on a friendly minion",
    REACHES_ATTACK: "Once this reaches an Attack (set it in 'At least')",
    GAINS_STATS: "Whenever this gains stats",
    SHIELD_BLOCKS: "After a friendly divine shield blocks damage",
    EXCESS_SUMMON: "Whenever you would summon a minion with no room (once per summoning effect)",
    SUMMONED: "When this is summoned (during combat)",
    CARD_TO_HAND: "Whenever a card is added to your hand",
    GAME_SO_FAR: "Before combat: this game's bonus so far (minions there already have it)",
    ALWAYS: "While this is on the board (always on)",
}
# Triggers set off by one friendly minion; an effect may count only minions
# of one type or one minion name ("after a friendly Beast dies", "avenge 3
# Undead", "whenever you summon another <name>"): effect "event_type".
EVENT_TYPE_TRIGGERS = (FRIEND_DIES, AVENGE, FRIEND_SUMMONED, FRIEND_LOSES_SHIELD, FRIEND_ATTACKS,
                       FRIEND_KILLS, SHIELD_BLOCKS, FRIEND_ATTACKED, FRIEND_GAINS_KEYWORD,
                       FRIEND_GAINS_ATTACK, FRIEND_DEATHRATTLE, FRIEND_DEALS_DAMAGE, FRIEND_AFTER_ATTACK,
                       FRIEND_BATTLECRY, FRIEND_GEM_PLAYED, EXCESS_SUMMON)
# An effect on these may also require the event minion to have an effect with
# a given trigger: effect "event_trigger" ("whenever a friendly Rally minion attacks").
EVENT_TRIGGER = "event_trigger"
# Triggers that fire at most once per combat by their nature.
ONCE_PER_COMBAT_TRIGGERS = (HAS_SPACE,)

# --- Effects: what they do --------------------------------------------------
SUMMON = "summon"
BUFF = "buff"
GIVE_KEYWORD = "give_keyword"
DAMAGE = "damage"
CUSTOM = "custom"
PLAY_GEM = "play_gem"
GEM_BONUS = "gem_bonus"
SPELL_BONUS = "spell_bonus"
REMOVE_KEYWORDS = "remove_keywords"
DESTROY = "destroy"
SUMMON_DEAD = "summon_dead"
SUMMON_RANDOM = "summon_random"
SUMMON_FROM_HAND = "summon_from_hand"
GAME_BUFF = "game_buff"
TRIGGER_DEATHRATTLES = "trigger_deathrattles"
TRIGGER_BATTLECRIES = "trigger_battlecries"
SPLIT_STATS = "split_stats"
SUMMON_COMBINED = "summon_combined"
GRANT = "grant"
GAIN_DEATHRATTLES = "gain_deathrattles"
COPY_DEATHRATTLES = "copy_deathrattles"
BECOME_COPY = "become_copy"
EXTRA_DEATHRATTLES = "extra_deathrattles"
EXTRA_BATTLECRIES = "extra_battlecries"
ALL_TYPES = "all_types"
AURA_ATTACK = "aura_attack"  # name kept for saved files; it now gives attack and/or health
AURA_PER_DEAD = "aura_per_dead"
AURA_PER_HERO_DAMAGE = "aura_per_hero_damage"
AURA_HERO_LOW = "aura_hero_low"
SET_HEALTH = "set_health"
ATTACK_NOW = "attack_now"
GROW_COUNTER = "grow_counter"
SUMMON_COPY = "summon_copy"
GET_RANDOM = "get_random"
GET_CARDS = "get_cards"  # cards that do nothing in this fight by themselves: only CARD_TO_HAND notices them

ACTIONS = {
    SUMMON: "Summon minions",
    BUFF: "Give +attack/+health",
    GIVE_KEYWORD: "Give a keyword",
    DAMAGE: "Deal damage",
    CUSTOM: "Custom effect (an effect file)",
    PLAY_GEM: "Play a gem (+attack/+health that grows each game)",
    GEM_BONUS: "Make your gems give more this game",
    SPELL_BONUS: "Make your tavern spells give more this game",
    REMOVE_KEYWORDS: "Remove keywords",
    DESTROY: "Destroy",
    SUMMON_DEAD: "Summon the first friendly minions that died this combat (highest stats)",
    SUMMON_RANDOM: "Summon random minions from the shop pool",
    SUMMON_FROM_HAND: "Summon copies of minions in your hand (they stay in the hand)",
    GAME_BUFF: "Give a type or minion +attack/+health this game (wherever they are)",
    TRIGGER_DEATHRATTLES: "Set off friendly minions' deathrattles (they stay on the board)",
    TRIGGER_BATTLECRIES: "Set off friendly minions' battlecries",
    SPLIT_STATS: "Give this minion's stats split among minions (one point at a time, at random)",
    SUMMON_COMBINED: "Summon a minion made of two random parts (one's card, both's stats and effects)",
    GRANT: "Give minions an effect (e.g. a deathrattle)",
    GAIN_DEATHRATTLES: "Gain the deathrattles of the minion that set it off",
    COPY_DEATHRATTLES: "Gain the deathrattles of your left-most deathrattle minions",
    BECOME_COPY: "Become an exact copy of the minion to the left of this",
    EXTRA_DEATHRATTLES: "Your deathrattles trigger extra times",
    EXTRA_BATTLECRIES: "Your battlecries trigger extra times",
    ALL_TYPES: "This minion has every minion type",
    AURA_ATTACK: "Your other minions have +attack/+health (while this is on the board)",
    AURA_PER_DEAD: "This has +attack/+health for each friendly minion that died this combat",
    AURA_PER_HERO_DAMAGE: "This has +attack/+health for each damage your hero has taken this game",
    AURA_HERO_LOW: "This has +attack/+health while your hero has this much health or less",
    SET_HEALTH: "Set minions' health to a number",
    ATTACK_NOW: "Make minions attack immediately (an extra attack)",
    SUMMON_COPY: "Summon an exact copy of minions (each next to its original)",
    GET_RANDOM: "Get random minions from the shop pool (into your hand)",
    GET_CARDS: "Get other cards (a coin, a spell: sets off 'a card is added to your hand')",
    GROW_COUNTER: "Add to one of this card's counters (\"improve this\")",
}
# Actions that are always-on rules: only with trigger ALWAYS, and ALWAYS only
# with them. extra_deathrattles: "count" extra runs of each friendly
# deathrattle; with several such minions the biggest count applies (not added).
ALWAYS_ACTIONS = (EXTRA_DEATHRATTLES, EXTRA_BATTLECRIES, ALL_TYPES, AURA_ATTACK, AURA_PER_DEAD, AURA_PER_HERO_DAMAGE, AURA_HERO_LOW)
# all_types: the minion counts as every type named in the battle (a card attached to it: "has all minion types").
# Always-on rules that change stats (auras): auras.refresh_auras keeps them up
# to date. A player card (trinket, quest reward) may own aura_attack and the
# "extra times" rules (PLAYER_ALWAYS_ACTIONS); the other auras count for their own minion.
AURA_ACTIONS = (AURA_ATTACK, AURA_PER_DEAD, AURA_PER_HERO_DAMAGE, AURA_HERO_LOW)
PLAYER_ALWAYS_ACTIONS = (AURA_ATTACK, EXTRA_DEATHRATTLES, EXTRA_BATTLECRIES)
# grant: the effect given is stored whole under "effect" (any trigger and
# action a minion may have; it may not itself be a grant). It is added after
# the minion's own effects and is lost by a reborn copy.
# summon_from_hand: which hand minions ("pick"); ties go to the leftmost.
HAND_PICKS = {"highest_attack": "highest-attack", "highest_health": "highest-health", "random": "random",
              "got_by_this": "just-got (by this card's 'get')"}
GOT_BY_THIS = "got_by_this"  # only minions this card's own get_random put in the hand this combat
# Optional effect switches (true or left out):
PER_TYPE = "per_type"            # repeat once per minion type among your living minions
EXTRA_HITS = "extra_hits"  # give divine shield: one that already has it takes this many more hits
DISCARD_HAND = "discard_hand"  # summon: only if the hand has this many cards; the right-most ones are discarded
OVERFLOW = "overflow"  # summon: one whole effect, run once for each newcomer that does not fit
# excess_summon trigger only: fire once for each minion that does not fit, instead of once per
# summoning effect that has any (the game's "would summon an excess minion" fires once per effect:
# log, 39 two-minion summons with no room set such cards off 39-40 times, not 78).
EACH_EXCESS = "each_excess"
# start_of_combat only: runs with the player cards, before any minion's Start of Combat, and deaths are handled
# right after (a hero power acting through a card on a minion; log: its kill's deathrattles ran before the next
# minion's Start of Combat).
FIRST = "first"
KEEP_KEYWORDS = "keep_keywords"  # summon: newcomers get this minion's bonus keywords
# summon / attack_now: each minion makes one extra attack right away (out of
# turn: the attack order is unchanged). Log: a hero power's left minion first.
ATTACKS_NOW = "attacks_now"
# avenge + summon: deaths of the minion it summons don't count toward the
# next time ("reawakens after 3 friendly deaths, not counting itself").
EXCEPT_SUMMONED = "except_summoned"
# destroy: once its side has space, an exact copy of each destroyed minion
# comes back where it stood ("destroy it; once you have space, resummon a copy").
RETURN_COPY = "return_copy"
# destroy: the copies come back only once its side has no minion left ("after
# your last minion dies, resummon them"); implies an exact copy, so it is not
# combined with return_copy.
RETURN_AFTER_LAST = "return_after_last"
KEYWORD_LIST = "keywords"  # remove_keywords: only these; left out: every bonus keyword
# buff filters: only friendly minions with this keyword / with an odd or even tier ("repeat for your
# minions with Divine Shield", "your odd-Tier minions"). Applies to the friendly minions the target rule picks from.
WITH_KEYWORD = "with_keyword"
TIER_PARITY = "tier_parity"
PARITIES = ("odd", "even")
MAX_TIER_FIELD = "max_tier"  # aura_attack: only minions of this tier or lower
PLAIN = "plain"
PART_JOIN = " + "  # a minion made of two parts is named "<card part> + <other part>"
ALSO_GET = "also_get"  # summon_combined: an identical copy also goes to the hand  # summon_dead: the card's own stats, not the stats it died with
# summon: skipped while a minion of that name is already on its side ("a god
# that reawakens": never two at once, 0 of 3,486 logged boards had two).
# An avenge summon with it also does not count deaths while one is there.
ONLY_ONE = "only_one"
# game_buff: only minions summoned later get it; the ones there already have
# it (their logged stats include it). Used with the game_so_far trigger.
POOL_ONLY = "pool_only"
# summon_random filters: only minions with a deathrattle; only minions of the
# side's tavern tier. The pool is the library's minions marked "in the shop
# pool" (not golden copies, not tokens).
WITH_DEATHRATTLE = "with_deathrattle"
OWN_TIER = "own_tier"
# avenge: the deaths still needed come from one of the owner's counters (a
# mission's "(7 left!)"), not from avenge X. X is used if that counter is missing.
AVENGE_COUNTER = "avenge_counter"

# --- "This game" bonuses: a player-level +attack/+health for a group --------
# game_buff's "group" is a minion type, a minion name (its golden copy
# counts too) or EVERY_MINION. Each side keeps a total per group; minions summoned from their
# card during combat (and reborn ones) get it. Copies keep their own stats.
GOLDEN_SUFFIX = " (golden)"  # added to a golden minion's name
EVERY_MINION = "every minion"  # game_buff group: all of that side's minions, with or without a type

# --- Gems: a player-level buff that grows during the game -------------------
# A gem gives +GEM_BASE attack/health plus the player's bonus this game (read
# from the log on import; GEM_BONUS effects raise it during combat).
GEM_BASE = (1, 1)

# --- Effects: who they hit --------------------------------------------------
SELF = "self"
ALL_FRIENDS = "all_friends"
OTHER_FRIENDS = "other_friends"
RANDOM_FRIEND = "random_friend"
RANDOM_OTHER_FRIEND = "random_other_friend"
ADJACENT_FRIENDS = "adjacent_friends"
LEFTMOST_FRIEND = "leftmost_friend"
LEFTMOST_FRIENDS = "leftmost_friends"
LEFTMOST_COUNT = 3     # how many minions "leftmost_friends" names
RIGHTMOST_FRIEND = "rightmost_friend"
LEFTMOST_IN_HAND = "leftmost_in_hand"  # a buff only: the left-most minion in the hand
EVENT_MINION = "event_minion"
FRIEND_TO_LEFT = "friend_to_left"
FRIEND_TO_RIGHT = "friend_to_right"
LEFT_AND_RIGHTMOST_FRIENDS = "left_and_rightmost_friends"
HIGHEST_ATTACK_FRIEND = "highest_attack_friend"
HIGHEST_HEALTH_FRIEND = "highest_health_friend"
LOWEST_ATTACK_FRIEND = "lowest_attack_friend"
LOWEST_HEALTH_FRIEND = "lowest_health_friend"
HIGHEST_HEALTH_ENEMY = "highest_health_enemy"
LOWEST_HEALTH_ENEMY = "lowest_health_enemy"
EVENT_NEIGHBOURS = "event_neighbours"
EVENT_AND_NEIGHBOURS = "event_and_neighbours"
ALL_ENEMIES = "all_enemies"
RANDOM_ENEMY = "random_enemy"
LEFTMOST_ENEMY = "leftmost_enemy"
RIGHTMOST_ENEMY = "rightmost_enemy"
STRONGEST_ENEMY = "strongest_enemy"
ALL_OTHER_MINIONS = "all_other_minions"
PREVIOUS_TARGETS = "previous_targets"
KILLER = "killer"  # the minion whose hit killed this one (deathrattles)
RANDOM_EVENT_NEIGHBOUR = "random_event_neighbour"
ONE_OF_EACH_TYPE = "one_of_each_type"
LEFTMOST_DEATHRATTLE_FRIEND = "leftmost_deathrattle_friend"    # never the owner
RIGHTMOST_DEATHRATTLE_FRIEND = "rightmost_deathrattle_friend"
RIGHTMOST_BATTLECRY_FRIEND = "rightmost_battlecry_friend"
# Next to the owner, with a deathrattle, never a copy of the owner's own card (golden or not).
# The random one is picked once per run of the effect's trigger: repeat runs ("deathrattles
# trigger an extra time") reuse it (log: 7 of 7 deaths, every repeat set off the same neighbour).
RANDOM_ADJACENT_DEATHRATTLE_FRIEND = "random_adjacent_deathrattle_friend"
ADJACENT_DEATHRATTLE_FRIENDS = "adjacent_deathrattle_friends"
# The minion a player card wakes (an avenge summon whose stats come from the
# card's counters, like the hidden rule's): a buff raises those stored stats,
# and buffs that minion too if it is on the board ("give the woken minion +2/+1").
WOKEN_MINION = "woken_minion"

_EVENT_LABEL = "the minion that set it off (attacker, target, dead or summoned minion)"
# The minions this owner's effect just before hit or summoned ("give them ...",
# "give it +2/+2 and divine shield" as two effects on one random minion).
_PREVIOUS_LABEL = "the same minion(s) as this card's effect before"

FRIEND_TARGETS = {
    SELF: "this minion",
    ALL_FRIENDS: "all friendly minions",
    OTHER_FRIENDS: "all other friendly minions",
    RANDOM_FRIEND: "a random friendly minion",
    RANDOM_OTHER_FRIEND: "a random other friendly minion",
    ADJACENT_FRIENDS: "the minions next to this one",
    LEFTMOST_FRIEND: "the leftmost friendly minion",
    LEFTMOST_FRIENDS: f"the {LEFTMOST_COUNT} leftmost friendly minions",
    RIGHTMOST_FRIEND: "the rightmost friendly minion",
    LEFT_AND_RIGHTMOST_FRIENDS: "the leftmost and rightmost friendly minions",
    FRIEND_TO_LEFT: "the minion to the left of this one",
    FRIEND_TO_RIGHT: "the minion to the right of this one",
    HIGHEST_ATTACK_FRIEND: "the friendly minion with the most attack",
    HIGHEST_HEALTH_FRIEND: "the friendly minion with the most health",
    LOWEST_ATTACK_FRIEND: "the friendly minion with the least attack",
    LOWEST_HEALTH_FRIEND: "the friendly minion with the least health",
    EVENT_MINION: _EVENT_LABEL,
    PREVIOUS_TARGETS: _PREVIOUS_LABEL,
    ALL_OTHER_MINIONS: "all other minions (both sides)",
    WOKEN_MINION: "the minion your player card wakes (and the stats it wakes with)",
    ONE_OF_EACH_TYPE: "a friendly minion of each type (one minion counts once)",
    LEFTMOST_DEATHRATTLE_FRIEND: "the leftmost other friendly minion with a deathrattle",
    RIGHTMOST_DEATHRATTLE_FRIEND: "the rightmost other friendly minion with a deathrattle",
    RIGHTMOST_BATTLECRY_FRIEND: "the rightmost other friendly minion with a battlecry",
    RANDOM_ADJACENT_DEATHRATTLE_FRIEND: "a random minion next to this one with a deathrattle (not a copy of this card; "
                                        "repeats keep the same one)",
    ADJACENT_DEATHRATTLE_FRIENDS: "the minions next to this one with a deathrattle (not copies of this card)",
}
DAMAGE_TARGETS = {
    ALL_ENEMIES: "all enemy minions",
    RANDOM_ENEMY: "a random enemy minion",
    LEFTMOST_ENEMY: "the leftmost enemy minion",
    RIGHTMOST_ENEMY: "the rightmost enemy minion",
    STRONGEST_ENEMY: "the enemy minion with the most attack",
    HIGHEST_HEALTH_ENEMY: "the enemy minion with the most health",
    LOWEST_HEALTH_ENEMY: "the enemy minion with the least health",
    ALL_OTHER_MINIONS: "all other minions (both sides)",
    EVENT_MINION: _EVENT_LABEL,
    EVENT_NEIGHBOURS: "the minions next to the one that set it off",
    RANDOM_EVENT_NEIGHBOUR: "a random minion next to the one that set it off (or where it stood)",
    KILLER: "the minion that killed this one",
    EVENT_AND_NEIGHBOURS: "the minion that set it off and the ones next to it",
    PREVIOUS_TARGETS: _PREVIOUS_LABEL,
}

# Which targets each targeted action may use (summon and custom have none).
TARGETS = {BUFF: {**FRIEND_TARGETS, LEFTMOST_IN_HAND: "the left-most minion in your hand"}, GIVE_KEYWORD: FRIEND_TARGETS, DAMAGE: DAMAGE_TARGETS,
           TRIGGER_DEATHRATTLES: FRIEND_TARGETS, TRIGGER_BATTLECRIES: FRIEND_TARGETS, SPLIT_STATS: FRIEND_TARGETS, GRANT: FRIEND_TARGETS, SET_HEALTH: DAMAGE_TARGETS,
           ATTACK_NOW: FRIEND_TARGETS, SUMMON_COPY: FRIEND_TARGETS,
           PLAY_GEM: FRIEND_TARGETS, REMOVE_KEYWORDS: DAMAGE_TARGETS,
           DESTROY: {**FRIEND_TARGETS, **DAMAGE_TARGETS}}

# --- Counters: numbers a card keeps that grow during a game -----------------
# A card can carry up to three (read from the game log on import). An effect may
# add one of its owner's counters to a number ("+X/+X, X improves each turn").
COUNTERS = {1: "counter 1", 2: "counter 2", 3: "counter 3"}
COUNTER_FIELDS = {BUFF: ("attack", "health"), DAMAGE: ("amount",), GEM_BONUS: ("attack", "health"),
                  SPELL_BONUS: ("attack", "health"),
                  GAME_BUFF: ("attack", "health"),
                  SUMMON: ("attack", "health")}
# A number may also add the owner's own stat ("damage equal to this minion's
# attack"): effect "plus_stat": {field: a key of OWN_STATS}. Same fields as
# counters; a summon's fields set the newcomers' stats.
OWN_STATS = {"attack": "this minion's attack", "health": "this minion's health",
             "twice_attack": "twice this minion's attack (add it to the number: 'triple its Attack')",
             "twice_health": "twice this minion's health (add it to the number: 'triple its Health')",
             "max_attack": "this minion's highest attack this combat",
             "max_health": "this minion's highest max health this combat",
             "hand_attack": "the total attack of your hand",
             "hand_health": "the total health of your hand",
             "hand_max_attack": "the attack of the highest-attack minion in your hand",
             "event_attack": "the attack of the minion that set it off",
             "event_health": "the health of the minion that set it off",
             "event_amount": "the amount (damage blocked, or excess damage)",
             "left_attack": "the attack of the minion to its left",
             "target_attack": "each target's own attack (e.g. double it)",
             "target_half_attack": "half each target's own attack (rounded down)",
             "target_health": "each target's own health",
             "gained_attack": "the Attack this minion just gained",
             "gained_health": "the Health this minion just gained",
             "deity_attack": "the Attack your Deity wakes with (your hidden rule's counter)",
             "deity_health": "the Health your Deity wakes with (your hidden rule's counter)"}
# The fighter attribute behind each (highest stats are kept by combat.Fighter).
OWN_STAT_FIELDS = {"attack": "attack", "health": "health",
                   "max_attack": "peak_attack", "max_health": "peak_health"}
# Twice the owner's own stat (a "triple" start-of-combat gift: +2x on top of the 1x it has).
OWN_STAT_TWICE = {"twice_attack": "attack", "twice_health": "health"}
# Stats summed over the minions in the owner's hand, not read from the owner.
HAND_TOTALS = {"hand_attack": "attack", "hand_health": "health"}
# The single highest such stat in the owner's hand.
HAND_HIGHEST = {"hand_max_attack": "attack"}
# Stats of the minion that set the effect off (the attacker, the summoned minion...).
EVENT_STATS = {"event_attack": "attack", "event_health": "health"}
EVENT_AMOUNT = "event_amount"  # damage a shield blocked; damage past what killed the target
LEFT_ATTACK = "left_attack"    # attack of the minion to the owner's left
# Stats of each target itself, added per target (buff only): "double its attack".
TARGET_STATS = {"target_attack": "attack", "target_half_attack": "attack", "target_health": "health"}
TARGET_HALVED = ("target_half_attack",)  # rounded down
# What a "whenever this gains stats" effect just gained: index into (attack, health).
GAIN_STATS = {"gained_attack": 0, "gained_health": 1}
# The stats the player's hidden rule gives its Deity when it wakes (the rule's counters).
DEITY_STATS = {"deity_attack": "attack", "deity_health": "health"}
# A buff or "this game" bonus marked as a tavern spell also gives the player's tavern spell bonus
# this game (read from the log, like the gem bonus): effect "tavern_spell": true.
TAVERN_SPELL = "tavern_spell"
# A number with a counter: when the owner carries counters read from the game log, the counter REPLACES the
# number (the game's own current amount; card data may be from before a patch). Without logged counters (a
# minion summoned in combat, one built by hand) the number stands.
LOGGED_AMOUNT = "logged_amount"

# --- The fields each action takes -------------------------------------------
# models.validate_effect refuses any field not listed for the effect's action
# (so an option is never accepted and then silently ignored), and any
# required field that is missing. Fields any effect may have:
COMMON_FIELDS = {"trigger", "action", "times", "limit", PER_TYPE, "avenge", AVENGE_COUNTER,
                 "event_type", EVENT_TRIGGER, "at_least", EACH_EXCESS, FIRST}
# action: (required fields, optional fields). "counters" and "plus_stat" are
# allowed where COUNTER_FIELDS lists the action. "type" limits it to one minion type.
ACTION_FIELDS = {
    SUMMON: ({"minion", "count"}, {"attack", "health", KEEP_KEYWORDS, EXCEPT_SUMMONED, ONLY_ONE, ATTACKS_NOW,
                                   OVERFLOW, DISCARD_HAND, LOGGED_AMOUNT}),
    BUFF: ({"target", "attack", "health"}, {"type", TAVERN_SPELL, WITH_KEYWORD, TIER_PARITY, LOGGED_AMOUNT}),
    GIVE_KEYWORD: ({"target", "keyword"}, {"type", EXTRA_HITS}),
    DAMAGE: ({"target", "amount"}, {LOGGED_AMOUNT}),
    CUSTOM: ({"script"}, set()),
    PLAY_GEM: ({"target"}, {"type"}),
    GEM_BONUS: ({"attack", "health"}, {LOGGED_AMOUNT}),
    SPELL_BONUS: ({"attack", "health"}, {LOGGED_AMOUNT}),
    REMOVE_KEYWORDS: ({"target"}, {KEYWORD_LIST}),
    DESTROY: ({"target"}, {RETURN_COPY, RETURN_AFTER_LAST}),
    SUMMON_DEAD: ({"count"}, {"type", PLAIN}),
    SUMMON_RANDOM: ({"count"}, {"type", WITH_DEATHRATTLE, OWN_TIER}),
    SUMMON_FROM_HAND: ({"count", "pick"}, {"type", "attack", "health"}),
    GAME_BUFF: ({"group", "attack", "health"}, {POOL_ONLY, TAVERN_SPELL, LOGGED_AMOUNT}),
    TRIGGER_DEATHRATTLES: ({"target"}, set()),
    TRIGGER_BATTLECRIES: ({"target"}, set()),
    SPLIT_STATS: ({"target"}, {"type"}),
    SUMMON_COMBINED: ({"parts", "count"}, {ALSO_GET}),  # parts: library minion names
    GRANT: ({"target", "effect"}, {"type"}),
    GAIN_DEATHRATTLES: (set(), set()),
    COPY_DEATHRATTLES: ({"count"}, set()),  # count: how many minions, left to right
    BECOME_COPY: (set(), set()),
    EXTRA_DEATHRATTLES: ({"count"}, set()),
    EXTRA_BATTLECRIES: ({"count"}, set()),
    ALL_TYPES: (set(), set()),
    AURA_ATTACK: ({"attack"}, {"health", "type", MAX_TIER_FIELD}),  # attack may be 0 if health is not
    AURA_PER_DEAD: ({"attack", "health"}, {"group"}),  # one may be 0; group: counts only that type / minion name
    AURA_PER_HERO_DAMAGE: ({"attack", "health"}, set()),  # one may be 0
    AURA_HERO_LOW: ({"attack", "health", "at_most"}, set()),  # at_most: hero health (armor not counted)
    SET_HEALTH: ({"target", "amount"}, set()),
    ATTACK_NOW: ({"target"}, set()),
    SUMMON_COPY: ({"target"}, {"type", "attack", "health"}),
    GET_RANDOM: ({"count"}, {"type"}),  # attack/health: the copy's stats instead
    GET_CARDS: ({"count"}, set()),
    GROW_COUNTER: ({"counter", "amount"}, set()),
}
# On/off fields: true or left out.
SWITCHES = {PER_TYPE, EACH_EXCESS, FIRST, KEEP_KEYWORDS, EXCEPT_SUMMONED, RETURN_COPY, RETURN_AFTER_LAST, ONLY_ONE, POOL_ONLY,
            WITH_DEATHRATTLE, OWN_TIER, ATTACKS_NOW, TAVERN_SPELL, PLAIN, ALSO_GET, LOGGED_AMOUNT}
# Actions that may be limited to one minion type ("give your Beasts +1/+1").
TYPE_FILTER_ACTIONS = {action for action, (_, optional) in ACTION_FIELDS.items() if "type" in optional}

# --- Player cards: effects owned by the player, not a minion ----------------
HERO_POWER = "hero_power"
TRINKET = "trinket"
ANOMALY = "anomaly"
QUEST_REWARD = "quest_reward"
HIDDEN_RULE = "hidden_rule"
SPELL = "spell"  # a tavern spell played before combat that acts in it (kept as a secret)
PLAYER_ENCHANTMENT = "player_enchantment"
ATTACHED = "attached"  # on a minion (magnetized card, enchantment): its effects act as the minion's

PLAYER_CARD_KINDS = {
    HERO_POWER: "Hero power",
    TRINKET: "Trinket",
    ANOMALY: "Anomaly",
    QUEST_REWARD: "Quest reward",
    HIDDEN_RULE: "Hidden rule or secret",
    SPELL: "Spell played before combat",
    PLAYER_ENCHANTMENT: "Player enchantment",
    ATTACHED: "Attached to a minion",
}
# Triggers a player card can use: the ones that do not need the owner to be
# a minion on the board.
PLAYER_TRIGGERS = (START_OF_COMBAT, FRIEND_DIES, AVENGE, FRIEND_SUMMONED, FRIEND_LOSES_SHIELD, HAS_SPACE,
                   FRIEND_ATTACKS, FRIEND_KILLS, SHIELD_BLOCKS, EXCESS_SUMMON, GAME_SO_FAR, FRIEND_ATTACKED,
                   FRIEND_GAINS_KEYWORD, FRIEND_DEATHRATTLE, FRIEND_AFTER_ATTACK, FRIEND_BATTLECRY, FRIEND_GEM_PLAYED,
                   CARD_TO_HAND)
# Triggers only a player card can use.
PLAYER_ONLY_TRIGGERS = (GAME_SO_FAR,)
# Targets that only make sense for a minion ("this minion", "next to this").
MINION_ONLY_TARGETS = (SELF, ADJACENT_FRIENDS, FRIEND_TO_LEFT, FRIEND_TO_RIGHT,
                       RANDOM_ADJACENT_DEATHRATTLE_FRIEND, ADJACENT_DEATHRATTLE_FRIENDS)


def display(key):
    """Screen label for a stored word, e.g. 'divine_shield' -> 'Divine shield'."""
    return key.replace("_", " ").capitalize()
