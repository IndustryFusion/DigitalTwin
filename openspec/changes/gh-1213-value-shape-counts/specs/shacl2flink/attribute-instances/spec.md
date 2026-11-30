## ADDED Requirements

### Requirement: A count on a value shape requires an attribute of its kind
A value shape is a property shape nested in an attribute's shape whose path is `ngsild:hasValue`, `ngsild:hasValueList` or `ngsild:hasJSON`. Its kind is Property, ListProperty or JsonProperty. When a value shape has `sh:minCount` of 1 or more, each live instance of the attribute that is not of its kind SHALL raise `CountConstraintComponent`, naming the instance as the other value checks do. An instance of its kind SHALL satisfy `sh:minCount 1`.

#### Scenario: A Property where a list is required
- **GIVEN** a shape whose attribute `hasItems` has a value shape on `ngsild:hasValueList` with `sh:minCount 1`
- **WHEN** an entity's `hasItems` is a Property
- **THEN** the validation raises `CountConstraintComponent` for that instance of `hasItems`
- **AND** no `NodeKindConstraintComponent` and no `DatatypeConstraintComponent` for it

#### Scenario: A list where a string is required, without sh:nodeKind
- **GIVEN** a shape whose attribute `hasName` has a value shape on `ngsild:hasValue` with `sh:minCount 1` and `sh:datatype xsd:string`, and no `sh:nodeKind`
- **WHEN** an entity's `hasName` is a ListProperty
- **THEN** the validation raises `CountConstraintComponent` for that instance of `hasName`

#### Scenario: An attribute of the required kind
- **GIVEN** the shapes of the two scenarios above
- **WHEN** `hasItems` is a ListProperty and `hasName` a Property with a string value
- **THEN** the validation raises no alert for either

### Requirement: sh:maxCount 0 on a value shape forbids its kind
When a value shape has `sh:maxCount 0`, each live instance of the attribute that is of its kind SHALL raise `CountConstraintComponent`. An instance SHALL satisfy any `sh:maxCount` of 1 or more, as an NGSI-LD attribute instance carries exactly one value.

#### Scenario: A forbidden kind
- **GIVEN** a shape whose attribute `hasData` has a value shape on `ngsild:hasJSON` with `sh:maxCount 0`
- **WHEN** an entity's `hasData` is a JsonProperty
- **THEN** the validation raises `CountConstraintComponent` for that instance of `hasData`

### Requirement: Value checks judge only an attribute of the value shape's kind
The checks a value shape declares (datatype, node kind, class, ranges, length, pattern, `sh:in`, `sh:hasValue`, and the checks on list elements) SHALL judge only the instances of the attribute that are of the value shape's kind. An instance of another kind SHALL satisfy them. Only a count on the value shape reports a mismatch of kind.

#### Scenario: A wrong kind without a count raises nothing
- **GIVEN** a shape whose attribute `hasLevel` has a value shape on `ngsild:hasValue` with `sh:nodeKind sh:Literal` and `sh:datatype xsd:integer`, and no count
- **WHEN** an entity's `hasLevel` is a ListProperty
- **THEN** the validation raises no alert for `hasLevel`

### Requirement: A count on a value shape decides a connective's branch
Inside `sh:or`, `sh:and`, `sh:xone` or `sh:not`, the count on a value shape SHALL be one of its branch's checks, so that an instance of another kind fails that branch.

#### Scenario: An attribute of neither kind of an sh:or
- **GIVEN** a shape whose attribute `hasSetting` has an `sh:or` of a value shape on `ngsild:hasValue` with `sh:minCount 1` and `sh:datatype xsd:string`, and a value shape on `ngsild:hasValueList` with `sh:minCount 1`
- **WHEN** an entity's `hasSetting` is a JsonProperty
- **THEN** the validation raises `OrConstraintComponent` for `hasSetting`

#### Scenario: Either kind of an sh:or
- **GIVEN** the shape of the scenario above
- **WHEN** an entity's `hasSetting` is a Property with a string value, and another entity's is a ListProperty
- **THEN** the validation raises no alert for either

### Requirement: Offline checks, Flink and pyshacl agree on value-shape counts
For every scenario of the requirements above, the offline checks (SQLite) and the streaming validation (Flink) SHALL report the same alerts, and the offline checks the same results as pyshacl on the same data.

#### Scenario: No divergence for attributes of the wrong kind
- **WHEN** the scenarios of the requirements above are compared with pyshacl
- **THEN** no divergence is reported
