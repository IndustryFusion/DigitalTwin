## ADDED Requirements

### Requirement: Turtle is parsed strictly
The package check SHALL parse every Turtle document of a package strictly as Turtle, with the document's location as its base IRI: a document holding an invalid IRI, a literal as a subject or a malformed number SHALL not parse, and the package SHALL be invalid, naming the document, as for any document of a role that does not parse. Valid Turtle SHALL parse as before.

#### Scenario: An invalid IRI
- **WHEN** `shacl.ttl` of a package holds the IRI `<http://example.org/a b>`
- **THEN** the package check reports the package invalid and names `shacl.ttl`

#### Scenario: A literal as subject
- **WHEN** a knowledge document holds a triple whose subject is a literal
- **THEN** the package check reports the package invalid and names the document

#### Scenario: Valid Turtle
- **WHEN** the packages of the repository are checked
- **THEN** each has the verdict it had before this change
