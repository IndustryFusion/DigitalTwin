# Fuseki

Fuseki holds the ontology and the knowledge of each realm (`fuseki.realms`), one dataset per realm at `/<realm>`.

## Access

Fuseki listens on its pod's loopback only (`fuseki.port`, 3032). An nginx sidecar in the same pod is the only way in. It has two ports, both on the `fuseki` service:

| Port | Name | What it serves |
|---|---|---|
| 3030 | `read` | Queries only: `/<realm>/query`, `/<realm>/sparql`, `/<realm>/get` (GET, HEAD, POST), and `/$/ping`. An update sent there is refused (400/415 from Fuseki), and every other path or method gets 403. |
| 3031 | `write` | Everything, including updates and graph writes (`/<realm>/update`, `/<realm>/data`). |

The NetworkPolicy `fuseki` decides who reaches which port. Everyone else is refused:

| Who | Ports |
|---|---|
| The ingress controller (`fuseki.networkPolicy.ingressNamespaces`, default `kube-system` and `ingress-nginx`). The ingress uses `write`, and fuseki-auth checks every request: `Factory-Reader` and `Factory-Admin` may read, only `Factory-Admin` may write. | `read`, `write` |
| A pod labelled `fuseki-access: write`, in any namespace: the KMS deployer Job. | `read`, `write` |
| A pod labelled `fuseki-access: read`, in any namespace. | `read` |
| Each entry of `fuseki.networkPolicy.readers`: a namespace and a pod selector, for a reader whose pods carry no label. By default XANA's backend (`xana-pdt`, `app.kubernetes.io/component: backend`). | `read` |

A port-forward is not subject to a NetworkPolicy. `make flink-deploy` (`fuseki_kms.sh`) writes the KMS graphs through a port-forward to `write`.

### A new in-cluster client

- To read, label its pods `fuseki-access: read` and use `http://fuseki.<namespace>.svc:3030`.
- Or add an entry to `fuseki.networkPolicy.readers` in the platform's values.
- A client that writes uses port 3031, and its pods carry `fuseki-access: write`.

To turn the policy off (e.g. on a cluster without NetworkPolicy support), set `fuseki.networkPolicy.enabled: false`. Port 3030 stays read-only either way.

A new pod is admitted by the NetworkPolicy a moment after it starts, so its first connections may be refused for about a second. A client should retry a refused connection briefly, as `fuseki_kms.sh` does (`FUSEKI_WAIT`).
