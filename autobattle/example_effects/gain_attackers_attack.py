"""Made-up example effect. Pair it with the trigger 'Whenever this is attacked'."""

DESCRIPTION = "Gain attack equal to the attacker's attack."


def run(ctx):
    if ctx.event_minion is not None:
        ctx.buff(ctx.me, attack=ctx.event_minion.attack)
