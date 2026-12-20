# SemForge documentation

One topic per page, in the order a new user needs them. The links between the
pages are relative, so the folder can move as a whole.

| Page | What it covers |
|---|---|
| [Installing SemForge](installation.md) | install, check, update and uninstall with uv or pipx; VS Code; the venv for development |
| [The KMS package](concept.md) | what a package is and how it is built, tested, versioned, packed, composed, compacted and deployed; the glossary |
| [Getting started](getting-started.md) | a package end to end: create, extend, test, version, pack, build on it, compact, deploy |
| [From an OPC UA nodeset to a package](opcua-package.md) | a package generated from OPC UA, every Make target and variable |
| [Command reference](commands.md) | every `semforge` command; generated from the CLI's help by `make docs` |

More on the SDK: [README](../README.md) (components, compaction, status),
[the VS Code extension](../vscode/README.md), and the design in
[manifest.md](../manifest.md) and [architecture.md](../architecture.md).
