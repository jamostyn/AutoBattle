"""Running chains of effects without growing Python's own call stack.

An effect can set off another, which sets off another, hundreds deep (a summon whose
"friend summoned" listener summons again ...). Plain function calls would nest that deep
and stop at Python's recursion limit. Instead the engine's steps are generators: a step
that needs another step done first yields it, and `drive` runs them from its own list,
in exactly the order plain calls would (the yielding step waits for the result).

- A yielded generator is run to its end first; its return value is sent back.
- Any other yielded value is sent straight back, so a step may cheaply hand back
  None or a number instead of a generator when it has nothing to do.
- An exception is thrown into the waiting step (its `finally` blocks still run).
No window, no files, no other imports from this package.
"""

from types import GeneratorType


def drive(work):
    """Run a step (a generator) and the steps it yields; return its value. Not a generator: returned as is."""
    if type(work) is not GeneratorType:
        return work
    stack, value, error = [work], None, None
    while True:
        try:
            if error is None:
                step = stack[-1].send(value)
            else:
                step, error = stack[-1].throw(error), None
        except StopIteration as done:
            stack.pop()
            if not stack:
                return done.value
            value = done.value
            continue
        except BaseException as err:  # passed to the step that waited for this one
            stack.pop()
            if not stack:
                raise
            error = err
            continue
        if type(step) is GeneratorType:
            stack.append(step)
            value = None
        else:
            value = step


def plain(name):
    """A method that runs the step method `name` to its end (for callers outside a chain, e.g. tests).
    Looked up on the object, so a subclass that changes the step changes this too."""
    def run(self, *args, **kwargs):
        return drive(getattr(self, name)(*args, **kwargs))
    run.__name__ = name.removesuffix("_steps")
    run.__doc__ = f"Runs {name} to its end."
    return run


def stepped(function):
    """A plain function that runs the step function `function` to its end."""
    def run(*args, **kwargs):
        return drive(function(*args, **kwargs))
    run.__name__ = function.__name__.removesuffix("_steps")
    run.__doc__ = function.__doc__
    return run
