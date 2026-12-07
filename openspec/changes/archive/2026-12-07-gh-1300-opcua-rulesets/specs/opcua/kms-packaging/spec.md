## ADDED Requirements

### Requirement: The package holds the rule sets of its companion specifications
`owl2kms.py` SHALL find, for each ontology it copies into the package's knowledge, the catalogue's rule set for the ontology's IRI, and SHALL hold in the package the shapes and knowledge of each rule set found, as the assembled form of a package with those rule sets as components. The package SHALL stay format 1 and SHALL record under `assembledFrom` each rule set with its name, version and digest. A companion specification without a rule set SHALL be skipped with a note naming it.

#### Scenario: Pump example
- **WHEN** `owl2kms.py` packages the pump example, whose knowledge holds the core, DI, Machinery and Pumps ontologies, and the catalogue names a rule set for core only
- **THEN** the package holds the shapes of `uarules-core`, its descriptor declares `format: 1` and names `uarules-core` with its version and digest under `assembledFrom`, and the output notes that DI, Machinery and Pumps have no rule set

#### Scenario: Alert in the package
- **GIVEN** a package generated from a test nodeset, built on public companion specifications, whose analog variable has an `EURange` of 0.0 to 400.0, built by shacl2flink
- **WHEN** the entity's attribute gets the value 401.0
- **THEN** the alert of the rule `EURange` is raised for the entity

#### Scenario: The package as a component
- **WHEN** a package of format 2 declares the generated package as a component
- **THEN** it is valid, as the generated package declares no components

### Requirement: The rule sets are chosen with an option
`owl2kms.py` SHALL accept `--rulesets` with `all` (the default), `none`, or a comma-separated list of rule set abbreviations. With `none` the package SHALL hold no rule set. A listed rule set SHALL be held only when the package contains its specification; a listed abbreviation that the catalogue does not know SHALL make the tool fail, naming it.

#### Scenario: None
- **WHEN** the pump example is packaged with `--rulesets none`
- **THEN** the package holds no shape of a rule set and its descriptor has no `assembledFrom`

#### Scenario: Unknown abbreviation
- **WHEN** `--rulesets core,foo` is given
- **THEN** nothing is written and the error names `foo`

### Requirement: The version of a specification is checked against its rule set
`owl2kms.py` SHALL compare the `MAJOR.MINOR` of the version an ontology records with the versions the catalogue says its rule set supports. With the same major and another minor version the rule set SHALL be held, with a warning naming the specification, its version and the supported versions. With another major version, or an ontology that records no version, the rule set SHALL NOT be held, with a warning of the same kind.

#### Scenario: Supported version
- **WHEN** the core ontology records `1.05.03` and `uarules-core` supports `1.05`
- **THEN** the rule set is held without a warning

#### Scenario: Another minor version
- **WHEN** the core ontology records `1.04.11`
- **THEN** the rule set is held, and a warning names the core specification, `1.04.11` and `1.05`

#### Scenario: Another major version
- **WHEN** the core ontology records `2.00.00`
- **THEN** the rule set is not held, and a warning names the core specification, `2.00.00` and `1.05`

### Requirement: One rule can be switched off in a package that uses the generated package
A rule of a rule set held by a generated package SHALL be switched off only in a package of format 2 that declares the generated package as a component, with an override that names the rule's shape and `deactivate: true`. `owl2kms.py` SHALL offer no way to switch off a single rule.

#### Scenario: EURange switched off
- **GIVEN** a package of format 2 with the generated pump package as a component and an override deactivating the shape of the rule `EURange`
- **WHEN** it is assembled and built by shacl2flink
- **THEN** no alert of the rule `EURange` is raised, and the other constraints of the component are unchanged

### Requirement: The layout of a package with rule sets
A package that holds rule sets SHALL have the layout of an assembled package: its shacl role a `shacl/` directory with one document per owner (`shacl/<owner>--<file>.ttl`, the generated layer named after the package), and its knowledge role a `knowledge/` directory named likewise. A package built with `--rulesets none`, or for which no rule set is found, SHALL keep the layout it has without rule sets. `make kms-packages-check` SHALL read the shapes of either layout.

#### Scenario: Pump package with the core rule set
- **WHEN** the pump example is packaged with the default `--rulesets all`
- **THEN** its shapes are `shacl/opcua-pumps--shacl.ttl` and `shacl/uarules-core--eurange.ttl`, and `make kms-packages-check` passes on it

#### Scenario: Pump package without rule sets
- **WHEN** the pump example is packaged with `--rulesets none`
- **THEN** its shapes are `shacl.ttl`, as without this change

### Requirement: A package rebuilt with other rule sets needs another version
The version of a generated package SHALL remain the caller's. A generated package rebuilt with other rule sets or rule-set versions SHALL be given another version by the caller to be updated in a consuming package, and a MAJOR version when a rule set it holds changes its MAJOR version or is no longer held. `owl2kms.py` SHALL print the rule sets and versions it holds, so that the caller sees the change.

#### Scenario: Rule set updated
- **GIVEN** a consuming package with the component `opcua-pumps` 0.1.0, built with `uarules-core` 1.0.0
- **WHEN** `opcua-pumps` is rebuilt with `uarules-core` 1.1.0 as version 0.2.0, and the component is updated to it
- **THEN** the update is taken, and its report names the rules `uarules-core` 1.1.0 adds

#### Scenario: Same version
- **WHEN** `opcua-pumps` is rebuilt with `uarules-core` 1.1.0 and kept at 0.1.0
- **THEN** updating the component to it is refused, as a changed package needs a new version

### Requirement: The package check covers the rule sets
`make kms-packages-check` SHALL fail, naming the package, when the generated `opcua-pumps` built with the default rule sets does not hold the rule `EURange` of `uarules-core`, or its descriptor does not name `uarules-core` under `assembledFrom`.

#### Scenario: Rule set missing
- **WHEN** `make kms-packages-check` runs on an `opcua-pumps` built with `--rulesets none`
- **THEN** it fails and names `opcua-pumps` and the missing rule set

## MODIFIED Requirements

### Requirement: The package holds the model and its whole type system
The package's knowledge SHALL be a `knowledge/` directory holding the instance ontology, the entities and every ontology they import through `owl:imports`, transitively, one file each. W3C vocabularies and the NGSI-LD vocabulary SHALL NOT be copied there. An import that cannot be read SHALL make the tool fail, naming it.

#### Scenario: Companion specifications contained
- **WHEN** the pump example's instance ontology imports the Pumps, Machinery, DI and core ontologies
- **THEN** all of them are files in `knowledge/`, and every `sh:targetClass` in the package's shapes names a class declared in `knowledge/`

#### Scenario: Unreadable import
- **WHEN** an imported ontology is neither a readable file nor a reachable URL
- **THEN** no package is written and the error names that import

### Requirement: Nothing refers to the machine that built the package
No member SHALL refer to a location on the machine that assembled it. An `owl:imports` of a file that was copied into the package SHALL name the copied ontology's IRI instead of its file path. The descriptor SHALL record where each knowledge file of the generated layer came from only as a URL or as a name relative to the inputs, also when the package holds rule sets.

#### Scenario: Local inputs
- **WHEN** the chain runs on locally built ontologies, so that `nodeset2owl.py` writes `owl:imports <file:///…>`
- **THEN** no member of the package contains `file:` or the absolute path of the build directory

#### Scenario: Origins with rule sets
- **WHEN** the pump example is packaged with the core rule set
- **THEN** the descriptor still records the origin of each knowledge file of the generated layer, and names `uarules-core` under `assembledFrom`
