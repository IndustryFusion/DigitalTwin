# opcua/type-shapes Specification

## Purpose
Defines how the class hierarchy and the SHACL shapes generated from OPC UA types place every declaration: in the shape of the type or interface that declares it, applied to the instances of its subtypes and implementing types through `rdfs:subClassOf`, and with the declaring type as the attribute's domain.

## Requirements

### Requirement: A type is a subclass of every interface it implements
The generated knowledge SHALL state that a type is `rdfs:subClassOf` each interface it implements, for every `HasInterface` reference of the type, and that an interface is `rdfs:subClassOf` its supertype interface.

#### Scenario: A type implements two interfaces
- **GIVEN** a `DeviceType` that implements the interfaces `ISubNameplateType` and `IExtraType`, where `ISubNameplateType` is a subtype of `INameplateType`
- **WHEN** the instances, shapes and knowledge are generated
- **THEN** the knowledge states `DeviceType rdfs:subClassOf ISubNameplateType` and `DeviceType rdfs:subClassOf IExtraType`, and `ISubNameplateType rdfs:subClassOf INameplateType`

### Requirement: An interface's members are validated by the interface's own shape
Each interface implemented by a type in the model that declares members with rules SHALL get one shape that targets the interface's class and constrains those members. The shape of an implementing type SHALL NOT repeat them. The members of every implemented interface SHALL be validated, not only those of the first one.

#### Scenario: A mandatory member of the second interface is missing
- **GIVEN** the `DeviceType` above, where `IExtraType` declares a mandatory variable `Label`
- **WHEN** a `DeviceType` entity has no `hasLabel`
- **THEN** validation reports a violation on that entity for `hasLabel`

#### Scenario: A member of an inherited interface is constrained by that interface's shape
- **GIVEN** the `DeviceType` above, where `INameplateType` declares a mandatory variable `Manufacturer`
- **WHEN** a `DeviceType` entity has `hasManufacturer`
- **THEN** validation reports no violation for `hasManufacturer`, and the shape of `DeviceType` does not constrain `hasManufacturer`

### Requirement: A superclass without rules has no shape
A supertype or interface that declares no member with a rule SHALL get no shape, and SHALL still be a superclass in the knowledge. A type that instances of the model have SHALL keep its shape.

#### Scenario: An interface without members has no shape but stays a superclass
- **GIVEN** a type that implements an interface which declares no members
- **WHEN** the shapes and knowledge are generated
- **THEN** no shape targets the interface, and the knowledge states that the type is `rdfs:subClassOf` the interface

### Requirement: Every declaration is validated in the shape of the type that declares it
The shape of a type SHALL constrain only the members that the type itself declares. A member that a supertype declares SHALL be validated on the instances of the subtype by the supertype's shape, through the subtype's `rdfs:subClassOf` its supertype; this SHALL hold for abstract supertypes as well.

#### Scenario: A mandatory member of an abstract supertype is missing
- **GIVEN** an abstract `BaseDeviceType` that declares a mandatory variable `Location`, and its subtype `DeviceType` that does not redeclare it
- **WHEN** a `DeviceType` entity has no `hasLocation`
- **THEN** validation reports a violation on that entity for `hasLocation`, and the shape of `DeviceType` does not constrain `hasLocation`

### Requirement: A redeclaration is kept only when it narrows the inherited declaration
When a subtype redeclares a member that a supertype or interface declares, the subtype's shape SHALL NOT constrain the member if the redeclaration is identical to the inherited one. If the redeclaration narrows it — mandatory instead of optional, or a subclass of the inherited class — the subtype's shape SHALL constrain the member as redeclared, and the inherited constraint SHALL apply as well.

#### Scenario: An optional member made mandatory is required on the subtype
- **GIVEN** `BaseDeviceType` declares an optional variable `Serial`, and `DeviceType` redeclares it as mandatory
- **WHEN** a `DeviceType` entity has no `hasSerial`
- **THEN** validation reports a violation on that entity for `hasSerial`

#### Scenario: A member narrowed to a subclass is checked against the subclass
- **GIVEN** `BaseDeviceType` declares an optional object `Part` of `PartType`, and `DeviceType` redeclares it with `SubPartType`, a subtype of `PartType`
- **WHEN** a `DeviceType` entity's `hasPart` refers to a `PartType` entity that is no `SubPartType`
- **THEN** validation reports a violation on that entity for `hasPart`

#### Scenario: An identical redeclaration adds no constraint
- **GIVEN** `BaseDeviceType` declares an optional variable `Counter`, and `DeviceType` redeclares it unchanged; `INameplateType` declares an optional `Note`, and `DeviceType` redeclares it unchanged
- **WHEN** the shapes are generated
- **THEN** the shape of `DeviceType` constrains neither `hasCounter` nor `hasNote`

### Requirement: An incompatible override is reported by the generator and by validation
When a subtype redeclares a member with a class that is no subclass of the inherited one, the generator SHALL report it as before, and both the inherited and the redeclared constraint SHALL apply, so that validation reports an instance that meets only one of them.

#### Scenario: An override with an unrelated class
- **GIVEN** a subtype that redeclares an inherited object member with a class that is no subclass of the inherited class
- **WHEN** the shapes are generated and an instance of the subtype refers to an entity of the redeclared class
- **THEN** the generator reports the inconsistent override, and validation reports a violation for the inherited class

### Requirement: A folder's redeclared reference takes the common supertype
When a folder type redeclares a reference of its supertype with a different class, both declarations SHALL constrain the referenced entity to the nearest common supertype of the two classes, also for the supertype's own instances, and the generator SHALL report the folder inconsistency. A redeclaration outside folders SHALL be handled as any other redeclaration.

#### Scenario: A folder subtype organizes objects of another class
- **GIVEN** a folder type whose supertype organizes objects of `BType` and which itself organizes objects of `AType`, both subtypes of `CommonType`
- **WHEN** the shapes are generated
- **THEN** the reference requires `CommonType` in the supertype's shape, the subtype's shape does not repeat it, and the generator reports the folder inconsistency

#### Scenario: The supertype's own instances are widened as well
- **GIVEN** the folder types above
- **WHEN** an instance of the folder supertype organizes an object of `AType`
- **THEN** validation reports no violation, as the supertype's shape holds the widened declaration

#### Scenario: A non-hierarchical reference narrowed by a subtype that is no folder
- **GIVEN** a type that is no folder, whose supertype has a non-hierarchical reference to `BType`, and which has the same reference to `BSubType`, a subtype of `BType`
- **WHEN** the shapes are generated
- **THEN** the supertype's shape requires `BType` and the subtype's shape requires `BSubType`

### Requirement: A fixed-name member of a superclass takes precedence over a placeholder
A child whose browse name is a fixed-name member declared by a superclass SHALL be that member, even when the name also matches a placeholder that the type itself declares; other children matching the placeholder SHALL remain its instances.

#### Scenario: A supertype's fixed member and a subtype's placeholder
- **GIVEN** a supertype that declares the member `ItemA`, and a subtype that declares the placeholder `Item<no>`
- **WHEN** an instance of the subtype has the children `ItemA` and `Item7`
- **THEN** `ItemA` is the supertype's member `hasItemA`, and `Item7` is an instance of the placeholder

### Requirement: An interface outside the interface hierarchy still counts
When a type's `HasInterface` refers to an object type that is not a subtype of `BaseInterfaceType`, the generator SHALL warn and SHALL still treat that object type, and its supertypes below `BaseObjectType`, as interfaces of the type, so that their members are validated.

#### Scenario: An interface derived from BaseObjectType
- **GIVEN** a type whose `HasInterface` refers to an object type derived directly from `BaseObjectType`
- **WHEN** the shapes and knowledge are generated
- **THEN** the generator warns, and the type is `rdfs:subClassOf` that object type

### Requirement: An attribute's domain is the type that declares it
The `rdfs:domain` of an attribute in the generated knowledge SHALL be the type or interface that declares the member. A type that redeclares a member inherited from one of its superclasses, identically or narrowed, SHALL NOT be a domain of the attribute.

#### Scenario: Redeclared and inherited attributes keep the declaring type as domain
- **GIVEN** the `BaseDeviceType`, `DeviceType` and interfaces above
- **WHEN** the knowledge is generated
- **THEN** `hasSerial`, `hasCounter` and `hasLocation` have the domain `BaseDeviceType`, `hasManufacturer` and `hasNote` the domain `INameplateType`, `hasLabel` the domain `IExtraType`, `hasSpeed` the domain `DeviceType`, and none of `hasSerial`, `hasCounter`, `hasNote` or `hasLocation` has the domain `DeviceType`

### Requirement: Unrelated superclasses that declare the same member are all its domains
When superclasses of a type that are not subclasses of one another each declare a member of the same name (e.g. the type's supertype and its interface), each of them SHALL be a domain of the attribute and each of their shapes SHALL apply. A redeclaration in the type SHALL be compared with the nearest of them: the type's interfaces before its supertype.

#### Scenario: A supertype and an interface declare a member of the same name
- **GIVEN** a type whose supertype and whose interface each declare an optional variable `Manufacturer`, and the type does not redeclare it
- **WHEN** the knowledge is generated
- **THEN** `hasManufacturer` has the supertype and the interface as domains, and not the type

### Requirement: Streaming validation agrees with SHACL over the class hierarchy
The shapes generated this way SHALL give the same violations in the streaming validation as in a SHACL processor, for a class with several superclasses over more than one level and a narrowing redeclaration.

#### Scenario: A class with two superclasses over two levels
- **GIVEN** shapes and knowledge where `Cutter` is a subclass of `Machine` and of `INameplate`, `Lasercutter` is a subclass of `Cutter` and has no shape of its own, and `Cutter` narrows `Machine`'s optional `hasSerial` to mandatory
- **WHEN** `Lasercutter` entities each miss one member — one of `Machine`, one of `INameplate`, the narrowed `hasSerial` — or hold a wrong data type for a member of `Cutter`, and a `Machine` entity has no `hasSerial`
- **THEN** the streaming validation reports exactly one violation for each of the `Lasercutter` entities and none for the `Machine` entity, as pySHACL does

### Requirement: Validation of a correct model is unchanged
For an instance that conforms to every declaration of its type, its supertypes and its interfaces, validation SHALL report no violation, as with the copied declarations before.

#### Scenario: The existing interface and inheritance cases keep their validation results
- **GIVEN** the OPC UA test models for interfaces, object subtype inheritance and reference types
- **WHEN** the shapes are generated per declaring type
- **THEN** the generated instances are unchanged and pySHACL reports the same results as before for them
