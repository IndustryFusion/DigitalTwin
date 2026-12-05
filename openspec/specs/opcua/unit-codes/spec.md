# opcua/unit-codes Specification

## Purpose
Defines how the OPC UA tools translate the unit of a variable, its `EngineeringUnits` Property, into the NGSI-LD `unitCode` of the variable's attribute in the instances, and into the unit rule of the shapes.

## Requirements

### Requirement: A UN/CEFACT unit becomes the attribute's unitCode
When a variable's `EngineeringUnits` give the UN/CEFACT namespace (`http://www.opcfoundation.org/UA/units/un/cefact`) and a `UnitId` that encodes a common code, the attribute made from the variable SHALL carry that common code as its NGSI-LD `unitCode` in the instances. The common code SHALL be the `UnitId` read as ASCII characters, one per byte from the most significant down, and SHALL be two or three of `A`-`Z` and `0`-`9` (UN/CEFACT Recommendation 20).

#### Scenario: The motor temperature of the pump example
- **WHEN** `owl2instances.py` is run on the pump example
- **THEN** the instance's `pumps:hasMotorTemperature` carries `unitCode` `"KEL"`, decoded from the `UnitId` `4932940`

#### Scenario: A two-character code and a code with digits
- **GIVEN** variables whose `EngineeringUnits` give the UN/CEFACT namespace and the `UnitId` `17476` (`0x4444`) and `4404786` (`0x433632`)
- **WHEN** the instances are generated
- **THEN** their attributes carry `unitCode` `"DD"` and `"C62"`

### Requirement: The shape of the declaring type requires the unitCode
When a type's declaration of a variable has `EngineeringUnits` with a UN/CEFACT common code, the shape that validates the declaration SHALL require that the attribute carries a `unitCode` and that it is that common code, in the form the SemForge SDK uses for unit rules: a `unitCode` property with the allowed codes as a list of one element and a minimum count of one.

#### Scenario: The pump's motor temperature requires kelvin
- **WHEN** the shapes of the pump example are generated
- **THEN** the shape of `pumps:DriveMeasurementsType` requires on `pumps:hasMotorTemperature` a `unitCode` from the list (`"KEL"`)

#### Scenario: A value in kelvin conforms
- **WHEN** the generated pump instances are validated against the generated shapes
- **THEN** validation reports no violation for the `unitCode` of `pumps:hasMotorTemperature`

#### Scenario: The SemForge SDK reads the rule
- **WHEN** the generated pump package is opened with the SemForge SDK
- **THEN** it lists `KEL` as the unit of `pumps:hasMotorTemperature`

### Requirement: A unit without a common code gives no unitCode and no rule
When a variable's `EngineeringUnits` give a namespace other than UN/CEFACT, give no `UnitId` or the `UnitId` `-1` (OPC UA's "no unit id available"), or give a `UnitId` that does not encode a common code, the attribute SHALL carry no `unitCode` from it and the shapes SHALL have no unit rule from it. The generator SHALL warn once per kind of reason: another namespace, no unit id, an invalid unit id.

#### Scenario: A unit of another namespace
- **GIVEN** two variables whose `EngineeringUnits` give a namespace other than UN/CEFACT
- **WHEN** the instances and shapes are generated
- **THEN** their attributes have no `unitCode`, no shape constrains their `unitCode`, and the generator warns once

#### Scenario: Invalid unit ids
- **GIVEN** variables whose `EngineeringUnits` give the UN/CEFACT namespace with the `UnitId` `0`, `-5` and `1263421772` (four bytes)
- **WHEN** the instances and shapes are generated
- **THEN** their attributes have no `unitCode`, no shape constrains it, and the generator warns once, for invalid unit ids

#### Scenario: No unit id available
- **GIVEN** a variable whose `EngineeringUnits` give the UN/CEFACT namespace with the `UnitId` `-1`
- **WHEN** the instances and shapes are generated
- **THEN** its attribute has no `unitCode`, no shape constrains it, and the generator warns once, for a missing unit id

#### Scenario: A variable without EngineeringUnits
- **GIVEN** a variable without `EngineeringUnits`, whose type's declaration has none either
- **WHEN** the instances and shapes are generated
- **THEN** its attribute has no `unitCode` and no shape constrains it, without a warning

### Requirement: A variable without its own unit takes its type's unit
When an instance's variable has no `EngineeringUnits` of its own, or none with a value, its attribute SHALL carry the `unitCode` of the nearest declaration of the variable in its type and the type's superclasses that has a UN/CEFACT unit.

#### Scenario: An instance variable without EngineeringUnits
- **GIVEN** a type whose variable `Temperature` has `EngineeringUnits` in kelvin, and an instance whose `Temperature` has no `EngineeringUnits`
- **WHEN** the instances are generated
- **THEN** the instance's `hasTemperature` carries `unitCode` `"KEL"`, and validation reports no violation for it

### Requirement: An instance with another unit than its type is reported
When an instance's variable has `EngineeringUnits` of its own that differ from the unit of its declaration, the instance SHALL keep its own unit and SHALL NOT take the type's: a UN/CEFACT unit becomes its `unitCode`, and a unit without a common code leaves it without `unitCode`, with a build warning that names the instance, the variable and the type's unit. Validation SHALL then report the instance against the type's unit rule.

#### Scenario: An instance in degree Celsius where the type says kelvin
- **GIVEN** a type whose variable `Temperature` has `EngineeringUnits` in kelvin, and an instance whose `Temperature` has `EngineeringUnits` in degree Celsius (`CEL`)
- **WHEN** the instances are generated and validated against the shapes
- **THEN** the instance's `hasTemperature` carries `unitCode` `"CEL"`, and validation reports one violation on `hasTemperature` for its `unitCode`

#### Scenario: An instance with a unit of another namespace where the type says kelvin
- **GIVEN** the type above, and an instance whose `Temperature` has `EngineeringUnits` of another namespace
- **WHEN** the instances are generated and validated against the shapes
- **THEN** the instance's `hasTemperature` has no `unitCode`, the generator warns that the instance's `Temperature` has a unit without a UN/CEFACT code under a type requiring `KEL`, and validation reports one count violation on `hasTemperature` for the missing `unitCode`

### Requirement: A subtype that changes the unit fails the build
When a subtype redeclares a variable with a UN/CEFACT unit that differs from the unit of the nearest declaration of the same variable in its supertypes, the generator SHALL fail with an error that names the subtype, the variable and both units, so that the package build stops before any data is validated.

#### Scenario: A subtype in degree Celsius of a type in kelvin
- **GIVEN** a `BaseType` whose variable `Temperature` has `EngineeringUnits` in kelvin, and a `SubType` that redeclares `Temperature` in degree Celsius
- **WHEN** `owl2instances.py` is run on the nodeset
- **THEN** it exits with an error naming `SubType`, `Temperature`, `KEL` and `CEL`

#### Scenario: A package with such a subtype
- **WHEN** a KMS package is built from that nodeset
- **THEN** the build fails with the same error, and no package is written

#### Scenario: A subtype that redeclares the same unit
- **GIVEN** the `BaseType` above, and a `SubType` that redeclares `Temperature` in kelvin
- **WHEN** `owl2instances.py` is run on the nodeset
- **THEN** it succeeds without an error for the unit

### Requirement: The EngineeringUnits are no sub-attribute
The `EngineeringUnits` Property of a variable SHALL NOT become a sub-attribute of the variable's attribute: neither the instances nor the shapes SHALL contain `opcua:hasEngineeringUnits`. The `EngineeringUnits` with their display name and description SHALL stay in the knowledge graph generated from the nodeset. With `--no-properties`, which leaves all Properties out, no attribute SHALL carry a `unitCode` and no shape SHALL have a unit rule.

#### Scenario: The pump example without the sub-attribute
- **WHEN** `owl2instances.py` is run on the pump example
- **THEN** neither the instances nor the shapes mention `opcua:hasEngineeringUnits`, and the knowledge graph of the pump nodeset still holds the `EngineeringUnits` of `MotorTemperature` with display name `K` and description `kelvin`

#### Scenario: Properties left out
- **WHEN** `owl2instances.py --no-properties` is run on the pump example
- **THEN** no attribute carries a `unitCode` and no shape constrains one
