## ADDED Requirements

### Requirement: The kept fingerprint names the package
Together with the fingerprint, the deploy SHALL keep the name, version and package digest of the deployed package, under the same rule as the fingerprint: written only after a completed deploy, and none of the new package left after a failed or interrupted one.

#### Scenario: After a completed deploy
- **WHEN** a package was deployed
- **THEN** the cluster keeps its name, version and package digest beside the fingerprint

#### Scenario: After a failed deploy
- **WHEN** a deploy of another package fails in the resync
- **THEN** the cluster keeps neither the fingerprint nor the name of the new package

### Requirement: A build is reproducible
Compiling the same package SHALL produce the same generated files in every process, whatever its hash seed: the same constraint rows with the same constraint ids, the same SQL and so the same fingerprint. This includes the shapes the compiler derives itself, such as the copies of a node shape applied to a relationship's object and the value shape it adds to a unit code.

#### Scenario: Two builds of the same package
- **WHEN** the same package is compiled twice, in separate processes with different hash seeds
- **THEN** every generated file is byte for byte the same

#### Scenario: A dry run of the deployed package
- **WHEN** the package that is deployed is built again and deployed as a dry run
- **THEN** the decision is unchanged

### Requirement: A build reads the package through the SDK
shacl2flink SHALL build every package from the form the SemForge SDK assembles from it, and SHALL know no rule of `contracts/kms-package` itself. A plain package SHALL only be laid out again, its entities unchanged. A package the SDK refuses SHALL fail with the SDK's reason; goals that read no package SHALL not need one.

#### Scenario: A model grouped under model/
- **WHEN** a package holds `model/model-instance.jsonld` and `model/examples/`, and a validation deploy of it runs
- **THEN** it builds and deploys as the same package with its model at the root would

#### Scenario: A package that does not verify
- **WHEN** `make build` runs on a package without a model
- **THEN** it fails with the SDK's reason, naming the missing role, and no make rule of its own

#### Scenario: The same output
- **WHEN** a plain package is built through the SDK, and again from its three files given directly
- **THEN** the generated files are byte for byte the same

#### Scenario: No package needed
- **WHEN** the deployer's Job runs a validation undeploy, where no package exists
- **THEN** the undeploy runs
