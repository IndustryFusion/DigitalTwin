# This repo contains Helm charts for deploying ScorpioBroker

A `creds.yaml` file contains the following information which is injected into Helm during the build process:
- Credentials for pulling images from the **ibn40/digitaltwin** Docker Hub repository
- Client secrets for the five Scorpio Broker modules registered as Clients in Keycloak

Please ensure your `kubectl` is configured to use the credentials to your Kubernetes cluster by default. Generally this would mean adding your credentials to `~/.kube/config` file.

## Installation

Ensure the namespace exists before executing this command. You can create a new namespace using `kubectl create ns <namespace>`
```
helm install scorpio-release . -f creds.yaml -n <namespace>
```

## Egress

The context broker connects to endpoints its clients name: where a subscription sends its notifications, and the remote `@context` of a payload. These connections start inside the cluster. A NetworkPolicy, `scorpio-all-in-one-runner-egress`, decides where they may go. It is on in every environment.

| The broker reaches | Why | Values (`scorpio.egressPolicy`) |
|---|---|---|
| Name resolution | every host name | `dnsNamespaces`, `dnsPorts` |
| Postgres, Kafka | its data and its messages | `kafkaPorts` |
| The MQTT broker | notifications to `mqtt://` and `mqtts://` endpoints | `mqttInstance`, `mqttPorts` |
| Keycloak and the ingress controller | its tokens' keys, by Keycloak's external URL | `keycloakPorts`, `ingressNamespaces`, `ingressPorts`, `ingressPodSelector` |
| The notification targets inside the cluster, by default XANA's backend (`xana-pdt`, `app.kubernetes.io/component: backend`, port 8000) | notifications over HTTP | `notificationTargets` |
| Everything outside the cluster, over IPv4 | endpoints and contexts outside | all addresses without `podCidr`, `serviceCidr`, `nodeCidrs`, `blockedCidrs` and the metadata address `169.254.169.254` |

It reaches no other pod, neither by the pod's address nor through a Service. A target inside the cluster that is also served by the ingress can be named by its external URL.

**IPv6:** the rule for addresses outside the cluster is for IPv4 only. On a cluster with both address families the rules that name pods hold for both, and the broker reaches no IPv6 address outside the cluster.

### Set the ranges of your cluster

The defaults are k3s's ranges. **Every other cluster, and every production installation, must set its own**, or the policy leaves pods of the cluster open to the broker. In `helm/environment/<environment>.yaml`:

```yaml
scorpio:
  egressPolicy:
    podCidr: 10.244.0.0/16
    serviceCidr: 10.96.0.0/12
    nodeCidrs: [192.168.10.0/24]   # the broker then reaches the nodes on the ingress ports only
```

- **Pods:** `kubectl get nodes -o jsonpath='{range .items[*]}{.spec.podCIDR}{"\n"}{end}'` prints each node's part of the range. Some network plugins keep the range in their own configuration.
- **Services:** `kubectl create service clusterip range --clusterip=1.1.1.1 --tcp=80 --dry-run=server` is refused with the valid range in the message.
- **Nodes:** `kubectl get nodes -o wide` prints their addresses.

`nodeCidrs` is empty by default, since no default fits. The nodes then count as outside the cluster, and helm says so after the installation. `blockedCidrs` takes further addresses outside the cluster that the broker must not reach, such as other link-local service addresses of your cloud provider. Name them one by one: a cluster with NodeLocal DNSCache resolves names on such an address, usually `169.254.20.10`.

The rule for the ingress controller covers every pod of its namespaces on the ingress ports. `ingressPodSelector` narrows it to the controller's own pods, e.g. `{matchLabels: {app.kubernetes.io/name: ingress-nginx}}`.

### A notification target of your own

A service of yours inside the cluster that a subscription notifies over HTTP has to be listed. The list replaces the default one, so keep XANA's backend in it:

```yaml
scorpio:
  egressPolicy:
    notificationTargets:
      - namespace: xana-pdt
        podSelector: {matchLabels: {app.kubernetes.io/component: backend}}
        ports: [8000]
      - namespace: my-namespace
        podSelector: {matchLabels: {app: my-receiver}}
        ports: [8080]   # the pod's port, not the Service's
```

A target without a namespace, a selector or ports fails the installation, because it would open more than it names.

### What a blocked notification looks like

The broker doesn't know the policy. It accepts the subscription with `201` and tries to notify the endpoint. The target receives nothing, then or later. `GET /ngsi-ld/v1/subscriptions/<id>` shows `"status": "failed"`, `timesFailed` and `lastFailure` under `notification`, and the broker logs `failed to send notification for subscription` with the subscription's id.

### What the protection depends on

**The cluster's network plugin has to enforce NetworkPolicies.** k3s does. On a cluster whose plugin doesn't, the policy is installed and has no effect: there is **no protection**. Check it after the installation, from the broker's own pod:

```bash
kubectl -n iff exec deploy/scorpio-all-in-one-runner -- curl -s -o /dev/null -m 10 -w '%{http_code}\n' http://alerta:8080/
```

`000` (and curl's exit code 7 or 28) means that the policy holds. Any other number is an answer of Alerta, so the broker isn't restricted.

The plugin should **refuse** blocked connections, not drop them silently, because a dropped connection takes longer to fail. k3s refuses them; for other plugins see their documentation.

A policy takes hold a moment after a pod has started, so it doesn't cover the broker's first second.

To switch the policy off: `scorpio.egressPolicy.enabled: false`.

## Time limits of notifications

An endpoint has to take a notification and answer within a limit. An endpoint that needs longer for its work should answer first and do it afterwards. The limits are values of the chart, under `notification_vars`:

| Variable | Default | Meaning |
|---|---|---|
| `SCORPIO_NOTIFICATION_CONNECT_TIMEOUT` | `2s` | for the connection |
| `SCORPIO_NOTIFICATION_TIMEOUT` | `5s` | for one notification, with its retries and its answer |
| `SCORPIO_NOTIFICATION_FIRST_PAUSE` | `10s` | how long an endpoint that reached a limit gets no new attempt; doubles each time |
| `SCORPIO_NOTIFICATION_LONGEST_PAUSE` | `5m` | the longest pause; `0s` switches the pauses off |

An endpoint that answered its last notification pauses only when it reaches a limit twice in a row. Notifications during a pause count as failed in the subscription (`timesFailed`, `lastFailure`) and aren't sent later.
