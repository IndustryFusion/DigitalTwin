Issue: #1329

## Why

After `semforge new`, the only way to bring an existing ontology, a set of SHACL rules or NGSI-LD entities into a package is to copy files by hand into the right role, often after turning the role file into a directory first. Nothing says which role a file belongs in, whether it loads there, or what it changed. The getting-started guide shows this as `mkdir`, `mv` and `cp`.

## What Changes

- A new command `semforge add <file> --as knowledge|shacl|model [--to <package>] [--dry-run]` puts a file into a role of a package.
- When the role is one file with content, it becomes a directory: the old file moves into it, beside the new one.
- It refuses, and changes nothing: a name that is already in the role, a file that does not parse, a file that does not fit the role, and a file with which the package does not load.
- Afterwards it reports what the file added (classes, shapes or entities), the errors `semforge check` finds and the violations of the model that are new.
- `--dry-run` reports the same and writes nothing.
- The getting-started guide uses it instead of `mkdir`, `mv` and `cp`.

## Out of Scope

- Adding test cases: they are written by the editor or by hand under `tests/`.
- Merging a file into an existing role file; the file is always added as a file of its own.
- Removing a file from a role.
- Several files in one call.

## Impact

- **Components:** SemForge SDK (command line, documentation).
- **Specifications:** `semforge-sdk/package-tools` gains one requirement.
- **No contract change:** the package it writes follows `contracts/kms-package` as it is (a role is one file or one directory).
