Every task names its test. The getting-started guide, run as written by a unit test and once more with SemForge installed by uv, is the end-to-end test.

## 1. The command

- [x] 1.1 `semforge add <file> --as knowledge|shacl|model [--to <package>] [--dry-run]`, with help in the form of the other commands and a row in the command reference. Verified: the reference and help tests.
- [x] 1.2 A role file with content becomes a role directory, the old file kept under its name; an empty role, or a role that is a directory, gets the file directly. Verified: unit tests per role, flat and grouped.
- [x] 1.3 The refusals: a name already in the role, a file that does not parse, a file that does not fit the role, a package that does not load with the file; nothing is changed. Verified: unit tests compare the package's files before and after.
- [x] 1.4 The report: what was added, the check's errors, the new violations; exit codes 0, 1 and 2. Verified: unit tests.
- [x] 1.5 `--dry-run` writes nothing and reports the same. Verified: a unit test.

## 2. Documentation

- [x] 2.1 The getting-started guide adds `plant.ttl` with `semforge add` instead of `mkdir`, `mv` and `cp`. Verified: the guide's test.
- [x] 2.2 The SDK README and the concept page mention it where roles are explained. Verified by reading; the link tests.
