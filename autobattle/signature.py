"""Checking that published card data was signed with the owner's key (RSA-3072, SHA-256, PKCS #1 v1.5).

Standard library only: checking needs one ``pow``. The app holds only PUBLIC keys, so nothing here can
sign. The private key never leaves the computer that publishes and is never on GitHub, so someone who
gets into the GitHub account still can't make card data the app accepts.
"""

import hashlib

KEY_BYTES = 384      # RSA-3072; a key or signature of any other length is refused
EXPONENT = 65537
# Signed along with the data, so a signature made for anything else never counts here.
PURPOSE = b"Autobattler Helper card data, format 1\n"
# DER header of "a SHA-256 digest follows" (RFC 8017, section 9.2, note 1).
SHA256_HEADER = bytes.fromhex("3031300d060960864801650304020105000420")

# The public keys (moduli) card data may be signed with. Empty until the real key is made: until then
# no published card data is accepted at all.
PUBLIC_KEYS = ()


def signed_block(data):
    """The exact block a right signature decodes to. Built whole and compared whole: reading the
    padding piece by piece is how forged signatures get accepted."""
    tail = SHA256_HEADER + hashlib.sha256(PURPOSE + data).digest()
    return b"\x00\x01" + b"\xff" * (KEY_BYTES - len(tail) - 3) + b"\x00" + tail


def is_signed(data, signature, keys=None):
    """True only when ``signature`` (bytes) was made for exactly ``data`` with one of the keys."""
    if len(signature) != KEY_BYTES:
        return False
    number = int.from_bytes(signature, "big")
    for modulus in PUBLIC_KEYS if keys is None else keys:
        if modulus.bit_length() == 8 * KEY_BYTES and number < modulus and \
                pow(number, EXPONENT, modulus).to_bytes(KEY_BYTES, "big") == signed_block(data):
            return True
    return False
