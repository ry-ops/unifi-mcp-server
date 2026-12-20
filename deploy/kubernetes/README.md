# UniFi MCP server on Kubernetes

One replica of `ghcr.io/ry-ops/unifi-mcp-server`, serving MCP over HTTP inside the cluster at `http://unifi-mcp.unifi-mcp:8765/mcp`. It runs read-only and non-root, with a read-only root filesystem and no service account token. A NetworkPolicy lets in only pods from its own namespace.

**1. Create the secret.** Keep the values out of shell history, for example by reading them from your password manager:

```bash
kubectl create namespace unifi-mcp
kubectl -n unifi-mcp create secret generic unifi-mcp \
  --from-literal=UNIFI_API_KEY="$(op read op://Homelab/unifi-mcp/credential)" \
  --from-literal=UNIFI_MCP_AUTH_TOKEN="$(openssl rand -hex 32)"
```

For [local mode](../../README.md#local-mode), add `UNIFI_LOCAL_URL` and `UNIFI_LOCAL_CERT_SHA256` to the same secret, and use a key made on the console.

**2. Deploy:** `kubectl apply -k deploy/kubernetes`

**3. Connect a client** in the cluster to `http://unifi-mcp.unifi-mcp:8765/mcp` with `Authorization: Bearer <UNIFI_MCP_AUTH_TOKEN>`. To reach it from outside, put it behind a TLS ingress or Tailscale, add that host name to `UNIFI_MCP_ALLOWED_HOSTS`, and widen the NetworkPolicy. Never expose it as plain HTTP on the open internet.

**Settings** are in the Deployment's `env`: `UNIFI_PROFILE` (lean, mean, angry) and `UNIFI_READ_ONLY`. Writes stay off until you set `UNIFI_READ_ONLY` to `"false"`. Anyone with the token can then make changes, so think twice in a shared cluster.

**Upgrades:** the image tag `3.11` follows 3.11.x releases. Pin a full version (`3.11.0`) or a digest if you'd rather move by hand.
