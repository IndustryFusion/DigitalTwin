# Install on k3d

The whole platform runs on one machine in a [k3d](https://k3d.io) cluster. This is what the Kubernetes
end-to-end tests do on every change, on Ubuntu 22.04 and 24.04.

**You need:** Ubuntu 22.04 or 24.04, an account with `sudo`, about 16 GB of memory and 50 GB of disk, and internet
access (behind a proxy, see [Building and installing behind a corporate proxy](../../helm/README.md#building-and-installing-behind-a-corporate-proxy)).

## 1. Prepare the machine (once)

In a checkout of the repository:

```bash
(cd test && bash ./prepare-platform.sh)
```

It installs Docker, k3d, kubectl, helm and helmfile and creates the cluster with its local registry.

## 2. Build and install

```bash
(cd test/bats && bash ./prepare-test.sh)
(cd test && bash build-local-platform.sh)
(cd test && bash ./install-platform.sh -l -c all)
```

The first run takes a while: every image is built or downloaded. Docker Hub limits anonymous downloads.

## 3. Check

```bash
kubectl -n iff get pods
```

All pods are `Running` or `Completed`. Keycloak, the context broker and Alerta answer under the host names the
installation configured; [Accessing Keycloak and Scorpio](../../helm/README.md#accessing-keycloak-and-scorpio) lists
them, and [Default users](../../helm/README.md#default-users) the users and how to read their passwords.

Next: [A first machine](../../semantic-model/dataservice/opcua-pump-tutorial.md).
