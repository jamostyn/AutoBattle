"""Made-up example effect. Works with any trigger."""

DESCRIPTION = "Deal damage equal to this minion's attack to a random enemy."


def run(ctx):
    if ctx.enemies:
        ctx.damage(ctx.rng.choice(ctx.enemies), ctx.me.attack)
