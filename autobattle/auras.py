"""Auras: always-on stat bonuses that follow the board (V.AURA_ACTIONS).
Rules: docs/COMBAT_RULES.md ("Auras"). combat.py calls refresh_auras after
every change to a side's board or to its list of dead minions."""

from . import vocabulary as V
from .actions import in_group


def aura_wanted(side, fighter):
    """(attack, health) this fighter gets from auras right now: other minions'
    and player cards' `aura_attack`, and its own `aura_per_dead`, `aura_per_hero_damage` and `aura_hero_low`."""
    attack = health = 0
    for giver in (*side.fighters, *side.players):
        for effect, _ in giver.effects:
            if effect["trigger"] != V.ALWAYS:
                continue
            if effect["action"] == V.AURA_ATTACK:
                gives = giver is not fighter and (not effect.get("type") or in_group(fighter.template, effect["type"])) \
                    and fighter.template.tier <= effect.get(V.MAX_TIER_FIELD, V.MAX_TIER)
                times = 1
            elif effect["action"] == V.AURA_PER_DEAD:
                gives = giver is fighter
                times = sum(1 for dead in side.dead if not effect.get("group") or in_group(dead.template, effect["group"]))
            elif effect["action"] == V.AURA_PER_HERO_DAMAGE:
                gives = giver is fighter
                times = side.hero_damage
            elif effect["action"] == V.AURA_HERO_LOW:
                gives = giver is fighter and side.hero_health is not None and side.hero_health <= effect["at_most"]
                times = 1
            else:
                continue
            if gives:
                attack += effect.get("attack", 0) * times
                health += effect.get("health", 0) * times
    return attack, health


def refresh_auras(side, already_counted=False):
    """Bring each fighter's aura stats up to date after the board changed.
    Attack never goes below 0. Health only moves for a living minion and never
    below 1 (an aura leaving does not kill; a hit already taken stays taken).
    already_counted: the stats given (a logged board) include auras already."""
    for fighter in side.fighters:
        attack, health = aura_wanted(side, fighter)
        old_attack, old_health = fighter.aura, fighter.aura_health
        # Aura numbers first: the peak stats (Fighter.__setattr__) leave auras out.
        fighter.aura, fighter.aura_health = attack, health
        if already_counted:
            object.__setattr__(fighter, "peak_attack", max(fighter.attack - attack, 0))
            object.__setattr__(fighter, "peak_health", max(fighter.health + fighter.damage - health, 1))
            continue
        fighter.attack = max(fighter.attack + attack - old_attack, 0)
        if fighter.alive and health != old_health:
            fighter.health = max(fighter.health + health - old_health, 1)
