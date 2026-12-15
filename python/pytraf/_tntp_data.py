"""The TNTP test networks that `pytraf.fetch_tntp` can download, and how it downloads them.

Standard library only, and no relative imports: ``data/tntp/fetch.py`` loads this file by its
path, so it works from a checkout without the compiled extension.

The files come from https://github.com/bstabler/TransportationNetworks at one pinned commit.
Every file has a SHA-256 below, and a download that does not match is an error. The data
is not part of the package.
"""

import hashlib
import os
import sys
import tempfile
from pathlib import Path
from typing import Callable, Optional

COMMIT = "d1639b4ef218c17928ba573e806ddf8ba5e7ae6d"
BASE = "https://raw.githubusercontent.com/bstabler/TransportationNetworks"
USER_AGENT = "pytraf"
ENV_VAR = "PYTRAF_DATA"

# name -> upstream folder and the files of each kind: net and trips always; flow (published
# link flows) and node (coordinates) when upstream has them.
NETWORKS: dict[str, dict[str, str]] = {
    "Anaheim": {
        "folder": "Anaheim",
        "net": "Anaheim_net.tntp",
        "trips": "Anaheim_trips.tntp",
        "flow": "Anaheim_flow.tntp",
    },
    "Austin": {"folder": "Austin", "net": "Austin_net.tntp", "trips": "Austin_trips_am.tntp"},
    "BerlinCenter": {
        "folder": "Berlin-Center",
        "net": "berlin-center_net.tntp",
        "trips": "berlin-center_trips.tntp",
        "node": "berlin-center_node.tntp",
    },
    "BerlinFriedrichshain": {
        "folder": "Berlin-Friedrichshain",
        "net": "friedrichshain-center_net.tntp",
        "trips": "friedrichshain-center_trips.tntp",
        "node": "friedrichshain-center_node.tntp",
    },
    "BerlinMitteCenter": {
        "folder": "Berlin-Mitte-Center",
        "net": "berlin-mitte-center_net.tntp",
        "trips": "berlin-mitte-center_trips.tntp",
        "node": "berlin-mitte-center_node.tntp",
    },
    "BerlinMittePrenzlauerbergFriedrichshainCenter": {
        "folder": "Berlin-Mitte-Prenzlauerberg-Friedrichshain-Center",
        "net": "berlin-mitte-prenzlauerberg-friedrichshain-center_net.tntp",
        "trips": "berlin-mitte-prenzlauerberg-friedrichshain-center_trips.tntp",
        "node": "berlin-mitte-prenzlauerberg-friedrichshain-center_node.tntp",
    },
    "BerlinPrenzlauerbergCenter": {
        "folder": "Berlin-Prenzlauerberg-Center",
        "net": "berlin-prenzlauerberg-center_net.tntp",
        "trips": "berlin-prenzlauerberg-center_trips.tntp",
        "node": "berlin-prenzlauerberg-center_node.tntp",
    },
    "BerlinTiergarten": {
        "folder": "Berlin-Tiergarten",
        "net": "berlin-tiergarten_net.tntp",
        "trips": "berlin-tiergarten_trips.tntp",
        "node": "berlin-tiergarten_node.tntp",
    },
    "Birmingham": {
        "folder": "Birmingham-England",
        "net": "Birmingham_Net.tntp",
        "trips": "Birmingham_Trips.tntp",
        "node": "Birmingham_Nodes.tntp",
    },
    "Braess": {"folder": "Braess-Example", "net": "Braess_net.tntp", "trips": "Braess_trips.tntp"},
    "ChicagoRegional": {
        "folder": "chicago-regional",
        "net": "ChicagoRegional_net.tntp",
        "trips": "ChicagoRegional_trips.tntp",
        "flow": "ChicagoRegional_flow.tntp",
        "node": "ChicagoRegional_node.tntp",
    },
    "ChicagoSketch": {
        "folder": "Chicago-Sketch",
        "net": "ChicagoSketch_net.tntp",
        "trips": "ChicagoSketch_trips.tntp",
        "flow": "ChicagoSketch_flow.tntp",
        "node": "ChicagoSketch_node.tntp",
    },
    "EasternMassachusetts": {
        "folder": "Eastern-Massachusetts",
        "net": "EMA_net.tntp",
        "trips": "EMA_trips.tntp",
    },
    "Philadelphia": {
        "folder": "Philadelphia",
        "net": "Philadelphia_net.tntp",
        "trips": "Philadelphia_trips.tntp",
        "node": "Philadelphia_node.tntp",
    },
    "SiouxFalls": {
        "folder": "SiouxFalls",
        "net": "SiouxFalls_net.tntp",
        "trips": "SiouxFalls_trips.tntp",
        "flow": "SiouxFalls_flow.tntp",
        "node": "SiouxFalls_node.tntp",
    },
}

# "folder/file" -> SHA-256 of the file at COMMIT.
SHA256: dict[str, str] = {
    "Anaheim/Anaheim_flow.tntp": "eecd21c2a908b6a1c6729045ea260e96df1de026f05281d341fc281f2552cebe",
    "Anaheim/Anaheim_net.tntp": "99933b415e9500b13907829c37a43cfa9141714fad5af279081e28e5f9356f9a",
    "Anaheim/Anaheim_trips.tntp": "906893854cd0db4479c0b5f07678ce5616fa8e42e2b997f918c378309c66a94e",
    "Austin/Austin_net.tntp": "349a324f6b47c8d7bfabb171b1db56e8ef5803432a6f7e41d421aa646f623041",
    "Austin/Austin_trips_am.tntp": "78b865537f588373734a7d30879a8631495080ce270541ed6502cc696d7fed42",
    "Berlin-Center/berlin-center_net.tntp": "324801e4d49485cfaa3641ed54250bf1764c925e7324bf2685ecef191a1badfd",
    "Berlin-Center/berlin-center_node.tntp": "a838375c7cf8c45c2b446c109bc3cb0814a9743c7a55b45937619ad73cd750dd",
    "Berlin-Center/berlin-center_trips.tntp": "f44ea3dbf376075ced1b666c7e3ec88ca3cd3edcf9ec155384f332579d2398e1",
    "Berlin-Friedrichshain/friedrichshain-center_net.tntp": "dd195025dbaff8ef749201fa128f797fbe6ac833a75b9225018d2402961f175f",
    "Berlin-Friedrichshain/friedrichshain-center_node.tntp": "a16290623325c5a2ece08322273e2ff32f2ef22aa5b066625784ab770efe52e1",
    "Berlin-Friedrichshain/friedrichshain-center_trips.tntp": "015fabbe78cd274a698e478b56ce72e1b7cfd48b0dab8e248ca8e529b4220474",
    "Berlin-Mitte-Center/berlin-mitte-center_net.tntp": "5f3c4cea156fffea2c8666287dd52abe87f1145059253932c1133c0cc6c7c313",
    "Berlin-Mitte-Center/berlin-mitte-center_node.tntp": "5d268f941b4b73821cc36804186cbc29b2d1af4937a9c033a712498d9d5db6d8",
    "Berlin-Mitte-Center/berlin-mitte-center_trips.tntp": "1e9d985d15cb8ebd1675f5a94a549f0e2c5a07d97f173db19ae297726473934f",
    "Berlin-Mitte-Prenzlauerberg-Friedrichshain-Center/berlin-mitte-prenzlauerberg-friedrichshain-center_net.tntp": "8cb7c04d3f35a2f9d0f30b49058098924fe5ebe7c5cbaacc20555def8b0723f5",
    "Berlin-Mitte-Prenzlauerberg-Friedrichshain-Center/berlin-mitte-prenzlauerberg-friedrichshain-center_node.tntp": "64bbf24abd822e37c797ca1091bcd9a8a487fe5639681560cbc233008d97685f",
    "Berlin-Mitte-Prenzlauerberg-Friedrichshain-Center/berlin-mitte-prenzlauerberg-friedrichshain-center_trips.tntp": "397e927022eb90ff79d620e059d65609c2db74b7969cba8a213657363b8d00cd",
    "Berlin-Prenzlauerberg-Center/berlin-prenzlauerberg-center_net.tntp": "1b221a5edb9f1924fc5b1ad043aa395925907962fa192f41a2534f34163e40aa",
    "Berlin-Prenzlauerberg-Center/berlin-prenzlauerberg-center_node.tntp": "0c08307d7908a4fa5851e1c5338d1f1bda02e338191a32e89d01cb4261369b14",
    "Berlin-Prenzlauerberg-Center/berlin-prenzlauerberg-center_trips.tntp": "6c43242eb5cde76f39a0674493b79f4c631629fc203bb11009415d300c8720da",
    "Berlin-Tiergarten/berlin-tiergarten_net.tntp": "b6cec5bb9f15ba0d77924c6d3cf921a057ea478835610b1ae410041cc07b6038",
    "Berlin-Tiergarten/berlin-tiergarten_node.tntp": "018e7d53772f723e8375d641d985a3ebbc2eba88af9be3e2745ea8aef9ce329c",
    "Berlin-Tiergarten/berlin-tiergarten_trips.tntp": "c8c78280f705aa24a2ee4884d56600088a30f899d17412203524c85ecd53552c",
    "Birmingham-England/Birmingham_Net.tntp": "c1610c1ac78213c43a5d96702cb9aa9d6bca9dc1f27972783fcee1f3d5635af9",
    "Birmingham-England/Birmingham_Nodes.tntp": "a01d99ee5c0111435efdb264f0e190472cd6f66185a6783415557138edd2758f",
    "Birmingham-England/Birmingham_Trips.tntp": "eded7c720987cd5c63054a39633e73a593a74b27c6417b81449f3eb088ff6976",
    "Braess-Example/Braess_net.tntp": "4cec6e3cd603604347c4ed3deb0de815e62241147d40932e0e962fbd26d83d01",
    "Braess-Example/Braess_trips.tntp": "4723c01fa0ffbef3d427ba16519cabe74ece85fca67f2aa3e70446053f625423",
    "chicago-regional/ChicagoRegional_flow.tntp": "b4cbc629a5796fdb93af7ff59c8bf06abd6dea256ae82cfc0e96a277c5f6e15e",
    "chicago-regional/ChicagoRegional_net.tntp": "5134323ddb0a664d0265e45226250a55c6ce45055f7b4dd85638a7a1847bb0c2",
    "chicago-regional/ChicagoRegional_node.tntp": "b993d56798822d3efe81db302d5b424274f63ac796c5a5ece0b445e5af13bbfe",
    "chicago-regional/ChicagoRegional_trips.tntp": "20e23d207c08e2ae81f0e4e64d2b5fe5a3b314595b717e185d0c098880019a7e",
    "Chicago-Sketch/ChicagoSketch_flow.tntp": "068ee541d0e4d06e1e829bebc629ecf18c0f1eaf3b8239aff82de7ac3631370b",
    "Chicago-Sketch/ChicagoSketch_net.tntp": "4396bff6101cb5ad3edaf0eb5b9aec051055cb7f0d85be907d24b43f98bf0027",
    "Chicago-Sketch/ChicagoSketch_node.tntp": "21e7f3a0f033ad731ba9e7424607fcddea105c0fb3571410307839d3972393f1",
    "Chicago-Sketch/ChicagoSketch_trips.tntp": "efe68abffc4af09e344cf1e175cfc048c08f4cd8f1f5454f74371b40e8245edc",
    "Eastern-Massachusetts/EMA_net.tntp": "c806a95307029e8f1a4415e5ac24bff392a3fb720e17ac56b960f0c2028c28ae",
    "Eastern-Massachusetts/EMA_trips.tntp": "004570cf4d191ca1cec21aae0ee304720083617475d6cef91856c3ee483037dd",
    "Philadelphia/Philadelphia_net.tntp": "5e4fecbfcf93dc9e7d99fd708a545c148a7fd8a9f0c4a48ae105c33f779172a3",
    "Philadelphia/Philadelphia_node.tntp": "5f45863c44dea3ded0e507b5829d1ff42de7ee82ae377f336648e67658dd9ed6",
    "Philadelphia/Philadelphia_trips.tntp": "311a654275ea0ac2219dbfa647b8edccb18457f8a86ae9f1c5a8551364aee0ac",
    "SiouxFalls/SiouxFalls_flow.tntp": "5d0b83a22ecc3ce79dabb2b2972162b78c5eda571dcb5b3687429d8397654fee",
    "SiouxFalls/SiouxFalls_net.tntp": "ace99b24cec69c273ff0cf3d6d074110177f0cc0ae24b0c7a9f4f4cb5e27635c",
    "SiouxFalls/SiouxFalls_node.tntp": "91c0b954dcfc6f6f08f48de1ce9d245261f5188a33aef76acf3ce1fff0809969",
    "SiouxFalls/SiouxFalls_trips.tntp": "56f9566857f3f66730fd5c4232258d7ee3ac2931a476526331afd062f4958de7",
}


def names() -> list[str]:
    """The names `fetch` accepts."""
    return list(NETWORKS)


def default_folder() -> Path:
    """Where downloads go without a ``folder`` argument: ``$PYTRAF_DATA`` if set, else the
    user cache folder (``$XDG_CACHE_HOME`` or ``~/.cache`` on Linux, ``~/Library/Caches`` on
    macOS, ``%LOCALAPPDATA%`` on Windows) with ``pytraf/tntp`` below it."""
    env = os.environ.get(ENV_VAR)
    if env:
        return Path(env).expanduser()
    if sys.platform == "win32":
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Caches"
    else:
        root = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return root / "pytraf" / "tntp"


def _digest_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download(url: str, target: Path, expected: str, timeout: float) -> None:
    """Downloads `url` to `target` through a temporary file in the same folder, so an
    interrupted download leaves nothing behind that looks finished."""
    import socket
    import urllib.error
    import urllib.request

    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    fd, temporary = tempfile.mkstemp(dir=target.parent, prefix=target.name + ".", suffix=".part")
    try:
        digest = hashlib.sha256()
        try:
            with (
                os.fdopen(fd, "wb") as out,
                urllib.request.urlopen(request, timeout=timeout) as response,
            ):
                for chunk in iter(lambda: response.read(1 << 20), b""):
                    digest.update(chunk)
                    out.write(chunk)
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
            reason = getattr(e, "reason", e)
            raise OSError(
                f"could not download {url}: {reason}. Are you offline? "
                f"Allow {timeout:g} s per request, or put the files in {target.parent} yourself"
            ) from e
        if digest.hexdigest() != expected:
            raise ValueError(
                f"{target.name}: the download from {url} has SHA-256 {digest.hexdigest()}, "
                f"expected {expected}; the file was not saved"
            )
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def fetch(
    name: str,
    folder: Optional[os.PathLike] = None,
    timeout: float = 30.0,
    log: Optional[Callable[[str], None]] = None,
) -> Path:
    """Makes sure the files of network `name` are in ``<folder>/<name>/`` and returns that
    folder. A file that is there and matches its SHA-256 is kept; a missing or different one
    is downloaded. `folder` defaults to `default_folder()`."""
    if name not in NETWORKS:
        raise ValueError(f"unknown network {name!r}; choose from {', '.join(NETWORKS)}")
    entry = NETWORKS[name]
    root = Path(folder).expanduser() if folder is not None else default_folder()
    target = root / name
    target.mkdir(parents=True, exist_ok=True)
    for kind in ("net", "trips", "flow", "node"):
        if kind not in entry:
            continue
        file = entry[kind]
        key = f"{entry['folder']}/{file}"
        path = target / file
        if path.exists() and _digest_of(path) == SHA256[key]:
            if log:
                log(f"{name}/{file}: already there")
            continue
        if log:
            log(f"{name}/{file}: downloading ...")
        _download(f"{BASE}/{COMMIT}/{key}", path, SHA256[key], timeout)
    return target
