"""RSA keys made up on the spot for tests, and signing with them. The app itself can only check signatures.

Seeded, so a run is repeatable: worthless as real keys, and never used as such. The signature is built here from
the standard's own description, not with the app's code."""

import hashlib
import random
from functools import lru_cache

SEEDS = (299, 2168, 2313)   # random numbers from these seeds happen to be prime: no search at every test run


@lru_cache(maxsize=None)
def _prime(seed):
    n = random.Random(seed).getrandbits(1536) | (0b11 << 1534) | 1   # two top bits: the product has full length
    assert all(pow(a, n - 1, n) == 1 for a in (2, 3)), "this seed no longer gives a prime"
    return n


@lru_cache(maxsize=None)
def make_key(number):
    """Key 1 or 2: (public modulus, private exponent)"""
    p, q = _prime(SEEDS[0]), _prime(SEEDS[number])
    return p * q, pow(65537, -1, (p - 1) * (q - 1))


def _raise(number, key):
    """number ** private, worked out modulo each prime and joined (four times faster than in one go)."""
    _, private = make_key(key)
    p, q = _prime(SEEDS[0]), _prime(SEEDS[key])
    a, b = pow(number, private % (p - 1), p), pow(number, private % (q - 1), q)
    return b + q * ((a - b) * pow(q, -1, p) % p)


@lru_cache(maxsize=None)
def sign(data, key, label=b"Autobattler Helper card data, format 1\n", block=None):
    """The signature for ``data``; ``block`` replaces the whole padded block (to try wrong paddings)."""
    if block is None:
        tail = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(label + data).digest()
        block = b"\0\1" + b"\xff" * (384 - 3 - len(tail)) + b"\0" + tail
    return _raise(int.from_bytes(block, "big"), key).to_bytes(384, "big")
