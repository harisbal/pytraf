# Contributing

Bug reports, questions, ideas and pull requests are all welcome. You don't need to know Rust to help: the Python
layer, the docs and new test cases matter just as much.

<div class="grid cards features contribute" markdown>

-   :material-bug-outline:{ .feature-icon } **[Report a bug](#report-a-bug)**

    Something fails, or a result looks wrong.

-   :material-comment-question-outline:{ .feature-icon } **[Ask or suggest](https://github.com/harisbal/pytraf/issues)**

    Open an issue, for questions as well.

-   :material-source-pull:{ .feature-icon } **[Change the code](#set-up)**

    Set up, test and open a pull request.

-   :material-file-document-edit-outline:{ .feature-icon } **[Improve the docs](#docs)**

    Fix a sentence or add a use case.

</div>

## Report a bug { #report-a-bug }

Open an [issue](https://github.com/harisbal/pytraf/issues) with:

- the PyTraf version (`pytraf.__version__`), your Python version and operating system;
- the smallest network and demand that show the problem, as code that can be copied and run;
- what you expected and what you got, with the full error message.

If flows look wrong, say what you compared them with, and include `result.relative_gap`: at a loose gap, two
correct runs can differ a little on each link.

## Set up { #set-up }

You need [Rust](https://rustup.rs), Python 3.9 or newer and [uv](https://docs.astral.sh/uv/) (or plain `venv` and
`pip`).

```sh
git clone https://github.com/harisbal/pytraf && cd pytraf
uv venv .venv && source .venv/bin/activate
uv pip install numpy pandas pytest maturin
maturin develop --release
pytest
```

Run `maturin develop --release` again after every change to the Rust code. Python changes apply directly.

| Folder | What is in it |
|---|---|
| `crates/core` | the solver: networks, shortest paths, gradient projection. No file reading, no Python |
| `crates/io` | TNTP and GMNS readers |
| `crates/python` | the bridge between Rust and Python |
| `python/pytraf` | the Python API: ids, networks, demand, classes, results |
| `docs` | this site |
| `benchmarks`, `tools` | scripts for the benchmarks page and the drawings in the docs |

The [architecture](design/architecture.md) page shows how the parts fit together.

## Make a change { #make-a-change }

1. **For anything large, open an issue first**, so we agree on the approach before you spend time on it.
2. **Add a test.** Check solver changes against something independent of the code: a published solution, an
   equilibrium worked out by hand, or an equivalent model.
3. **Record design decisions.** A change to the model or the API needs a short
   [decision record](design/decisions/index.md): what was decided, why, and what it costs.
4. **Add a line to the [changelog](changelog.md)** if users will notice the change.
5. **Run the checks** before you open the pull request:

```sh
cargo fmt --check
cargo clippy --workspace --all-targets
cargo test --workspace
ruff check . && ruff format --check .
maturin develop --release && pytest
```

CI uses ruff 0.17.7 (`uv pip install ruff==0.17.7`); `ruff format .` fixes the formatting, and the
settings are in `pyproject.toml`.

If Cargo cannot find a Python interpreter, point it at yours: `export PYO3_PYTHON="$PWD/.venv/bin/python"`.

The same checks run on every pull request, with the Python tests on Linux, macOS and Windows.

Keep a pull request to one topic. It is easier to review, and faster to merge.

## Docs { #docs }

The site is built with MkDocs from the files in `docs`. To see your changes as you write:

```sh
uv pip install "mkdocs>=1.6,<2" "mkdocs-material>=9.7,<10" "mkdocstrings[python]>=0.26" ruff
mkdocs serve
```

Run `mkdocs build --strict` before you open the pull request: it fails on broken links. Outputs shown under an
example must come from running it.

## Support and licence { #support }

PyTraf is maintained by [its author](https://github.com/harisbal), so answers can take a while. It is
released under the [MIT licence](https://github.com/harisbal/pytraf/blob/main/LICENSE), and contributions are
accepted under the same terms.
