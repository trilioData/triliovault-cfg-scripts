# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Purpose

This directory contains the OpenShift user workload monitoring stack for TrilioVault on RHOSO 18. It deploys three Prometheus exporters into the `trilio-monitoring` namespace and Grafana into `openshift-user-workload-monitoring` to expose TrilioVault backup/restore, RabbitMQ, and pod-health metrics via three dashboards: **Trilio Openstack Backup Monitor**, **Trilio RabbitMQ Queue Monitoring**, and **TrilioVault Pod Health Overview** (the "Improved" dashboard set).

## Namespace split (important)

**Exporters live in `trilio-monitoring`** — not `openshift-user-workload-monitoring`. OpenShift's user workload Prometheus uses a `serviceMonitorNamespaceSelector` that excludes namespaces with `openshift.io/cluster-monitoring: "true"`. Because `openshift-user-workload-monitoring` carries that label, any ServiceMonitor placed there is silently ignored. The `trilio-monitoring` namespace does not have that label and is correctly watched.

**Grafana stays in `openshift-user-workload-monitoring`** — it is monitoring infrastructure, not a user workload.

## Architecture

```
Prometheus (OpenShift UWM) ──scrapes──> kube-state-metrics   [trilio-monitoring:8080]
                           ──scrapes──> openstack-exporter    [trilio-monitoring:9180]
                           ──scrapes──> sql-exporter          [trilio-monitoring:9399]
                           ──scrapes──> rabbitmq-exporter     [trilio-monitoring:9419]
Grafana ──queries──> Thanos Querier ──reads──> Prometheus
rabbitmq-exporter ──polls──> RabbitMQ management API (port 15671 HTTPS) in trilio-openstack namespace
```

### Components

| Directory | Exporter | Metrics |
|-----------|----------|---------|
| `kube-state-metrics/` | `registry.k8s.io/kube-state-metrics:v2.18.0` | Kubernetes resource state (feeds Pod Health Overview) |
| `openstack_exporter/` | `ghcr.io/openstack-exporter/openstack-exporter:latest` | OpenStack infrastructure (feeds Backup Monitor) |
| `sql_exporter/` | `docker.io/burningalchemist/sql_exporter:latest` | workloadmgr MySQL DB (feeds Backup Monitor) |
| `rabbitmq_exporter/` | `docker.io/kbudde/rabbitmq-exporter:latest` | RabbitMQ queue metrics (feeds RabbitMQ Queue Monitoring) |
| `grafana/` | Integreatly Grafana Operator v12.1.0 | Dashboards + datasource |

### SQL Exporter Metrics

Per-operation metrics share one status classification: `successful` = available/mounted/mounting/unmounting, `failed` = error, `cancelled` = cancelled, `running` = anything else except deleted/deleting. Epoch values are computed with `TIMESTAMPDIFF(SECOND, '1970-01-01', col)` because workloadmgr DATETIMEs are UTC and `UNIX_TIMESTAMP(col)` would apply the DB session time zone. `error_msg` / `warning_msg` labels are capped at 512 characters (the column allows 4096): longer messages are mostly shell commands (e.g. the nbdkit restore error) that made table rows unreadably tall, and long label values bloat Prometheus.

The `sql_exporter/sql-exporter-config.yaml` defines the `mysql_workloads` collector, querying the `workloadmgr` database for:
- `mysql_trilio_snapshots_info` — snapshot counts by project/status (successful, failed, running)
- `mysql_trilio_restore_info` — restore counts by project/status
- `mysql_trilio_backup_size_info` — backup size in GB by project
- `mysql_trilio_restore_size_info` — logical (restore) size in GB by project; same underlying `snapshots.restore_size` column the `mysql_trilio_backup_size_info` query already selects as `total_restore_size` but never exposed as a metric value, so it's split into its own metric rather than added as a second `values` column (which would require `value_label` and silently change what `sum(mysql_trilio_backup_size_info)` returns for every existing panel)
- `mysql_trilio_snapshots_status` — per-snapshot detail with workload/snapshot IDs
- `mysql_trilio_snapshot_last_updated` — one series per (not deleted) snapshot; value = finish time in **ms** (now() while running) so panels filter on `>= $__from <= $__to`. Labels carry `WorkloadName`, `snapshot_type`, `host`, `status`, `error_msg`, `warning_msg`. This is the backbone of almost every Backup Monitor panel
- `mysql_trilio_restore_last_updated` — the same for restores (`restore_type`, `host`, `error_msg`, `warning_msg`)
- `trilio_snapshot_duration_seconds` / `trilio_restore_duration_seconds` — per-operation `time_taken` (elapsed so far while running); minimal labels, joined to the `*_last_updated` series on `SnapshotID` / `RestoreID`
- `trilio_snapshot_data_size_bytes` — bytes each snapshot wrote to the backup target (`snapshots.size`)
- `trilio_snapshot_progress_percent` / `trilio_restore_progress_percent` — in-progress operations only; value = `progress_percent`, labels `raw_status` and `progress_msg` (only the **last line** of workloadmgr's cumulative, newline-separated progress log)
- `trilio_workload_last_success_timestamp` — per live workload, unix **seconds** of its last successful snapshot (0 = never); `time() - value` is the workload's RPO. Also carries the workload `Status`, its `backup_target` (from `workload_metadata.backup_target_types`) and `schedule` = enabled/disabled/unknown. `workloads.jobschedule` is a protocol-0 pickle; its `enabled` key is always serialised as `Venabled\np<memo>\nI01` (or `I00`), so a SQL `REGEXP` reads it without unpickling. RPO breaches (dashboard and alert) only count `schedule="enabled"` workloads; unscheduled workloads are reported separately
- `trilio_workload_last_snapshot_info` — the latest snapshot of each live workload (status + error message), value = its start time in seconds
- `trilio_protected_vm_info` — one series per (VM, workload); the dashboard lists unprotected instances as `openstack_nova_server_status unless on(id)` this metric
- `trilio_snapshot_daily_total` / `trilio_restore_daily_total` — finished operations per project, **UTC day** (`day` label, `YYYY-MM-DD`), status (and snapshot type) over the last 35 days, **including since-deleted rows**. workloadmgr soft-deletes snapshots (`status='deleted'`, `deleted=1`) and keeps `error_msg`, `finished_at`, `time_taken` and `size`, so a deleted row with an empty `error_msg` was a successful run. Without this, retention prunes most history (on the Kolla lab, 36 retained vs 231 run in 35 days) and per-day trends shrink to the retained snapshots
- `trilio_snapshot_daily_duration_seconds_sum` / `trilio_snapshot_daily_bytes_sum` — per day and type, successful snapshots only; average duration = sum / `trilio_snapshot_daily_total{status="successful"}`
- `trilio_workload_snapshot_duration_seconds{stat="last"|"baseline"}` — per workload and type: the last successful run and the average of the 10 successful runs before it (pruned included, only when at least 3); drives the duration-regression column and `TrilioSnapshotDurationRegression`. Uses sql_exporter `value_label: stat` to emit both values from one query
- `trilio_workload_typical_interval_seconds` — a workload's observed cadence: average gap between its last 11 successful snapshots (at least 4). The dashboard's LATE state and `TrilioWorkloadBackupLate` use `2 x interval + 15m`, which catches a stopped hourly schedule hours before a 24h RPO breach, without parsing the jobschedule pickle's hourly/daily/weekly policy
- `trilio_snapshot_phase_seconds_avg{phase}` — average seconds per workloadmgr phase (`Quiescing instances`, `Creating disk snapshots`, `Calculating snapshot size`, `Transferring data`, `Committing disk changes`) per workload and type, parsed from the per-VM `snapshot_vm_metadata` key `progress_tasks` (a JSON timeline with `started_at`/`finished_at` per phase). Read with `JSON_EXTRACT` over an index list, not `JSON_TABLE` (needs MariaDB 10.6+; the RHOSO Galera may be older). Separates throughput-bound backups (Transferring data) from backup-target-bound ones (Committing disk changes = merging into the image chain on the target)
- `trilio_history_day_start_ms` — start of each history day in ms; dashboard history panels filter with `... and on(day) (trilio_history_day_start_ms >= $__from - 86399999 <= $__to)` because a `day` label cannot be compared to the time range directly
- `trilio_backup_target_info` — backup target types → target (kind, export, online/offline, default)
- `trilio_wlm_service_heartbeat_age_seconds` — seconds since each workloadmgr service updated `services.updated_at`; > 60s (`service_down_time`) means workloadmgr itself treats it as down
- `openstack_protected_vm` — count of unique VMs in active workloads per project
- `openstack_protected_vm_total` — true global `COUNT(DISTINCT vm_id)` across all projects, avoiding the double-count `sum(openstack_protected_vm)` is susceptible to when a VM's `workload_vms` rows span more than one project; not yet wired to a dashboard panel
- `trilio_allowed_quota_value` / `trilio_quota_high_watermark` — quota tracking
- `trilio_workload_info` / `trilio_workload_vm_info` — full workload metadata
- `trilio_volume_backup_plan_info` / `trilio_volume_backup_plan_volume_info` — Volume Backup Plan metadata and the volumes each plan covers (its own `volume_backup_plan`/`volumes`/`volume_backup`/`volume_restore` tables, not a variant of the instance-workload schema), mirroring `trilio_workload_info`/`trilio_workload_vm_info`
- `mysql_trilio_volume_backup_info` / `mysql_trilio_volume_restore_info` — Volume Backup Plan backup/restore counts by project/status, mirroring `mysql_trilio_snapshots_info`/`mysql_trilio_restore_info`
- `mysql_trilio_volume_backup_last_updated` / `mysql_trilio_volume_restore_last_updated` — per-backup/per-restore last-status-change timestamp for Volume Backup Plans, mirroring `mysql_trilio_snapshot_last_updated`/`mysql_trilio_restore_last_updated`; `error_msg`/`warning_msg` are `LEFT(..., 512)`-capped the same way, since `volume_backup`/`volume_restore` allow the same 4096-char columns. Powers the "Failed volume backups"/"Failed volume restores" tables
- `mysql_trilio_volume_backup_size_info` / `mysql_trilio_volume_restore_size_info` — Volume Backup Plan backup/restore size in GB by project
- `mysql_trilio_volume_backup_plan_staleness_hours` — hours since the last successful backup for each active Volume Backup Plan (since creation if never successful)
  - Deliberately **not** ported from the pre-merge branch: `mysql_trilio_workload_backup_staleness_hours` (one Prometheus series + one SQL query per active workload, purely redundant with the already-exported `trilio_workload_last_success_timestamp`, which the richer "Workload protection status" panel already derives RPO/staleness from via PromQL) and `mysql_trilio_running_job_age_minutes` (a generic cross-feature stuck-job metric, out of Volume Backup Plan scope and overlapping with the existing `TrilioSnapshotHung`/`TrilioRestoreHung` alert logic). Skipping both avoided adding SQL queries and Prometheus series that duplicate data already being collected
  - Quota types (`project_quota_types`) are generic across both features — no separate Volume Backup Plan quota metric was needed; the existing "Trilio quota usage" table already covers it

## Deployment Order & Prerequisites

### 1. Enable user workload monitoring (once per cluster)
```bash
oc apply -f cm-cluster-monitoring-config.yaml
```

### 2. kube-state-metrics
```bash
cd kube-state-metrics/
bash deploy.sh
```
The script validates the namespace and ServiceMonitor CRD before applying manifests and waits for rollout.

### 3. openstack-exporter

Create the Keystone CA secret first (reads from `combined-ca-bundle` secret in `openstack` namespace):
```bash
cd openstack_exporter/
bash create_keystone_cacert_secret.sh
```

Substitute environment variables in the clouds ConfigMap, then apply:
```bash
oc apply -f openstack-exporter-clouds-cm.yaml
oc apply -f openstack-exporter-deployment.yaml
oc apply -f openstack-exporter-service.yaml
oc apply -f openstack-exporter-servicemonitor.yaml
oc apply -f openstack-exporter-route.yaml
```

The `openstack-exporter-clouds-cm.yaml` uses `${VAR}` placeholders — substitute before applying:
`OPENSTACK_KEYSTONE_AUTH_URL`, `OPENSTACK_ADMIN_USER_NAME`, `OPENSTACK_ADMIN_USER_PASSWORD`, `OPENSTACK_PROJECT_NAME`, `OPENSTACK_USER_DOMAIN_NAME`, `OPENSTACK_PROJECT_DOMAIN_NAME`

### 4. sql-exporter

Create the DSN secret (must match format `mysql://USER:PASSWORD@HOST:3306/workloadmgr`):
```bash
oc create secret generic sql-exporter-secret \
  --from-literal=dsn='mysql://USER:PASSWORD@HOST:3306/workloadmgr' \
  -n trilio-monitoring
```

Then apply:
```bash
cd sql_exporter/
oc apply -f sql-exporter-config.yaml
oc apply -f sql-exporter-deployment.yaml
oc apply -f sql-exporter-service.yaml
oc apply -f sql-exporter-servicemonitor.yaml
oc apply -f sql-exporter-route.yaml
```

### 5. rabbitmq-exporter

The exporter connects to the RabbitMQ management API (port 15671 HTTPS) and scrapes queue/exchange metrics filtered to the `workloadmgr` and `dmapi` vhosts.

#### Vhost → node-type mapping

| RabbitMQ vhost | Trilio components | Node type |
|----------------|-------------------|-----------|
| `workloadmgr`  | wlm-api, wlm-workloads, wlm-cron, wlm-scheduler | Controller |
| `dmapi`        | datamover, trilio-dms (per compute FQDN) | Compute |

Both vhosts live in the **same** central `trilio-rabbitmq-cluster`. A single exporter instance covers both, and the Grafana dashboard splits them into dedicated **Controller Node** and **Compute Node** sections automatically.

The management API user must have the `monitoring` or `administrator` tag. In RHOSO 18 retrieve the default admin credentials with:
```bash
oc get secret trilio-rabbitmq-cluster-default-user -n trilio-openstack -o yaml
```

**To freshly install:**
```bash
cd rabbitmq_exporter/
export RABBITMQ_HOST="trilio-rabbitmq-cluster.trilio-openstack.svc"
export RABBITMQ_MONITORING_USER="<management-user>"
export RABBITMQ_MONITORING_PASSWORD="<management-password>"
envsubst < rabbitmq-exporter-secret.yaml | oc apply -f -
bash deploy.sh
```

Apply the Grafana dashboard CR after the exporter is running:
```bash
oc apply -f grafana/grafana-trilio-rabbitmq-dashboard.yaml
```

#### Multi-instance deployment (optional — only needed for separate RabbitMQ clusters)

If a future deployment has a dedicated RabbitMQ cluster per compute node (rather than the shared central cluster), deploy one exporter per cluster. The single `ServiceMonitor` already selects all of them via `app: rabbitmq-exporter`. Each instance is distinguished in Prometheus by the `rabbitmq-exporter-instance` label set on the Service and Pod, which the `ServiceMonitor` relabels into the `instance` metric label. The dashboard **Exporter Instance** variable then lets you filter by instance.

Steps to add a second instance (e.g. for `compute-0`):
1. Copy `rabbitmq-exporter-secret.yaml` → `rabbitmq-exporter-secret-compute-0.yaml`; update `RABBIT_URL`.
2. Copy `rabbitmq-exporter-deployment.yaml` → `rabbitmq-exporter-deployment-compute-0.yaml`; set:
   - `metadata.name: rabbitmq-exporter-compute-0`
   - pod label `rabbitmq-exporter-instance: compute-0`
3. Copy `rabbitmq-exporter-service.yaml` → `rabbitmq-exporter-service-compute-0.yaml`; set:
   - `metadata.name: rabbitmq-exporter-compute-0`
   - `labels.rabbitmq-exporter-instance: compute-0`
4. Apply both new manifests — the existing `ServiceMonitor` picks them up automatically.

**Note**: If a NetworkPolicy in the `trilio-openstack` namespace blocks ingress, add an ingress rule allowing TCP 15671 before deploying.

### 6. Alerts (PrometheusRule)

```bash
oc apply -f alerts/trilio-backup-alerts.yaml
```
14 rules in three groups: failed snapshot/restore (one alert per operation, active for 1h, carries `error_msg`), success rate < 90% per project over 24h, hung (> 6h) or stalled (no progress change in 2h) jobs, a full/incremental run taking more than 2x its workload baseline, a scheduled workload behind 2x its usual backup interval, RPO breach / never backed up (scheduled workloads only), storage quota > 90%, WLM service heartbeat > 120s, backup target offline, and sql-exporter down (which otherwise silences every other Trilio alert). The dashboard's **Firing Trilio alerts** panel reads `ALERTS{alertname=~"Trilio.+"}`, so it stays empty until the rule is applied.

`alerts/trilio-backup-alerts-test.yaml` holds `promtool test rules` unit tests for the firing / not-firing / resolve paths (instructions in its header). Run them after any rule change; promtool needs the plain rule groups, not the PrometheusRule object. `TrilioSnapshotNoProgress` uses `changes(max by (ProjectID, SnapshotID) (...)[2h:5m])` because `progress_msg` is a label, so each new progress step is a new series and a plain `changes()` would never see a change.

```bash
oc apply -f alerts/trilio-quota-alerts.yaml
```
Two broader quota rules (`TrilioQuotaApproachingLimit` at 80%, `TrilioQuotaBreached` at 100%) that cover **every** `project_quota_types` entry (Workloads, Snapshots, VMs, Volumes, Storage — both instance-workload and Volume Backup Plan usage share the same `Storage` quota type) via `trilio_quota_high_watermark` / `trilio_allowed_quota_value`. This is complementary, not redundant, with `TrilioQuotaNearlyExhausted` in `trilio-backup-alerts.yaml`: that one is Storage-only, single-tier (90%), computed straight from `mysql_trilio_backup_size_info` instead of the watermark metric. Kept both rather than merging them to avoid touching already-reviewed alert logic for a change outside Volume Backup Plan scope.

### 7. Grafana

Create the credentials secret (base64-encode the values):
```bash
oc apply -f grafana/grafana-secret-creds_original.yaml  # after substituting base64 values
oc apply -f grafana/grafana-instance.yaml
oc apply -f grafana/grafana-datasource.yaml
```

#### Grafana Dashboards

**Trilio Openstack Backup Monitor design** (`TrilioGrafanaDashboard.json`, uid `T4O`): a single scope-aware dashboard, not separate project and cloud sections. The `project` variable is multi-select with **All = the whole cloud** (`allValue: .*`, so projects deleted from Keystone that still own workloads are included), and every query filters on `ProjectID=~"$project"`. Sections: SLA tiles (labels inside the tile: a w=3 panel title truncates) → firing Trilio alerts → activity & performance (status donuts, snapshots per day, per-snapshot duration/size scatter, duration by workload) → failures (top failure reasons grouped by `error_msg`, failed snapshot/restore tables, warnings) → in progress → workload RPO & coverage → **Volume Backup Plan protection & activity** (status donuts, plan/size stats, failed volume backup/restore tables, staleness table — same project-scope-aware pattern as the rest of the dashboard, built directly from the Volume Backup Plan metrics above) → per-project summary → capacity & quotas (quota table: used, allowed, high watermark, %) → platform health (WLM heartbeats, exporter scrape state) → status-filtered drill-down lists. Things that are easy to break when editing it:
- Panels use the `${datasource}` variable, never a hard-coded datasource uid (the RHOSO GrafanaDatasource uid is generated per install).
- Trend panels (**Snapshots per day**, **Daily success rate**, **Average snapshot duration per day**, **Data written per day**) are instant queries over the day-aggregated history metrics; the `day` label is converted to a time field client-side (`convertFieldType` with `dateFormat: YYYY-MM-DD`). The duration scatter plots individual retained snapshots the same way. Do not turn these into range queries: OpenShift UWM Prometheus keeps only 24h by default, so a range query cannot show a 7/30-day trend. **Concurrent operations** is the one deliberate range query (recent load only); it falls back to `0 * max(up{job="sql-exporter"} == 1)` rather than `vector(0)` so it does not draw zeros for periods Prometheus has no data for.
- Project names come from joining `openstack_identity_project_info` on `ProjectID` (`... * on(ProjectID) group_left(project) ... or on(ProjectID) label_replace(..., "project", "$1", "ProjectID", ...)`); the `or` branch keeps rows for projects Keystone no longer knows, labelled with their ID.
- Tables use `max by (<explicit labels>)` so OpenShift's extra target labels (`namespace`, `pod`, `service`, `endpoint`, `prometheus` ...) never show up as columns.
- Tiles and donut slices link to the drill-down tables with `viewPanel=panel-<id>` — panel ids are referenced from links, so renumbering panels breaks the links.
- Grafana 12 tables grow the **whole row** when any column wraps text: only the failure tables wrap `error_msg`; the drill-down lists keep messages on one line (hover → inspect for full text).
- `label_replace` on `error_msg` must use `(?s)(.*)`: RE2's `.` does not match newlines and the label is silently left unset.
- Storage quota (`trilio_allowed_quota_value{QuotaName="Storage"}`) is in **GiB**, the same unit as `mysql_trilio_backup_size_info`.

Each dashboard is stored as a JSON file and loaded via a ConfigMap + GrafanaDashboard CR pair.

**Trilio Backup/Restore Dashboard** (SQL exporter + openstack-exporter metrics; ~180 KB, so use `oc create configmap` or `oc create configmap --dry-run=client -o yaml | oc replace -f -` — `oc apply` stores a copy in the 256 KB `last-applied-configuration` annotation):
```bash
oc create configmap trilio-backup-dashboard \
  --from-file=dashboard.json=grafana/TrilioGrafanaDashboard.json \
  -n openshift-user-workload-monitoring
oc apply -f grafana/grafana-trilio-backup-dashboard.yaml
```

**Trilio RabbitMQ Dashboard** (rabbitmq-exporter metrics):
```bash
oc create configmap trilio-rabbitmq-dashboard \
  --from-file=dashboard.json=grafana/TrilioRabbitMQDashboard.json \
  -n openshift-user-workload-monitoring
oc apply -f grafana/grafana-trilio-rabbitmq-dashboard.yaml
```

**TrilioVault Pod Health Overview Dashboard** (kube-state-metrics — pod/container health):
```bash
oc create configmap trilio-pod-health-dashboard \
  --from-file=dashboard.json=grafana/TrilioPodsHealthDashboard.json \
  -n openshift-user-workload-monitoring
oc apply -f grafana/grafana-trilio-pod-health-dashboard.yaml
```

The Pod Health Overview dashboard requires kube-state-metrics to be running (step 2 above). It monitors all pods matching `triliovault-.*` in the selected namespace and shows:
- Pod phase stat tiles (Running / Pending / Failed / CrashLoopBackOff / Pods With Restarts / Deployments Ready)
- Pod status table (all states) and phase distribution pie chart
- CrashLoopBackOff / waiting-pod detail table
- Pod status and container restart trends over time
- Deployment health and container restart-count tables
- Container CPU/memory requests-vs-limits table
- Controller-node pod CPU, memory, and network I/O time series
- Failed-pod list (dedicated row)
- Compute-node container inventory and state stat tiles (Running / Exited / Stopped / Other)

The `PROMETHEUS_TOKEN` in the Grafana secret must be a valid bearer token with access to the Thanos Querier.

## Key Conventions

- **Namespace split**: exporters (`kube-state-metrics`, `openstack_exporter`, `sql_exporter`, `rabbitmq_exporter`) land in `trilio-monitoring`; Grafana and its dashboards land in `openshift-user-workload-monitoring`. Never apply a ServiceMonitor to `openshift-user-workload-monitoring` — see "Namespace split" above for why it would be silently ignored.
- **Secrets are not checked in**: `grafana-secret-creds_original.yaml` is a template; actual credentials must be base64-encoded before applying.
- **sql-exporter DSN**: `sql-exporter-config.yaml`'s `target.data_source_name` reads `${DSN}` from the `sql-exporter-secret` Secret's `dsn` key (see step 4) — the DSN itself, not individual user/password/host vars, is substituted at the container env level.
- **openstack-exporter clouds.yaml**: Uses `${VAR}` shell-style placeholders that must be substituted with `envsubst` or manually before `oc apply`.
- **ServiceMonitor scrape interval**: All exporters use 30s. Changing this also requires updating Prometheus retention or alerting rules if any exist.
- **rabbitmq-exporter vhost filter**: `INCLUDE_VHOST=^(workloadmgr|dmapi)$` anchors the regex so only Trilio vhosts are scraped. Adjust if vhost names change.
- **rabbitmq-exporter credentials**: The secret is not checked in with real values. Use `envsubst < rabbitmq-exporter-secret.yaml | oc apply -f -` to inject credentials at deploy time.
