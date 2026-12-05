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
