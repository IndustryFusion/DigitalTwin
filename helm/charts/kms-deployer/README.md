<!--
Copyright (c) 2026 IndustryFusion Foundation

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
-->

# kms-deployer

The KMS deployer is the one way a KMS package is deployed to the platform: a
Kubernetes Job that `make flink-deploy`, CI and a GUI backend start alike. Its
contract is `openspec/specs/contracts/kms-deployer`; the model import is
`openspec/specs/kms-deployer/model-import`.

This chart installs, in the platform's namespace:

- the ServiceAccount `kms-deployer` and its least-privilege Role;
- the Role `kms-deployer-caller`, bound to the ServiceAccounts in
  `kmsDeployer.callers`;
- the ConfigMap `kms-deployer-job`, the Job template callers fill in;
- the ValidatingAdmissionPolicy that admits a Job of the deployer only as the
  template defines it;
- the hook Job `kms-deployer-build-key` (see below).

The platform's helmfile installs it; `helm/values.yaml.gotmpl` sets its values
from the helmfile environment.

## Values

| Value | Default | Meaning |
|---|---|---|
| `kmsDeployer.helmfileEnvironment` | the helmfile environment | the environment the Job deploys the validation with |
| `kmsDeployer.callers` | none | ServiceAccounts (`name`, `namespace`) that may start the Job, such as a GUI's backend |
| `kmsDeployer.resources` | 1 CPU (limit 2), 512Mi (limit 2Gi) | the Job's resources |
| `kmsDeployer.buildKeyHook` | `true` | record the build key after every install and upgrade |
| `kmsDeployer.execPods` | the Postgres and Kafka broker pods | the only pods the Job may exec into |
| `kmsDeployer.activeDeadlineSeconds` | 7200 | a deploy that has not ended by then is stopped |
| `kmsDeployer.ttlSecondsAfterFinished` | 86400 | how long an ended Job is kept |
| `kmsDeployer.packageSizeLimit` | 1Gi | the size of the Job's package directory |

## The build key

A prepared build (`TARGET=package ACTION=verify` with `PREPARED_URL`) is used by
a deploy only when it was built under the deploy's own build key: the hash of
the image's build inputs and the settings that change the build. A caller
reads the current key under `build` in the ConfigMap `kms-deployer-prepared`,
and prepares its packages again when it changes.

The key is recorded:

- by the hook Job after every install or upgrade of this chart;
- by every Job of the deployer at its start.

**An image updated without the chart** (pushed again under the same tag, with
no chart upgrade) runs no hook, so `build` names the earlier image's key until
the next Job runs. A deploy is still right, since it never uses a build of
another key, but a caller shows its prepared packages as current. After such
an update, record the key at once:

```bash
cd semantic-model/shacl2flink
make kms-deployer-build-key
```

It runs a Job with `TARGET=package ACTION=build-key`, which takes no Lease and
changes nothing else.
