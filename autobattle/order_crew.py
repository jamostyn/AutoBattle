"""Fights the battles of a best-order search in several copies of this program at once, so a search of 50,000
battles and more takes about a minute and the window and the overlay stay quick (they are in another program).

A copy (a "helper") is started with HELPER_FLAG and talks over pipes: it is sent the fight once, then batches
of jobs, and answers each batch. It stops when its input closes, so none outlives the app. No window and no
thread here. `best_orders` waits for the helpers, so window code runs it off the window's thread. If no helper
can be started, the battles are fought in this program: slower, same answer.
"""

import os
import pickle
import random
import subprocess
import sys
import time
from collections import deque
from dataclasses import replace

from . import compat
from .custom import load_scripts
from .models import DataError
from .order_fights import fight_order, marks
from .order_search import Tally, affordable, different_orders, search

HELPER_FLAG = "--order-battles"
CHECK_FLAG = "--check-helpers"   # for the build scripts: do helpers work in this packaged app?
MOST_HELPERS = 6                 # more gain little, and each takes about 40 MB of memory
BATCH_SECONDS = 0.25             # work per batch, so Stop and the progress bar never wait long
FIRST_BATCH = 20                 # battles in a batch until the speed is known
QUEUED = 2                       # batches a helper holds: the next one is there when it finishes one
CLOSE_SECONDS = 2                # a helper ends after its batch when its input closes; then it is stopped by force
TARGET_SECONDS = 90              # a search is cut to about this long when battles are slow (never below the least
                                 # numbers in order_search, so the slowest late fights take longer)
READY = "ready"
GONE = (OSError, EOFError, pickle.UnpicklingError, ValueError)   # what a helper that died looks like from here


def helper_count(cores=None):
    """Half the processor cores: the game and the rest of the computer keep the others."""
    return max(1, min((cores or os.cpu_count() or 2) // 2, MOST_HELPERS))


# --- In a helper ------------------------------------------------------------------------------
def _answer(setup, mine, batch):
    started = time.perf_counter()
    done = [(order, fight_order(setup, order, battles, seed, mine)) for order, battles, seed in batch]
    return done, time.perf_counter() - started


def helper_main():
    """A helper's whole life (entry.py, HELPER_FLAG)."""
    try:
        told, answers = compat.take_pipes()
    except OSError:
        return 1
    compat.give_way()

    def say(value):
        pickle.dump(value, answers)
        answers.flush()
    try:
        setup, script_names, mine = pickle.load(told)
        if script_names:   # functions can't be sent: the same files are loaded here
            scripts = load_scripts()
            missing = [name for name in script_names if name not in scripts]
            if missing:
                say(f"effect files not found: {', '.join(missing)}")
                return 1
            setup = replace(setup, scripts=scripts)
        say(READY)
        while True:
            say(_answer(setup, mine, pickle.load(told)))
    except EOFError:     # the app closed the pipe: done
        return 0
    except OSError:      # the app is gone
        return 1


# --- In the app -------------------------------------------------------------------------------
class _Helper:
    def __init__(self, hello):
        self.process = subprocess.Popen(**compat.own_program(HELPER_FLAG), stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.send(hello)

    def send(self, value):
        pickle.dump(value, self.process.stdin)
        self.process.stdin.flush()

    def read(self):
        return pickle.load(self.process.stdout)

    def hang_up(self):
        try:
            self.process.stdin.close()
        except OSError:    # it died with something still unsent
            pass

    def end(self, seconds):
        try:
            self.process.wait(seconds)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.process.stdout.close()


class Crew:
    """The helpers of one search. Use it in a `with` block: leaving it ends them all."""

    def __init__(self, setup, mine=0, helpers=None):
        self.setup, self.mine = setup, mine
        self.helpers, self.problem = [], ""   # why there are fewer helpers than asked for
        self._waiting = deque()               # (helper, batch) in the order sent
        self._seconds = None                  # what one battle takes in one helper
        hello = (replace(setup, scripts={}), sorted(setup.scripts), mine)
        started = []
        for _ in range(helper_count() if helpers is None else helpers):
            try:
                started.append(_Helper(hello))
            except (*GONE, pickle.PicklingError, TypeError) as problem:
                self.problem = f"{type(problem).__name__}: {problem}"
                break
        for helper in started:
            try:
                answer = helper.read()
            except GONE as problem:
                answer = f"{type(problem).__name__}: {problem}"
            if answer == READY:
                self.helpers.append(helper)
            else:
                self.problem = answer
                self._drop(helper)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        helpers, self.helpers = self.helpers, []
        for helper in helpers:     # all at once, then wait: they finish side by side
            helper.hang_up()
        for helper in helpers:
            helper.end(CLOSE_SECONDS)

    def _drop(self, helper):
        """A helper that failed: stop it and give its unanswered batches back."""
        if helper in self.helpers:
            self.helpers.remove(helper)
        helper.hang_up()
        helper.process.kill()
        helper.end(CLOSE_SECONDS)
        back = [job for owner, batch in self._waiting if owner is helper for job in batch]
        self._waiting = deque(pair for pair in self._waiting if pair[0] is not helper)
        return back

    def _batch(self, jobs):
        """The next jobs, about BATCH_SECONDS of work."""
        room = FIRST_BATCH if self._seconds is None else BATCH_SECONDS / max(self._seconds, 1e-9)
        batch = []
        while jobs and (not batch or room >= jobs[0][1]):
            batch.append(jobs.popleft())
            room -= batch[-1][1]
        return batch

    def _hand_out(self, jobs):
        for helper in list(self.helpers):
            while jobs and sum(owner is helper for owner, _ in self._waiting) < QUEUED:
                batch = self._batch(jobs)
                self._waiting.append((helper, batch))
                try:
                    helper.send(batch)
                except GONE:
                    jobs.extendleft(self._drop(helper))
                    break

    def fight(self, jobs):
        """Yields (order, Tally) for every (order, battles, seed) asked, as they get done. What each job gives
        doesn't depend on which helper fights it. Run it to its end, or close the crew."""
        jobs = deque(jobs)
        while jobs or self._waiting:
            self._hand_out(jobs)
            if not self.helpers:
                answer = _answer(self.setup, self.mine, self._batch(jobs))
            else:
                helper, _ = self._waiting[0]
                try:
                    answer = helper.read()
                except GONE:
                    jobs.extendleft(self._drop(helper))
                    continue
                self._waiting.popleft()
            done, seconds = answer
            battles = sum(tally.battles + tally.errors for _, tally in done)
            self._seconds = seconds / max(battles, 1)
            yield from done


def _speed(crew, orders, rng):
    """Seconds per battle with every helper busy, over a few battles of random orders."""
    jobs = [(rng.choice(orders), FIRST_BATCH, rng.getrandbits(48)) for _ in range(4 * max(len(crew.helpers), 1))]
    started = time.perf_counter()
    fought = sum(tally.battles + tally.errors for _, tally in crew.fight(jobs))
    return (time.perf_counter() - started) / max(fought, 1)


def best_orders(setup, mine=0, stop=lambda: False, seed=None, helpers=None, seconds=TARGET_SECONDS):
    """The whole search for one fight (a FightSetup or DuosSetup): yields order_search.Views, the last one
    finished. stop(): checked all the time; True ends it, leaving the last View as it was. mine: Duos, which of
    the team's boards is yours. seconds: about how long it may take."""
    looks = marks(setup, mine)
    if not looks:
        raise DataError("You had no minions in this fight, so there is nothing to rearrange.")
    with Crew(setup, mine, helpers) as crew:
        orders = different_orders(looks)
        battles, fresh = affordable(len(orders), _speed(crew, orders, random.Random(seed)), seconds)
        for view in search(looks, crew.fight, battles, fresh, seed):
            if stop():
                return
            yield view


def check_main(argv):
    """CHECK_FLAG [FILE]: does a helper of this very program answer? Exit code 0 = yes. With a file name the
    answer is also written there (a windowed Windows program has no console)."""
    from .models import Minion, Slot, Warband
    from .replay_fight import FightSetup
    big, small = Minion("Big", 1, 3, 3), Minion("Small", 1, 1, 1)
    setup = FightSetup({"Big": big, "Small": small}, Warband("A", 1, [Slot("Big")]), Warband("B", 1, [Slot("Small")]))
    with Crew(setup, helpers=2) as crew:
        working = len(crew.helpers)
        total = Tally()
        for _, tally in crew.fight([((0,), 20, 1)] * 4):
            total.add(tally)
        good = working == 2 and len(crew.helpers) == 2 and total.wins == 80
        text = "helpers OK" if good else f"helpers FAILED: {working} of 2 started, {total.wins} of 80 won. {crew.problem}"
    if argv:
        try:
            with open(argv[0], "w", encoding="utf-8") as report:
                report.write(text + "\n")
        except OSError:
            pass
    stream = sys.stdout if good else sys.stderr
    if stream:
        print(text, file=stream)
    return 0 if good else 1
