## Context

A package has three roles, each one file or one directory of files (`contracts/kms-package`). The model's directory is `model-instance/`, at the root or under `model/`. `semforge component add` adds whole packages; nothing adds a single file.

## Decisions

**A role file becomes a role directory, keeping its file.** When the role is one file, its content is kept as a file of the new directory under the same name (`knowledge.ttl` becomes `knowledge/knowledge.ttl`), and the new file goes beside it. The union of the directory's files is the role's content, so validation reads the same old content plus the new file. Alternative: merge the new file into the role file. That mixes sources and loses the file's own prefixes and comments.

**Check before and after, undo on failure.** The file must parse in the role's format: Turtle for knowledge and shacl, JSON-LD for the model. A model file must hold NGSI-LD entities, and a knowledge or shapes file must not be JSON-LD. Then the package is loaded with the file in place. If it does not load, every change is undone and the command refuses. Alternative: refuse only on a parse error. A file can parse and still break the package (two forms of a role, an unknown context), and a half-changed package is worse than none.

**Report, don't judge.** What the file added (classes and properties for knowledge, shapes and rules for shacl, entities by type for the model), the errors of `semforge check`, and the violations of the model that were not there before. The exit code is 0 when the file was added, also with new violations: they are what the author asked to see, not a failure of the command. It is 1 when `check` reports an error, 2 when the command refused.

**`--dry-run`** does everything in a copy of the package and reports the same; the package is not touched.

## Risks

- A large ontology makes the check before and after slow. The model is validated twice, as `semforge validate` would.
