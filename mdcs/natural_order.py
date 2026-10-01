"""Ordering by what a number means rather than by how it is spelled.

A person photographing a book names the files after the pages: `5.jpg`,
`6.jpg`, … `100.jpg`. Sorted as text that reads 100, 101, 11, 5, 6 — the
book is bound in the wrong order and every page of it is in the wrong
place. Word does the same thing to itself, writing its own media as
`image1`, `image2`, and past nine of them `image10` lands between `image1`
and `image2`.

The cloud upload path does not need this: the browser sorts the chosen
files with an `Intl.Collator` set to numeric collation, and from that
moment order is carried by an integer slot in the object key, never by a
name (see `mdcs.cloud.uploader` and `mdcs.cloud.objects.slot_of`). This is
for every other way pages arrive — the members of an archive, and the
local upload paths, which had nothing but the name to go on and compared
it as text.
"""

from __future__ import annotations

import re

__all__ = ["natural_key", "natural_sorted"]

_DIGITS = re.compile(r"(\d+)")


def natural_key(name: str) -> tuple[object, ...]:
    """A sort key that reads runs of digits as the numbers they are.

    Case is folded so `Page2` and `page10` order together, and each part is
    tagged with its kind before comparison so a name that is all digits can
    never be compared against a name that is not — `(0, 5)` against
    `(1, "a")` is an ordering, `5 < "a"` is a `TypeError`.
    """
    parts: list[object] = []
    for chunk in _DIGITS.split(str(name)):
        if not chunk:
            continue
        if chunk.isdigit():
            # The literal follows the number so that `01` and `1` are
            # neighbours rather than equal, and stay in a fixed order.
            parts.append((0, int(chunk), chunk))
        else:
            parts.append((1, 0, chunk.casefold()))
    return tuple(parts)


def natural_sorted(names, *, key=None):
    """``sorted`` by :func:`natural_key`, optionally through an accessor."""
    if key is None:
        return sorted(names, key=natural_key)
    return sorted(names, key=lambda item: natural_key(key(item)))
