"""Turn rules for `Network.from_tables`: ``BANNED``, a number of minutes, or a `Delay`.

``Network.from_tables(links, turns={...})`` takes a dict keyed by ``(from_link, to_link)``::

    {("centre-1", "shortcut"): pytraf.BANNED,
     ("ring-1", "ring-2"): 0.5,
     ("centre-1", "centre-2"): pytraf.Delay(free_flow=0.2, capacity=900)}
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from numbers import Real
from typing import Any, Union

import numpy as np

__all__ = ["BANNED", "Delay"]


class _Banned:
    """The type of `BANNED`; there is only one instance."""

    __slots__ = ()
    _instance: _Banned | None = None

    def __new__(cls) -> _Banned:
        if cls._instance is None:
            cls._instance = object.__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "pytraf.BANNED"

    def __copy__(self) -> _Banned:
        return self

    def __deepcopy__(self, memo: Any) -> _Banned:
        return self

    def __reduce__(self) -> str:
        return "BANNED"


BANNED = _Banned()
"""The turn is not allowed. Use it as a value in the ``turns`` dict of `Network.from_tables`."""


def _number(value: Any, what: str) -> float:
    """`value` as a finite float; bool and NaN are errors."""
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (Real, np.number)):
        raise ValueError(f"{what} must be a number, not {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{what} must be finite, not {value!r}")
    return number


@dataclass(frozen=True)
class Delay:
    """A delay on a turn that grows with the turn's own traffic, in minutes.

    The delay at a volume is ``free_flow * (1 + b * (volume / capacity) ** power)``, the BPR
    function of a link. It is added to the travel time of the turn, together with ``penalty``
    if there is one. A banned turn has no delay: give `BANNED` instead.

    Args:
        free_flow: The delay in minutes with no traffic on the turn, at least 0.
        capacity: Vehicles per hour at which the delay grows by the factor ``1 + b``; above 0.
        b: Scales how fast the delay grows (default 0.15), at least 0.
        power: How sharply it grows (default 4), at least 1.
        penalty: A fixed extra time in minutes that is always added (default none).
    """

    free_flow: float
    capacity: float
    b: float = 0.15
    power: float = 4.0
    penalty: float | None = None

    def __post_init__(self) -> None:
        for name, low, strict in (
            ("free_flow", 0.0, False),
            ("capacity", 0.0, True),
            ("b", 0.0, False),
            ("power", 1.0, False),
        ):
            value = _number(getattr(self, name), f"Delay.{name}")
            if value < low or (strict and value == low):
                bound = f"above {low:g}" if strict else f"at least {low:g}"
                raise ValueError(f"Delay.{name} must be {bound}, not {value:g}")
        if self.penalty is not None and _number(self.penalty, "Delay.penalty") < 0:
            raise ValueError(f"Delay.penalty must be at least 0, not {self.penalty:g}")


TurnRule = Union[_Banned, float, Delay]
"""What a turn in the ``turns`` dict can be: `BANNED`, a penalty in minutes or a `Delay`."""


def is_pair_dict(turns: Mapping) -> bool:
    """Whether a non-empty mapping is keyed by ``(from_link, to_link)`` pairs, as opposed to a
    table of columns keyed by name. A mix, or any other key, is an error."""
    pairs = [isinstance(key, tuple) for key in turns]
    if all(pairs):
        return True
    names = [isinstance(key, str) for key in turns]
    if not any(pairs) and all(names):
        return False
    if any(pairs) and any(names):
        raise ValueError(
            "turns mixes (from_link, to_link) pairs and column names as keys; "
            "use one form or the other"
        )
    wrong = next(key for key, p, n in zip(turns, pairs, names) if not p and not n)
    raise ValueError(
        f"turns: a key must be a (from_link, to_link) pair or a column name, not {wrong!r}"
    )


def columns_from_pairs(turns: Mapping) -> dict[str, list[Any]]:
    """The turns table (a dict of columns) that a ``{(from_link, to_link): rule}`` dict means."""
    columns: dict[str, list[Any]] = {
        name: []
        for name in (
            "from_link",
            "to_link",
            "banned",
            "penalty",
            "delay_free_flow",
            "delay_capacity",
            "delay_b",
            "delay_power",
        )
    }
    nan = float("nan")
    for key, rule in turns.items():
        if len(key) != 2:
            raise ValueError(f"turns: the key {key!r} is not a (from_link, to_link) pair")
        where = f"turns[{key!r}]"
        banned, penalty, delay = False, nan, (nan, nan, nan, nan)
        if rule is BANNED:
            banned = True
        elif isinstance(rule, Delay):
            penalty = nan if rule.penalty is None else float(rule.penalty)
            delay = (float(rule.free_flow), float(rule.capacity), float(rule.b), float(rule.power))
        elif isinstance(rule, (bool, np.bool_)) or not isinstance(rule, (Real, np.number)):
            raise ValueError(
                f"{where}: use pytraf.BANNED, a number of minutes or a pytraf.Delay, not {rule!r}"
            )
        else:
            penalty = _number(rule, where)
            if penalty < 0:
                raise ValueError(f"{where}: a penalty cannot be negative, not {penalty:g}")
        columns["from_link"].append(key[0])
        columns["to_link"].append(key[1])
        columns["banned"].append(banned)
        columns["penalty"].append(penalty)
        for name, value in zip(("free_flow", "capacity", "b", "power"), delay):
            columns[f"delay_{name}"].append(value)
    return columns
