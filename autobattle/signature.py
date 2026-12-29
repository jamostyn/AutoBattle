"""Checking that published card data was signed with the publisher's key (RSA-3072, SHA-256, PKCS #1 v1.5).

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

# The public keys (moduli) card data may be signed with. A key that was only lost stays here beside the new one:
# card data people already have is checked with it at every start. A stolen one is taken out.
PUBLIC_KEYS = (int(
    "b54b298bd7579ce31ef4a671acbc67bb4e75e4ad797318bd20f05af448c02f3a8f793f125405ce40da0c5651151ed975"
    "70082709891495f9e2921d43901e666ad2f0db22bbf597ffa0f9c389216addfcc16dd19fab00bd5e51118284ec5df562"
    "95bd2840583eba76b9721d3cd1fa4bc3604f3c25e81ca2d054b4236bd116ab5346f3392e9cfe084614fc2faa7d55f5d9"
    "a33f7f549dbb3d14581973f64219f28fabc24e08efa041230c217026e18da3cb96361e0689ade38009c139afc9fe29f1"
    "1163a69d2eb2482c804c67c310acb84675906668292f66cd992edbb6d0785c7462fff22bee8a827e907d1b5d06257899"
    "6b42a912a42075d4296d38c0c577ae296eb65e3f14d287f7e6b9d7ee0659d225fd19406d519eea6641d6bb83c10e4932"
    "b28ce11391bd27916b334bdaea84ecd0b34c5a3685f37b33da8ca1feaa3f0addc3f304ec7830bf2c467a179e524a79c7"
    "db01d0467d71be16f95b3966961c8a8b8492b34ac6cdfc505f5ca861f06dd7ed3c256bfb64e2a7344207f66d778d3687", 16),)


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
