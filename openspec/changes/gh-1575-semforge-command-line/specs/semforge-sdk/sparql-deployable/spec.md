## REMOVED Requirements

### Requirement: The package's queries that cannot be deployed are named
**Reason**: It named `semforge export`, which the maintainers removed from the command line for 1.0 (#1564).
**Migration**: The requirement below says the same without `export`: `semforge check` lists each query once.

## ADDED Requirements

### Requirement: The package's queries that cannot be deployed are listed by check
The capability check SHALL report, for every SPARQL constraint and rule of the package that the check refuses, an error `SF-CAP-006` on its shape that names the shape, whether it is a constraint or a rule, its message and the reason. `semforge check` SHALL list each once, as `not-deployable`, with the file and line of the query, or the shapes file when the check names no line, and exit 1.

#### Scenario: In the Problems panel
- **WHEN** a package has one SPARQL constraint with the message "broken one" whose query reads `$this ?attribute ?value`
- **THEN** the capability check reports one `SF-CAP-006` that names its shape and "broken one"

#### Scenario: A rule in the Problems panel
- **WHEN** a package has one SPARQL rule whose `CONSTRUCT` reads `$this ?attribute ?value`
- **THEN** the capability check reports one `SF-CAP-006` on its shape that calls it a rule

#### Scenario: In the terminal
- **WHEN** `semforge check` is run on that package
- **THEN** it lists one `not-deployable` row at the line of the shapes file where the query starts, naming "broken one", and exits 1

#### Scenario: Every query can be deployed
- **WHEN** every SPARQL constraint and rule of a package can be compiled
- **THEN** no `SF-CAP-006` and no `not-deployable` row is reported
