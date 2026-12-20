# Installing SemForge

SemForge is installed once per machine, as a command-line tool of its own:
`semforge` is then on your path in every directory, and the VS Code extension
finds it there. A virtual environment inside the SDK's folder is only for
developing SemForge itself ([below](#for-development-a-venv-in-the-sdk)).

The commands on this page are run from the root of a checkout of this
repository, in this order, by a test (`tests/unit/test_installation.py`).

## What you need

- A checkout of this repository: SemForge is installed from its folder
  `semantic-model/SemForge-SDK`.
- Python 3.10 or newer.
- [uv](https://docs.astral.sh/uv/) or [pipx](https://pipx.pypa.io/): either
  puts a tool into an environment of its own and its command on your path.

## Install

With uv:

```bash
uv tool install semantic-model/SemForge-SDK
semforge --version
```

or with pipx:

<!-- not run: the same with pipx; the test runs uv -->
```console
pipx install semantic-model/SemForge-SDK
semforge --version
```

If the shell then says `semforge: command not found`, the folder the tool
manager puts commands into (`~/.local/bin` on Linux and macOS) is not on your
path yet. Each adds it to your shell's configuration for you; open a new
terminal afterwards:

<!-- not run: changes the shell's configuration -->
```console
uv tool update-shell     # or: pipx ensurepath
```

The cross-check against shacl2flink (`semforge validate --cross-check
sqlite`) needs two more packages; install them with SemForge:

<!-- not run: the same installation with an extra; the test installs the plain one -->
```console
uv tool install 'semantic-model/SemForge-SDK[crosscheck]'
```

## Check it

```bash
semforge --help
semforge new hello --namespace https://example.org/hello/
semforge test hello
```

`semforge new` writes a package that already works into `hello/`, and
`semforge test` runs its two test cases. The [getting-started
guide](getting-started.md) goes on from here, and the [command
reference](commands.md) describes every command.

## Update

SemForge's version number changes less often than its code, so after pulling a
newer checkout install it again from the folder (`git pull` first):

```bash
uv tool install --reinstall semantic-model/SemForge-SDK
semforge --version
```

<!-- not run: the same with pipx; the test runs uv -->
```console
pipx install --force semantic-model/SemForge-SDK
```

Reload any open VS Code window afterwards (**Developer: Reload Window**), so
that the extension starts the new language server.

## Uninstall

```bash
uv tool uninstall semforge
```

<!-- not run: the same with pipx; the test runs uv -->
```console
pipx uninstall semforge
```

This removes the command and its environment; your packages stay where they
are.

## VS Code

The extension in `vscode/` is installed on its own; see
[its README](../vscode/README.md). It starts SemForge's language server with
the first Python it finds of these:

1. the setting `semforge.pythonPath`;
2. a venv of the SDK, searched upwards from the folder you opened (the
   development setup below);
3. the `semforge` on your path: the Python its script starts, which is the
   environment uv or pipx made. `~/.local/bin` is searched even when VS Code
   was started from a menu with a shorter path;
4. `python3`.

**SemForge: Doctor** shows which one it chose and whether it can import
`semforge`. On Windows, and wherever none of these fits, set
`semforge.pythonPath` to the environment's Python; `uv tool dir` prints where
uv keeps it. On WSL, install SemForge in WSL and use a WSL window, as the
extension's README describes.

## For development: a venv in the SDK

To work on SemForge itself, use a virtual environment in the SDK's folder. It
installs SemForge editable, with the development tools, so a change to its
code takes effect at once:

<!-- not run: the developer's setup, which the unit tests themselves run in -->
```console
cd semantic-model/SemForge-SDK
make setup      # venv/, pinned dependencies, editable install
make test       # pytest, 80 % coverage
make lint       # flake8
make docs       # the command reference from the CLI's help
make test-e2e   # the VS Code extension in a real VS Code
```

Inside the repository the extension prefers this venv to an installed
SemForge, so the editor runs the code you are changing.
