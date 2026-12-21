# A first alert

A package's rules run as the validation on Flink. Once it runs, every attribute change is checked, and a broken rule
becomes an alert in Alerta within about a second.

## 1. Deploy the validation

The platform's default package is [`kms/example`](../../semantic-model/kms/example/README.md). To deploy its
validation:

```bash
cd semantic-model/shacl2flink
make setup        # once
make flink-deploy
```

`make flink-deploy` starts the KMS deployer's Job, which builds the validation from the package and installs it
([KMS deployer](../../helm/charts/kms-deployer/README.md)). Another package: `make flink-deploy KMS=../kms/<name>`.

## 2. Import the package's model

The package's entity instances go into the context broker with the deployer's model import; its dry run first says
what it would create and update, and refuses a package whose context the broker can't load:

```bash
DRY_RUN=true ./kms_deployer_run.sh model import ../kms/example
./kms_deployer_run.sh model import ../kms/example
```

## 3. Break a rule

Change an attribute of an imported entity so that one of the package's shapes no longer holds, for example with the
data explorer of XANA or a `PATCH` to the context broker. The alert appears in Alerta and on the Kafka topic
`iff.alerts`; setting the value back closes it. [Timing of alerts](../../helm/README.md#timing-of-alerts) explains
how long that takes, and [the package's examples](../../semantic-model/kms/example/examples/README.md) show which
values break which rule.
