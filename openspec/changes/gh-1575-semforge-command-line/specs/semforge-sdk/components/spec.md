## MODIFIED Requirements

### Requirement: Assemble
`semforge assemble <package> -o <dir>` SHALL write the assembled form of a package; `--pack` SHALL pack it beside the directory as `<name>-<version>.kms.zip`; `--context inline|published` SHALL decide whether the entities carry the context or name the published one, by default as the package's `assemble.context` setting says, else published. A package without components SHALL be written again in the standard layout, its content unchanged. The command is meant for tools; its help SHALL say that authors do not need it, since `semforge compact` assembles by itself.

#### Scenario: Assembled and packed
- **WHEN** `semforge assemble plant -o out/plant-0.1.0 --pack` is run
- **THEN** `out/plant-0.1.0` verifies as a format 1 package and `out/plant-0.1.0.kms.zip` is its archive

#### Scenario: Context by setting
- **WHEN** `plant/kms.yaml` declares `assemble: {context: inline}` and `semforge assemble plant -o out` is run without `--context`
- **THEN** every entity of `out/model-instance.jsonld` carries the context

#### Scenario: Without components
- **WHEN** `semforge assemble demo -o out` is run on a package without components
- **THEN** `out` verifies, with the same knowledge, shapes and model as `demo`
