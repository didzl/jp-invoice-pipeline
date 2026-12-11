# Day 6: Run the Pipeline on Kubernetes (kind) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run db, erp, web and worker on a local kind cluster with plain manifests, prove it in CI with a kind smoke job, and document it in the README.

**Architecture:** One image (`jp-invoice-pipeline:latest`, built from the existing `Dockerfile`) is loaded into kind and used by three Deployments that differ only in `command`, exactly like `docker-compose.yml`. Postgres runs as a single-replica StatefulSet with a PVC. Secrets and the supplier master are created with `kubectl create` from local files and never committed; everything else is applied with `kubectl apply -k k8s`.

**Tech Stack:** kind, kubectl (bundled with Docker Desktop), Kustomize (built into kubectl), GitHub Actions `helm/kind-action`.

**Spec:** `docs/superpowers/specs/2026-11-29-jp-invoice-pipeline-design.md` (deployment section is new; decisions below were agreed in the day 6 grilling session on 2026-12-04).

## Global Constraints

- Earlier constraints still hold: English code/commits/README, Conventional Commits, commit per task after checks pass, never push or merge without asking, tests and CI never call the real Claude API, secrets only in `.env` (never in git).
- Branch: `day6`. Merge commit into main: `feat: merge day6 - ...`.
- Decisions (user-approved):
  - Cluster: kind, cluster name `invoice`, created from `k8s/kind-config.yaml` locally and in CI. The file only pins `nodes[0].image` to a `kindest/node:vX.Y.Z@sha256:...` taken from the release notes of the kind version actually installed (never from memory), so local and CI run the same Kubernetes version. Docker Desktop's kubectl is v1.36; the node must be within one minor version of it. No port mappings (access is port-forward only).
  - Manifests: plain YAML + Kustomize in `k8s/`. No Helm, no Ingress, no NodePort.
  - Namespace `invoice`, set once via `namespace:` in `k8s/kustomization.yaml`; the namespace itself is created with `kubectl create namespace invoice` (before secrets).
  - Postgres: `postgres:17`, StatefulSet `db`, replicas 1, `volumeClaimTemplates` 1Gi, headless Service `db` (port 5432). Readiness: `pg_isready -U invoice -d invoice`.
  - Secrets (created by command, referenced by name):
    - `anthropic`: `kubectl -n invoice create secret generic anthropic --from-env-file=.env` (holds `ANTHROPIC_API_KEY`).
    - `db`: `--from-literal=POSTGRES_USER=invoice --from-literal=POSTGRES_PASSWORD=invoice --from-literal=POSTGRES_DB=invoice --from-literal=DATABASE_URL=postgresql://invoice:invoice@db:5432/invoice`.
  - ConfigMap `suppliers`: `kubectl -n invoice create configmap suppliers --from-file=suppliers.json=data/synth/suppliers.json`, mounted read-only at `/data/synth` in erp with `SUPPLIERS_PATH=/data/synth/suppliers.json`.
  - Labels: every workload and its Service selector use `app: <name>` (`db`, `erp`, `web`, `worker`).
  - Image: `jp-invoice-pipeline:latest`, `imagePullPolicy: Never` (the `latest` tag would otherwise default to `Always` and fail to pull).
  - erp: Deployment + Service `erp` port 8001, command `uvicorn mock_erp.app:app --host 0.0.0.0 --port 8001`, readinessProbe `GET /openapi.json` (FastAPI default, no code change).
  - web: Deployment + Service `web` port 8000, image default command, `ERP_URL=http://erp:8001`, `DATABASE_URL` from Secret `db`, readinessProbe `GET /` (it queries the DB, so ready means DB reachable).
  - worker: Deployment, command `python -m invoice_pipeline.worker`, `ERP_URL=http://erp:8001`. No probe (no HTTP server).
  - Secret wiring in app containers: explicit `env[].valueFrom.secretKeyRef` only (`DATABASE_URL` from `db`, `ANTHROPIC_API_KEY` from `anthropic`), never `envFrom`, so extra keys in `.env` never reach a pod. Postgres alone uses `envFrom` on Secret `db`.
  - web and worker get an initContainer `wait-for-db` (`postgres:17`, `until pg_isready -h db -U invoice; do sleep 1; done`).
  - Resources: app containers requests `cpu: 100m, memory: 128Mi`, limits `memory: 512Mi` (worker `1Gi`, Tesseract); db requests `100m/256Mi`, limit `512Mi`. No CPU limits.
  - Access: `kubectl -n invoice port-forward svc/web 18000:8000` (binds 127.0.0.1). Local ports 18000/18001 so Compose (8000/8001) can stay up.
  - No `securityContext.runAsNonRoot`: the image's user is the name `app`, and kubelet refuses to verify a non-numeric user. The image already runs as non-root.
- Out of scope: Helm, Ingress, HA Postgres, cloud deploy, real-key E2E in CI, NetworkPolicy.

## Review Focus

1. **Secrets created after `apply`**: pods sit in `CreateContainerConfigError`, then start on their own once the secrets exist. The README order (namespace → secrets/configmap → apply) avoids it; Task 2 checks recovery once.
2. **Image not loaded or stale**: forgetting `kind load` gives `ErrImageNeverPull`; after a rebuild the pods keep the old image until `kubectl -n invoice rollout restart deploy`. README states both.
3. **db pod restart must keep data**: Task 2 deletes `db-0` and checks the uploaded document is still listed.
4. **Missing `suppliers` ConfigMap**: erp pod stays `ContainerCreating` (volume is required on purpose, so an empty supplier master never sends everything to `needs_review` silently).
5. **Dummy API key in CI**: `anthropic.Anthropic()` only needs a non-empty key to construct; the worker idles on an empty queue, so a dummy value is enough for the smoke job.

---

### Task 1: Postgres on kind

**Files:**
- Create: `k8s/kind-config.yaml` (not listed in `kustomization.yaml`)
- Create: `k8s/kustomization.yaml` (`namespace: invoice`, `resources:` list — start with `db.yaml`)
- Create: `k8s/db.yaml` (StatefulSet `db` + headless Service `db`, per Global Constraints)

**Interfaces:**
- Produces: Service DNS `db:5432`; Secret `db` keys `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `DATABASE_URL`; namespace `invoice`.

- [ ] **Step 1: Install kind (user approves the command first)**

Run: `winget install Kubernetes.kind`. Append `/c/Users/HanPC/AppData/Local/Microsoft/WinGet/Links` to PATH in `.superpowers/env.sh` (the agent's Bash does not pick up the new PATH). Expected: `source .superpowers/env.sh && kind version` prints `kind v0.x`.

- [ ] **Step 2: Pin the node image and create the cluster**

Write `k8s/kind-config.yaml` with the node image and digest listed for this kind version in its GitHub release notes. Run: `kind create cluster --name invoice --config k8s/kind-config.yaml` then `kubectl cluster-info --context kind-invoice`. Expected: control plane URL on `127.0.0.1`; `kubectl version` shows server and client within one minor version.

- [ ] **Step 3: Write `k8s/kustomization.yaml` and `k8s/db.yaml`**

Postgres env comes from Secret `db` via `envFrom` (it ignores `DATABASE_URL`). `serviceName: db`, Service `clusterIP: None`.

- [ ] **Step 4: Render check**

Run: `kubectl kustomize k8s`. Expected: StatefulSet and Service, both with `namespace: invoice`.

- [ ] **Step 5: Create namespace and secret, apply, wait**

```powershell
kubectl create namespace invoice
kubectl -n invoice create secret generic db --from-literal=POSTGRES_USER=invoice --from-literal=POSTGRES_PASSWORD=invoice --from-literal=POSTGRES_DB=invoice --from-literal=DATABASE_URL=postgresql://invoice:invoice@db:5432/invoice
kubectl apply -k k8s
kubectl -n invoice rollout status statefulset/db --timeout=120s
kubectl -n invoice exec db-0 -- pg_isready -U invoice -d invoice
```
Expected: rollout complete; `accepting connections`; `kubectl -n invoice get pvc` shows one `Bound` claim.

- [ ] **Step 6: Commit**

`git add k8s && git commit -m "feat: run Postgres as a StatefulSet on kind"`

---

### Task 2: erp, web and worker

**Files:**
- Create: `k8s/erp.yaml`, `k8s/web.yaml`, `k8s/worker.yaml`
- Modify: `k8s/kustomization.yaml` (add the three files)

**Interfaces:**
- Consumes: Service `db`, Secret `db` (Task 1).
- Produces: Services `erp:8001`, `web:8000`; Secrets `anthropic`; ConfigMap `suppliers`; Deployments `erp`, `web`, `worker`.

- [ ] **Step 1: Build and load the image**

Run: `docker build -t jp-invoice-pipeline:latest .` then `kind load docker-image jp-invoice-pipeline:latest --name invoice`. Expected: `Image ... loaded` (no error).

- [ ] **Step 2: Write the three manifests** per Global Constraints (env, command, probes, initContainer, resources, `imagePullPolicy: Never`).

- [ ] **Step 3: Apply before creating `anthropic`/`suppliers` (Review Focus 1, 4)**

Run: `kubectl apply -k k8s`, then `kubectl -n invoice get pods`. Expected: worker `CreateContainerConfigError`, erp `ContainerCreating`.

- [ ] **Step 4: Create them and wait for recovery**

```powershell
kubectl -n invoice create secret generic anthropic --from-env-file=.env
kubectl -n invoice create configmap suppliers --from-file=suppliers.json=data/synth/suppliers.json
kubectl -n invoice wait --for=condition=Available deploy --all --timeout=180s
```
Expected: all three `condition met` without re-applying.

- [ ] **Step 5: Smoke through port-forward**

Run (Bash, background port-forward): `kubectl -n invoice port-forward svc/web 18000:8000 &` and `kubectl -n invoice port-forward svc/erp 18001:8001 &`, then `curl -fsS -o /dev/null -w "%{http_code}\n" localhost:18000/` and `curl -fsS localhost:18001/openapi.json`. Expected: `200`; ERP OpenAPI JSON.

- [ ] **Step 6: One real document end to end (ask the user first: ~$0.0003 on Haiku)**

Upload one PDF from `data/synth` in the browser at `http://localhost:18000`. Expected: within ~30 s it reaches `registered` with an `ERP-` id (`kubectl -n invoice logs deploy/worker` shows `processed 1`).

Done 2026-12-11 on Docker Desktop Kubernetes (kubeadm, fresh cluster), following the README steps as written. `inv-0000.pdf` was uploaded through the port-forward and reached `registered` as `ERP-000001`. The extraction came from claude-haiku-5-5 with 1231 input and 238 output tokens, about $0.00024. The worker logged `processed 1`. Afterwards the namespace was deleted.

- [ ] **Step 7: Data survives a db restart (Review Focus 3)**

Run: `kubectl -n invoice delete pod db-0`, `kubectl -n invoice rollout status statefulset/db`, restart the web port-forward, reload `/`. Expected: the document from Step 6 is still listed.

- [ ] **Step 8: Commit**

`git add k8s && git commit -m "feat: run erp, web and worker on kind with readiness probes and DB wait"`

---

### Task 3: CI smoke job on kind

**Files:**
- Modify: `.github/workflows/ci.yml` (new job `k8s`; keep `test` and `build`)

**Interfaces:**
- Consumes: everything in `k8s/` (Tasks 1–2).

- [ ] **Step 1: Add job `k8s`** (`runs-on: ubuntu-latest`), steps in this order:
  1. `actions/checkout@v4`
  2. `helm/kind-action` with `cluster_name: invoice`, `config: k8s/kind-config.yaml`, and `version:` set to the same kind version as local (check the action's current major on its README)
  3. `docker build -t jp-invoice-pipeline:latest .` and `kind load docker-image jp-invoice-pipeline:latest --name invoice`
  4. Create namespace, Secret `db` (same literals as Task 1), Secret `anthropic` with `--from-literal=ANTHROPIC_API_KEY=dummy-ci-key` (comment: the smoke test never extracts), ConfigMap `suppliers` from a file containing `[]`
  5. `kubectl apply -k k8s`, `rollout status statefulset/db --timeout=180s`, `wait --for=condition=Available deploy --all --timeout=180s`
  6. Background `port-forward svc/web 18000:8000`, retry `curl -fsS localhost:18000/` up to 10 times
  7. `if: failure()`: `kubectl -n invoice get pods -o wide`, `describe pods`, `logs --all-containers -l app` for debugging

- [ ] **Step 2: Lint locally**

Run: `kubectl kustomize k8s > $null` (PowerShell) and check the workflow YAML parses: `uv run python -c "import yaml,sys; yaml.safe_load(open('.github/workflows/ci.yml'))"` (if PyYAML is not installed, skip and rely on the CI run). Expected: no error.

- [ ] **Step 3: Commit**

`git add .github/workflows/ci.yml && git commit -m "ci: deploy to kind and smoke-test the review UI"`

The job is proven only after the user approves a push of `day6`; ask then, and fix forward on failure.

---

### Task 4: README

**Files:**
- Modify: `README.md` (new section "Run on Kubernetes (kind)" after "Run everything with Docker"; one line in the status/intro; Known limitations)

- [ ] **Step 1: Write the section**: prerequisites (kind, kubectl), the command sequence from Tasks 1–2 in order (create cluster with `--config k8s/kind-config.yaml` → build/load → namespace → secrets/configmap → apply → wait → port-forward), the rebuild loop (`kind load` + `kubectl -n invoice rollout restart deploy`), teardown (`kind delete cluster --name invoice`), and a 4-row table mapping each Compose service to its Kubernetes object. Under 40 lines.

- [ ] **Step 2: Known limitations**: add "Kubernetes manifests target a local kind cluster: single Postgres replica, no Ingress, no NetworkPolicy."

- [ ] **Step 3: Check commands**: copy each command from the README into a fresh shell against a deleted-and-recreated cluster. Expected: `wait` reports all deployments available and `/` loads.

- [ ] **Step 4: Commit**

`git add README.md && git commit -m "docs: add Kubernetes (kind) instructions"`
