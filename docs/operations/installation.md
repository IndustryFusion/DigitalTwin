# Installation

There are three ways to install the platform. All of them install the same charts with one `helmfile`; they differ
in where the images come from and which cluster runs them.

| Way | For | Steps |
|---|---|---|
| **Local k3d** | development, evaluation, the CI | [Install on k3d](../getting-started/k3d.md) |
| **Hosted cluster** | a production installation on an existing Kubernetes cluster | [Other installation options](../../helm/README.md#other-installation-options-hosted-k8s-cluster) and the [installation script](../../helm/README.md#installation-script) |
| **Air-gapped** | a cluster without internet access | [Install with airgap mode](../../helm/README.md#install-with-airgap-mode) |

## Before you start

- **Ranges of your cluster.** The context broker's egress policy uses k3s's address ranges by default. On every other
  cluster, set yours, or the policy leaves the cluster's pods open to the broker:
  [Set the ranges of your cluster](../../helm/charts/scorpio/README.md#set-the-ranges-of-your-cluster).
- **Host names and TLS.** The environment file (`helm/environment/<name>.yaml`) names the host names of Keycloak, the
  context broker and Alerta; [Configure keycloak.local DNS](../../helm/README.md#configure-keycloaklocal-dns) shows the
  local case.
- **Sizing.** [Sizing](../../helm/README.md#sizing) and, above about 1500 values per second, the
  [high-throughput profile](../../helm/README.md#high-throughput-profile).

## After the installation

1. Read the passwords of the [default users](../../helm/README.md#default-users) and change them.
2. Give people their [roles](../../helm/README.md#roles-and-how-to-get-them).
3. Deploy a package's validation and import its model ([A first alert](../getting-started/first-alert.md)).
4. Install XANA ([XANA](../xana/index.md)).
