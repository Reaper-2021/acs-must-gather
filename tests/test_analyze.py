#!/usr/bin/env python3
"""Tests for analysis/acs-analyze.

Self-contained: each test builds a synthetic must-gather bundle in a temp dir,
runs the analyzer as a subprocess, and asserts on exit code / output. Stdlib
only - run with `python3 -m unittest` or `make test`.
"""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ANALYZER = os.path.join(HERE, "..", "analysis", "acs-analyze")


def load_module():
    """Load the extension-less acs-analyze script as a module for unit tests."""
    src = open(ANALYZER, encoding="utf-8").read()
    mod = types.ModuleType("acs_analyze")
    exec(compile(src, ANALYZER, "exec"), mod.__dict__)
    return mod


ACS = load_module()


def _write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)


def _write_json(path, obj):
    _write(path, json.dumps(obj))


def build_bundle(root, *, healthy=True):
    """Create a minimal image sub-directory under root and return its path."""
    img = os.path.join(root, "quay-io-example-acs-must-gather-sha256-deadbeef")
    diag = os.path.join(img, "acs-diagnostics")
    bundle = os.path.join(img, "acs-diagnostic-bundle")

    _write_json(os.path.join(diag, "central-metadata.json"),
                {"version": "4.11.2", "buildFlavor": "release",
                 "releaseBuild": True,
                 "licenseStatus": "VALID" if healthy else "EXPIRED"})
    _write_json(os.path.join(bundle, "versions.json"),
                {"MainVersion": "4.11.2", "CollectorVersion": "4.11.2",
                 "ScannerVersion": "4.11.2", "Database": "PostgresDB",
                 "DatabaseServerVersion": "15.18"})
    _write_json(os.path.join(diag, "central-db-status.json"),
                {"databaseAvailable": healthy, "databaseType": "PostgresDB",
                 "databaseVersion": "15.18", "databaseIsExternal": False})
    _write_json(os.path.join(diag, "central-clusters.json"),
                {"clusters": [{
                    "name": "my-cluster", "collectionMethod": "CORE_BPF",
                    "status": {"sensorVersion": "4.11.2"}}]})

    # A pod manifest under namespaces/ (regex-scanned for restart/OOM).
    pod_dir = os.path.join(img, "namespaces", "stackrox", "pods", "scanner-x")
    oom = "reason: OOMKilled" if not healthy else "reason: Completed"
    _write(os.path.join(pod_dir, "scanner-x.yaml"), textwrap.dedent(f"""\
        status:
          containerStatuses:
          - name: scanner
            restartCount: {0 if healthy else 12}
            lastState:
              terminated:
                {oom}
        """))
    return img


def run(path):
    env = dict(os.environ, NO_COLOR="1")
    proc = subprocess.run([sys.executable, ANALYZER, path],
                          capture_output=True, text=True, env=env)
    return proc.returncode, proc.stdout + proc.stderr


class AnalyzeTest(unittest.TestCase):
    def test_healthy_bundle_exits_zero(self):
        with tempfile.TemporaryDirectory() as d:
            build_bundle(d, healthy=True)
            code, out = run(d)
            self.assertEqual(code, 0, out)
            self.assertIn("Central 4.11.2", out)
            self.assertIn("Verdict: healthy", out)

    def test_unhealthy_bundle_exits_one(self):
        with tempfile.TemporaryDirectory() as d:
            build_bundle(d, healthy=False)
            code, out = run(d)
            self.assertEqual(code, 1, out)
            self.assertIn("OOMKilled", out)
            self.assertIn("license status is EXPIRED", out)
            self.assertIn("FAILING checks", out)

    def test_missing_bundle_exits_two(self):
        with tempfile.TemporaryDirectory() as d:
            code, out = run(d)
            self.assertEqual(code, 2, out)
            self.assertIn("could not find", out)

    def test_auto_discovery_through_nested_dir(self):
        # Simulate must-gather.local.XXXX/quay-.../ nesting.
        with tempfile.TemporaryDirectory() as d:
            nested = os.path.join(d, "must-gather.local.123")
            os.makedirs(nested)
            build_bundle(nested, healthy=True)
            code, out = run(d)  # point at the parent, not the image dir
            self.assertEqual(code, 0, out)


class MemParsingTest(unittest.TestCase):
    def test_mem_to_bytes(self):
        self.assertEqual(ACS.mem_to_bytes("512Mi"), 512 * 1024**2)
        self.assertEqual(ACS.mem_to_bytes("4Gi"), 4 * 1024**3)
        self.assertEqual(ACS.mem_to_bytes("1000Mi"), 1000 * 1024**2)
        self.assertEqual(ACS.mem_to_bytes("2000000"), 2000000)
        self.assertEqual(ACS.mem_to_bytes("1G"), 1000**3)
        self.assertIsNone(ACS.mem_to_bytes("not-a-quantity"))

    def test_container_mem_limit_sorted_yaml(self):
        # Mirrors `oc get -o yaml` output: keys alphabetical, so the list item
        # starts with `- command:` and `name:`/`resources:` are plain keys.
        manifest = textwrap.dedent("""\
            spec:
              containers:
              - command:
                - /entrypoint.sh
                env:
                - name: ROX_MEMLIMIT
                  value: "1Gi"
                image: example/central
                name: central
                resources:
                  limits:
                    cpu: 500m
                    memory: 1000Mi
                  requests:
                    cpu: 200m
                    memory: 200Mi
              - name: central-db
                resources:
                  limits:
                    memory: 4Gi
            """)
        self.assertEqual(ACS.container_mem_limit(manifest, "central"),
                         1000 * 1024**2)
        self.assertEqual(ACS.container_mem_limit(manifest, "central-db"),
                         4 * 1024**3)
        self.assertIsNone(ACS.container_mem_limit(manifest, "nope"))


class ScannerV4Test(unittest.TestCase):
    def _run_check(self, status_text):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            _write(os.path.join(adv, "scanner-v4", "stackrox",
                                "scanner-v4-status.txt"), status_text)
            rep = ACS.Report()
            ACS.check_scanner_v4(adv, rep)
            return rep.results

    def test_healthy_scanner_v4(self):
        text = textwrap.dedent("""\
            # Scanner V4 pod status
            === scanner-v4-indexer-abc  [scanner-v4-indexer] ===
              phase: Running
              ready: true
              restarts: 0
              lastState:
            === scanner-v4-matcher-def  [scanner-v4-matcher] ===
              phase: Running
              ready: true
              restarts: 1
              lastState:
            """)
        results = self._run_check(text)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].status, ACS.OK)

    def test_not_ready_scanner_v4(self):
        text = textwrap.dedent("""\
            === scanner-v4-matcher-def  [scanner-v4-matcher] ===
              phase: Running
              ready: false
              restarts: 9
              lastState: terminated
            """)
        results = self._run_check(text)
        self.assertEqual(results[0].status, ACS.WARN)
        self.assertIn("not ready", results[0].detail)

    def test_absent_scanner_v4_is_silent(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            os.makedirs(adv)
            rep = ACS.Report()
            ACS.check_scanner_v4(adv, rep)
            self.assertEqual(rep.results, [])


def _vuln(cve, sev, fixed_by=None, cvss=7.0, suppressed=False):
    v = {"cve": cve, "severity": sev, "cvss": cvss}
    if fixed_by:
        v["fixedBy"] = fixed_by
    if suppressed:
        v["suppressed"] = True
    return v


def _workload_line(dep_ns, dep_name, image_full, vulns):
    """One NDJSON line as the vuln-mgmt export emits it."""
    return json.dumps({"result": {
        "deployment": {"namespace": dep_ns, "name": dep_name},
        "images": [{
            "name": {"fullName": image_full},
            "scan": {"components": [{"name": "openssl", "vulns": vulns}]},
        }],
    }})


class ImageCveTest(unittest.TestCase):
    def _write_export(self, adv, lines):
        _write(os.path.join(adv, "vuln-report", "vuln-mgmt-workloads.json"),
               "\n".join(lines) + "\n")

    def test_absent_is_silent(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            os.makedirs(adv)
            rep = ACS.Report()
            ACS.check_image_cves(adv, rep)
            self.assertEqual(rep.results, [])

    def test_fixable_critical_warns(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            self._write_export(adv, [_workload_line(
                "stackrox", "central", "quay.io/rhacs/main:4.5",
                [_vuln("CVE-2024-1", "CRITICAL_VULNERABILITY_SEVERITY", "1.1.1w"),
                 _vuln("CVE-2024-2", "LOW_VULNERABILITY_SEVERITY")])])
            rep = ACS.Report()
            ACS.check_image_cves(adv, rep)
            r = rep.results[0]
            self.assertEqual(r.status, ACS.WARN)
            self.assertIn("FIXABLE CRITICAL", r.detail)

    def test_no_fixable_is_info(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            self._write_export(adv, [_workload_line(
                "stackrox", "central", "quay.io/rhacs/main:4.5",
                [_vuln("CVE-2024-3", "MODERATE_VULNERABILITY_SEVERITY")])])
            rep = ACS.Report()
            ACS.check_image_cves(adv, rep)
            self.assertEqual(rep.results[0].status, ACS.INFO)

    def test_suppressed_cve_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            self._write_export(adv, [_workload_line(
                "stackrox", "central", "quay.io/rhacs/main:4.5",
                [_vuln("CVE-2024-4", "CRITICAL_VULNERABILITY_SEVERITY",
                       "1.1.1w", suppressed=True)])])
            rep = ACS.Report()
            ACS.check_image_cves(adv, rep)
            # Only suppressed CVE present -> no fixable critical -> INFO.
            self.assertEqual(rep.results[0].status, ACS.INFO)

    def test_shared_image_counted_once(self):
        # Same image backs two deployments -> its CVEs must be counted once, not
        # doubled. (Regression: earlier the summary multiplied by deployments.)
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            self._write_export(adv, [
                _workload_line("ns1", "app1", "quay.io/x/shared:1",
                               [_vuln("CVE-A", "CRITICAL_VULNERABILITY_SEVERITY", "1.1")]),
                _workload_line("ns2", "app2", "quay.io/x/shared:1",
                               [_vuln("CVE-A", "CRITICAL_VULNERABILITY_SEVERITY", "1.1")]),
            ])
            rep = ACS.Report()
            ACS.check_image_cves(adv, rep)
            r = rep.results[0]
            # One image, one fixable-critical CVE (not two).
            self.assertIn("1/1 image(s)", r.detail)
            self.assertTrue(any("1 CVEs (1 fixable, 1 fix-crit" in ln
                                for ln in r.lines), r.lines)

    def test_same_cve_across_components_counted_once(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            _write(os.path.join(adv, "vuln-report", "vuln-mgmt-workloads.json"),
                   json.dumps({"result": {
                       "deployment": {"namespace": "ns", "name": "app"},
                       "images": [{
                           "name": {"fullName": "quay.io/x/img:1"},
                           "scan": {"components": [
                               {"name": "libc", "vulns": [
                                   _vuln("CVE-DUP", "CRITICAL_VULNERABILITY_SEVERITY", "1.1")]},
                               {"name": "libssl", "vulns": [
                                   _vuln("CVE-DUP", "CRITICAL_VULNERABILITY_SEVERITY", "1.1")]},
                           ]},
                       }],
                   }}) + "\n")
            rep = ACS.Report()
            ACS.check_image_cves(adv, rep)
            self.assertTrue(any("1 CVEs" in ln for ln in rep.results[0].lines),
                            rep.results[0].lines)

    def test_image_filter_drilldown(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            self._write_export(adv, [
                _workload_line("stackrox", "central", "quay.io/rhacs/main:4.5",
                               [_vuln("CVE-2024-1", "CRITICAL_VULNERABILITY_SEVERITY", "1.1.1w")]),
                _workload_line("app", "web", "docker.io/library/nginx:1.20",
                               [_vuln("CVE-2024-9", "LOW_VULNERABILITY_SEVERITY")]),
            ])
            rep = ACS.Report()
            ACS.check_image_cves(adv, rep, image_filter="nginx")
            self.assertEqual(len(rep.results), 1)
            self.assertIn("nginx", rep.results[0].name)
            self.assertIn("CVE-2024-9", " ".join(rep.results[0].lines))

    def test_image_filter_no_match(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            self._write_export(adv, [_workload_line(
                "stackrox", "central", "quay.io/rhacs/main:4.5",
                [_vuln("CVE-2024-1", "CRITICAL_VULNERABILITY_SEVERITY", "1.1.1w")])])
            rep = ACS.Report()
            ACS.check_image_cves(adv, rep, image_filter="doesnotexist")
            self.assertEqual(rep.results[0].status, ACS.INFO)
            self.assertIn("no scanned image matches", rep.results[0].detail)


class ViolationsTest(unittest.TestCase):
    def _run(self, alerts_obj):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            _write_json(os.path.join(adv, "vuln-report", "violations.json"),
                        alerts_obj)
            rep = ACS.Report()
            ACS.check_violations(adv, rep)
            return rep.results

    def test_critical_violation_warns(self):
        results = self._run({"alerts": [
            {"policy": {"severity": "CRITICAL_SEVERITY"}, "lifecycleStage": "RUNTIME"},
            {"policy": {"severity": "LOW_SEVERITY"}, "lifecycleStage": "DEPLOY"},
        ]})
        self.assertEqual(results[0].status, ACS.WARN)
        self.assertIn("CRITICAL=1", results[0].detail)

    def test_empty_alerts_ok(self):
        results = self._run({"alerts": []})
        self.assertEqual(results[0].status, ACS.OK)

    def test_absent_is_silent(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            os.makedirs(adv)
            rep = ACS.Report()
            ACS.check_violations(adv, rep)
            self.assertEqual(rep.results, [])


class DbInitTest(unittest.TestCase):
    def _run(self, log_name, content):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            _write(os.path.join(adv, "platform", "stackrox", log_name), content)
            rep = ACS.Report()
            ACS.check_db_init(adv, rep)
            return rep.results

    def test_permission_error_fails(self):
        results = self._run("central-db-init-init-db.log",
                            "starting db-init\nmkdir /var/lib/stackrox/.db-init: "
                            "permission denied\n")
        self.assertEqual(results[0].status, ACS.FAIL)
        self.assertIn("permission error", results[0].detail)
        self.assertIn("central-db data volume", results[0].detail)

    def test_fatal_error_fails(self):
        results = self._run("central-db-init-init-db.log",
                            "panic: runtime error: invalid memory address or nil "
                            "pointer dereference\n")
        self.assertEqual(results[0].status, ACS.FAIL)

    def test_clean_db_init_ok(self):
        results = self._run("central-db-init-init-db.log",
                            "db-init completed successfully\n")
        self.assertEqual(results[0].status, ACS.OK)

    def test_scanner_db_permission_error_fails(self):
        # scanner-db and scanner-v4-db share the same init-db container and must
        # be triaged the same way; the label carries the DB base name.
        results = self._run("scanner-db-init-init-db.log",
                            "initdb: could not create directory: permission denied\n")
        self.assertEqual(results[0].status, ACS.FAIL)
        self.assertIn("scanner-db init", results[0].name)
        self.assertIn("scanner-db data volume", results[0].detail)

    def test_scanner_v4_db_clean_ok(self):
        results = self._run("scanner-v4-db-init-init-db.log",
                            "initdb complete\n")
        self.assertEqual(results[0].status, ACS.OK)
        self.assertIn("scanner-v4-db init", results[0].name)

    def test_sensor_crs_registration_failure_fails(self):
        # The Sensor crs init container registers the Secured Cluster; a
        # registration/cert failure there is triaged distinctly from a DB volume.
        results = self._run("sensor-init-crs.log",
                            "crs.go:60: Info: registering cluster\n"
                            "crs.go:88: Error: failed to register cluster: "
                            "unauthorized\n")
        self.assertEqual(results[0].status, ACS.FAIL)
        self.assertIn("sensor init", results[0].name)
        self.assertIn("registration", results[0].detail)

    def test_sensor_crs_clean_ok(self):
        # The real healthy crs log wording must not false-positive.
        results = self._run(
            "sensor-init-crs.log",
            "crs.go:48: Info: Ensuring certificates for Secured Cluster "
            "services are present.\n"
            "crs.go:60: Info: Sensor service certificate available, skipping "
            "CRS-based cluster registration.\n")
        self.assertEqual(results[0].status, ACS.OK)
        self.assertIn("sensor init", results[0].name)

    def test_absent_is_silent(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            os.makedirs(adv)
            rep = ACS.Report()
            ACS.check_db_init(adv, rep)
            self.assertEqual(rep.results, [])


class SensorIpDupTest(unittest.TestCase):
    def _run(self, body):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            _write(os.path.join(adv, "secured-cluster-local", "stackrox",
                                "sensor-ip-duplication.txt"), body)
            rep = ACS.Report()
            ACS.check_sensor_ip_dup(adv, rep)
            return rep.results

    def test_high_count_warns(self):
        results = self._run("# header\ncount: 5000\n")
        self.assertEqual(results[0].status, ACS.WARN)
        self.assertIn("5000", results[0].detail)

    def test_low_count_info(self):
        results = self._run("count: 3\n")
        self.assertEqual(results[0].status, ACS.INFO)

    def test_zero_count_ok(self):
        results = self._run("count: 0\n")
        self.assertEqual(results[0].status, ACS.OK)

    def test_absent_is_silent(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            os.makedirs(adv)
            rep = ACS.Report()
            ACS.check_sensor_ip_dup(adv, rep)
            self.assertEqual(rep.results, [])


class NodeKernelsTest(unittest.TestCase):
    def _run(self, matrix):
        with tempfile.TemporaryDirectory() as d:
            core = os.path.join(d, "cluster-scoped-resources", "core")
            _write(os.path.join(core, "node-kernel-matrix.txt"), matrix)
            rep = ACS.Report()
            ACS.check_node_kernels(d, rep)
            return rep.results

    def test_distinct_kernels_reported(self):
        matrix = textwrap.dedent("""\
            NAME     OS-IMAGE   KERNEL-VERSION       RUNTIME
            node-a   RHCOS      5.14.0-100.el9.x86_64  cri-o
            node-b   RHCOS      5.14.0-200.el9.x86_64  cri-o
            """)
        results = self._run(matrix)
        self.assertEqual(results[0].status, ACS.INFO)
        self.assertIn("2 node(s)", results[0].detail)
        self.assertIn("2 distinct kernel", results[0].detail)

    def test_absent_is_silent(self):
        with tempfile.TemporaryDirectory() as d:
            rep = ACS.Report()
            ACS.check_node_kernels(d, rep)
            self.assertEqual(rep.results, [])


class FeatureFlagsTest(unittest.TestCase):
    def test_lists_rhacs5_flags(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            _write(os.path.join(adv, "feature-flags", "featureflags.json"), json.dumps({
                "featureFlags": [
                    {"name": "CISA KEV", "envVar": "ROX_CISA_KEV", "enabled": True},
                    {"name": "Virtual Machines", "envVar": "ROX_VIRTUAL_MACHINES",
                     "enabled": False},
                ]
            }))
            rep = ACS.Report()
            ACS.check_feature_flags(adv, rep)
            self.assertEqual(len(rep.results), 1)
            self.assertEqual(rep.results[0].status, ACS.INFO)
            joined = "\n".join(rep.results[0].lines)
            self.assertIn("CISA KEV: enabled", joined)
            self.assertIn("Virtual machines: disabled", joined)

    def test_absent_is_silent(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            os.makedirs(adv)
            rep = ACS.Report()
            ACS.check_feature_flags(adv, rep)
            self.assertEqual(rep.results, [])


class VirtualMachinesTest(unittest.TestCase):
    def test_empty_inventory_is_info(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            _write(os.path.join(adv, "virtual-machines", "rbac",
                                "stackrox-vsock-access.yaml"), "kind: ClusterRole\n")
            _write(os.path.join(adv, "virtual-machines",
                                "virtualmachines-vms.json"),
                   json.dumps({"virtualMachines": []}))
            rep = ACS.Report()
            ACS.check_virtual_machines(adv, rep)
            statuses = {r.name: r.status for r in rep.results}
            self.assertEqual(statuses.get("VM VSOCK RBAC"), ACS.OK)
            self.assertEqual(statuses.get("Virtual machines"), ACS.INFO)

    def test_missing_vsock_rbac_warns(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            _write(os.path.join(adv, "virtual-machines", "rbac",
                                "stackrox-vsock-access.yaml.error"),
                   "not found")
            rep = ACS.Report()
            ACS.check_virtual_machines(adv, rep)
            self.assertEqual(rep.results[0].status, ACS.WARN)
            self.assertIn("vsock-access", rep.results[0].detail)

    def test_empty_vsock_yaml_with_error_warns(self):
        """Regression: oc get > yaml || echo > yaml.error leaves empty yaml."""
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            rbac = os.path.join(adv, "virtual-machines", "rbac")
            _write(os.path.join(rbac, "stackrox-vsock-access.yaml"), "")
            _write(os.path.join(rbac, "stackrox-vsock-access.yaml.error"),
                   "not found")
            rep = ACS.Report()
            ACS.check_virtual_machines(adv, rep)
            self.assertEqual(rep.results[0].status, ACS.WARN)
            self.assertIn("vsock-access", rep.results[0].detail)


class FileActivityTest(unittest.TestCase):
    def test_enabled_without_fact_warns(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            ns = os.path.join(adv, "file-activity", "stackrox")
            _write(os.path.join(ns, "securedcluster-fileActivityMonitoring.yaml"),
                   json.dumps({"items": [{
                       "name": "stackrox-secured-cluster-services",
                       "fileActivityMonitoring": {"mode": "Enabled"},
                   }]}))
            _write(os.path.join(ns, "fact-logs.txt.skipped"), "fact missing")
            rep = ACS.Report()
            ACS.check_file_activity(adv, rep)
            self.assertEqual(rep.results[0].status, ACS.WARN)
            self.assertIn("fact", rep.results[0].detail.lower())


class KevTest(unittest.TestCase):
    def test_disabled_flag_warns(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            _write(os.path.join(adv, "feature-flags", "featureflags.json"),
                   json.dumps({"featureFlags": [
                       {"envVar": "ROX_CISA_KEV", "enabled": False}]}))
            os.makedirs(os.path.join(adv, "kev"))
            rep = ACS.Report()
            ACS.check_kev(adv, rep)
            self.assertEqual(rep.results[0].status, ACS.WARN)
            self.assertIn("disabled", rep.results[0].detail)

    def test_search_hits_ok(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            _write(os.path.join(adv, "feature-flags", "featureflags.json"),
                   json.dumps({"featureFlags": [
                       {"envVar": "ROX_CISA_KEV", "enabled": True}]}))
            _write(os.path.join(adv, "kev", "search-cisa-kev.json"),
                   json.dumps({"results": [{"id": "cve-1"}, {"id": "cve-2"}]}))
            rep = ACS.Report()
            ACS.check_kev(adv, rep)
            self.assertEqual(rep.results[0].status, ACS.OK)


class ScannerV4OnlyTest(unittest.TestCase):
    def test_legacy_residue_warns(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            _write(os.path.join(adv, "scanner-v4", "stackrox",
                                "scanner-v4-status.txt"), textwrap.dedent("""\
                === scanner-v4-matcher-x  [scanner-v4-matcher] ===
                  phase: Running
                  ready: true
                  restarts: 0
                """))
            _write(os.path.join(adv, "scanner-v4", "stackrox",
                                "scanner-v4-only-posture.txt"), textwrap.dedent("""\
                scanner-v4-indexer: present
                legacy-scanner: PRESENT_UNEXPECTED
                legacy-scanner-db: absent
                """))
            rep = ACS.Report()
            ACS.check_scanner_v4(adv, rep)
            names = [r.name for r in rep.results]
            self.assertIn("Scanner V4-only [stackrox]", names)
            only = [r for r in rep.results if r.name.startswith("Scanner V4-only")][0]
            self.assertEqual(only.status, ACS.WARN)


class ComplianceTest(unittest.TestCase):
    def test_healthy_integration_is_ok(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            _write_json(os.path.join(adv, "compliance", "integrations.json"),
                        {"integrations": [{"clusterName": "prod",
                                           "operatorInstalled": True,
                                           "status": "HEALTHY",
                                           "statusErrors": []}]})
            rep = ACS.Report()
            ACS.check_compliance(adv, rep)
            r = [x for x in rep.results if x.name == "Compliance integration"][0]
            self.assertEqual(r.status, ACS.OK)

    def test_operator_not_installed_warns(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            _write_json(os.path.join(adv, "compliance", "integrations.json"),
                        {"integrations": [{"clusterName": "prod",
                                           "operatorInstalled": False,
                                           "status": "UNHEALTHY",
                                           "statusErrors": ["operator missing"]}]})
            rep = ACS.Report()
            ACS.check_compliance(adv, rep)
            r = [x for x in rep.results if x.name == "Compliance integration"][0]
            self.assertEqual(r.status, ACS.WARN)

    def test_failing_checkresults_warn(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            _write_json(os.path.join(adv, "compliance", "operator",
                                     "checkresults-summary.json"),
                        {"total": 5, "failing": [
                            {"name": "ocp4-audit", "status": "FAIL",
                             "severity": "high"}]})
            rep = ACS.Report()
            ACS.check_compliance(adv, rep)
            r = [x for x in rep.results if x.name == "Compliance check results"][0]
            self.assertEqual(r.status, ACS.WARN)

    def test_absent_is_silent(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            os.makedirs(adv)
            rep = ACS.Report()
            ACS.check_compliance(adv, rep)
            self.assertEqual(rep.results, [])


class IntegrationsTest(unittest.TestCase):
    def test_unhealthy_integration_warns(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            _write_json(os.path.join(adv, "integrations",
                                     "integrationhealth-imageintegrations.json"),
                        {"integrationHealth": [
                            {"name": "quay", "type": "IMAGE_INTEGRATION",
                             "status": "UNHEALTHY",
                             "errorMessage": "401 unauthorized"}]})
            rep = ACS.Report()
            ACS.check_integrations(adv, rep)
            r = [x for x in rep.results if x.name == "Integration health"][0]
            self.assertEqual(r.status, ACS.WARN)

    def test_healthy_integration_is_ok(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            _write_json(os.path.join(adv, "integrations",
                                     "integrationhealth-notifiers.json"),
                        {"integrationHealth": [
                            {"name": "slack", "status": "HEALTHY",
                             "errorMessage": ""}]})
            rep = ACS.Report()
            ACS.check_integrations(adv, rep)
            r = [x for x in rep.results if x.name == "Integration health"][0]
            self.assertEqual(r.status, ACS.OK)

    def test_absent_is_silent(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            os.makedirs(adv)
            rep = ACS.Report()
            ACS.check_integrations(adv, rep)
            self.assertEqual(rep.results, [])


class ConnectivityTest(unittest.TestCase):
    REFUSED = ("common/centralclient: checking central status over HTTP failed: "
               "pinging Central: connection refused\n")

    def _run(self, summary_text, clusters_json=None):
        with tempfile.TemporaryDirectory() as d:
            bundle = os.path.join(d, "quay-io-x-acs-must-gather-sha256-abc")
            adv = os.path.join(bundle, "advanced-acs-diagnostics")
            _write(os.path.join(adv, "secured-cluster-local", "stackrox",
                                "sensor-connectivity-summary.txt"), summary_text)
            if clusters_json is not None:
                _write_json(os.path.join(bundle, "acs-diagnostics",
                                         "central-clusters.json"), clusters_json)
            rep = ACS.Report()
            ACS.check_connectivity(adv, bundle, rep)
            return [r for r in rep.results if r.name.startswith("Sensor connectivity")]

    def test_historical_marker_with_healthy_cluster_warns(self):
        r = self._run(self.REFUSED, {"clusters": [
            {"name": "c", "healthStatus": {"sensorHealthStatus": "HEALTHY"}}]})
        self.assertEqual(r[0].status, ACS.WARN)
        self.assertIn("historical", r[0].detail)

    def test_marker_with_unhealthy_cluster_fails(self):
        r = self._run(self.REFUSED, {"clusters": [
            {"name": "c", "healthStatus": {"sensorHealthStatus": "UNHEALTHY"}}]})
        self.assertEqual(r[0].status, ACS.FAIL)

    def test_marker_without_cluster_data_fails(self):
        # Cannot confirm current health (central-clusters.json absent) -> stay FAIL.
        r = self._run(self.REFUSED, clusters_json=None)
        self.assertEqual(r[0].status, ACS.FAIL)

    def test_mixed_health_fails(self):
        # Any unhealthy cluster keeps the FAIL (do not mask a real problem).
        r = self._run(self.REFUSED, {"clusters": [
            {"name": "a", "healthStatus": {"sensorHealthStatus": "HEALTHY"}},
            {"name": "b", "healthStatus": {"sensorHealthStatus": "UNHEALTHY"}}]})
        self.assertEqual(r[0].status, ACS.FAIL)

    def test_established_no_marker_ok(self):
        r = self._run("Established connection to Central\n", {"clusters": [
            {"name": "c", "healthStatus": {"sensorHealthStatus": "HEALTHY"}}]})
        self.assertEqual(r[0].status, ACS.OK)


class VulnReportPostureTest(unittest.TestCase):
    def _mk(self, d, lines):
        adv = os.path.join(d, "advanced-acs-diagnostics")
        _write(os.path.join(adv, "vuln-report", "vuln-mgmt-workloads.json"),
               "\n".join(lines) + "\n")
        return adv

    def test_absent_is_silent(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            os.makedirs(adv)
            rep = ACS.Report()
            ACS.check_vuln_report_posture(adv, rep)
            self.assertEqual(rep.results, [])

    def test_platform_dominated_warns(self):
        with tempfile.TemporaryDirectory() as d:
            lines = [_workload_line("myapp", "a", "img-app",
                     [_vuln("CVE-A", "IMPORTANT_VULNERABILITY_SEVERITY", "1.1")])]
            for i in range(9):  # 9 platform rows + 1 app row -> 90% platform
                lines.append(_workload_line("openshift-x", f"p{i}", "img-plat",
                             [_vuln(f"CVE-P{i}", "LOW_VULNERABILITY_SEVERITY")]))
            rep = ACS.Report()
            ACS.check_vuln_report_posture(self._mk(d, lines), rep)
            r = [x for x in rep.results if x.name == "Vuln report posture"][0]
            self.assertEqual(r.status, ACS.WARN)
            self.assertIn("distinct", r.detail)

    def test_actionable_counts_app_fixable_critical_only(self):
        with tempfile.TemporaryDirectory() as d:
            lines = [
                _workload_line("myapp", "a", "img1", [
                    _vuln("CVE-1", "CRITICAL_VULNERABILITY_SEVERITY", "1.1"),  # actionable
                    _vuln("CVE-2", "LOW_VULNERABILITY_SEVERITY", "1.1")]),      # not crit/imp
                _workload_line("openshift-x", "p", "img2", [
                    _vuln("CVE-3", "CRITICAL_VULNERABILITY_SEVERITY", "1.1")]),  # platform
            ]
            rep = ACS.Report()
            ACS.check_vuln_report_posture(self._mk(d, lines), rep)
            r = [x for x in rep.results if x.name == "Vuln report posture"][0]
            self.assertTrue(any("actionable" in l and ": 1" in l for l in r.lines))

    def test_row_cap_truncation_warns(self):
        with tempfile.TemporaryDirectory() as d:
            lines = [_workload_line("myapp", "a", "img1", [
                _vuln("CVE-1", "IMPORTANT_VULNERABILITY_SEVERITY", "1.1"),
                _vuln("CVE-2", "IMPORTANT_VULNERABILITY_SEVERITY", "1.1")])]
            adv = self._mk(d, lines)
            orig = ACS.REPORT_ROW_CAP
            try:
                ACS.REPORT_ROW_CAP = 2  # 2 rows -> at cap
                rep = ACS.Report()
                ACS.check_vuln_report_posture(adv, rep)
            finally:
                ACS.REPORT_ROW_CAP = orig
            r = [x for x in rep.results if x.name == "Vuln report posture"][0]
            self.assertEqual(r.status, ACS.WARN)
            self.assertTrue(any("cap" in l.lower() for l in r.lines))


class CentralApiHealthTest(unittest.TestCase):
    CORE = ["central-metadata.json", "central-clusters.json",
            "central-db-status.json", "central-upgrade-status.json"]

    def _diag(self, d):
        diag = os.path.join(d, "bundle", "acs-diagnostics")
        os.makedirs(diag, exist_ok=True)
        return os.path.join(d, "bundle")

    def _result(self, rep):
        hits = [r for r in rep.results if r.name == "Central API reachability"]
        return hits[0] if hits else None

    def test_not_attempted_is_silent(self):
        with tempfile.TemporaryDirectory() as d:
            bundle = self._diag(d)
            rep = ACS.Report()
            ACS.check_central_api_health(bundle, rep)
            self.assertIsNone(self._result(rep))

    def test_all_core_present_is_ok(self):
        with tempfile.TemporaryDirectory() as d:
            bundle = self._diag(d)
            for fn in self.CORE:
                _write_json(os.path.join(bundle, "acs-diagnostics", fn), {"x": 1})
            rep = ACS.Report()
            ACS.check_central_api_health(bundle, rep)
            self.assertEqual(self._result(rep).status, ACS.OK)

    def test_all_core_failed_is_fail_with_http000(self):
        with tempfile.TemporaryDirectory() as d:
            bundle = self._diag(d)
            diag = os.path.join(bundle, "acs-diagnostics")
            for fn in self.CORE:  # empty stub + .error = attempted, got nothing
                _write(os.path.join(diag, fn), "")
                _write(os.path.join(diag, fn + ".error"), "Failed to collect")
            _write(os.path.join(bundle, "acs-debug-dump", "collection-error.txt"),
                   "Failed to download debug dump\nHTTP status: 000\n")
            rep = ACS.Report()
            ACS.check_central_api_health(bundle, rep)
            r = self._result(rep)
            self.assertEqual(r.status, ACS.FAIL)
            self.assertTrue(any("000" in l for l in r.lines))
            self.assertTrue(any("ROX_API_TOKEN" in l for l in r.lines))

    def test_partial_failure_is_warn(self):
        with tempfile.TemporaryDirectory() as d:
            bundle = self._diag(d)
            diag = os.path.join(bundle, "acs-diagnostics")
            _write_json(os.path.join(diag, "central-metadata.json"), {"v": 1})
            _write_json(os.path.join(diag, "central-clusters.json"), {"c": []})
            _write(os.path.join(diag, "central-db-status.json"), "")
            _write(os.path.join(diag, "central-db-status.json.error"), "boom")
            rep = ACS.Report()
            ACS.check_central_api_health(bundle, rep)
            self.assertEqual(self._result(rep).status, ACS.WARN)


class ReportConfigPostureTest(unittest.TestCase):
    def _adv(self, d, cfgs):
        adv = os.path.join(d, "advanced-acs-diagnostics")
        _write_json(os.path.join(adv, "integrations",
                                 "report-configurations.json"),
                    {"reportConfigs": cfgs})
        return adv

    def _result(self, rep):
        hits = [r for r in rep.results if r.name == "Report config posture"]
        return hits[0] if hits else None

    def test_absent_is_silent(self):
        with tempfile.TemporaryDirectory() as d:
            adv = os.path.join(d, "advanced-acs-diagnostics")
            os.makedirs(os.path.join(adv, "integrations"))
            rep = ACS.Report()
            ACS.check_report_config_posture(adv, rep)
            self.assertIsNone(self._result(rep))

    def test_unscoped_all_sev_both_warns(self):
        with tempfile.TemporaryDirectory() as d:
            adv = self._adv(d, [{"name": "everything",
                                 "vulnReportFilters": {"fixability": "BOTH",
                                                       "severities": []}}])
            rep = ACS.Report()
            ACS.check_report_config_posture(adv, rep)
            r = self._result(rep)
            self.assertEqual(r.status, ACS.WARN)
            self.assertTrue(any("no Collection scope" in l for l in r.lines))
            self.assertTrue(any("includes non-fixable" in l for l in r.lines))

    def test_well_scoped_is_info(self):
        with tempfile.TemporaryDirectory() as d:
            adv = self._adv(d, [{
                "name": "app-crit",
                "vulnReportFilters": {
                    "fixability": "FIXABLE",
                    "severities": ["CRITICAL_VULNERABILITY_SEVERITY",
                                   "IMPORTANT_VULNERABILITY_SEVERITY"]},
                "resourceScope": {"collectionScope": {"collectionId": "abc"}}}])
            rep = ACS.Report()
            ACS.check_report_config_posture(adv, rep)
            self.assertEqual(self._result(rep).status, ACS.INFO)

    def test_snake_case_keys_parsed(self):
        with tempfile.TemporaryDirectory() as d:
            adv = self._adv(d, [{
                "name": "snake",
                "vuln_report_filters": {
                    "fixability": "FIXABLE",
                    "severities": ["CRITICAL_VULNERABILITY_SEVERITY"]},
                "resource_scope": {"collection_scope": {"collection_id": "x"}}}])
            rep = ACS.Report()
            ACS.check_report_config_posture(adv, rep)
            # scoped + fixable + single severity -> no risk flags -> INFO
            self.assertEqual(self._result(rep).status, ACS.INFO)


if __name__ == "__main__":
    unittest.main()
