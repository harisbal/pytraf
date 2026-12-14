"""PyTraf: path-based static traffic assignment.

Links and nodes are known by your own ids. The Rust extension works on positions; the classes
here translate your ids on the way in and back on the way out. Tables can be pandas DataFrames or
any mapping of column name to array-like, and pandas is needed only for ``to_pandas()``.

    import pytraf

    net = pytraf.Network.from_tables(links_df, turns_df, nodes=nodes_df)
    demand = pytraf.Demand.from_table(trips_df)
    result = net.assign(demand, gap=1e-6)
    result.links.to_pandas()   # indexed by link_id; or the numpy arrays: result.links.flow, ...
"""

from __future__ import annotations

from ._pytraf import __version__
from .datasets import TntpData, fetch_tntp
from .model import Demand, Network, TrafficClass, assign
from .options import Order, Unreachable
from .results import AssignResult
from .turns import BANNED, Delay

__all__ = [
    "BANNED",
    "AssignResult",
    "Delay",
    "Demand",
    "Network",
    "Order",
    "TntpData",
    "TrafficClass",
    "Unreachable",
    "__version__",
    "assign",
    "fetch_tntp",
]
