## Purpose

Reduce a KMS package's knowledge, at packaging time, to what its validation reads, so that the package SemForge
validates and tests is the package that is deployed, with a knowledge that costs the platform only what it uses.

## ADDED Requirements

### Requirement: Compact a package
`semforge compact <package> -o <dir>` SHALL write the compacted form of a format 1 package into `<dir>`, which SHALL
not exist or be empty; `--pack` SHALL also pack it beside the directory as `<name>-<version>.kms.zip`. The source
package SHALL NOT be changed. The command SHALL print the number of knowledge triples before and after.

#### Scenario: Compacted and packed
- **WHEN** `semforge compact kms/example -o out/example --pack` is run
- **THEN** `out/example` verifies as a format 1 package, `out/example-<version>.kms.zip` is its archive, the output
  names the knowledge triples before and after, and `kms/example` is unchanged

#### Scenario: Output not empty
- **WHEN** `<dir>` holds a file
- **THEN** nothing is written, and the command exits with an error naming `<dir>`

### Requirement: The compacted knowledge keeps types and the class hierarchy
The compacted knowledge SHALL hold every `rdf:type` and every `rdfs:subClassOf` triple of the source knowledge.

#### Scenario: Class hierarchy kept
- **WHEN** the knowledge holds `ex:CentrifugalPump rdfs:subClassOf ex:Pump` and `ex:Pump rdfs:subClassOf ex:Device`,
  and a shape checks `sh:class ex:Device`
- **THEN** the compacted knowledge holds both triples, and every `rdf:type` triple of the source

### Requirement: The compacted knowledge keeps the predicates the shapes name
The compacted knowledge SHALL hold every triple of the source knowledge whose predicate is named in a path of a
shape, by `sh:targetSubjectsOf`, `sh:targetObjectsOf`, `sh:equals`, `sh:disjoint`, `sh:lessThan` or
`sh:lessThanOrEquals`, or as the predicate of a triple rule or in one of its node expressions.

#### Scenario: Predicate of a path
- **WHEN** a property shape has `sh:path ( ex:hasPart [ sh:zeroOrMorePath ex:contains ] )`
- **THEN** every `ex:hasPart` and every `ex:contains` triple of the knowledge is kept

#### Scenario: Predicate of a target
- **WHEN** a shape has `sh:targetSubjectsOf ex:servedBy`
- **THEN** every `ex:servedBy` triple of the knowledge is kept

### Requirement: The compacted knowledge keeps the predicates a SPARQL query names
The compacted knowledge SHALL hold every triple of the source knowledge whose predicate is an IRI written in a
SPARQL query of the shapes (constraints, constraint components, rules, targets and functions), resolved with the
prefixes the query declares.

#### Scenario: Predicate read by a SPARQL constraint
- **WHEN** a SPARQL constraint reads `?class ex:isValidFor ?other` from the knowledge
- **THEN** every `ex:isValidFor` triple of the knowledge is kept

#### Scenario: Predicate written by a SPARQL rule
- **WHEN** a SPARQL rule constructs `?a ex:feeds ?b` from `?a ex:pipesTo ?b`
- **THEN** every `ex:feeds` and every `ex:pipesTo` triple of the knowledge is kept

### Requirement: The compacted knowledge keeps what the compile reads about the shapes' terms
The compacted knowledge SHALL hold the `rdfs:label` triples whose subject is a value of `sh:severity` in the shapes,
and the `rdfs:domain` triples whose subject is a value of `sh:targetSubjectsOf` in the shapes.

#### Scenario: Label of a severity
- **WHEN** a shape names `sh:severity ex:Critical` and the knowledge holds `ex:Critical rdfs:label "critical"` and
  `ex:Pump rdfs:label "Pump"`
- **THEN** the first triple is kept and the second is not

### Requirement: The compacted knowledge keeps nothing else
The compacted knowledge SHALL hold no triple that the requirements above do not keep.

#### Scenario: Descriptions dropped
- **WHEN** the knowledge holds `ex:Pump rdfs:comment "A pump"` and no shape or query names `rdfs:comment`
- **THEN** the compacted knowledge does not hold that triple

### Requirement: A variable predicate over the knowledge is refused
The command SHALL refuse, write nothing and name the shape when a SPARQL query of the shapes holds a triple pattern
with a variable predicate, unless the pattern's object is, in the same group, the subject of a pattern whose
predicate is a constant IRI in the NGSI-LD namespace (`https://uri.etsi.org/ngsi-ld/`): such a pattern reads entity
attributes, not knowledge. `$PATH` in a constraint component's validator is not a variable predicate.

#### Scenario: Attribute pattern of an entity
- **WHEN** a SPARQL constraint holds `$this ?attribute [ ngsi-ld:hasValue ?value ]` and the knowledge holds no
  NGSI-LD triple
- **THEN** the package is compacted

#### Scenario: Relationship pattern of an entity
- **WHEN** a SPARQL constraint holds `$this ?relationship [ ngsi-ld:hasObject ?other ]`
- **THEN** the package is compacted

#### Scenario: Path of a constraint component
- **WHEN** the validator of a SPARQL-based constraint component holds `$this $PATH ?value`
- **THEN** the package is compacted, because `$PATH` stands for the path of the shape that uses the component, and the
  predicates of that path are kept

#### Scenario: Variable predicate over the knowledge
- **WHEN** a SPARQL constraint holds `?class ?p ?other . ?other a owl:Class`
- **THEN** nothing is written and the error names the shape and says that a variable predicate can read any
  knowledge triple

### Requirement: NGSI-LD triples in the knowledge stop the attribute exception
When a variable-predicate pattern is accepted because it reads entity attributes, and the knowledge holds a triple
whose predicate is in the NGSI-LD namespace, the command SHALL refuse, write nothing and name that triple.

#### Scenario: NGSI-LD triple in the knowledge
- **WHEN** a constraint holds `$this ?attribute [ ngsi-ld:hasValue ?value ]` and the knowledge holds a triple with
  the predicate `ngsi-ld:hasValue`
- **THEN** nothing is written and the error names that triple

### Requirement: Constructs whose reads cannot be bounded are refused
The command SHALL refuse, write nothing and name the shape when the shapes hold a negated property path in a SPARQL
query, a closed shape (`sh:closed true`) or a SPARQL query that does not parse.

#### Scenario: Negated property path
- **WHEN** a SPARQL constraint holds `$this !rdf:type ?o`
- **THEN** nothing is written and the error names the shape

#### Scenario: Closed shape
- **WHEN** a node shape declares `sh:closed true`
- **THEN** nothing is written and the error names the shape

#### Scenario: Query that does not parse
- **WHEN** a SPARQL constraint's query does not parse
- **THEN** nothing is written and the error names the shape

### Requirement: A package with components is compacted from its assembled form
The command SHALL refuse a package that declares components, write nothing, and say to assemble it with `semforge
assemble` and compact the assembled form.

#### Scenario: Package with components
- **WHEN** the package declares components
- **THEN** nothing is written and the error says to run `semforge assemble` and compact the assembled form

### Requirement: Compaction checks that validation is unchanged
Before writing, the command SHALL validate the package's main model and every example of its suite with the source
knowledge and with the compacted knowledge, and SHALL refuse, writing nothing, when one validation report differs,
naming the model and the first result that differs. A result is the focus node, the constraint component, the path,
the shape, the value and the severity.

#### Scenario: Same results
- **WHEN** `kms/example` is compacted
- **THEN** the check passes for the main model and every example, and the output says how many models were compared

#### Scenario: A dropped triple that validation needed
- **WHEN** the compaction's selection is made to drop the triples of a predicate a SPARQL constraint reads
- **THEN** the check fails, nothing is written, and the error names the model and the result that differs

### Requirement: Compaction is deterministic
Compacting the same package twice SHALL give the same package digest, also in different directories and on
different machines with the same SDK version.

#### Scenario: Twice
- **WHEN** `kms/example` is compacted into two different directories
- **THEN** both have the same package digest

### Requirement: A compacted form is not published
`semforge publish` SHALL refuse a package whose descriptor declares `compactedFrom`, and say that the source package
is published. `semforge test` and `semforge verify --tests` SHALL run on a compacted form as on any package.

#### Scenario: Publish refused
- **WHEN** `semforge publish out/example` is run on a compacted form
- **THEN** nothing is published and the message names the source digest from `compactedFrom`

#### Scenario: Tests on the compacted form
- **WHEN** `semforge test out/example` is run on the compacted form of `kms/example`
- **THEN** every example gives the result it gives on `kms/example`
