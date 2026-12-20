## ADDED Requirements

### Requirement: Add a file to a role
`semforge add <file> --as knowledge|shacl|model` SHALL copy the file into that role of the package at `--to`, or of the package the current directory is in. When the role is one file with content, it SHALL become a directory of the same role, with the old file kept in it under its name and the new file beside it. When the role is a directory, the file SHALL be added to it.

#### Scenario: An ontology into a role file
- **WHEN** `semforge add plant.ttl --as knowledge --to demo` is run and `demo` holds `knowledge.ttl`
- **THEN** `demo/knowledge/knowledge.ttl` holds the former content, `demo/knowledge/plant.ttl` the new file, and `demo/knowledge.ttl` no longer exists

#### Scenario: Into a role directory
- **WHEN** `semforge add rules.ttl --as shacl --to demo` is run and `demo` holds `shacl/`
- **THEN** `demo/shacl/rules.ttl` is added and the other files of `shacl/` are unchanged

#### Scenario: Entities into a grouped model
- **WHEN** `semforge add plant.jsonld --as model --to demo` is run and `demo` holds `model/model-instance.jsonld`
- **THEN** `demo/model/model-instance/model-instance.jsonld` and `demo/model/model-instance/plant.jsonld` hold the model

### Requirement: A file that cannot be added changes nothing
`semforge add` SHALL refuse, change nothing and exit 2 when the role already holds a file of that name, when the file does not parse as the role's format (Turtle for knowledge and shacl, JSON-LD with NGSI-LD entities for the model), or when the package does not load with the file. The report SHALL say why.

#### Scenario: A name clash
- **WHEN** the role is a directory that already holds `plant.ttl`, and `semforge add plant.ttl --as knowledge` is run
- **THEN** nothing is changed, the report names `plant.ttl`, and the exit code is 2

#### Scenario: A file that does not fit the role
- **WHEN** `semforge add plant.ttl --as model` is run
- **THEN** nothing is changed, the report says that the model takes JSON-LD, and the exit code is 2

#### Scenario: A file that does not parse
- **WHEN** `semforge add broken.ttl --as shacl` is run on a file that is not valid Turtle
- **THEN** nothing is changed, the report names the file and the line, and the exit code is 2

### Requirement: add reports what the file changed
After adding a file, `semforge add` SHALL report what the file added (classes for knowledge, shapes for shacl, entities for the model), the errors `semforge check` finds, and the violations of the model that were not there before. It SHALL exit 0 when the file was added and 1 when `semforge check` reports an error. With `--dry-run` it SHALL give the same report and write nothing.

#### Scenario: What an ontology adds
- **WHEN** `semforge add plant.ttl --as knowledge --to demo` adds a file that declares the class `plant:Press`
- **THEN** the report names `plant:Press`, and the exit code is 0

#### Scenario: New violations
- **WHEN** `semforge add plant.jsonld --as model --to demo` adds an entity that breaks a constraint
- **THEN** the report names that violation as new, and the exit code is 0

#### Scenario: Dry run
- **WHEN** `semforge add plant.ttl --as knowledge --dry-run` is run
- **THEN** the package's files are unchanged, and the report is the one the command would give without `--dry-run`
