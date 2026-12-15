"""Ids as the caller wrote them: integers or strings, compared as given.

An id array is a numpy array of ``int64`` (all integers), ``str`` (all strings) or ``object``
(a mix). ``np.asarray([1, "a"])`` would turn the ``1`` into ``"1"``, so lists are never handed to
numpy as they are. Lookups are vectorised: one sort of the known ids, then a binary search for the
queried ones.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

import numpy as np
from numpy.typing import NDArray

__all__ = ["Lookup", "as_ids", "concat_ids", "factorize", "same_ids", "show"]

_SHOWN = 5  # how many ids an error names


def _kind_of(t: type) -> str:
    if issubclass(t, (bool, np.bool_)):
        return "bool"
    if issubclass(t, (int, np.integer)):
        return "int"
    if issubclass(t, str):
        return "str"
    if issubclass(t, (float, np.floating)):
        return "float"
    return t.__name__


def as_ids(values: Any, what: str) -> NDArray[Any]:
    """`values` as a 1-D id array: ``int64``, ``str`` or, for a mix, ``object``.

    Accepts arrays, lists, pandas Series and Index (anything with ``to_numpy``). Raises a
    ``ValueError`` that says what is wrong for floats (including NaN), missing values, booleans
    and other types.
    """
    if hasattr(values, "to_numpy"):
        values = values.to_numpy()
    if not isinstance(values, np.ndarray):
        # Never let numpy pick one dtype for a list that mixes integers and strings.
        items = list(values)
        array = np.empty(len(items), dtype=object)
        try:
            array[:] = items
        except ValueError as e:
            raise ValueError(f"{what}: ids must be integers or strings") from e
        values = array
    if values.ndim != 1:
        raise ValueError(f"{what}: expected one id per row, got an array of shape {values.shape}")
    kind = values.dtype.kind
    if kind in "iu":
        if kind == "u" and values.size and values.max() > np.iinfo(np.int64).max:
            raise ValueError(f"{what}: ids above {np.iinfo(np.int64).max} are not supported")
        return values.astype(np.int64, copy=False)
    if kind == "f":
        bad = ~np.isfinite(values)
        if bad.any():
            raise ValueError(
                f"{what}: {int(bad.sum())} of {len(values)} ids are NaN or infinite; "
                "ids must be integers or strings, with no missing values"
            )
        if (values != np.floor(values)).any():
            raise ValueError(f"{what}: ids must be integers or strings, not fractional numbers")
        return values.astype(np.int64)
    if kind == "U":
        return values
    if kind == "O":
        return _object_ids(values, what)
    raise ValueError(f"{what}: ids must be integers or strings, not {values.dtype}")


def _object_ids(values: NDArray[Any], what: str) -> NDArray[Any]:
    kinds = {_kind_of(t) for t in set(map(type, values))}
    if kinds == {"float"}:
        return as_ids(values.astype(np.float64), what)
    others = kinds - {"int", "str"}
    if others:
        missing = kinds & {"NoneType", "float", "NAType"}
        extra = " (None and NaN are missing values)" if missing else ""
        raise ValueError(
            f"{what}: ids must be integers or strings, found {', '.join(sorted(others))}{extra}"
        )
    if kinds == {"str"}:
        return values.astype(str)
    if kinds == {"int"}:
        try:
            return values.astype(np.int64)
        except OverflowError as e:
            raise ValueError(f"{what}: integer ids must fit in 64 bits") from e
    return values  # a mix of integers and strings


def _is_str(values: NDArray[Any]) -> NDArray[np.bool_]:
    """For a mixed ``object`` array: which entries are strings."""
    return np.frompyfunc(lambda x: isinstance(x, str), 1, 1)(values).astype(bool)


def _parts(
    ids: NDArray[Any],
) -> tuple[NDArray[np.int64], NDArray[np.intp] | None, NDArray[Any], NDArray[np.intp] | None]:
    """Splits an id array into ``(ints, int rows, strings, string rows)``. A rows entry of
    ``None`` means all rows, in order."""
    empty_int = np.empty(0, dtype=np.int64)
    empty_str = np.empty(0, dtype="U1")
    if ids.dtype.kind == "i":
        return ids, None, empty_str, np.empty(0, dtype=np.intp)
    if ids.dtype.kind == "U":
        return empty_int, np.empty(0, dtype=np.intp), ids, None
    is_str = _is_str(ids)
    int_rows, str_rows = np.flatnonzero(~is_str), np.flatnonzero(is_str)
    return ids[int_rows].astype(np.int64), int_rows, ids[str_rows].astype(str), str_rows


def factorize(ids: NDArray[Any]) -> tuple[NDArray[Any], NDArray[np.int64]]:
    """The distinct ids (integers first, each kind sorted) and, per row, the index of its id."""
    ints, int_rows, strs, str_rows = _parts(ids)
    if int_rows is None:
        unique, codes = np.unique(ints, return_inverse=True)
        return unique, codes.reshape(-1).astype(np.int64)
    if str_rows is None:
        unique, codes = np.unique(strs, return_inverse=True)
        return unique, codes.reshape(-1).astype(np.int64)
    unique_int, code_int = np.unique(ints, return_inverse=True)
    unique_str, code_str = np.unique(strs, return_inverse=True)
    unique = np.empty(len(unique_int) + len(unique_str), dtype=object)
    unique[: len(unique_int)] = unique_int.tolist()
    unique[len(unique_int) :] = unique_str.tolist()
    codes = np.empty(len(ids), dtype=np.int64)
    codes[int_rows] = code_int.reshape(-1)
    codes[str_rows] = code_str.reshape(-1) + len(unique_int)
    return unique, codes


class _Sorted:
    """Known ids of one kind, sorted, with the position each had."""

    def __init__(self, values: NDArray[Any], rows: NDArray[np.intp] | None) -> None:
        order = np.argsort(values, kind="stable")
        self.values = values[order]
        self.positions = order if rows is None else rows[order]

    def duplicates(self) -> NDArray[Any]:
        same = self.values[1:] == self.values[:-1]
        return np.unique(self.values[1:][same])

    def find(self, queries: NDArray[Any]) -> NDArray[np.int64]:
        if len(self.values) == 0 or len(queries) == 0:
            return np.full(len(queries), -1, dtype=np.int64)
        at = np.minimum(np.searchsorted(self.values, queries), len(self.values) - 1)
        return np.where(self.values[at] == queries, self.positions[at], -1)


def show(ids: Sequence[Any]) -> str:
    """A few ids for an error message, as the caller would write them."""
    shown = [repr(i.item() if isinstance(i, np.generic) else i) for i in list(ids)[:_SHOWN]]
    more = len(ids) - _SHOWN
    return ", ".join(shown) + (f" and {more} more" if more > 0 else "")


class Lookup:
    """Maps ids to positions; the ids must be unique."""

    def __init__(self, ids: NDArray[Any], what: str) -> None:
        self.ids = ids
        ints, int_rows, strs, str_rows = _parts(ids)
        self._ints = _Sorted(ints, int_rows)
        self._strs = _Sorted(strs, str_rows)
        for part in (self._ints, self._strs):
            dup = part.duplicates()
            if len(dup):
                raise ValueError(f"duplicate {what} ids: {show(dup.tolist())}")

    def __len__(self) -> int:
        return len(self.ids)

    def find(self, queries: NDArray[Any]) -> NDArray[np.int64]:
        """The position of each query id, or -1 if it is unknown."""
        ints, int_rows, strs, str_rows = _parts(queries)
        found = np.full(len(queries), -1, dtype=np.int64)
        for part, values, rows in ((self._ints, ints, int_rows), (self._strs, strs, str_rows)):
            if len(values) == 0:
                continue
            at = part.find(values)
            if rows is None:
                found = at
            else:
                found[rows] = at
        return found

    def resolve(
        self, queries: NDArray[Any], what: str, noun: str, source: str = "the network"
    ) -> NDArray[np.int64]:
        """Like `find`, but raises a ``ValueError`` naming the first unknown ids. If one would
        match as the other type (``1`` for ``"1"``), the error says so."""
        found = self.find(queries)
        if (found < 0).any():
            raise ValueError(self._unknown(queries[found < 0], what, noun, source))
        return found

    def _unknown(self, missing: NDArray[Any], what: str, noun: str, source: str) -> str:
        unique = list(dict.fromkeys(missing.tolist()))
        text = f"{what}: {len(unique)} {noun} id(s) not in {source}: {show(unique)}"
        hints = []
        for value in unique[:_SHOWN]:
            if isinstance(value, str):
                stripped = value.strip()
                # ASCII digits only, and a size an int64 id can have.
                if (
                    re.fullmatch(r"-?[0-9]{1,18}", stripped)
                    and self.find(np.array([int(stripped)]))[0] >= 0
                ):
                    hints.append(f"{value!r} is a string, but {int(stripped)} is a {noun} id")
            elif isinstance(value, int) and self.find(np.array([str(value)]))[0] >= 0:
                hints.append(f"{value!r} is an integer, but {str(value)!r} is a {noun} id")
        if hints:
            text += ". Ids are compared as given, and " + "; ".join(hints)
        return text


def same_ids(a: NDArray[Any], b: NDArray[Any]) -> bool:
    """Whether two id arrays hold the same ids in the same order (``1`` and ``"1"`` differ)."""
    if len(a) != len(b):
        return False
    if a.dtype.kind == b.dtype.kind and a.dtype.kind != "O":
        return bool(np.array_equal(a, b))
    return a.tolist() == b.tolist()


def concat_ids(a: NDArray[Any], b: NDArray[Any]) -> NDArray[Any]:
    """Two id arrays one after the other, without turning integers into strings."""
    if a.dtype.kind == b.dtype.kind and a.dtype.kind != "O":
        return np.concatenate([a, b])
    out = np.empty(len(a) + len(b), dtype=object)
    out[: len(a)] = a.tolist()
    out[len(a) :] = b.tolist()
    return out
