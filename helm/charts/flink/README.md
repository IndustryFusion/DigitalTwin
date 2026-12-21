# Flink

The Flink session cluster of the platform, with its SQL gateway, and the Flink services operator.

## Access

Flink's services are cluster-internal. The NetworkPolicy `flink` decides who reaches the Flink pods; everyone else is refused:

| Who | REST service (8081) | SQL gateway (9000) |
|---|---|---|
| Flink's own pods (every port) | yes | yes |
| The Flink Kubernetes operator (`app.kubernetes.io/name: flink-kubernetes-operator`) | yes | no |
| A pod of the same namespace labelled `flink-access: submit`: the Flink services operator | yes | yes |
| A pod of the same namespace labelled `flink-access: rest`: the platform watchdog, the connect-restarter, the KMS deployer | yes | no |
| Each entry of `flink.networkPolicy.clients`: a namespace and a pod selector. By default XANA's backend (`xana-pdt`, `app.kubernetes.io/component: backend`) | yes | no |

`kubectl port-forward` and `kubectl exec` are not subject to a NetworkPolicy. To open Flink's web page:

```bash
kubectl -n iff port-forward svc/flink-jobmanager-rest 8081
```

A new pod is admitted a moment after it starts, so its first connections may be refused for about a second. A client should retry briefly, as the watchdog and the connect-restarter do (`FLINK_WAIT_S`).

`flink.networkPolicy.enabled: false` turns the policy off, e.g. on a cluster without NetworkPolicy support.
