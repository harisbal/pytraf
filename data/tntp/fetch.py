#!/usr/bin/env python3
"""Downloads TNTP test networks into data/tntp/<Name>/.

    python data/tntp/fetch.py ChicagoRegional Philadelphia
    python data/tntp/fetch.py --list

The names, URLs and checksums are those of `pytraf.fetch_tntp` (python/pytraf/_tntp_data.py):
files come from https://github.com/bstabler/TransportationNetworks at one pinned commit and are
checked against a SHA-256. The upstream data is for academic research purposes only; cite the
source. Files that are already there and match are kept.
"""

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load_catalog():
    """The catalog module, loaded by path so the compiled extension is not needed."""
    path = HERE.parents[1] / "python" / "pytraf" / "_tntp_data.py"
    spec = importlib.util.spec_from_file_location("_tntp_data", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def main(names):
    catalog = load_catalog()
    if names == ["--list"]:
        print("\n".join(catalog.names()))
        return
    for name in names:
        if name not in catalog.NETWORKS:
            sys.exit(f"unknown network '{name}'; choose from {', '.join(catalog.names())}")
    for name in names:
        catalog.fetch(name, HERE, log=lambda line: print(line, flush=True))
        print(f"{name}: done")


if __name__ == "__main__":
    main(sys.argv[1:] or sys.exit(__doc__))
