"""Fixtures shared by the tests: Sioux Falls and its published equilibrium."""

import numpy as np
import pytest

import pytraf

from _helpers import (
    DATA,
)


@pytest.fixture(scope="module")
def sioux():
    net = pytraf.Network.from_tntp(str(DATA / "SiouxFalls_net.tntp"))
    demand = pytraf.Demand.from_tntp(str(DATA / "SiouxFalls_trips.tntp"))
    return net, demand


@pytest.fixture(scope="module")
def published():
    """Published equilibrium volumes; the flow file lists links in network-file order."""
    rows = [line.split() for line in (DATA / "SiouxFalls_flow.tntp").read_text().splitlines()]
    return np.array([float(r[2]) for r in rows if len(r) >= 4 and r[0].isdigit()])
