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
| `kmsDeployer.policyWait.seconds` | `120` | how long the upgrade waits for the admission policy to admit a new image (#1532) |
| `kmsDeployer.policyWait.image` | `bitnamilegacy/kubectl:1.28-debian-11` | the image of that wait, from `externalRegistry` |
| `kmsDeployer.execPods` | the Postgres and Kafka broker pods | the only pods the Job may exec into |
| `kmsDeployer.activeDeadlineSeconds` | 7200 | a deploy that has not ended by then is stopped |
| `kmsDeployer.ttlSecondsAfterFinished` | 86400 | how long an ended Job is kept |
| `kmsDeployer.packageSizeLimit` | 1Gi | the size of the Job's package directory |

## The contexts of a model import

Before a model import (or its dry run) reads or writes anything, the broker is
asked to load each context the entities will carry: the package's published
context (`context.published` in `kms.yaml`), or the entities' own when none is
published. The NGSI-LD core context is skipped. The broker loads it through a
read that names it, with its own network: outside the cluster, and inside it only
through the ingress' external URLs (see `helm/charts/scorpio/README.md`,
"Egress"). A context it can't load refuses the import as `rejected` at step
`import`, and nothing is written. The message names the URL and why, as the
deployer finds it when it loads the URL itself. Each URL has 30 s
(`CONTEXT_TIMEOUT`).

The broker caches the contexts it loaded, without expiry. A context fixed after a
refusal for a missing `@context`, or changed at the same URL after the broker
loaded it, is seen only after its cached copy is deleted
(`DELETE /ngsi-ld/v1/jsonldContexts/{id}`, the id being the URL, encoded) or the
broker restarts. A context that failed to load (no answer, a status other than
200, not JSON) is not cached: the next import loads it again.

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

**An upgrade with a new image tag.** The upgrade changes the admission policy
`kms-deployer-<namespace>` to the new image and starts the build-key hook with
it, and the API server enforces the changed policy a moment later. So the hook
Job `kms-deployer-policy-wait` runs first: it dry-runs the build-key Job until
the policy admits the new image, for at most `kmsDeployer.policyWait.seconds`
(120). Its ServiceAccount `kms-deployer-policy-wait` may create Jobs, so it
exists only while the hooks run, and the policy
`kms-deployer-policy-wait-<namespace>` refuses every request of it that is not
a dry run. If the wait ran out, the release is `failed` and the log of
`job/kms-deployer-policy-wait` names the policy: run the same upgrade, or
`helmfile sync`, again.
