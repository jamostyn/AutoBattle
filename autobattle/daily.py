"""Was something already done within the last day? One small stamp file per caller; no window, no network."""

import json
import time

EVERY_S = 24 * 3600
CLOCK_SLACK_S = 60   # a stamp further in the future than this means the clock was set back: not "just done"


def is_due(stamp, now=None):
    """False when ``record`` was called for this stamp file within the last day."""
    now = time.time() if now is None else now
    try:
        last = float(json.loads(stamp.read_text(encoding="utf-8"))["last"])
    except (OSError, ValueError, KeyError, TypeError):
        return True
    return now - last >= EVERY_S or last > now + CLOCK_SLACK_S


def record(stamp, now=None):
    try:
        stamp.write_text(json.dumps({"last": time.time() if now is None else now}), encoding="utf-8")
    except OSError:
        pass  # worst case the next start does it again
