# Changelog

This file helps users learn about what is new in a release of ACS Must-Gather.

Put an entry in this file if your change is user-visible and you consider it _particularly noteworthy_. Especially:
- Any changes that introduce a deprecation in functionality, OR
- Obscure side-effects that are not obviously apparent based on the PR associated with the changes.

ACS Must-Gather is a must-gather image for collecting diagnostic information from
Red Hat Advanced Cluster Security (RHACS / StackRox) deployments on OpenShift
clusters. It collects three complementary layers of data: **acs-must-gather**
(platform-specific cluster data), **acs-diagnostic-bundle** (the full
`roxctl central debug download-diagnostics` bundle), and **acs-debug-dump**
(Central's `roxctl central debug dump`, including a 30-second CPU profile).

## [1.10.3] - 2026-12-14

### Added

- `acs-analyze` (analyzer-only; host-side tooling, **no image change**): two new
  checks that make the tool self-diagnose the two failure modes seen in a recent
  support case.
  - **"Central API reachability"** — detects when the must-gather could not reach
    Central during collection. It looks at the core Central endpoints
    (`/v1/metadata`, `/v1/clusters`, `/v1/database/status`,
    `/v1/centralhealth/upgradestatus`) plus the roxctl diagnostic bundle and debug
    dump, treating a `.error` breadcrumb or an empty stub as a failure. If all core
    endpoints failed it **FAILs** (the bundle is missing all Central-side data); a
    partial failure **WARNs**. It classifies `HTTP 000` as a timeout/transport
    failure (network path / port-forward / air-gapped egress) rather than an auth
    rejection, and recommends re-collecting with the latest tool and
    `ROX_API_TOKEN`. This turns a pile of empty files into one actionable finding.
  - **"Report config posture"** — audits vulnerability report *configurations* for
    scope that produces oversized / silently-truncated CSV exports: no Collection
    scope (spans every namespace, platform included), all severities, and
    non-fixable CVEs included. WARNs when any configuration is at risk and
    suggests scoping to a Collection of app namespaces + Fixable + severity ≥
    Important, split per cluster. The config-side companion to the
    1,000,000-row export cap check. (Replaces the previous informational report
    count in the integration-health check.)

## [1.10.2] - 2026-12-14

### Added

- `acs-analyze` (analyzer-only; host-side tooling, **no image change**): new
  **"Vuln report posture"** check that gives the report-shaped view of the vuln
  data a "why does my vulnerability report have a million rows?" support case
  needs. From the opt-in `vuln-report/` export it counts the
  `cluster × namespace × deployment × image × component × CVE` rows a CSV export
  would produce, the distinct CVEs behind them (the inflation factor), the share
  in platform/infra namespaces (OpenShift/Kubernetes/ODF — Red Hat's to patch,
  not the customer's), the fixable percentage, the severity split, and the
  actionable subset (app namespaces + fixable + Critical/Important). It WARNs
  when the data is at/over the 1,000,000-row export cap (so CSV reports come back
  silently **truncated**), approaching it, or dominated by platform namespaces,
  and suggests scoping reports to a Collection of app namespaces + Fixable +
  severity ≥ Important, split per cluster. Suppressed (snoozed) CVEs are excluded,
  matching report behavior.

## [1.10.1] - 2026-12-14

### Fixed

- `acs-analyze` (analyzer-only; host-side tooling, **no image change**): the Sensor
  connectivity check no longer FAILs on **historical** connection errors when the
  secured cluster is connected now. It cross-checks Central's live view
  (`central-clusters.json` `sensorHealthStatus`): if Central currently reports the
  cluster(s) HEALTHY (and none unhealthy), stale markers (e.g. a Central restart
  days earlier) are reported as WARN with a "historical" note instead of FAIL.
  FAIL is preserved when current health cannot be confirmed (central-clusters.json
  missing) or any cluster is unhealthy.

## [1.10.0] - 2026-12-14

### Added Features

- New advanced collectors (default on) that close coverage gaps against current
  StackRox `master`:
  - `compliance/` — compliance triage from both sides. Central's v2 compliance
    API (`/v2/compliance/integrations` for **Compliance Operator integration
    health per secured cluster**, plus scan configurations, overall stats, and
    a capped scan-results snapshot) and the
    `openshift-compliance` namespace itself (operator pod logs/events via
    `oc adm inspect`, the `compliance.openshift.io` config/status CRs, a
    check-result rollup by status with the failing checks listed, and
    profile/rule catalog counts). The operator namespace is overridable with
    `COMPLIANCE_OPERATOR_NS`.
  - `integrations/` — integration health (`/v1/integrationhealth/*` for image
    registries, notifiers, external backups, vulnerability definitions,
    declarative config), discovered clusters, delegated registry config,
    vulnerability **report configurations** (`/v2/reports/configurations` +
    node reports), and vulnerability **exceptions**
    (`/v2/vulnerability-exceptions`). Only health and configuration metadata is
    requested; integration credentials are never collected.
- `acs-analyze` checks for Compliance Operator integration health / failing
  compliance checks (`check_compliance`) and integration health / report configs
  / CVE exceptions (`check_integrations`).

### Technical Changes

- Image version bumped to **1.10.0**.
- New toggles: `GATHER_ADV_COMPLIANCE`, `GATHER_ADV_INTEGRATIONS`,
  `ADV_COMPLIANCE_TIMEOUT`, `ADV_COMPLIANCE_RESULT_LIMIT`, `COMPLIANCE_OPERATOR_NS`,
  `ADV_INTEGRATIONS_TIMEOUT`.

## [1.9.0] - 2026-12-02

### Added Features

- RHACS **5.0** advanced collectors (default on unless noted):
  - `feature-flags/` — `GET /v1/featureflags` plus Central/Sensor/Matcher env and
    Central/SecuredCluster CR excerpts for VM / FAM / KEV / Scanner V4.
  - `virtual-machines/` — VSOCK RBAC, KubeVirt/HCO samples, Sensor VMScraper log
    markers, capped `/v2/virtualmachines` APIs, and an in-guest `roxagent`
    checklist (guest journals are not reachable from must-gather).
  - `file-activity/` — SecuredCluster FAM mode, Collector `fact` sidecar /
    `fact-config`, FAM policies, and capped `FILE_ACCESS` alerts.
  - `kev/` — capped `CISA KEV:true` search plus Matcher env/log evidence
    (full fleet CVE export with KEV columns remains opt-in via
    `GATHER_ADV_VULN_REPORT`).
- `gather_central` now inspects `deployment/central-worker` and
  `service/central-ocp` (plus public `central-ocp-tls` metadata).
- Scanner V4 collector records **V4-only posture** (legacy scanner residue) and
  Matcher OSV/VEX / CISA KEV feed env.
- `acs-analyze` checks for feature flags, virtual machines, file activity,
  CISA KEV, and Scanner V4-only residue.

### Technical Changes

- Image version bumped to **1.9.0**; VERSIONING matrix adds RHACS **5.0**.
- CI keeps Python **3.9** on `ubuntu-22.04` (not available on current
  `ubuntu-latest`) alongside **3.12 / 3.13**.

## [1.8.2] - 2026-09-18

### Fixed

- Collector toggles can now be set through `oc adm must-gather`. The entrypoint
  is now exec-form and `gather` accepts trailing `KEY=VALUE` arguments and
  exports them, so options like the opt-in vuln-report can be enabled with
  `-- /usr/bin/gather GATHER_ADV_VULN_REPORT=true`. Previously the shell-form
  entrypoint silently dropped any appended command/arguments, leaving no
  supported way to flip a toggle at collection time.

## [1.8.1] - 2026-09-18

### Security

- When `GATHER_ADV_VULN_REPORT=true`, container env **values** in
  `vuln-mgmt-workloads.json` are redacted to `<redacted>` (keys and
  `envVarSource` retained). If scrubbing fails, the raw export is removed
  rather than shipped (`scrub_vuln_workloads_env`).

## [1.8.0] - 2026-09-16

### Added Features

- `ROX_API_TOKEN` bearer-token authentication for Central API collectors
  (preferred over reading the admin password secret).
- Integration tests with recorded Central API fixtures (`make test-integration`).
- `scripts/check-no-bundles.sh` and CI job to block committed must-gather
  output paths.
- gitleaks secret scanning in CI.
- [VERSIONING.md](VERSIONING.md) documenting RHACS minor-version tags and
  distribution status (community tooling, not `registry.redhat.io`).

### Changed Defaults

- `GATHER_ADV_VULN_REPORT` now defaults to **`false`** (opt-in for the
  high-sensitivity CVE/violation export layer).

### Technical Changes

- `resolve_central_api_auth()` centralizes token vs admin-password selection;
  `write_central_curl_config()` supports Bearer or basic-auth curl configs.

## [1.7.0] - 2026-09-16

### Added Features

- `REDUCE_LOGS` support aligned with OpenShift must-gather:
  `skip_rotated_logs` omits `--rotated-pod-logs` from `oc adm inspect`;
  `compress_logs` gzips collected `.log` files ≥10MB after all sub-collectors
  finish.
- BATS unit tests for `collection-scripts/common.sh` (`make test-shell`).
- [SECURITY.md](SECURITY.md) with vulnerability reporting and data-handling
  guidance.
- README *Permissions* section documenting cluster-admin requirements.
- `.github/CODEOWNERS` and pull request template.
- CI image build + Trivy scan job on every pull request.

### Technical Changes

- `init_log_collection` centralizes `MUST_GATHER_SINCE*` and `REDUCE_LOGS`
  parsing; exported globals are inherited by parallel sub-gatherers.

## [1.6.1] - 2026-09-16

### Bug Fixes

- Cluster-scoped collection now inspects ACS custom resource instances
  (`Central`, `SecuredCluster`, `SecurityPolicy`) across all namespaces.
  `inspect_resource` forwards extra `oc adm inspect` flags such as
  `--all-namespaces` instead of dropping them.
- `gather_diagnostics` now uses the same auto-assigned Central port-forward as
  the other Central API collectors (removed `lsof` / fixed-port logic).
- Advanced Scanner V4 collection describes `scanner-v4-db` StatefulSets as well
  as Deployments.
- `/must-gather/version` follows the OpenShift must-gather contract: product
  name on line 1, semver on line 2.

### Technical Changes

- Central pod discovery, admin password lookup, port-forward setup, and curl
  auth are centralized in `common.sh` and reused by all Central API collectors.
- README time-bounded collection examples now use `oc adm must-gather --since`
  / `--since-time` (the supported client flags) instead of passing env vars as
  gather arguments.

## [1.6.0] - 2026-08-21

### Added Features

- Known-issue diagnostics under the advanced layer
  (`advanced-acs-diagnostics/platform/`). A new best-effort sub-collector,
  `gather_advanced_platform`, that captures platform scoping, storage, and
  startup forensics that map to recurring support cases but that `oc adm inspect`
  does not surface cleanly:
  - The `init-db` init-container log (current + previous) for **every** RHACS
    PostgreSQL database — `central-db`, `scanner-db`, and `scanner-v4-db` — since
    a permission error on the data volume is the classic `db-init`
    CrashLoopBackOff and the log is lost once the pod is recreated.
  - The Sensor `crs` init-container log (CRS-based cluster registration and cert
    setup — a failure there stops the Secured Cluster from registering or
    connecting).
  - Per-database Postgres migration / lock / slow-upgrade markers.
  - `oc describe pvc` (binding/provisioning events the PVC yaml does not spell
    out), the OpenShift internal-registry CA configmap
    (`image-registry-certificates`, needed to debug `x509: certificate signed by
    unknown authority` after a CA rotation), and a single chronologically-sorted
    events file per namespace.
  - Toggle with `GATHER_ADV_PLATFORM`; timeout `ADV_PLATFORM_TIMEOUT`
    (default `DIAG_TIMEOUT`, `30`).
- Cluster-scoped collection now includes a node-to-kernel matrix (OS image +
  kernel version per node) and ClusterVersion (OpenShift), StorageClasses, and
  PersistentVolumes.
- The analyzer (`analysis/acs-analyze`) gained checks for per-database `db-init`
  permission/startup failures on any RHACS database (central-db / scanner-db /
  scanner-v4-db), the Sensor duplicate-IP warning count, and distinct node
  kernel versions.

### Technical Changes

- Scanner V4 collection additionally reports matcher/indexer memory tuning
  (`GOMEMLIMIT`) and the component `Service` / `Endpoints`; secured-cluster
  collection adds an x509 CA-rotation marker and a count of the
  `belongs to 2 or more deployments` duplicate-IP warning.

## [1.5.0] - 2026-08-21

### Added Features

- Image-CVE / vulnerability and policy-violation snapshot under the advanced
  layer (`advanced-acs-diagnostics/vuln-report/`). A new best-effort
  sub-collector, `gather_advanced_vuln_report`, pulled from Central's REST API
  (admin basic-auth over `oc port-forward`, the same mechanism as the debug
  dump). The officially-supported bundle describes Central's *health*; it does
  not carry the per-image CVE findings or the violation list a support case
  usually turns on. Includes:
  - `vuln-mgmt-workloads.json` — streaming `/v1/export/vuln-mgmt/workloads`
    (every deployment joined to its images with full CVE data, the
    machine-readable dataset the analyzer filters).
  - `image-cves.csv` — human-readable image CVEs (opens in any spreadsheet).
  - `violations.json` — policy violations, paged; and
    `alerts-summary-counts-*.json` — violation rollups by cluster / category.
  - Violations default to `ACTIVE,ATTEMPTED` to keep the bundle bounded on
    long-lived clusters — set `ADV_VULN_ALERT_STATES` for a fuller history.
  - Toggle with `GATHER_ADV_VULN_REPORT`; timeout `ADV_VULN_TIMEOUT`
    (default `300`).
- The analyzer (`analysis/acs-analyze`) now summarizes image-scan CVEs (flagging
  images with fixable critical / important findings) and policy violations by
  severity when the `vuln-report/` layer is present; pass `--image <name>` to
  drill into the per-CVE list for a specific image.

## [1.4.1] - 2026-08-21

### Technical Changes

- Hardened the image base: pinned the base image by digest and patched OS
  packages.

## [1.4.0] - 2026-08-21

### Added Features

- Offline must-gather bundle health analyzer (`analysis/acs-analyze`). A
  standalone, stdlib-only Python tool that reads an extracted must-gather and
  prints an automated, scored health report — `OK` / `WARN` / `FAIL` / `SKIP` —
  entirely offline, never contacting a cluster. It exits non-zero if any check
  `FAIL`s, so it is CI / scripting friendly. New `make test` and `make analyze`
  targets.
- Central-independent Scanner V4 health collection under the advanced layer
  (`advanced-acs-diagnostics/scanner-v4/`). A new best-effort sub-collector,
  `gather_advanced_scanner_v4`, collected directly from the indexer / matcher /
  db pods: a pod-status table (phase / ready / restarts / last-state / image),
  each component's `/health/readiness` (HTTPS 9443) and Prometheus `/metrics`
  (9091, best-effort), vulnerability-updater / definitions markers grep'd from
  the component logs, and `oc describe` for the indexer / matcher / db
  deployments. Toggle with `GATHER_ADV_SCANNER_V4`; timeout
  `ADV_SCANNER_V4_TIMEOUT` (default `DIAG_TIMEOUT`, `30`).

### Technical Changes

- The shared `collect_via_pf` port-forward helper was hoisted into `common.sh`
  so both the Scanner V4 collector and later collectors reuse it.

### Note

- The analyzer (`analysis/acs-analyze`) is host-side tooling and is intentionally
  **not** copied into the image (the Dockerfile only `COPY`s
  `collection-scripts/*`), so analyzer-only changes do not require an image
  rebuild.

## [1.3.0] - 2026-08-19

### Added Features

- Advanced ACS diagnostics layer (`advanced-acs-diagnostics/`). A new best-effort
  layer collected in addition to the officially-supported diagnostic bundle and
  debug dump, targeting data those layers cannot provide. It is isolated — a
  failure here never affects the rest of the must-gather — and can be turned off
  with `GATHER_ADVANCED=false`. All future advanced collectors will land here.
  It contains three independent collectors:
  - **Secured-cluster local diagnostics** (`secured-cluster-local/`): Sensor,
    Collector, and Admission Controller data collected directly from the pods
    **without requiring Central or an admin login** — the data that is missing
    when Sensor cannot reach Central. Includes Sensor pprof (heap/goroutine) and
    its cluster-entities store, Prometheus `/metrics` from Sensor / Admission
    Controller / Collector, the Collector probe/driver type and pod state, and a
    connectivity/certificate summary grep'd from the Sensor log. Toggle with
    `GATHER_ADV_SECURED_CLUSTER`.
  - **TLS certificate expiry report** (`tls-certs/`): decodes only the public
    certificate material from RHACS TLS secrets (private keys are never read) and
    reports subject/issuer/validity, flagging certs that expire within 30 days.
    This is invisible in a normal must-gather because `oc adm inspect` redacts
    secrets. Requires `openssl` (now installed in the image). Toggle with
    `GATHER_ADV_TLS_CERTS`.
  - **Crash & upgrade forensics** (`crash-upgrade-forensics/`): previous-container
    logs for restarted containers, `oc describe pod` output, the `sensor-upgrader`
    deployment/logs/RBAC, and Central's Administration Events (best-effort).
    Toggle with `GATHER_ADV_FORENSICS`.

### Removed Features

### Deprecated Features

### Technical Changes

- The image now installs `openssl` (used by the TLS certificate expiry report).

## [1.2.0] - 2026-08-15

### Added Features

- #10: Central debug dump collection (`acs-debug-dump`). Downloads Central's debug
  dump from the `/debug/dump` endpoint (equivalent to `roxctl central debug dump`)
  and extracts it into the `acs-debug-dump/` folder so it is browsable within the
  must-gather. It is the deepest, Central-focused diagnostic layer and includes:
  - A 30-second CPU profile, plus heap, goroutine, and mutex profiles
  - Two Prometheus metrics passes and Central-DB (PostgreSQL) data
  - Central version, system access control, notifiers, and log-imbue data
- #10: Enabled by default via `GATHER_DEBUG_DUMP`. Because the CPU profile briefly
  adds load to Central, this collector can be turned off with `GATHER_DEBUG_DUMP=false`.
- #10: New environment variables: `GATHER_DEBUG_DUMP`, `DEBUG_DUMP_TIMEOUT`, and
  `DEBUG_DUMP_LOGS`.

### Technical Changes

- #10: Like the diagnostic bundle, the debug dump authenticates with the admin
  password from the `central-htpasswd` secret (falling back to
  `stackrox-admin-password`) over an `oc port-forward`, since Central container
  images do not ship `curl`.

## [1.1.0] - 2026-08-14

### Added Features

- #7: RHACS diagnostic bundle collection (`acs-diagnostic-bundle`). The full
  diagnostic bundle produced by `roxctl central debug download-diagnostics`,
  downloaded from Central's `/api/extensions/diagnostics` endpoint and unpacked
  into the `acs-diagnostic-bundle/` folder. It contains deep RHACS data from
  Central and every connected Secured Cluster, including:
  - Build versions and Central-DB (PostgreSQL) diagnostics (`pg_stat` statistics)
  - Prometheus metrics and heap / goroutine / mutex profiles
  - System configuration, scrubbed auth providers, roles, and notifiers
  - Telemetry data
  - Kubernetes introspection (resource manifests, pod logs, events) from Central
    and each Secured Cluster
- #7: New environment variables: `GATHER_DIAGNOSTIC_BUNDLE`, `DIAG_BUNDLE_TIMEOUT`,
  `DIAG_BUNDLE_SINCE`, `DIAG_BUNDLE_CLUSTERS`, `DIAG_BUNDLE_COMPLIANCE_OPERATOR`,
  and `DIAG_BUNDLE_DATABASE_ONLY`.

### Technical Changes

- #7: Central serves the diagnostics endpoint with admin authentication only. The
  password is read from the `central-htpasswd` secret (falling back to
  `stackrox-admin-password`), and Central is reached over an `oc port-forward`
  since Central container images do not ship `curl`.

## [1.0.0] - 2026-08-14

### Added Features

- Initial release of the ACS Must-Gather image (`acs-must-gather`) collecting
  platform-specific data about the OpenShift cluster where RHACS is running.
- Operator: RHACS operator namespace (pods, logs, deployments, events) and OLM
  resources (ClusterServiceVersion, Subscription, InstallPlan).
- Central Services: Central deployment, Central DB, Scanner V4 (indexer, matcher,
  database), legacy Scanner (if present), ConfigMaps, Services, Routes,
  NetworkPolicies, PVCs, and HPAs.
- Secured Cluster Services: Sensor deployment, Collector DaemonSet, Admission
  Controller deployment, and NetworkPolicies.
- Cluster-Scoped Resources: ACS CRDs and CR instances (Central, SecuredCluster,
  SecurityPolicy), Validating/Mutating WebhookConfigurations, ClusterRoles and
  ClusterRoleBindings, SecurityContextConstraints (OpenShift), and node summary.
- #6: Central Diagnostics via port-forward + admin authentication:
  - `/v1/metadata` — Central version and build info
  - `/v1/clusters` — connected cluster list
  - `/v1/centralhealth/upgradestatus` — upgrade/rollback status
  - `/v1/database/status` — database health
  - `/debug/goroutine` — goroutine stack dump
  - `/debug/heap` — heap memory profile
- Time-bounded collection via `MUST_GATHER_SINCE` and `MUST_GATHER_SINCE_TIME`.
- Environment variables: `MUST_GATHER_SINCE`, `MUST_GATHER_SINCE_TIME`,
  `MUST_GATHER_DIR`, `GATHER_DIAGNOSTICS`, `INSPECT_TIMEOUT`, and `DIAG_TIMEOUT`.
