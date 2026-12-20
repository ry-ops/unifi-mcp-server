"""Offline tests: every spec operation has a tool, and each tool sends the right request.

Run with: uv run python -m unittest discover -s tests
No network access and no API key needed; HTTP is mocked.
"""
import asyncio, inspect, json, os, re, subprocess, sys, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["UNIFI_API_KEY"] = "test-key"
os.environ["UNIFI_CONSOLE_ID"] = "CONSOLE:1"
os.environ["UNIFI_SITE_ID"] = "11111111-1111-1111-1111-111111111111"
os.environ["UNIFI_READ_ONLY"] = "false"  # register every tool; ConfigTest covers the read-only default

import unifi_mcp.client as uc
import unifi_mcp.tools as unifi_tools
import unifi_mcp.guards as guards
import unifi_mcp.redact as redact
import unifi_mcp.audit as audit_mod
import unifi_mcp.setup_plan as setup_plan
import unifi_mcp.apply_setup as apply_setup
import unifi_mcp.protect_events as protect_events
from mcp.server.fastmcp import Image
import base64
import tempfile
import main

sys.path.insert(0, str(ROOT / "scripts"))
import generate_tools

# The generator's spec list is the only place the bundled spec files are named
SPECS = {e["api"]: ROOT / e["file"] for e in generate_tools.SPECS}
VERSIONS = {e["api"]: generate_tools.spec_version(e) for e in generate_tools.SPECS}

class FakeResponse:
    status_code, reason, text = 200, "OK", '{"data": [], "count": 0, "totalCount": 0}'
    url = ""
    content, headers = b"\xff\xd8jpeg", {"Content-Type": "image/jpeg"}
    def json(self):
        return json.loads(self.text)

def spec_operations(api):
    spec = json.loads(SPECS[api].read_text())
    for path, item in spec["paths"].items():
        for method, op in item.items():
            entry = next(e for e in generate_tools.SPECS if e["api"] == api)
            if method in ("get", "post", "put", "patch", "delete") and generate_tools.op_id_of(method, path, op) not in entry["skip"]:
                yield method.upper(), path, op

def sample_args(fn):
    args = {}
    for name, p in inspect.signature(fn).parameters.items():
        if p.default is not inspect.Parameter.empty:
            continue
        args[name] = {"body": {"example": True}, "file_base64": "aGk=", "file_name": "chime.mp3"}.get(name, 7 if "int" in str(p.annotation) else f"{name}-value")
    return args

class CoverageTest(unittest.TestCase):
    def test_every_spec_operation_has_one_tool(self):
        tools = {(o["api"], o["method"], o["path"]) for o in unifi_tools.OPERATIONS}
        for api in SPECS:
            for method, path, op in spec_operations(api):
                self.assertIn((api, method, path), tools, f"{method} {path} has no tool")
        self.assertEqual(len(tools), len(unifi_tools.OPERATIONS), "two tools share an operation")

    def test_network_operation_count(self):
        self.assertEqual(sum(o["api"] == "network" for o in unifi_tools.OPERATIONS),
                         len(list(spec_operations("network"))))
        self.assertTrue(all(VERSIONS["network"] in o["spec"] for o in unifi_tools.OPERATIONS if o["api"] == "network"))

    def test_generated_file_is_current(self):
        r = subprocess.run([sys.executable, str(ROOT / "scripts/generate_tools.py"), "--check"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr or r.stdout)

    def test_registered_tools_match_commands_md(self):
        names = {t.name for t in asyncio.run(main.mcp.list_tools())}
        expected = {o["name"] for o in unifi_tools.OPERATIONS if not o["optional"]} | {n for n, _ in generate_tools.HELPERS + generate_tools.WRITE_HELPERS}
        self.assertEqual(names, expected)
        commands = (ROOT / "docs/commands.md").read_text()
        for name in {o["name"] for o in unifi_tools.OPERATIONS} | {n for h in generate_tools.OPTIONAL_HELPERS.values() for n, _ in h}:
            self.assertIn(f"`{name}`", commands, name)

class RequestShapeTest(unittest.TestCase):
    def test_each_tool_sends_its_method_and_path(self):
        for op in unifi_tools.OPERATIONS:
            fn = unifi_tools.FUNCTIONS[op["name"]]
            args = sample_args(fn)
            with mock.patch.object(uc.SESSION, "request", return_value=FakeResponse()) as req:
                fn(**args)
            method, url = req.call_args.args
            kwargs = req.call_args.kwargs
            self.assertEqual(method, op["method"], op["name"])
            self.assertEqual(kwargs["headers"]["X-API-KEY"], "test-key")
            prefix = (uc.CLOUD_BASE + f"/v1/connector/consoles/CONSOLE:1/proxy/{op['api']}/integration"
                      if op["api"] in ("network", "protect", "innerspace") else uc.CLOUD_BASE)
            pattern = re.escape(op["path"]).replace(r"\{siteId\}", re.escape(os.environ["UNIFI_SITE_ID"]))
            pattern = re.sub(r"\\\{\w+\\\}", r"[^/]+", pattern)
            self.assertRegex(url, "^" + re.escape(prefix) + pattern + "$", op["name"])
            self.assertEqual(kwargs["json"], args.get("body"), op["name"])

    def test_query_parameters_drop_none(self):
        with mock.patch.object(uc.SESSION, "request", return_value=FakeResponse()) as req:
            unifi_tools.list_adopted_devices(filter="state.eq('ONLINE')")
        self.assertEqual(req.call_args.kwargs["params"], {"offset": 0, "limit": 25, "filter": "state.eq('ONLINE')"})

    def test_path_traversal_rejected(self):
        for bad in ("..", "a/b", "."):
            with self.assertRaises(uc.UniFiHTTPError):
                unifi_tools.get_adopted_device_details(device_id=bad)

    def test_offset_pagination(self):
        pages = [{"offset": 0, "count": 2, "totalCount": 3, "data": [1, 2]},
                 {"offset": 2, "count": 1, "totalCount": 3, "data": [3]}]
        responses = [mock.Mock(status_code=200, text=json.dumps(p), url="", json=lambda p=p: p) for p in pages]
        with mock.patch.object(uc.SESSION, "request", side_effect=responses):
            out = unifi_tools.list_adopted_devices(limit=2, all_pages=True)
        self.assertEqual(out["data"], [1, 2, 3])

class StartupTest(unittest.TestCase):
    def test_startup_writes_nothing_to_stdout_and_survives_cp1252(self):
        # Issue #39: startup output on stdout corrupts MCP stdio and emoji crash cp1252 consoles
        env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
        code = "import main; print('READY', len(main.OPERATIONS), file=__import__('sys').stderr)"
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr.decode("cp1252", "replace"))
        self.assertEqual(r.stdout, b"")
        self.assertIn(b"READY", r.stderr)

class SafetyTest(unittest.TestCase):
    def test_hints(self):
        ops = {o["name"]: o for o in unifi_tools.OPERATIONS}
        self.assertTrue(ops["list_adopted_devices"]["read_only"])
        self.assertTrue(ops["delete_network"]["destructive"])
        self.assertTrue(ops["execute_adopted_device_action"]["destructive"])
        self.assertTrue(ops["cloud_query_isp_metrics"]["read_only"])
        self.assertFalse(ops["create_network"]["read_only"])
        # A new personal WiFi password locks out the old one within seconds
        self.assertTrue(ops["issue_personal_wifi_password"]["destructive"])
        self.assertTrue(ops["end_hotspot_guest_access_by_filter"]["destructive"])
        self.assertTrue(ops["list_hotspot_guests"]["read_only"])
        # Creates that can cause an outage are marked destructive (3.0.0); harmless ones aren't
        for name in ("create_firewall_policy", "create_acl_rule", "create_network", "create_wifi_broadcast", "adopt_devices"):
            self.assertTrue(ops[name]["destructive"], name)
        for name in ("generate_vouchers", "create_custom_firewall_zone", "create_dns_policy", "create_traffic_matching_list"):
            self.assertFalse(ops[name]["destructive"], name)

    def test_requests_stay_on_api_ui_com(self):
        with self.assertRaises(uc.UniFiHTTPError):
            uc._request("GET", "https://example.com/v1/hosts")

    def test_describe_operation_inlines_body_schema(self):
        out = main.describe_operation("create_firewall_policy")
        self.assertEqual(out["method"], "POST")
        self.assertNotIn("$ref", json.dumps(out["request_body_schema"])[:200])
        self.assertIn("action", out["request_body_schema"]["properties"])

    def test_describe_operation_expands_variants(self):
        body = main.describe_operation("create_network")["request_body_schema"]
        self.assertEqual(set(body["variants"]), {"GATEWAY", "SWITCH", "UNMANAGED"})
        self.assertIn("ipv4Configuration", json.dumps(body["variants"]["GATEWAY"]))
        self.assertLess(len(json.dumps(main.describe_operation("create_firewall_policy"))), 60000)

def fake(status=200, payload=None, headers=None, url="https://api.ui.com/v1/connector/consoles/C/proxy/network/integration/v1/x"):
    text = json.dumps(payload) if payload is not None else ""
    return mock.Mock(status_code=status, reason="R", text=text, url=url, headers=headers or {},
                     json=lambda: json.loads(text))

class RetryTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(uc, "_sleep")
        self.sleep = p.start()
        self.addCleanup(p.stop)
        q = mock.patch.object(uc, "log")
        q.start()
        self.addCleanup(q.stop)

    def test_get_retries_on_gateway_errors_then_succeeds(self):
        seq = [fake(502), fake(503), fake(200, {"ok": 1})]
        with mock.patch.object(uc.SESSION, "request", side_effect=seq) as req:
            self.assertEqual(uc._request("GET", uc.CLOUD_BASE + "/v1/hosts"), {"ok": 1})
        self.assertEqual(req.call_count, 3)
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [1.0, 2.0])

    def test_retry_after_is_respected_and_capped(self):
        seq = [fake(429, headers={"Retry-After": "7"}), fake(429, headers={"Retry-After": "999"}), fake(200, {})]
        with mock.patch.object(uc.SESSION, "request", side_effect=seq):
            uc._request("GET", uc.CLOUD_BASE + "/v1/hosts")
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [7.0, uc.RETRY_AFTER_MAX_S])

    def test_writes_retry_429_but_not_gateway_errors(self):
        with mock.patch.object(uc.SESSION, "request", side_effect=[fake(429), fake(200, {})]) as req:
            uc._request("POST", uc.CLOUD_BASE + "/v1/x", body={})
        self.assertEqual(req.call_count, 2)
        with mock.patch.object(uc.SESSION, "request", side_effect=[fake(502)]) as req:
            with self.assertRaises(uc.UniFiHTTPError):
                uc._request("POST", uc.CLOUD_BASE + "/v1/x", body={})
        self.assertEqual(req.call_count, 1)

    def test_gives_up_with_a_plain_message_when_console_unreachable(self):
        with mock.patch.object(uc.SESSION, "request", return_value=fake(502)) as req:
            with self.assertRaisesRegex(uc.UniFiHTTPError, "couldn't reach the console"):
                uc._request("GET", uc.CLOUD_BASE + "/v1/connector/consoles/C/proxy/network/integration/v1/x")
        self.assertEqual(req.call_count, 1 + uc.RETRY_ATTEMPTS)

    def test_401_says_the_key_is_bad_and_where_it_came_from(self):
        with mock.patch.object(uc.SESSION, "request", return_value=fake(401)), \
                mock.patch.object(uc, "KEY_SOURCE", "macOS Keychain"):
            with self.assertRaisesRegex(uc.UniFiHTTPError, r"rejected the API key \(401\), from macOS Keychain.*API Keys"):
                uc._request("GET", uc.CLOUD_BASE + "/v1/hosts")

    def test_connection_errors_retry_for_get_only(self):
        err = uc.requests.ConnectionError("boom")
        with mock.patch.object(uc.SESSION, "request", side_effect=[err, fake(200, {"ok": 1})]):
            self.assertEqual(uc._request("GET", uc.CLOUD_BASE + "/v1/hosts"), {"ok": 1})
        with mock.patch.object(uc.SESSION, "request", side_effect=[err]) as req:
            with self.assertRaisesRegex(uc.UniFiHTTPError, "UNIFI_TIMEOUT_S"):
                uc._request("DELETE", uc.CLOUD_BASE + "/v1/x")
        self.assertEqual(req.call_count, 1)

class PagingCapTest(unittest.TestCase):
    def pages(self, total, size, start=0):
        out, off = [], start
        while off < total:
            n = min(size, total - off)
            out.append(fake(200, {"offset": off, "limit": size, "count": n, "totalCount": total,
                                  "data": list(range(off, off + n))}))
            off += n
        return out

    def test_all_pages_uses_the_largest_page_size(self):
        with mock.patch.object(uc.SESSION, "request", side_effect=self.pages(250, 200)) as req:
            out = unifi_tools.list_adopted_devices(all_pages=True)
        self.assertEqual(req.call_args_list[0].kwargs["params"]["limit"], 200)
        self.assertEqual(out["count"], 250)
        self.assertNotIn("truncated", out)

    def test_all_pages_stops_at_max_items(self):
        with mock.patch.object(uc, "MAX_ITEMS", 300), \
             mock.patch.object(uc.SESSION, "request", side_effect=self.pages(1000, 200)) as req:
            out = unifi_tools.list_connected_clients(all_pages=True)
        self.assertEqual(req.call_count, 2)
        self.assertEqual((out["count"], out["totalCount"], len(out["data"])), (300, 1000, 300))
        self.assertTrue(out["truncated"])
        self.assertIn("offset=300", out["note"])

    def test_total_count_is_kept_when_starting_from_an_offset(self):
        with mock.patch.object(uc.SESSION, "request", side_effect=self.pages(450, 200, start=100)) as req:
            out = unifi_tools.list_adopted_devices(offset=100, all_pages=True)
        self.assertEqual(req.call_count, 2)  # no extra empty page
        self.assertEqual((out["offset"], out["count"], out["totalCount"]), (100, 350, 450))

    def test_cloud_all_pages_stops_at_max_items_and_hands_back_the_token(self):
        pages = [fake(200, {"data": [1, 2], "nextToken": "t1"}), fake(200, {"data": [3, 4], "nextToken": "t2"})]
        with mock.patch.object(uc, "MAX_ITEMS", 4), mock.patch.object(uc.SESSION, "request", side_effect=pages):
            out = unifi_tools.cloud_list_devices(all_pages=True)
        self.assertEqual(out["data"], [1, 2, 3, 4])
        self.assertTrue(out["truncated"])
        self.assertEqual(out["nextToken"], "t2")

    def test_site_helpers_are_not_capped(self):
        with mock.patch.object(uc, "MAX_ITEMS", 10), \
             mock.patch.object(uc.SESSION, "request", side_effect=self.pages(250, 200)):
            self.assertEqual(len(uc.paginate("/v1/sites/{siteId}/clients")), 250)

class ConfigTest(unittest.TestCase):
    def test_bad_numbers_fail_with_a_clear_message(self):
        for raw in ("30s", "0", "-5"):
            with mock.patch.dict(os.environ, {"UNIFI_TIMEOUT_S": raw}):
                with self.assertRaisesRegex(uc.UniFiConfigError, "UNIFI_TIMEOUT_S"):
                    uc.env_int("UNIFI_TIMEOUT_S", 30, 1, 600)
        with mock.patch.dict(os.environ, {"UNIFI_TIMEOUT_S": " 45 "}):
            self.assertEqual(uc.env_int("UNIFI_TIMEOUT_S", 30, 1, 600), 45)

    def test_read_only_is_the_default(self):
        # An empty value counts as unset; a variable already in the environment also stops secrets.env setting it
        env = {**os.environ, "UNIFI_READ_ONLY": ""}
        code = ("import asyncio, main, sys; names = {t.name for t in asyncio.run(main.mcp.list_tools())}; "
                "print(main.uc.READ_ONLY, len(names), 'delete_network' in names, 'list_networks' in names, file=sys.stderr)")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        read_only = sum(o["read_only"] and not o["optional"] for o in unifi_tools.OPERATIONS) + len(generate_tools.HELPERS)
        self.assertEqual(r.stderr.split()[-4:], ["True", str(read_only), "False", "True"])

    def test_read_only_needs_a_clear_true_or_false(self):
        for raw, want in (("false", False), ("0", False), ("No", False), ("true", True), ("on", True)):
            with mock.patch.dict(os.environ, {"UNIFI_READ_ONLY": raw}):
                self.assertEqual(uc.env_bool("UNIFI_READ_ONLY", True), want, raw)
        with mock.patch.dict(os.environ, {"UNIFI_READ_ONLY": "flase"}):
            with self.assertRaisesRegex(uc.UniFiConfigError, "true or false"):
                uc.env_bool("UNIFI_READ_ONLY", True)

    def test_server_refuses_to_start_with_a_bad_timeout(self):
        env = {**os.environ, "UNIFI_TIMEOUT_S": "30s"}
        r = subprocess.run([sys.executable, "-c", "import main"], cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("UNIFI_TIMEOUT_S must be a whole number", r.stderr)

class ForceGuardTest(unittest.TestCase):
    NET = "22222222-2222-2222-2222-222222222222"

    def respond(self, refs):
        """Fake console: network details, references, and the DELETE itself."""
        def handler(method, url, **kw):
            if method == "DELETE":
                return fake(200, {})
            if url.endswith("/references"):
                return fake(200, {"referenceResources": refs})
            return fake(200, {"id": self.NET, "name": "IoT", "vlanId": 40})
        return mock.patch.object(uc.SESSION, "request", side_effect=handler)

    REFS = [{"resourceType": "CLIENT", "referenceCount": 2, "references": [{"referenceId": "c1"}, {"referenceId": "c2"}]},
            {"resourceType": "WAN", "referenceCount": 0, "references": []}]

    def deletes(self, req):
        return [c for c in req.call_args_list if c.args[0] == "DELETE"]

    def test_force_without_confirmation_lists_the_impact_and_deletes_nothing(self):
        with self.respond(self.REFS) as req:
            with self.assertRaisesRegex(guards.UniFiGuardError, r"Not deleted.*confirm_force='[0-9a-f]{12}'.*CLIENT"):
                guards.delete_network(network_id=self.NET, force=True)
        self.assertEqual(self.deletes(req), [])

    def test_force_with_the_right_code_deletes(self):
        with self.respond(self.REFS):
            impact = guards.network_impact(self.NET, None)
        code = guards._code(impact)
        with self.respond(self.REFS) as req:
            guards.delete_network(network_id=self.NET, force=True, confirm_force=code)
        (call,) = self.deletes(req)
        self.assertEqual(call.kwargs["params"], {"force": True})

    def test_code_stops_working_when_references_change(self):
        with self.respond(self.REFS):
            code = guards._code(guards.network_impact(self.NET, None))
        more = self.REFS + [{"resourceType": "DEVICE", "referenceCount": 1, "references": [{"referenceId": "d1"}]}]
        with self.respond(more) as req:
            with self.assertRaisesRegex(guards.UniFiGuardError, "doesn't match"):
                guards.delete_network(network_id=self.NET, force=True, confirm_force=code)
        self.assertEqual(self.deletes(req), [])

    def test_unreferenced_network_and_plain_deletes_go_straight_through(self):
        with self.respond([{"resourceType": "CLIENT", "referenceCount": 0, "references": []}]) as req:
            guards.delete_network(network_id=self.NET, force=True)
        self.assertEqual(len(self.deletes(req)), 1)
        with self.respond(self.REFS) as req:
            guards.delete_network(network_id=self.NET)
        self.assertEqual(len(self.deletes(req)), 1)
        self.assertEqual(req.call_count, 1)  # no lookups without force

    def test_force_is_refused_when_references_cannot_be_read(self):
        def handler(method, url, **kw):
            if method == "DELETE":
                return fake(200, {})
            if url.endswith("/references"):
                return fake(500, {"code": "api.unexpected-error"})
            return fake(200, {"id": self.NET, "name": "SECURITY"})
        with mock.patch.object(uc.SESSION, "request", side_effect=handler) as req:
            with self.assertRaisesRegex(guards.UniFiGuardError, "couldn't provide it"):
                guards.delete_network(network_id=self.NET, force=True, confirm_force="anything")
        self.assertEqual(self.deletes(req), [])

    def test_wifi_force_always_needs_confirmation(self):
        with self.respond([]) as req:
            with self.assertRaisesRegex(guards.UniFiGuardError, "can't list what uses a Wi-Fi broadcast"):
                guards.delete_wifi_broadcast(wifi_broadcast_id=self.NET, force=True)
        self.assertEqual(self.deletes(req), [])

    def test_guarded_tools_are_what_the_server_registers(self):
        tools = {t.name: t for t in asyncio.run(main.mcp.list_tools())}
        for name in guards.GUARDED:
            extra = "confirm_force" if name.startswith("delete_") else "confirm_impact"
            self.assertIn(extra, tools[name].inputSchema["properties"], name)
            gen_params = set(inspect.signature(unifi_tools.FUNCTIONS[name]).parameters)
            self.assertEqual(set(inspect.signature(guards.GUARDED[name]).parameters), gen_params | {extra}, name)

class RedactTest(unittest.TestCase):
    WIFI = "33333333-3333-3333-3333-333333333333"
    CURRENT = {"id": WIFI, "name": "Home", "enabled": True,
               "securityConfiguration": {"type": "WPA2_PERSONAL", "passphrase": "real-secret-1",
                                         "presharedKeys": [{"network": {"networkId": "n1"}, "passphrase": "ppsk-one"},
                                                           {"network": {"networkId": "n2"}, "passphrase": "ppsk-two"}]}}

    def tool(self, name):
        fn = {t.name: t for t in main.mcp._tool_manager.list_tools()}[name].fn
        return getattr(fn, "sync", fn)

    def console(self, sent):
        def handler(method, url, **kw):
            if method == "GET":
                return fake(200, self.CURRENT)
            sent.append(kw.get("json"))
            return fake(200, {**kw.get("json", {}), "id": self.WIFI})
        return mock.patch.object(uc.SESSION, "request", side_effect=handler)

    def test_spec_secret_fields(self):
        self.assertEqual(set(unifi_tools.SECRET_FIELDS), {"passphrase", "password"})
        self.assertEqual({o["name"] for o in unifi_tools.OPERATIONS if o["body_has_secrets"]},
                         {"create_wifi_broadcast", "update_wifi_broadcast", "mobility_update_wifi_settings"})

    def test_results_hide_secrets_everywhere(self):
        with self.console([]):
            out = self.tool("get_wifi_broadcast_details")(wifi_broadcast_id=self.WIFI)
        text = json.dumps(out)
        self.assertNotIn("real-secret-1", text)
        self.assertNotIn("ppsk-", text)
        self.assertEqual(out["securityConfiguration"]["passphrase"], redact.PLACEHOLDER)
        self.assertEqual(out["name"], "Home")
        guest = {"data": [{"id": "g", "personalWifiPassword": {"ssid": "Guests", "password": "guest-pw", "chosenByGuest": False}}]}
        self.assertEqual(redact.redact(guest)["data"][0]["personalWifiPassword"],
                         {"ssid": "Guests", "password": redact.PLACEHOLDER, "chosenByGuest": False})
        # Backstop for responses the specs don't describe; non-string and empty values are left alone
        self.assertEqual(redact.redact({"radiusSecret": "x", "presharedKeyNetworkIds": ["n1"], "password": ""}),
                         {"radiusSecret": redact.PLACEHOLDER, "presharedKeyNetworkIds": ["n1"], "password": ""})

    def test_update_keeps_the_current_secret_when_sent_redacted(self):
        with self.console([]):
            body = self.tool("get_wifi_broadcast_details")(wifi_broadcast_id=self.WIFI)
        body["name"] = "Home renamed"
        body["securityConfiguration"]["presharedKeys"].reverse()  # matched by network, not position
        sent = []
        with self.console(sent):
            out = self.tool("update_wifi_broadcast")(wifi_broadcast_id=self.WIFI, body=body)
        (put,) = sent
        self.assertEqual(put["securityConfiguration"]["passphrase"], "real-secret-1")
        self.assertEqual([k["passphrase"] for k in put["securityConfiguration"]["presharedKeys"]], ["ppsk-two", "ppsk-one"])
        self.assertEqual(put["name"], "Home renamed")
        self.assertNotIn("real-secret-1", json.dumps(out))  # the response is redacted too

    def test_a_new_secret_is_sent_as_given(self):
        sent = []
        body = json.loads(json.dumps(self.CURRENT))
        body["securityConfiguration"]["passphrase"] = "brand-new-secret"
        body["securityConfiguration"].pop("presharedKeys")
        with self.console(sent) as req:
            self.tool("update_wifi_broadcast")(wifi_broadcast_id=self.WIFI, body=body)
        self.assertEqual(sent[0]["securityConfiguration"]["passphrase"], "brand-new-secret")
        self.assertEqual([c.args[0] for c in req.call_args_list], ["PUT"])  # no lookup needed

    def test_placeholder_refused_where_it_cannot_be_kept(self):
        with self.console([]):
            with self.assertRaisesRegex(redact.UniFiSecretError, "no current value"):
                self.tool("create_wifi_broadcast")(body={"name": "x", "securityConfiguration": {"passphrase": redact.PLACEHOLDER}})
        body = json.loads(json.dumps(self.CURRENT))
        body["securityConfiguration"]["presharedKeys"] = [{"network": {"networkId": "n9"}, "passphrase": redact.PLACEHOLDER}]
        sent = []
        with self.console(sent):
            with self.assertRaisesRegex(redact.UniFiSecretError, "matches 0 current entries"):
                self.tool("update_wifi_broadcast")(wifi_broadcast_id=self.WIFI, body=body)
        self.assertEqual(sent, [])

    def test_errors_hide_secrets(self):
        err = fake(400, {"message": "bad", "request": {"passphrase": "leaky", "name": "x"}})
        with mock.patch.object(uc.SESSION, "request", return_value=err):
            with self.assertRaises(uc.UniFiHTTPError) as cm:
                self.tool("list_wifi_broadcasts")()
        self.assertNotIn("leaky", str(cm.exception))
        self.assertIn(redact.PLACEHOLDER, str(cm.exception))

    def test_opt_out_shows_secrets(self):
        with mock.patch.object(uc, "SHOW_SECRETS", True), self.console([]):
            out = self.tool("get_wifi_broadcast_details")(wifi_broadcast_id=self.WIFI)
        self.assertEqual(out["securityConfiguration"]["passphrase"], "real-secret-1")

    def test_wrapping_keeps_the_tool_schema(self):
        tools = {t.name: t for t in asyncio.run(main.mcp.list_tools())}
        self.assertEqual(set(tools["update_wifi_broadcast"].inputSchema["properties"]), {"wifi_broadcast_id", "body", "site_id"})
        self.assertIn("confirm_force", tools["delete_network"].inputSchema["properties"])  # guard still in place
        self.assertTrue(tools["update_wifi_broadcast"].description.startswith("Update Wifi Broadcast."))

class AuditTest(unittest.TestCase):
    Z = {"int": "11111111-0000-0000-0000-000000000001", "iot": "11111111-0000-0000-0000-000000000002",
         "empty": "11111111-0000-0000-0000-000000000003", "ext": "11111111-0000-0000-0000-000000000004"}

    def console(self):
        z = self.Z
        def net(i, name, isolated=False, guard=True, mdns=False):
            return {"id": f"n{i}", "name": name, "zoneId": z["int"], "isolationEnabled": isolated, "mdnsForwardingEnabled": mdns,
                    "internetAccessEnabled": True, "ipv4Configuration": {"dhcpConfiguration": {"mode": "SERVER"}},
                    **({"dhcpGuarding": {"trustedDhcpServerIpAddresses": ["10.0.0.1"]}} if guard else {})}
        nets = {"n1": net(1, "LAN"), "n2": net(2, "LAB"), "n3": net(3, "CAMS", isolated=True, guard=False, mdns=True)}
        zones = [{"id": z["int"], "name": "Internal", "networkIds": ["n1", "n2", "n3"], "metadata": {"origin": "SYSTEM_DEFINED"}},
                 {"id": z["iot"], "name": "IoT", "networkIds": [], "metadata": {"origin": "USER_DEFINED"}},
                 {"id": z["empty"], "name": "Spare", "networkIds": [], "metadata": {"origin": "USER_DEFINED"}},
                 {"id": z["ext"], "name": "External", "networkIds": [], "metadata": {"origin": "SYSTEM_DEFINED"}},
                 {"id": "11111111-0000-0000-0000-000000000005", "name": "Hotspot", "networkIds": [], "metadata": {"origin": "SYSTEM_DEFINED"}}]
        def pol(name, src, dst, action, origin="USER_DEFINED", index=10000, **kw):
            return {"id": name, "name": name, "enabled": kw.pop("enabled", True), "index": index, "action": {"type": action},
                    "source": {"zoneId": z[src], **kw.pop("source", {})}, "destination": {"zoneId": z[dst]},
                    "loggingEnabled": kw.pop("logging", True), "metadata": {"origin": origin}, **kw}
        policies = [
            pol("default int", "int", "int", "ALLOW", "SYSTEM_DEFINED", 2147483647),
            pol("established", "int", "int", "ALLOW", "DERIVED", 30000, connectionStateFilter=["ESTABLISHED"]),
            pol("trusted", "int", "int", "ALLOW", logging=False,
                source={"trafficFilter": {"type": "MAC_ADDRESS", "macAddressFilter": {"macAddresses": ["aa:bb:cc:dd:ee:01", "aa:bb:cc:dd:ee:02"]}}}),
            pol("iot block", "iot", "int", "BLOCK", logging=False),
            pol("old", "int", "ext", "BLOCK", enabled=False),
        ]
        wifi = {
            "w1": {"id": "w1", "name": "Open", "enabled": True, "network": {"type": "SPECIFIC", "networkId": "n3"},
                   "securityConfiguration": {"type": "OPEN"}, "clientFilteringPolicy": {"action": "ALLOW", "macAddressFilter": ["aa:bb:cc:dd:ee:03"]},
                   "clientIsolationEnabled": False},
            "w2": {"id": "w2", "name": "Old", "enabled": True, "network": {"type": "SPECIFIC", "networkId": "n1"},
                   "securityConfiguration": {"type": "WPA2_PERSONAL", "passphrase": "do-not-show"}, "clientIsolationEnabled": False,
                   "mdnsProxyConfiguration": {"mode": "AUTO"}},
            "w3": {"id": "w3", "name": "Off", "enabled": False, "securityConfiguration": {"type": "OPEN"}},
        }
        page = lambda items: (lambda **kw: {"data": list(items), "totalCount": len(items)})
        patches = [
            mock.patch.object(unifi_tools, "list_networks", page([{"id": k, "name": v["name"]} for k, v in nets.items()])),
            mock.patch.object(unifi_tools, "get_network_details", lambda network_id, site_id=None: nets[network_id]),
            mock.patch.object(unifi_tools, "list_firewall_zones", page(zones)),
            mock.patch.object(unifi_tools, "list_firewall_policies", page(policies)),
            mock.patch.object(unifi_tools, "list_wifi_broadcasts", page([{"id": k, "name": v["name"]} for k, v in wifi.items()])),
            mock.patch.object(unifi_tools, "get_wifi_broadcast_details", lambda wifi_broadcast_id, site_id=None: wifi[wifi_broadcast_id]),
            mock.patch.object(unifi_tools, "list_adopted_devices", page([{"id": "d1", "name": "core switch", "firmwareUpdatable": True},
                                                                         {"id": "d2", "name": "ap", "firmwareUpdatable": False}])),
        ]
        return patches

    def run_audit(self, extra=(), tier="hardened"):
        patches = self.console() + list(extra)
        for p in patches:
            p.start()
        self.addCleanup(mock.patch.stopall)
        return main.audit_network(site_id="site-1", tier=tier)

    def find(self, out, check, subject_part):
        cats = {"segmentation": ("zone", "network")}.get(check, (check,))
        return [f for f in out["findings"] if f["id"].split(".")[0] in cats and subject_part in f["subject"]]

    def test_findings(self):
        out = self.run_audit()
        self.assertEqual(out["zone_defaults"], {"Internal -> Internal": "ALLOW"})
        self.assertEqual(out["segmentation"], {"Internal": ["CAMS", "LAB", "LAN"]})
        (shared,) = self.find(out, "segmentation", "zone Internal")
        self.assertIn("Not isolated: LAB, LAN", shared["finding"])
        (iot,) = self.find(out, "segmentation", "zone IoT")
        self.assertEqual(iot["severity"], "medium")
        self.assertIn("iot block", iot["finding"])
        (spare,) = self.find(out, "segmentation", "Spare")
        self.assertEqual(spare["severity"], "low")
        (open_wifi,) = [f for f in self.find(out, "wifi", "Open") if "open" in f["finding"]]
        self.assertEqual(open_wifi["severity"], "high")
        self.assertIn("MAC allowlist of 1", open_wifi["finding"])
        self.assertTrue([f for f in self.find(out, "wifi", "Open") if "reach each other" in f["finding"]])
        self.assertTrue(self.find(out, "wifi", "Old"))
        self.assertFalse(self.find(out, "wifi", "Off"), "disabled broadcasts aren't audited")
        (dhcp,) = self.find(out, "dhcp", "CAMS")
        self.assertIn("1 of 3 networks", dhcp["finding"])
        (mac,) = self.find(out, "firewall", "policy trusted")
        self.assertIn("2 addresses", mac["finding"])
        self.assertIn("Logging is off", mac["finding"])
        self.assertTrue(self.find(out, "firewall", "iot block"))
        self.assertTrue([f for f in self.find(out, "firewall", "old") if f["severity"] == "info"])
        self.assertTrue(self.find(out, "mdns", "CAMS"))
        (fw,) = self.find(out, "firmware", "core switch")
        self.assertEqual(fw["tier"], "essentials")
        (cam,) = self.find(out, "segmentation", "network CAMS")
        self.assertEqual(cam["tier"], "hardened")
        self.assertEqual(mac["tier"], "hardened")
        self.assertEqual(open_wifi["tier"], "essentials")
        order = [(audit_mod.TIERS.index(f["tier"]) if f["tier"] else 3, audit_mod.SEVERITY.index(f["severity"])) for f in out["findings"]]
        self.assertEqual(order, sorted(order))
        self.assertTrue(any("group rekey" in n for n in out["not_checked"]))
        self.assertTrue(any("mDNS proxy mode: not returned for Open" in n for n in out["not_checked"]))
        self.assertTrue(any("IDS/IPS" in n for n in out["not_checked"]))
        text = json.dumps(out)
        self.assertNotIn("do-not-show", text)
        self.assertNotIn("aa:bb:cc", text, "the audit reports MAC counts, not MACs")

    def test_tiers(self):
        out = self.run_audit(tier="essentials")
        self.assertEqual(out["meets"], "none")
        self.assertEqual({f["tier"] for f in out["findings"]} - {None}, {"essentials"})
        self.assertEqual(out["gaps"]["essentials"], 3)  # open Wi-Fi, DHCP guarding, firmware
        self.assertGreater(out["gaps"]["recommended"], 0)
        rec = self.run_audit(tier="recommended")
        self.assertEqual({f["tier"] for f in rec["findings"]} - {None}, {"essentials", "recommended"})
        self.assertEqual(rec["gaps"], out["gaps"], "gaps count every tier, whatever was asked for")
        with self.assertRaises(uc.UniFiConfigError):
            audit_mod.audit("site-1", "expert")

    def test_meets_the_highest_tier_without_gaps(self):
        def clean(**kw):
            return {"data": [], "totalCount": 0}
        empty = [mock.patch.object(unifi_tools, n, clean) for n in
                 ("list_networks", "list_firewall_policies", "list_wifi_broadcasts", "list_adopted_devices")]
        out = self.run_audit(empty)
        self.assertEqual(out["meets"], "essentials")  # only the unused custom zones remain, a Recommended gap
        self.assertEqual(out["gaps"], {"essentials": 0, "recommended": 1, "hardened": 0})
        self.assertIsNone(out["meets_note"])
        mock.patch.stopall()
        out = self.run_audit(empty + [mock.patch.object(unifi_tools, "list_firewall_zones", clean)])
        self.assertEqual(out["meets"], "hardened")
        mock.patch.stopall()
        def broken(**kw):
            raise uc.UniFiHTTPError("500")
        out = self.run_audit(empty + [mock.patch.object(unifi_tools, "list_firewall_zones", broken)])
        self.assertEqual(out["meets"], "hardened")
        self.assertIn("may not fully meet", out["meets_note"])

    def test_accepted_exceptions(self):
        accept = "wifi.open:Open = cameras can't do WPA; dhcp.unguarded:*; firewall.block-unlogged:iot block; wifi.open:Gone"
        with mock.patch.dict(os.environ, {"UNIFI_AUDIT_ACCEPT": accept}):
            out = self.run_audit(tier="essentials")
        ids = {f["id"] for f in out["accepted"]}
        self.assertEqual(ids, {"wifi.open:Open", "dhcp.unguarded:CAMS"})  # only up to the tier asked for
        with mock.patch.dict(os.environ, {"UNIFI_AUDIT_ACCEPT": accept}):
            out = self.run_audit(tier="hardened")
        self.assertIn("firewall.block-unlogged:iot block", {f["id"] for f in out["accepted"]})
        self.assertEqual(out["gaps"]["essentials"], 1)  # firmware is still waiting
        self.assertNotIn("wifi.open:Open", {f["id"] for f in out["findings"]})
        reason = next(f["reason"] for f in out["accepted"] if f["id"] == "wifi.open:Open")
        self.assertEqual(reason, "cameras can't do WPA")
        self.assertEqual(out["unmatched_exceptions"], ["wifi.open:Gone"])
        self.assertIn("UNIFI_AUDIT_ACCEPT", out["how_to_accept"])

    def test_grouped_findings_list_each_id(self):
        out = self.run_audit([mock.patch.object(unifi_tools, "list_adopted_devices",
                                                lambda **kw: {"data": [{"id": "a", "name": "sw1", "firmwareUpdatable": True},
                                                                       {"id": "b", "name": "sw2", "firmwareUpdatable": True}]})])
        (fw,) = self.find(out, "firmware", "sw1")
        self.assertEqual(fw["id"], "firmware.update-waiting:*")
        self.assertEqual(fw["ids"], ["firmware.update-waiting:sw1", "firmware.update-waiting:sw2"])
        mock.patch.stopall()
        with mock.patch.dict(os.environ, {"UNIFI_AUDIT_ACCEPT": "firmware.update-waiting:sw1"}):
            out = self.run_audit([mock.patch.object(unifi_tools, "list_adopted_devices",
                                                    lambda **kw: {"data": [{"id": "a", "name": "sw1", "firmwareUpdatable": True},
                                                                           {"id": "b", "name": "sw2", "firmwareUpdatable": True}]})])
        (fw,) = self.find(out, "firmware", "sw2")
        self.assertEqual(fw["id"], "firmware.update-waiting:sw2")
        self.assertNotIn("ids", fw)

    def test_exception_parsing(self):
        self.assertEqual(audit_mod.parse_exceptions(" a.b:x = why = because ;; c.d:* ;"), {"a.b:x": "why = because", "c.d:*": ""})

    def test_a_failed_read_is_reported_not_raised(self):
        def broken(**kw):
            raise uc.UniFiHTTPError("500 from the console")
        out = self.run_audit([mock.patch.object(unifi_tools, "list_firewall_policies", broken)])
        self.assertTrue(any(n.startswith("firewall policies: the console returned an error") for n in out["not_checked"]))
        self.assertFalse(self.find(out, "firewall", ""))
        self.assertTrue(self.find(out, "wifi", "Open"), "other checks still run")

    def test_registered_read_only(self):
        tools = {t.name: t for t in asyncio.run(main.mcp.list_tools())}
        self.assertTrue(tools["audit_network"].annotations.readOnlyHint)
        self.assertIn("audit_network", {p.name for p in asyncio.run(main.mcp.list_prompts())})

class BlastRadiusTest(unittest.TestCase):
    GW, SW, AP, MESH, CAM = (f"{c * 8}-0000-0000-0000-000000000000" for c in "abcde")

    def console(self, sent, broken=False):
        devices = {
            self.GW: {"name": "gateway", "model": "UDM Pro", "uplink": None, "ports": []},
            self.SW: {"name": "switch", "model": "USW 24 PoE", "uplink": self.GW,
                      "ports": [{"idx": 1, "state": "UP", "poe": {"enabled": True, "state": "UP"}},
                                {"idx": 2, "state": "UP", "poe": {"enabled": True, "state": "DOWN"}}]},
            self.AP: {"name": "office ap", "model": "U6+", "uplink": self.SW, "ports": []},
            self.MESH: {"name": "garage ap", "model": "AC Pro", "uplink": self.AP, "ports": []},
            self.CAM: {"name": "leaf switch", "model": "USW Flex", "uplink": self.SW,
                       "ports": [{"idx": 3, "state": "UP", "poe": {"enabled": True, "state": "UP"}}]},
        }
        clients = [{"uplinkDeviceId": self.AP}, {"uplinkDeviceId": self.MESH}, {"uplinkDeviceId": self.GW}]
        def handler(method, url, **kw):
            if method == "POST":
                sent.append((url, kw.get("json")))
                return fake(200, {})
            if broken and "/devices" in url:
                return fake(500, {"message": "boom"})
            tail = url.split("/devices")[-1].strip("/") if "/devices" in url else None
            if url.endswith("/clients") or "/clients?" in url:
                return fake(200, {"data": clients, "totalCount": len(clients), "offset": 0, "limit": 200})
            if tail == "" or (tail and tail.startswith("?")):
                return fake(200, {"data": [{"id": i, "name": d["name"], "model": d["model"], "state": "ONLINE"} for i, d in devices.items()],
                                  "totalCount": len(devices), "offset": 0, "limit": 200})
            d = devices[tail.split("?")[0]]
            return fake(200, {"id": tail, "name": d["name"], "model": d["model"], "interfaces": {"ports": d["ports"]},
                              **({"uplink": {"deviceId": d["uplink"]}} if d["uplink"] else {})})
        return mock.patch.object(uc.SESSION, "request", side_effect=handler)

    def tool(self, name):
        fn = {t.name: t for t in main.mcp._tool_manager.list_tools()}[name].fn
        return getattr(fn, "sync", fn)

    def refused(self, call):
        with self.assertRaises(guards.UniFiGuardError) as cm:
            call()
        msg = str(cm.exception)
        code = msg.split("confirm_impact='")[1].split("'")[0]
        impact = json.loads(msg.split("Impact: ", 1)[1])
        return msg, code, impact

    def test_gateway_restart_needs_confirming(self):
        sent, restart = [], self.tool("execute_adopted_device_action")
        with self.console(sent):
            msg, code, impact = self.refused(lambda: restart(device_id=self.GW, body={"action": "RESTART"}))
            self.assertTrue(impact["is_gateway"])
            self.assertIn("loses its connection", msg)
            self.assertEqual(len(impact["devices_behind_it"]), 4)
            self.assertEqual(impact["clients_connected_through_them"], 3)
            self.assertEqual(sent, [])
            _, again, _ = self.refused(lambda: restart(device_id=self.GW, body={"action": "RESTART"}, confirm_impact="nope"))
            self.assertEqual(again, code)
            restart(device_id=self.GW, body={"action": "RESTART"}, confirm_impact=code)
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0][0].endswith(f"/devices/{self.GW}/actions"))

    def test_upstream_ap_needs_confirming_leaf_does_not(self):
        sent, restart = [], self.tool("execute_adopted_device_action")
        with self.console(sent):
            msg, _, impact = self.refused(lambda: restart(device_id=self.AP, body={"action": "RESTART"}))
            self.assertFalse(impact["is_gateway"])
            self.assertEqual([d["name"] for d in impact["devices_behind_it"]], ["garage ap"])
            self.assertEqual(impact["clients_connected_through_them"], 2)
            restart(device_id=self.MESH, body={"action": "RESTART"})
        self.assertEqual(len(sent), 1)

    def test_powered_port_with_devices_behind_the_switch_needs_confirming(self):
        sent, cycle = [], self.tool("execute_port_action")
        with self.console(sent):
            msg, code, impact = self.refused(lambda: cycle(device_id=self.SW, port_idx=1, body={"action": "POWER_CYCLE"}))
            self.assertIn("doesn't say which one", msg)
            names = {c["name"]: [b["name"] for b in c["devices_behind_it"]] for c in impact["could_be_powering"]}
            self.assertEqual(names, {"office ap": ["garage ap"], "leaf switch": []})
            cycle(device_id=self.SW, port_idx=2, body={"action": "POWER_CYCLE"})  # PoE not delivering: nothing to cut
            cycle(device_id=self.CAM, port_idx=3, body={"action": "POWER_CYCLE"})  # nothing uplinks through it
            cycle(device_id=self.SW, port_idx=1, body={"action": "POWER_CYCLE"}, confirm_impact=code)
        self.assertEqual(len(sent), 3)

    def test_unreadable_topology_refuses(self):
        sent, restart = [], self.tool("execute_adopted_device_action")
        with self.console(sent, broken=True):
            with self.assertRaisesRegex(guards.UniFiGuardError, "couldn't read the device topology"):
                restart(device_id=self.GW, body={"action": "RESTART"})
        self.assertEqual(sent, [])

    def test_schema_offers_confirm_impact(self):
        tools = {t.name: t for t in asyncio.run(main.mcp.list_tools())}
        for name in ("execute_adopted_device_action", "execute_port_action"):
            self.assertIn("confirm_impact", tools[name].inputSchema["properties"])
            self.assertTrue(tools[name].annotations.destructiveHint)

class McpFeaturesTest(unittest.TestCase):
    """Elicitation and progress, through a real MCP client session (in memory)."""
    GW, SW, AP, MESH, CAM = BlastRadiusTest.GW, BlastRadiusTest.SW, BlastRadiusTest.AP, BlastRadiusTest.MESH, BlastRadiusTest.CAM
    console = BlastRadiusTest.console

    def call(self, name, args, elicit=None, progress=None):
        from mcp.shared.memory import create_connected_server_and_client_session as connect
        async def run():
            async with connect(main.mcp, elicitation_callback=elicit) as session:
                return await session.call_tool(name, args, progress_callback=progress)
        return asyncio.run(run())

    def test_handshake_reports_this_package_version(self):
        import tomllib
        want = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
        self.assertEqual(main.mcp._mcp_server.create_initialization_options().server_version, want)
        self.assertEqual(main.VERSION, want)

    def answer(self, action, confirm=True):
        from mcp import types
        asked = []
        async def elicit(context, params):
            asked.append(params.message)
            return types.ElicitResult(action=action, content={"confirm": confirm} if action == "accept" else None)
        return elicit, asked

    def restart_gateway(self, elicit):
        sent = []
        with self.console(sent):
            result = self.call("execute_adopted_device_action", {"device_id": self.GW, "body": {"action": "RESTART"}}, elicit)
        return result, sent

    def test_user_says_yes_in_the_client(self):
        elicit, asked = self.answer("accept")
        result, sent = self.restart_gateway(elicit)
        self.assertFalse(result.isError, result.content)
        self.assertEqual(len(asked), 1)
        self.assertIn("Restarting 'gateway'", asked[0])
        self.assertEqual([body for _, body in sent], [{"action": "RESTART"}])

    def test_no_or_cancel_changes_nothing(self):
        for action, confirm in (("decline", True), ("cancel", True), ("accept", False)):
            elicit, asked = self.answer(action, confirm)
            result, sent = self.restart_gateway(elicit)
            self.assertTrue(result.isError)
            self.assertIn("Not done", result.content[0].text)
            self.assertEqual(sent, [], action)

    def test_clients_without_elicitation_get_the_confirm_code(self):
        result, sent = self.restart_gateway(None)
        self.assertTrue(result.isError)
        self.assertIn("confirm_impact=", result.content[0].text)
        self.assertEqual(sent, [])

    def test_a_wrong_code_is_not_rescued_by_asking(self):
        elicit, asked = self.answer("accept")
        sent = []
        with self.console(sent):
            result = self.call("execute_adopted_device_action",
                               {"device_id": self.GW, "body": {"action": "RESTART"}, "confirm_impact": "000000000000"}, elicit)
        self.assertTrue(result.isError)
        self.assertEqual((asked, sent), ([], []))

    def test_all_pages_reports_progress(self):
        items = [{"id": str(i)} for i in range(450)]
        def handler(method, url, params=None, **kw):
            offset, limit = params.get("offset") or 0, params.get("limit") or 25
            return fake(200, {"data": items[offset:offset + limit], "offset": offset, "limit": limit,
                              "count": len(items[offset:offset + limit]), "totalCount": len(items)})
        seen = []
        async def progress(done, total, message):
            seen.append((done, total))
        with mock.patch.object(uc.SESSION, "request", side_effect=handler):
            result = self.call("list_connected_clients", {"all_pages": True}, progress=progress)
        self.assertFalse(result.isError)
        self.assertEqual(json.loads(result.content[0].text)["count"], 450)
        self.assertEqual(seen, [(200, 450), (400, 450)])

class SetupPlanTest(unittest.TestCase):
    console = AuditTest.console
    Z = AuditTest.Z

    def plan(self, tier="recommended", extra=(), accept=""):
        for p in self.console() + list(extra):
            p.start()
        self.addCleanup(mock.patch.stopall)
        with mock.patch.dict(os.environ, {"UNIFI_AUDIT_ACCEPT": accept}):
            return main.plan_network_setup(site_id="site-1", tier=tier)

    def test_recommended_creates_guest_and_iot_only(self):
        p = self.plan()
        self.assertEqual([(s["tool"], s["ref"]) for s in p["steps"]], [
            ("create_custom_firewall_zone", "guest-zone"), ("create_network", "guest-network"), ("create_wifi_broadcast", "guest-wifi"),
            ("create_custom_firewall_zone", "iot-zone"), ("create_network", "iot-network"),
            ("create_firewall_policy", "iot-allow-from-internal"), ("create_wifi_broadcast", "iot-wifi")])
        self.assertTrue(all(s["tool"].startswith("create_") for s in p["steps"]), "the plan only creates")
        guest = p["steps"][1]["body"]
        self.assertEqual(guest["zoneId"], "$ref:guest-zone.id")  # a zone of its own (the API can't create in Hotspot)
        self.assertTrue(guest["isolationEnabled"])
        self.assertEqual(guest["dhcpGuarding"]["trustedDhcpServerIpAddresses"], [guest["ipv4Configuration"]["hostIpAddress"]])
        for s in p["steps"]:
            if s["tool"] == "create_wifi_broadcast":
                self.assertFalse(s["body"]["enabled"], "Wi-Fi is created turned off")
                self.assertEqual(s["body"]["securityConfiguration"]["passphrase"], setup_plan.GENERATED)
                self.assertTrue(s["body"]["clientIsolationEnabled"])
        defined = set()
        for s in p["steps"]:  # every $ref points at an earlier step
            for ref in re.findall(r"\$ref:([\w-]+)\.id", json.dumps(s["body"])):
                self.assertIn(ref, defined, s["ref"])
            defined.add(s["ref"])
        self.assertEqual(p["plan_code"], setup_plan.plan_code(p["steps"]))
        self.assertIn("wifi.open:Open", {m["id"] for m in p["manual"]})
        self.assertEqual(next(m for m in p["manual"] if m["id"] == "wifi.open:Open")["tool"], "update_wifi_broadcast")

    def test_existing_segment_is_skipped_and_moving_it_is_manual(self):
        p = self.plan("hardened")
        self.assertIn({"segment": "Cameras", "reason": "network 'CAMS' already covers it"}, p["skipped_segments"])
        (move,) = [m for m in p["manual"] if m["id"] == "setup.segment:Cameras"]
        self.assertIn("a zone of its own", move["change"])
        self.assertNotIn("cameras-network", {s["ref"] for s in p["steps"]})

    def test_tier_and_exceptions_limit_the_plan(self):
        self.assertEqual({s["ref"] for s in self.plan("essentials")["steps"]}, {"guest-zone", "guest-network", "guest-wifi"})
        mock.patch.stopall()
        p = self.plan(accept="setup.segment:Guest = guests use the neighbour's Wi-Fi; wifi.open:Open")
        self.assertNotIn("guest-network", {s["ref"] for s in p["steps"]})
        self.assertIn("accepted", p["skipped_segments"][0]["reason"])
        self.assertNotIn("wifi.open:Open", {m["id"] for m in p["manual"]})

    def test_vlan_and_subnet_avoid_what_exists(self):
        for p in self.console():
            p.start()
        self.addCleanup(mock.patch.stopall)
        real = unifi_tools.get_network_details  # the console's fake, now that it's started
        def taken(network_id, site_id=None):
            d = dict(real(network_id=network_id, site_id=site_id))
            if network_id == "n1":
                d.update(vlanId=50, ipv4Configuration={"hostIpAddress": "192.168.51.1", "prefixLength": 24,
                                                       "dhcpConfiguration": {"mode": "SERVER"}})
            return d
        with mock.patch.object(unifi_tools, "get_network_details", taken), mock.patch.dict(os.environ, {"UNIFI_AUDIT_ACCEPT": ""}):
            p = main.plan_network_setup(site_id="site-1", tier="essentials")
        body = p["steps"][1]["body"]
        self.assertEqual(body["vlanId"], 51)
        self.assertNotEqual(body["ipv4Configuration"]["hostIpAddress"], "192.168.51.1")

    def test_reads_only(self):
        sent = []
        for p in self.console():
            p.start()
        self.addCleanup(mock.patch.stopall)
        with mock.patch.object(uc.SESSION, "request", side_effect=lambda m, u, **kw: sent.append(m)):
            main.plan_network_setup(site_id="site-1")
        self.assertEqual(sent, [], "every read is mocked; nothing else may be called")
        tools = {t.name: t for t in asyncio.run(main.mcp.list_tools())}
        self.assertTrue(tools["plan_network_setup"].annotations.readOnlyHint)

class ApplySetupTest(unittest.TestCase):
    console = AuditTest.console
    Z = AuditTest.Z

    def setUp(self):
        for p in self.console():
            p.start()
        self.addCleanup(mock.patch.stopall)
        self.tmp = Path(tempfile.mkdtemp()) / "setup-runs.json"
        mock.patch.object(apply_setup, "RUNS", self.tmp).start()
        mock.patch.dict(os.environ, {"UNIFI_AUDIT_ACCEPT": ""}).start()
        self.made, self.deleted, self.fail_on = {}, [], None
        def creator(kind):
            def create(body, site_id=None):
                if kind == self.fail_on:
                    echoed = (body.get("securityConfiguration") or {}).get("passphrase", "")
                    raise uc.UniFiHTTPError(f"400 api.validation: passphrase {echoed} too weak")
                oid = f"{kind}-{len(self.made) + 1}"
                self.made[oid] = dict(body, id=oid)
                return {"id": oid, "name": body.get("name")}
            return create
        def getter(param):
            def get(site_id=None, **kw):
                oid = kw[param]
                if oid not in self.made:
                    raise uc.UniFiHTTPError("404")
                return self.made[oid]
            return get
        def deleter(param):
            def delete(site_id=None, **kw):
                self.deleted.append(kw[param])
                self.made.pop(kw[param])
            return delete
        for kind, (g, d, param) in {"create_custom_firewall_zone": ("get_firewall_zone", "delete_custom_firewall_zone", "firewall_zone_id"),
                                    "create_network": ("get_network_details_created", "delete_network", "network_id"),
                                    "create_firewall_policy": ("get_firewall_policy", "delete_firewall_policy", "firewall_policy_id"),
                                    "create_wifi_broadcast": ("get_wifi_broadcast_details_created", "delete_wifi_broadcast", "wifi_broadcast_id")}.items():
            mock.patch.object(unifi_tools, kind, creator(kind)).start()
            mock.patch.object(unifi_tools, d, deleter(param)).start()
            if not g.endswith("_created"):
                mock.patch.object(unifi_tools, g, getter(param)).start()
        # network and Wi-Fi getters also serve the console's existing objects to the planner
        for name, param in (("get_network_details", "network_id"), ("get_wifi_broadcast_details", "wifi_broadcast_id")):
            existing = getattr(unifi_tools, name)
            def both(site_id=None, _existing=existing, _param=param, **kw):
                return self.made[kw[_param]] if kw[_param] in self.made else _existing(site_id=site_id, **kw)
            mock.patch.object(unifi_tools, name, both).start()

    def tool(self, name):
        fn = {t.name: t for t in main.mcp._tool_manager.list_tools()}[name].fn
        return getattr(fn, "sync", fn)

    def test_wrong_code_creates_nothing(self):
        with self.assertRaisesRegex(guards.UniFiGuardError, "plan_code doesn't match") as cm:
            self.tool("apply_network_setup")(plan_code="nope", tier="recommended", site_id="site-1")
        self.assertEqual(self.made, {})
        self.assertIn("create_network", str(cm.exception))

    def test_apply_fills_refs_keeps_passphrases_out_and_undo_removes_it_all(self):
        plan = main.plan_network_setup(site_id="site-1")
        out = self.tool("apply_network_setup")(plan_code=plan["plan_code"], tier="recommended", site_id="site-1")
        refs = {c["ref"]: c["id"] for c in out["created"]}
        self.assertEqual(list(refs), [s["ref"] for s in plan["steps"]])
        self.assertEqual(self.made[refs["guest-network"]]["zoneId"], refs["guest-zone"])
        iot_net, policy, iot_wifi = self.made[refs["iot-network"]], self.made[refs["iot-allow-from-internal"]], self.made[refs["iot-wifi"]]
        self.assertEqual(iot_net["zoneId"], refs["iot-zone"])
        self.assertEqual(policy["destination"]["zoneId"], refs["iot-zone"])
        self.assertEqual(iot_wifi["network"]["networkId"], refs["iot-network"])
        secret = iot_wifi["securityConfiguration"]["passphrase"]
        self.assertNotEqual(secret, setup_plan.GENERATED)
        self.assertGreaterEqual(len(secret), 24)
        self.assertNotEqual(secret, self.made[refs["guest-wifi"]]["securityConfiguration"]["passphrase"])
        self.assertNotIn(secret, json.dumps(out))
        self.assertNotIn(secret, self.tmp.read_text())
        self.assertFalse(iot_wifi["enabled"])
        runs = json.loads(self.tmp.read_text())
        self.assertTrue(runs[out["run_id"]]["finished"])
        self.made[refs["guest-network"]]["name"] = "Guest (mine now)"  # renamed since: left alone
        undone = self.tool("undo_network_setup")(run_id=out["run_id"])
        self.assertEqual(self.deleted, [refs[r] for r in ("iot-wifi", "iot-allow-from-internal", "iot-network", "iot-zone", "guest-wifi", "guest-zone")])
        self.assertEqual([i["ref"] for i in undone["left_alone"]], ["guest-network"])
        self.assertEqual(list(self.made), [refs["guest-network"]])

    def test_a_failed_step_stops_and_reports_the_run(self):
        self.fail_on = "create_wifi_broadcast"
        plan = main.plan_network_setup(site_id="site-1")
        with self.assertRaisesRegex(guards.UniFiGuardError, "Stopped at step 3 of 7") as cm:
            self.tool("apply_network_setup")(plan_code=plan["plan_code"], tier="recommended", site_id="site-1")
        self.assertIn("passphrase [REDACTED] too weak", str(cm.exception), "the generated passphrase is scrubbed")
        self.assertNotIn("[REDACTED] too weak", self.tmp.read_text().replace("passphrase [REDACTED] too weak", ""))
        run_id = re.search(r"run_id='([^']+)'", str(cm.exception)).group(1)
        self.assertEqual(len(json.loads(self.tmp.read_text())[run_id]["created"]), 2)
        self.tool("undo_network_setup")(run_id=run_id)
        self.assertEqual(self.made, {})

    def test_undo_retries_and_never_mistakes_an_error_for_gone(self):
        plan = main.plan_network_setup(site_id="site-1", tier="essentials")
        out = self.tool("apply_network_setup")(plan_code=plan["plan_code"], tier="essentials", site_id="site-1")
        zone_id = out["created"][0]["id"]
        calls = {"n": 0}
        real_get = unifi_tools.get_firewall_zone
        def flaky(site_id=None, **kw):
            calls["n"] += 1
            raise uc.UniFiHTTPError("GET .../zones -> 500 Internal Server Error")
        with mock.patch.object(apply_setup, "_sleep", lambda s: None), mock.patch.object(unifi_tools, "get_firewall_zone", flaky):
            first = self.tool("undo_network_setup")(run_id=out["run_id"])
        self.assertEqual(calls["n"], 2, "one retry")
        self.assertIn(zone_id, self.made, "an error is not 'already gone'")
        self.assertIn("run undo again", first["left_alone"][0]["why"])
        second = self.tool("undo_network_setup")(run_id=out["run_id"])  # the console is back
        self.assertEqual([i["ref"] for i in second["removed"]], ["guest-zone"])
        self.assertEqual(self.made, {})

    def test_undo_only_knows_recorded_runs(self):
        with self.assertRaisesRegex(guards.UniFiGuardError, "No setup run"):
            self.tool("undo_network_setup")(run_id="20260101-000000-abcdef")

    def test_write_helpers_need_write_mode(self):
        with mock.patch.object(uc, "READ_ONLY", True):
            self.assertEqual(main.register_write_helpers(), 0)
        tools = {t.name: t for t in asyncio.run(main.mcp.list_tools())}
        for name in ("apply_network_setup", "undo_network_setup"):
            self.assertTrue(tools[name].annotations.destructiveHint)

class ProtectTest(unittest.TestCase):
    def op(self, name):
        return next(o for o in unifi_tools.OPERATIONS if o["name"] == name)

    def run_server(self, **env):
        code = ("import asyncio, json, main, sys; t = asyncio.run(main.mcp.list_tools()); p = asyncio.run(main.mcp.list_prompts()); "
                "print(json.dumps({'names': [x.name for x in t], 'prompts': [x.name for x in p], "
                "'size': len(json.dumps([x.model_dump(mode='json') for x in t]))}))")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, **env}, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_protect_is_opt_in(self):
        off = self.run_server(UNIFI_APIS="")
        self.assertFalse([n for n in off["names"] if n.startswith(("protect_", "innerspace_", "mobility_")) or n == "collect_protect_events"])
        on = self.run_server(UNIFI_APIS="protect", UNIFI_READ_ONLY="false")
        protect = {o["name"] for o in unifi_tools.OPERATIONS if o["api"] == "protect"}
        self.assertEqual(set(on["names"]) - set(off["names"]), (protect - {"protect_permanently_disable_camera_microphone"}) | {"collect_protect_events"})
        self.assertEqual(set(on["prompts"]) - set(off["prompts"]), {n for n, _ in generate_tools.PROTECT_PROMPTS})
        # Protect adds tools the AI reads every turn; keep them in check too
        self.assertLess(on["size"] - off["size"], 75_000)
        mic = self.run_server(UNIFI_APIS="protect", UNIFI_READ_ONLY="false", UNIFI_PROTECT_ALLOW_MIC_DISABLE="true")
        self.assertIn("protect_permanently_disable_camera_microphone", mic["names"])
        read_only = self.run_server(UNIFI_APIS="protect", UNIFI_READ_ONLY="true")
        self.assertNotIn("protect_play_siren", read_only["names"])
        self.assertIn("protect_get_all_cameras", read_only["names"])

    def test_unknown_api_stops_startup(self):
        r = subprocess.run([sys.executable, "-c", "import main"], cwd=ROOT, env={**os.environ, "UNIFI_APIS": "protcet"},
                           capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("UNIFI_APIS: unknown protcet", r.stderr)

    def test_physical_and_access_actions_are_destructive(self):
        for name in ("protect_play_siren", "protect_enable_arm_alarm", "protect_disable_arm_alarm", "protect_activate_relay_output",
                     "protect_trigger_alarm_hub_output", "protect_create_rtsps_streams_for_camera", "protect_create_talkback_session_for_camera",
                     "protect_move_ptz_camera_to_preset", "protect_arm_an_external_arm_profile", "protect_permanently_disable_camera_microphone",
                     "protect_patch_camera_settings", "protect_delete_arm_profile"):
            self.assertTrue(self.op(name)["destructive"], name)
        for name in ("protect_create_live_view", "protect_ingest_a_pos_transaction", "protect_upload_device_asset_file"):
            o = self.op(name)
            self.assertFalse(o["read_only"] or o["destructive"], name)
        self.assertTrue(all(o["read_only"] for o in unifi_tools.OPERATIONS if o["api"] == "protect" and o["method"] == "GET"))
        self.assertEqual(self.op("protect_get_all_cameras")["docs"], f"https://developer.ui.com/protect/v{VERSIONS['protect']}/get-v1cameras")

    def test_snapshot_is_an_image(self):
        with mock.patch.object(uc.SESSION, "request", return_value=FakeResponse()) as req:
            img = unifi_tools.protect_get_camera_snapshot(id="cam-1", high_quality="true")
        self.assertIsInstance(img, Image)
        self.assertEqual((img.data, img._format), (b"\xff\xd8jpeg", "jpeg"))
        self.assertEqual(req.call_args.kwargs["headers"]["Accept"], "*/*")
        self.assertEqual(req.call_args.kwargs["params"], {"highQuality": "true"})
        with mock.patch.object(uc.SESSION, "request", return_value=FakeResponse()):
            content = asyncio.run(main.mcp._tool_manager.call_tool("get_application_info", {}))  # json tools unaffected
        bad = FakeResponse()
        bad.headers = {"Content-Type": "application/json"}
        with mock.patch.object(uc.SESSION, "request", return_value=bad), self.assertRaisesRegex(uc.UniFiHTTPError, "Expected an image"):
            unifi_tools.protect_get_camera_snapshot(id="cam-1")

    def test_upload_is_multipart_and_checked(self):
        with mock.patch.object(uc.SESSION, "request", return_value=FakeResponse()) as req:
            unifi_tools.protect_upload_device_asset_file(file_type="animations", file_base64=base64.b64encode(b"ID3sound").decode(),
                                                         file_name="chime.mp3", mime_type="audio/mpeg")
        self.assertEqual(req.call_args.kwargs["files"], {"file": ("chime.mp3", b"ID3sound", "audio/mpeg")})
        self.assertIsNone(req.call_args.kwargs["json"])
        for kw, msg in (({"file_base64": "not base64!"}, "valid base64"), ({"file_name": "../x.mp3"}, "plain file name"),
                        ({"file_base64": base64.b64encode(b"x" * (10 * 1024 * 1024 + 1)).decode()}, "at most")):
            args = {"file_type": "animations", "file_base64": "aGk=", "file_name": "a.mp3", "mime_type": "audio/mpeg", **kw}
            with mock.patch.object(uc.SESSION, "request") as req, self.assertRaisesRegex(uc.UniFiHTTPError, msg):
                unifi_tools.protect_upload_device_asset_file(**args)
            req.assert_not_called()

    def test_a_console_without_protect_says_so(self):
        missing = FakeResponse()
        missing.status_code, missing.reason, missing.text = 404, "Not Found", "OK"
        uc._APP_PRESENT.clear()
        self.addCleanup(uc._APP_PRESENT.clear)
        with mock.patch.object(uc.SESSION, "request", return_value=missing):
            with self.assertRaisesRegex(uc.UniFiHTTPError, "Protect isn't running on this console"):
                unifi_tools.protect_get_all_cameras()
        uc._APP_PRESENT["protect"] = True  # Protect is there: a 404 is about the camera, and says so
        with mock.patch.object(uc.SESSION, "request", return_value=missing):
            with self.assertRaisesRegex(uc.UniFiHTTPError, r"-> 404 Not Found"):
                unifi_tools.protect_get_camera_details(id="gone")

    def test_collect_events_listens_then_returns(self):
        class FakeWS:
            def __init__(self, msgs):
                self.msgs = list(msgs)
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def recv(self, timeout=None):
                if not self.msgs:
                    raise TimeoutError
                return self.msgs.pop(0)
        uc._APP_PRESENT["protect"] = True
        self.addCleanup(uc._APP_PRESENT.clear)
        msgs = ['{"type": "add", "item": {"type": "ring"}}', '{"type": "update"}']
        with mock.patch.object(protect_events, "connect", return_value=FakeWS(msgs)) as conn:
            out = protect_events.collect(seconds=2)
        url = conn.call_args.args[0]
        self.assertEqual(url, "wss://api.ui.com/v1/connector/consoles/CONSOLE:1/proxy/protect/integration/v1/subscribe/events")
        self.assertEqual(conn.call_args.kwargs["additional_headers"], {"X-API-KEY": "test-key"})
        self.assertEqual(out["count"], 2)
        self.assertEqual(out["messages"][0]["item"]["type"], "ring")
        with mock.patch.object(protect_events, "connect", return_value=FakeWS([])) as conn:
            out = protect_events.collect(seconds=999, feed="updates", model_keys=["camera", "light"])
        self.assertTrue(conn.call_args.args[0].endswith("/v1/subscribe/updates?modelKeys=camera%2Clight"))
        self.assertEqual(out["seconds"], 60)
        self.assertIn("keeps no history", out["note"])
        with self.assertRaisesRegex(uc.UniFiHTTPError, "needs model_keys"):
            protect_events.collect(feed="updates")

class InnerSpaceMobilityTest(unittest.TestCase):
    run_server = ProtectTest.run_server

    def test_opt_in_and_hints(self):
        off = self.run_server(UNIFI_APIS="")
        on = self.run_server(UNIFI_APIS="innerspace,mobility", UNIFI_READ_ONLY="false")
        want = {o["name"] for o in unifi_tools.OPERATIONS if o["api"] in ("innerspace", "mobility")} | {"innerspace_offline_aps"}
        self.assertEqual(set(on["names"]) - set(off["names"]), want)
        ro = self.run_server(UNIFI_APIS="mobility", UNIFI_READ_ONLY="true")
        self.assertNotIn("mobility_update_wifi_settings", ro["names"])
        self.assertIn("mobility_list_workspaces", ro["names"])
        ops = {o["name"]: o for o in unifi_tools.OPERATIONS}
        self.assertTrue(all(o["read_only"] for o in ops.values() if o["api"] == "innerspace"))
        for name in ("mobility_update_wifi_settings", "mobility_update_lan_dhcp_settings", "mobility_update_device_name"):
            self.assertTrue(ops[name]["destructive"], name)
        self.assertTrue(ops["mobility_update_wifi_settings"]["body_has_secrets"])
        self.assertEqual(ops["innerspace_list_floor_plans"]["docs"], f"https://developer.ui.com/innerspace/v{VERSIONS['innerspace']}/get-v1floor_plans")
        self.assertEqual(ops["protect_get_link_station_details"]["docs"], f"https://developer.ui.com/protect/v{VERSIONS['protect']}/get-v1link-stationsid")
        self.assertEqual(ops["mobility_list_devices"]["docs"], f"https://developer.ui.com/mobility/v{VERSIONS['mobility']}/listdevices")

    def test_paths_and_parameter_refs(self):
        with mock.patch.object(uc.SESSION, "request", return_value=FakeResponse()) as req:
            unifi_tools.mobility_list_device_clients(workspace_id="ws-1", device_id="dev-2")
            self.assertEqual(req.call_args.args[1], "https://api.ui.com/v1/mobility/workspaces/ws-1/devices/dev-2/clients")
            img = unifi_tools.innerspace_download_plan_asset_file(plan_id="p-1", filename="plan.png")
            self.assertTrue(req.call_args.args[1].endswith("/proxy/innerspace/integration/v1/assets/p-1/plan.png"))
        self.assertIsInstance(img, Image)

    def test_a_key_without_the_scope_says_so(self):
        denied = FakeResponse()
        denied.status_code, denied.reason, denied.url = 403, "Forbidden", "https://api.ui.com/v1/mobility/workspaces"
        denied.text = '{"code":"forbidden","message":"insufficient permissions"}'
        with mock.patch.object(uc.SESSION, "request", return_value=denied), \
                self.assertRaisesRegex(uc.UniFiHTTPError, "can't use UniFi Mobility \\(403\\).*write:mobility"):
            unifi_tools.mobility_list_workspaces()

    def test_offline_aps_land_on_their_floor_plan(self):
        def fake(method, url, **kw):
            r = FakeResponse()
            if url.endswith("/devices"):
                r.text = json.dumps({"data": [{"name": "Laundry AP", "macAddress": "AA:BB:CC:00:00:01", "state": "OFFLINE", "model": "U7"},
                                              {"name": "Office AP", "macAddress": "aa:bb:cc:00:00:02", "state": "ONLINE"},
                                              {"name": "Garage switch", "macAddress": "aa:bb:cc:00:00:03", "state": "OFFLINE"}],
                                     "count": 3, "totalCount": 3})
            elif url.endswith("/v1/access_points"):
                r.text = json.dumps({"access_points": [{"mac": "aa:bb:cc:00:00:01", "floor_plan_id": "p1", "x": 120, "y": 40, "height": 2.5, "model": "U7"},
                                                       {"mac": "aa:bb:cc:00:00:02", "floor_plan_id": "p1", "x": 5, "y": 5}]})
            elif url.endswith("/v1/floor_plans"):
                r.text = json.dumps({"floor_plans": [{"id": "p1", "name": "Ground floor", "ppm": 40, "image_url": "/proxy/innerspace/integration/v1/assets/p1/plan.png"}]})
            return r
        with mock.patch.object(uc.SESSION, "request", side_effect=fake):
            out = main.innerspace_offline_aps()
        self.assertEqual([(a["name"], a["floor_plan"], a["x"], a["y"]) for a in out["offline_on_a_plan"]], [("Laundry AP", "Ground floor", 120, 40)])
        self.assertEqual([d["name"] for d in out["offline_not_on_a_plan"]], ["Garage switch"])

class LaterItemsTest(unittest.TestCase):
    def test_preview_change_diffs_against_the_live_object(self):
        live = {"id": "n1", "name": "IoT", "vlanId": 30, "enabled": True, "dhcpGuarding": {"trustedDhcpServerIpAddresses": ["10.0.0.1"]}}
        get = mock.create_autospec(unifi_tools.get_network_details, return_value=live)
        with mock.patch.dict(unifi_tools.FUNCTIONS, {"get_network_details": get}):
            out = main.preview_change(tool_name="update_network", ids={"network_id": "n1", "bogus": "x"},
                                      body={"name": "IoT devices", "vlanId": 30, "dhcpGuarding": {"trustedDhcpServerIpAddresses": ["10.0.0.2"]}, "mtu": 1500})
        get.assert_called_once_with(network_id="n1", site_id=None)
        self.assertEqual({(c["field"], c["change"]) for c in out["changes"]},
                         {("name", "changed"), ("dhcpGuarding.trustedDhcpServerIpAddresses", "changed"), ("mtu", "added"), ("enabled", "dropped")})
        with self.assertRaisesRegex(uc.UniFiHTTPError, "is a DELETE"):
            main.preview_change(tool_name="delete_network", body={}, ids={})

    def test_preview_change_hides_secrets(self):
        live = {"id": "w1", "name": "Home", "securityConfiguration": {"type": "WPA2_PERSONAL", "passphrase": "hunter22"}}
        get = mock.create_autospec(unifi_tools.get_wifi_broadcast_details, return_value=live)
        with mock.patch.dict(unifi_tools.FUNCTIONS, {"get_wifi_broadcast_details": get}):
            out = main.preview_change(tool_name="update_wifi_broadcast", ids={"wifi_broadcast_id": "w1"},
                                      body={"name": "Home", "securityConfiguration": {"type": "WPA2_PERSONAL", "passphrase": "newpass99"}})
        self.assertNotIn("hunter22", json.dumps(out))
        self.assertNotIn("newpass99", json.dumps(out))
        self.assertEqual(out["changes"], [{"field": "securityConfiguration.passphrase", "change": "changed", "from": "[REDACTED]", "to": "[REDACTED]"}])

    def test_key_from_keychain_only_when_unset(self):
        done = subprocess.CompletedProcess([], 0, stdout="kc-key\n", stderr="")
        with mock.patch.object(uc.sys, "platform", "darwin"), mock.patch.object(uc.subprocess, "run", return_value=done) as run, \
                mock.patch.dict(os.environ, {"UNIFI_KEYCHAIN": ""}):
            self.assertEqual(uc.keychain_key(), "kc-key")
        self.assertEqual(run.call_args.args[0][:2], ["/usr/bin/security", "find-generic-password"])
        with mock.patch.object(uc.sys, "platform", "linux"), mock.patch.object(uc.subprocess, "run") as run:
            self.assertEqual(uc.keychain_key(), "")
            run.assert_not_called()
        with mock.patch.object(uc.sys, "platform", "darwin"), mock.patch.dict(os.environ, {"UNIFI_KEYCHAIN": "false"}), \
                mock.patch.object(uc.subprocess, "run") as run:
            self.assertEqual(uc.keychain_key(), "")
            run.assert_not_called()
        missing = subprocess.CompletedProcess([], 44, stdout="", stderr="could not be found")
        with mock.patch.object(uc.sys, "platform", "darwin"), mock.patch.object(uc.subprocess, "run", return_value=missing):
            self.assertEqual(uc.keychain_key(), "")

    def test_key_from_a_password_manager_command(self):
        ok = subprocess.CompletedProcess([], 0, stdout="\npm-key\nignored\n", stderr="")
        with mock.patch.dict(os.environ, {"UNIFI_API_KEY_COMMAND": "op read 'op://Home Lab/unifi/credential'"}), \
                mock.patch.object(uc.subprocess, "run", return_value=ok) as run:
            self.assertEqual(uc.command_key(), "pm-key")
        self.assertEqual(run.call_args.args[0], ["op", "read", "op://Home Lab/unifi/credential"])  # no shell
        with mock.patch.dict(os.environ, {"UNIFI_API_KEY_COMMAND": ""}), mock.patch.object(uc.subprocess, "run") as run:
            self.assertEqual(uc.command_key(), "")
            run.assert_not_called()
        failed = subprocess.CompletedProcess([], 1, stdout="", stderr="vault is locked")
        empty = subprocess.CompletedProcess([], 0, stdout="  \n", stderr="")
        with mock.patch.dict(os.environ, {"UNIFI_API_KEY_COMMAND": "op read x"}):
            for result, message in ((failed, "exited with 1: vault is locked"), (empty, "printed nothing"),
                                    (subprocess.TimeoutExpired("op", 60), "didn't finish in 60 s"),
                                    (FileNotFoundError("op"), "couldn't run")):
                kw = {"side_effect": result} if isinstance(result, BaseException) else {"return_value": result}
                with mock.patch.object(uc.subprocess, "run", **kw):
                    with self.assertRaisesRegex(uc.UniFiConfigError, message):
                        uc.command_key()

    def test_version_check_finds_newer_specs(self):
        sys.path.insert(0, str(ROOT))
        from scripts import check_api_versions as cv
        text = ("- [Network API v11.1.61](https://developer.ui.com/network/v11.1.61/gettingstarted)\n"
                "- [Network v11.2.3](https://developer.ui.com/network/v11.2.3/llms.txt)\n"
                "- [Network v11.0.104](https://developer.ui.com/network/v11.0.104/llms.txt)\n"
                "- [Protect v7.4.119](https://developer.ui.com/protect/v7.4.119/llms.txt)\n")
        self.assertEqual([(n["api"], n["available"]) for n in cv.newer(text)], [("network", "11.2.3")])
        self.assertEqual(cv.newer(""), [])

    def test_version_check_finds_specs_changed_in_place(self):
        sys.path.insert(0, str(ROOT))
        from scripts import check_api_versions as cv
        bundled = {e["file"]: (ROOT / e["file"]).read_bytes() for e in cv.SPECS}
        by_url = {cv.spec_url(e["slug"], cv.spec_version(e)): bundled[e["file"]] for e in cv.SPECS}
        # Same content, different key order and whitespace: not a change
        same = lambda url: json.dumps(json.loads(by_url[url]), indent=1).encode()
        self.assertEqual(cv.changed(same), [])
        cloud = next(e for e in cv.SPECS if e["api"] == "cloud")
        cloud_url = cv.spec_url(cloud["slug"], cv.spec_version(cloud))
        def edited(url):
            spec = json.loads(by_url[url])
            if url == cloud_url:
                spec["paths"]["/v1/new-thing"] = {"get": {"operationId": "newThing", "summary": "New Thing"}}
            return json.dumps(spec).encode()
        self.assertEqual([(n["kind"], n["api"]) for n in cv.changed(edited)], [("changed", "cloud")])
        # A spec that can't be fetched is skipped, and an API already reported as newer isn't checked again
        def missing(url):
            raise OSError("404")
        with mock.patch.object(cv.sys, "stderr"):
            self.assertEqual(cv.changed(missing), [])
        self.assertEqual(cv.changed(edited, skip=frozenset({"cloud"})), [])

class KeyAccessTest(unittest.TestCase):
    WHOAMI = {"data": {
        "key": {"id": "k1", "type": "ORG", "expiresAt": "2027-01-01T00:00:00Z"},
        "grants": {"appScope": ["network", "protect"], "scope": ["read:all"]},
        "reach": [
            {"surface": "site-manager", "allowed": True, "writes": False, "reason": "v1 keys are read-only"},
            {"surface": "connector", "allowed": True, "writes": True, "applications": ["network", "protect"]},
            {"surface": "mobility", "allowed": False, "reason": 'appScope does not include "mobility"'},
        ]}}

    def access(self, apis, whoami=None, now="2026-12-01T00:00:00+00:00"):
        with mock.patch.object(uc, "cloud_call", return_value=whoami or self.WHOAMI) as call, \
                mock.patch.object(uc, "APIS", frozenset(apis)):
            out = main.key_access(now=main.datetime.fromisoformat(now))
        call.assert_called_once_with("GET", "/v1/whoami")
        return out

    def test_reports_type_scope_and_reach(self):
        out = self.access(set())
        self.assertEqual((out["type"], out["app_scope"]), ("ORG", ["network", "protect"]))
        self.assertEqual(out["reach"]["connector"], {"allowed": True, "writes": True})
        self.assertIn("reason", out["reach"]["mobility"])
        self.assertNotIn("warnings", out)
        self.assertNotIn("k1", json.dumps(out["reach"]))

    def test_warns_when_unifi_apis_wants_an_app_the_key_cant_reach(self):
        out = self.access({"protect", "innerspace", "mobility"})
        self.assertEqual(len(out["warnings"]), 2, out["warnings"])
        self.assertTrue(any("innerspace" in w for w in out["warnings"]))
        self.assertTrue(any("mobility" in w and "appScope" in w for w in out["warnings"]))

    def test_warns_before_the_key_expires(self):
        out = self.access(set(), now="2026-12-25T00:00:00+00:00")
        self.assertTrue(any("expires in 7 days" in w for w in out["warnings"]))

    def test_whoami_failure_leaves_health_alone(self):
        with mock.patch.object(uc, "cloud_call", side_effect=uc.UniFiHTTPError("nope")):
            self.assertEqual(main.key_access(), {})

class InventoryTest(unittest.TestCase):
    DEVICES = [
        {"id": "sw", "name": "Office Switch", "model": "USW-24-PoE", "state": "ONLINE", "features": ["switching"],
         "interfaces": ["ports"]},
        {"id": "ap1", "name": "Hall AP", "model": "U7-Pro", "state": "ONLINE", "features": ["accessPoint"],
         "interfaces": ["radios"]},
        {"id": "ap2", "name": "Garage AP", "model": "U6-Lite", "state": "ONLINE", "features": ["accessPoint"],
         "interfaces": ["radios"]},
    ]
    CLIENTS = [
        {"id": "c1", "name": "nas", "type": "WIRED", "uplinkDeviceId": "sw", "ipAddress": "10.0.0.5"},
        {"id": "c2", "name": "phone", "type": "WIRELESS", "uplinkDeviceId": "ap1"},
        {"id": "c3", "name": "laptop", "type": "WIRELESS", "uplinkDeviceId": "ap1"},
        {"id": "c4", "name": "road-warrior", "type": "VPN"},
    ]
    PORTS = [
        {"idx": 1, "state": "UP", "connector": "RJ45", "speedMbps": 100, "maxSpeedMbps": 1000,
         "poe": {"enabled": True, "state": "LIMITED", "standard": "802.3at"}},
        {"idx": 2, "state": "UP", "connector": "RJ45", "speedMbps": 1000, "maxSpeedMbps": 2500},
        {"idx": 3, "state": "DOWN", "connector": "RJ45", "maxSpeedMbps": 1000},
        {"idx": 25, "state": "UP", "connector": "SFPPLUS", "speedMbps": 1000, "maxSpeedMbps": 10000},
    ]

    def setUp(self):
        lists = {"/v1/sites/{siteId}/devices": self.DEVICES, "/v1/sites/{siteId}/clients": self.CLIENTS}
        for target, kw in ((uc, {"paginate": lambda path, site_id=None, filter=None: lists[path],
                                 "default_site_id": lambda: "S"}),):
            for name, fn in kw.items():
                p = mock.patch.object(target, name, side_effect=fn)
                p.start()
                self.addCleanup(p.stop)
        p = mock.patch.object(uc, "network_call", return_value={"interfaces": {"ports": self.PORTS}})
        self.details = p.start()
        self.addCleanup(p.stop)

    def test_clients_grouped_busiest_first(self):
        out = main.clients_by_device()
        self.assertEqual([(d["name"], d["clients"]) for d in out["devices"]], [("Hall AP", 2), ("Office Switch", 1)])
        self.assertEqual(out["no_uplink_device"], {"VPN": 1})
        self.assertEqual([a["name"] for a in out["access_points_without_clients"]], ["Garage AP"])
        self.assertNotIn("client_list", out["devices"][0])

    def test_clients_for_one_device(self):
        out = main.clients_by_device(device="hall")
        self.assertEqual(len(out["devices"]), 1)
        self.assertEqual(sorted(c["name"] for c in out["devices"][0]["client_list"]), ["laptop", "phone"])
        self.assertEqual(main.clients_by_device(device="garage")["devices"][0]["clients"], 0)
        with self.assertRaisesRegex(uc.UniFiHTTPError, "No adopted device"):
            main.clients_by_device(device="nowhere")

    def test_port_report_flags_slow_copper_and_limited_poe(self):
        out = main.port_report()
        self.details.assert_called_once()  # only the device with ports
        self.assertEqual([(s["port"], s["speed_mbps"]) for s in out["slow_copper_links"]], [(1, 100)])
        self.assertEqual([p["port"] for p in out["poe_limited"]], [1])
        self.assertEqual(out["devices"][0]["by_state"], {"UP": 3, "DOWN": 1})
        self.assertNotIn("down_ports", out)
        self.assertEqual([p["port"] for p in main.port_report(device="office")["down_ports"]], [3])

class ExpectedSlowLinkTest(unittest.TestCase):
    """A UniFi device behind a switch that tops out at 100 Mbps (a USP PDU Pro's management port) explains one
    100 Mbps port on that switch; it can't vouch for two."""
    SWITCH = {"id": "sw", "name": "USW Enterprise 24 PoE", "model": "USW-Ent-24-PoE", "state": "ONLINE",
              "features": ["switching"], "interfaces": ["ports"]}
    PDU = {"id": "pdu", "name": "USP PDU Pro", "model": "USP PDU Pro", "state": "ONLINE",
           "features": ["switching"], "interfaces": ["ports"]}

    def report(self, switch_ports, pdu_uplink="sw", device=None):
        details = {
            "sw": {"interfaces": {"ports": switch_ports}},
            "pdu": {"uplink": {"deviceId": pdu_uplink},
                    "interfaces": {"ports": [{"idx": 1, "state": "UP", "connector": "RJ45", "speedMbps": 100, "maxSpeedMbps": 100}]}},
        }
        with mock.patch.object(uc, "paginate", return_value=[self.SWITCH, self.PDU]), \
                mock.patch.object(uc, "default_site_id", return_value="S"), \
                mock.patch.object(uc, "network_call", side_effect=lambda m, path, params: details[params["deviceId"]]):
            return main.port_report(device=device)

    @staticmethod
    def port(idx, speed):
        return {"idx": idx, "state": "UP", "connector": "RJ45", "speedMbps": speed, "maxSpeedMbps": 1000}

    def test_pdu_explains_its_100_mbps_port(self):
        out = self.report([self.port(12, 100), self.port(1, 1000)])
        self.assertEqual(out["slow_copper_links"], [])
        self.assertEqual([(e["port"], e["explained_by"]) for e in out["expected_slow_links"]],
                         [(12, ["USP PDU Pro (USP PDU Pro, 100 Mbps max)"])])
        # Asking about the switch alone still sees the PDU behind it
        self.assertEqual(self.report([self.port(12, 100)], device="enterprise")["slow_copper_links"], [])

    def test_one_pdu_cant_clear_two_slow_ports(self):
        out = self.report([self.port(12, 100), self.port(7, 100)])
        self.assertNotIn("expected_slow_links", out)
        self.assertEqual([(f["port"], f["maybe_expected"]) for f in out["slow_copper_links"]],
                         [(7, ["USP PDU Pro (USP PDU Pro, 100 Mbps max)"]), (12, ["USP PDU Pro (USP PDU Pro, 100 Mbps max)"])])

    def test_pdu_on_another_switch_or_other_speed_explains_nothing(self):
        self.assertEqual([f["port"] for f in self.report([self.port(12, 100)], pdu_uplink="elsewhere")["slow_copper_links"]], [12])
        out = self.report([self.port(12, 10)])
        self.assertEqual([f["port"] for f in out["slow_copper_links"]], [12])
        self.assertNotIn("maybe_expected", out["slow_copper_links"][0])

def loaded(env: dict) -> dict:
    """Tool and prompt names the server registers with these settings (a fresh process: settings are read at import)."""
    code = ("import asyncio, json, main; t = asyncio.run(main.mcp.list_tools()); p = asyncio.run(main.mcp.list_prompts()); "
            "print(json.dumps({'tools': sorted(x.name for x in t), 'prompts': sorted(x.name for x in p)}))")
    base = {k: v for k, v in os.environ.items() if not k.startswith("UNIFI_")}
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True,
                       env={**base, "UNIFI_API_KEY": "test", "UNIFI_KEYCHAIN": "false",
                            "UNIFI_ENV_FILE": os.devnull, **env})
    if r.returncode:
        raise AssertionError(r.stderr[-800:])
    return json.loads(r.stdout.strip().splitlines()[-1])

DEMO_RUN = """
import asyncio, json, requests
def no_network(*a, **k):
    raise AssertionError("demo mode made a network request")
requests.Session.request = no_network
import main
async def run():
    out = {"tools": sorted(t.name for t in await main.mcp.list_tools())}
    for name, args in CALLS:
        try:
            r = await main.mcp.call_tool(name, args)
            if isinstance(r, tuple):  # helpers with a typed result
                out[name] = r[1].get("result", r[1])
            else:  # generated tools: one text block, a block per item of a list, or an image
                parts = [json.loads(c.text) if c.type == "text" else c.type for c in r]
                out[name] = parts[0] if len(parts) == 1 and isinstance(parts[0], dict) else parts
        except Exception as e:
            out[name] = {"error": str(e)}
    return out
print(json.dumps(asyncio.run(run()), default=str))
"""

def demo(calls: list, env: dict = None) -> dict:
    """Run tools against UNIFI_DEMO in a fresh process, with every real HTTP request failing the test."""
    base = {k: v for k, v in os.environ.items() if not k.startswith("UNIFI_")}
    r = subprocess.run([sys.executable, "-c", f"CALLS = {calls!r}" + DEMO_RUN], cwd=ROOT, capture_output=True, text=True,
                       env={**base, "UNIFI_DEMO": "true", "UNIFI_KEYCHAIN": "false", "UNIFI_ENV_FILE": os.devnull,
                            "UNIFI_CONSOLE_ID": "REAL:1", "UNIFI_SITE_ID": "real-site", **(env or {})})
    if r.returncode:
        raise AssertionError(r.stderr[-1500:])
    return json.loads(r.stdout.strip().splitlines()[-1])

class DemoTest(unittest.TestCase):
    """UNIFI_DEMO=true: a made-up network, no key, no traffic, never writes."""
    def test_helpers_find_the_planted_problems(self):
        out = demo([("unifi_health", {}), ("get_site_status", {}), ("port_report", {}), ("clients_by_device", {}),
                    ("audit_network", {}), ("search_site", {"query": "nas"})])
        self.assertTrue(out["unifi_health"]["ok"])
        self.assertIn("made-up", out["unifi_health"]["demo"])
        status = out["get_site_status"]["devices"]
        self.assertEqual([d["name"] for d in status["not_online"]], ["AP Garage"])
        self.assertEqual([d["name"] for d in status["firmware_updatable"]], ["AP Living Room"])
        ports = out["port_report"]
        self.assertEqual([(s["device"], s["port"]) for s in ports["slow_copper_links"]], [("Rack Switch", 7)])
        self.assertEqual([(s["device"], s["port"]) for s in ports["expected_slow_links"]], [("Rack Switch", 12)])
        self.assertEqual([p["port"] for p in ports["poe_limited"]], [8])
        self.assertEqual(out["clients_by_device"]["access_points_without_clients"][0]["name"], "AP Garage")
        self.assertNotEqual(out["audit_network"]["meets"], "hardened")
        self.assertEqual([c["name"] for c in out["search_site"]["clients"]], ["NAS"])

    def test_read_only_even_when_writes_are_asked_for(self):
        out = demo([("list_wifi_broadcasts", {}), ("cloud_get_isp_metrics", {"type": "1h"}),
                    ("list_acl_rules", {}), ("get_network_details", {"network_id": "nope"})],
                   {"UNIFI_READ_ONLY": "false", "UNIFI_PROFILE": "angry"})
        self.assertFalse([t for t in out["tools"] if t.startswith(("create_", "update_", "delete_"))])
        self.assertNotIn("execute_adopted_device_action", out["tools"])
        self.assertTrue(all(w["securityConfiguration"]["passphrase"] == redact.PLACEHOLDER for w in out["list_wifi_broadcasts"]["data"]))
        self.assertEqual(len(out["cloud_get_isp_metrics"]["data"][0]["periods"]), 24)
        self.assertEqual(out["list_acl_rules"]["data"], [])  # a list the demo has nothing for: empty, like a fresh site
        self.assertIn("Not in the demo network", out["get_network_details"]["error"])

    def test_writes_are_refused_at_the_transport(self):
        from unifi_mcp import demo as demo_mod
        status, text = demo_mod.respond("DELETE", "/v1/connector/consoles/x/proxy/network/integration/v1/sites/s/networks/n")
        self.assertEqual(status, 405)
        self.assertIn("read-only", text)

    def test_protect_in_demo(self):
        out = demo([("protect_get_all_cameras", {}), ("protect_get_camera_snapshot", {"id": "00000009-0000-4000-8000-000000000001"})],
                   {"UNIFI_PROFILE": "angry"})
        self.assertEqual([c["name"] for c in out["protect_get_all_cameras"]], ["Driveway", "Front Door"])
        self.assertEqual(out["protect_get_camera_snapshot"], ["image"])

class LocalConsole:
    """A stand-in console on 127.0.0.1 with a self-signed certificate, answering the local Network API."""
    def __enter__(self):
        import http.server, shutil, ssl, threading, hashlib
        if not shutil.which("openssl"):
            raise unittest.SkipTest("openssl not installed")
        self.dir = Path(tempfile.mkdtemp())
        cert, key = self.dir / "cert.pem", self.dir / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=console", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
        der = ssl.PEM_cert_to_DER_cert(cert.read_text())
        self.fingerprint = ":".join(f"{b:02X}" for b in hashlib.sha256(der).digest())
        self.seen = []
        outer = self
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                outer.seen.append((self.path, self.headers.get("X-API-KEY")))
                body = {"/proxy/network/integration/v1/info": {"applicationVersion": "10.1.68"},
                        "/proxy/network/integration/v1/sites?limit=200": {"data": [{"id": "s1", "internalReference": "default", "name": "Default"}],
                                                                           "count": 1, "totalCount": 1, "offset": 0, "limit": 200}}.get(self.path)
                self.send_response(200 if body else 404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(body or {"error": "not found"}).encode())
            def log_message(self, *a):
                pass
        class Quiet(http.server.HTTPServer):
            def handle_error(self, request, client_address):
                pass  # the rejected-certificate tests drop the connection mid-handshake on purpose
        self.httpd = Quiet(("127.0.0.1", 0), Handler)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cert, key)
        self.httpd.socket = ctx.wrap_socket(self.httpd.socket, server_side=True)
        self.url = f"https://127.0.0.1:{self.httpd.server_address[1]}"
        self.cert = str(cert)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()

LOCAL_RUN = """
import asyncio, json, main
out = {"tools": sorted(t.name for t in asyncio.run(main.mcp.list_tools()))}
out["health"] = asyncio.run(main.mcp.call_tool("unifi_health", {}))[1]["result"]
print(json.dumps(out))
"""

def local(env: dict) -> dict:
    base = {k: v for k, v in os.environ.items() if not k.startswith("UNIFI_")}
    r = subprocess.run([sys.executable, "-c", LOCAL_RUN], cwd=ROOT, capture_output=True, text=True,
                       env={**base, "UNIFI_KEYCHAIN": "false", "UNIFI_ENV_FILE": os.devnull, "UNIFI_API_KEY": "local-key", **env})
    if r.returncode:
        raise AssertionError(r.stderr[-1500:])
    return json.loads(r.stdout.strip().splitlines()[-1])

class LocalModeTest(unittest.TestCase):
    """UNIFI_LOCAL_URL: the console on the LAN, at the specs' Local Console server, with its certificate pinned."""
    def test_pinned_certificate_reaches_the_console(self):
        with LocalConsole() as console:
            out = local({"UNIFI_LOCAL_URL": console.url, "UNIFI_LOCAL_CERT_SHA256": console.fingerprint, "UNIFI_PROFILE": "angry"})
        health = out["health"]
        self.assertTrue(health["ok"], health)
        self.assertEqual((health["mode"], health["tls"], health["default_site_id"]), ("local", "pinned certificate", "s1"))
        self.assertEqual(health["network_application"], {"applicationVersion": "10.1.68"})
        self.assertNotIn("consoles", health)
        self.assertEqual({key for _, key in console.seen}, {"local-key"})
        self.assertTrue(all(p.startswith("/proxy/network/integration/") for p, _ in console.seen))
        self.assertFalse([t for t in out["tools"] if t.startswith(("cloud_", "mobility_"))])
        self.assertIn("protect_get_all_cameras", out["tools"])

    def test_ca_bundle_reaches_the_console(self):
        with LocalConsole() as console:
            out = local({"UNIFI_LOCAL_URL": console.url, "UNIFI_LOCAL_CA_BUNDLE": console.cert})
        self.assertTrue(out["health"]["ok"], out["health"])
        self.assertEqual(out["health"]["tls"], "CA bundle")

    def test_wrong_fingerprint_and_unverified_certificate_fail(self):
        with LocalConsole() as console:
            wrong = local({"UNIFI_LOCAL_URL": console.url, "UNIFI_LOCAL_CERT_SHA256": "ab" * 32})
            unverified = local({"UNIFI_LOCAL_URL": console.url})  # self-signed, no pin: system CAs reject it
            no_opt_out = local({"UNIFI_LOCAL_URL": console.url, "UNIFI_LOCAL_VERIFY_TLS": "false"})  # not a setting
            self.assertEqual(console.seen, [])
        for out in (wrong, unverified, no_opt_out):
            self.assertFalse(out["health"]["ok"])
            self.assertIn("UNIFI_LOCAL_CERT_SHA256", out["health"]["error"])

    def test_local_url_must_be_https_and_bare(self):
        for bad in ("http://192.168.1.1", "https://192.168.1.1/proxy", "192.168.1.1"):
            with self.assertRaisesRegex(AssertionError, "UNIFI_LOCAL_URL must be https"):
                loaded({"UNIFI_LOCAL_URL": bad})
        with self.assertRaisesRegex(AssertionError, "64 hex digits"):
            loaded({"UNIFI_LOCAL_URL": "https://192.168.1.1", "UNIFI_LOCAL_CERT_SHA256": "abc"})

class ProfileTest(unittest.TestCase):
    def test_lean_mean_angry(self):
        lean, mean = loaded({"UNIFI_PROFILE": "lean"}), loaded({})
        angry = loaded({"UNIFI_PROFILE": "aNgRy"})
        self.assertLessEqual(set(lean["tools"]), set(mean["tools"]))
        self.assertLess(len(lean["tools"]), 30)
        self.assertTrue(set(main.HELPER_NAMES) - {"apply_network_setup", "undo_network_setup", "collect_protect_events",
                                                  "innerspace_offline_aps"} <= set(lean["tools"]))
        self.assertTrue(any(n.startswith("protect_") for n in angry["tools"]))
        self.assertTrue(any(n.startswith("innerspace_") for n in angry["tools"]))
        self.assertFalse(any(n.startswith("protect_") for n in mean["tools"]))
        # Writes stay off in every profile until UNIFI_READ_ONLY=false
        for out in (lean, mean, angry):
            self.assertNotIn("execute_adopted_device_action", out["tools"])
        self.assertIn("execute_adopted_device_action", loaded({"UNIFI_PROFILE": "lean", "UNIFI_READ_ONLY": "false"})["tools"])

    def test_playbooks_load_only_with_their_tools(self):
        # lean drops the playbooks that need tools only mean has
        self.assertEqual(set(loaded({"UNIFI_PROFILE": "lean"})["prompts"]),
                         set(main.PROMPTS) - {"change_firewall_safely", "guest_access", "whats_new", "monthly_review"})
        self.assertEqual(len(loaded({})["prompts"]), len(main.PROMPTS))
        self.assertIn("arm_protect", loaded({"UNIFI_PROFILE": "angry"})["prompts"])

    def test_every_lean_tool_and_playbook_tool_exists(self):
        names = {o["name"] for o in unifi_tools.OPERATIONS}
        self.assertLessEqual(main.LEAN, names)
        for name, fn in {**main.PROMPTS, **main.PROTECT_PROMPTS}.items():
            self.assertTrue(main.prompt_tools(fn), f"{name} names no tool")
        helpers = {n for n, _ in generate_tools.HELPERS + generate_tools.WRITE_HELPERS}
        helpers |= {n for v in generate_tools.OPTIONAL_HELPERS.values() for n, _ in v}
        self.assertEqual(main.HELPER_NAMES, helpers)

    def test_unknown_profile_stops_startup(self):
        with self.assertRaisesRegex(AssertionError, "UNIFI_PROFILE must be one of"):
            loaded({"UNIFI_PROFILE": "furious"})

class BlankSettingTest(unittest.TestCase):
    def test_blank_and_placeholder_settings_dont_hide_secrets_env(self):
        tmp = Path(tempfile.mkdtemp()) / "secrets.env"
        tmp.write_text("UNIFI_API_KEY=from-file\nUNIFI_PROFILE=lean\n")
        tmp.write_text("UNIFI_API_KEY=from-file\nUNIFI_PROFILE=lean\nUNIFI_READ_ONLY=false\n")
        env = {"UNIFI_API_KEY": "", "UNIFI_PROFILE": "${user_config.profile}", "UNIFI_SITE_ID": "kept",
               "UNIFI_READ_ONLY": "", "OTHER": ""}
        with mock.patch.dict(os.environ, env, clear=False):
            uc.clear_blank_settings()
            uc.load_env_file(tmp)
            self.assertEqual(os.environ["UNIFI_API_KEY"], "from-file")
            self.assertEqual(os.environ["UNIFI_PROFILE"], "lean")
            self.assertEqual(os.environ["UNIFI_SITE_ID"], "kept")
            self.assertEqual(os.environ["UNIFI_READ_ONLY"], "")  # empty still blocks the file: no writes by accident
            self.assertEqual(os.environ["OTHER"], "")

class PluginTest(unittest.TestCase):
    def test_skills_match_the_playbooks(self):
        r = subprocess.run([sys.executable, str(ROOT / "scripts/generate_skills.py"), "--check"], cwd=ROOT,
                           capture_output=True, text=True, env={**os.environ, "UNIFI_KEYCHAIN": "false"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr[-500:])

    def test_manifests(self):
        market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text())
        plugin = json.loads((ROOT / "plugin/.claude-plugin/plugin.json").read_text())
        servers = json.loads((ROOT / "plugin/.mcp.json").read_text())["mcpServers"]
        entry = market["plugins"][0]
        self.assertEqual((entry["name"], entry["source"]), (plugin["name"], "./plugin"))
        version = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M).group(1)
        self.assertEqual(plugin["version"], version)
        self.assertNotIn("version", entry)  # one place only
        self.assertEqual(plugin["userConfig"]["profile"]["options"], list(uc.PROFILES))
        self.assertTrue(plugin["userConfig"]["unifi_api_key"]["sensitive"])
        unifi = servers["unifi"]
        self.assertEqual(unifi["command"], "uvx")
        self.assertTrue(unifi["args"][0].startswith("unifi-cloud-mcp"))
        for name, value in unifi["env"].items():  # each setting comes from the install prompt
            self.assertRegex(value, r"^\$\{user_config\.[a-z_]+\}$", name)
            self.assertIn(value[len("${user_config."):-1], plugin["userConfig"])

    def test_registry_entry(self):
        server = json.loads((ROOT / "server.json").read_text())
        version = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M).group(1)
        self.assertEqual(server["version"], version)
        self.assertLessEqual(len(server["description"]), 100)
        pkg = server["packages"][0]
        self.assertEqual((pkg["registryType"], pkg["identifier"], pkg["version"]), ("pypi", "unifi-cloud-mcp", version))
        self.assertIn(f"mcp-name: {server['name']}", (ROOT / "README.md").read_text())

class ToolDescriptionTest(unittest.TestCase):
    """Descriptions tell the AI where an ID comes from and what a call returns (scored by Glama's TDQS)."""
    def tools(self):
        return {t.name: t for t in asyncio.run(main.mcp.list_tools())}

    def test_id_arguments_name_their_list_call(self):
        tools = self.tools()
        self.assertEqual(tools["get_switch_stack"].inputSchema["properties"]["switch_stack_id"]["description"],
                         "Switch stack ID; from list_switch_stacks.")
        self.assertIn("from list_firewall_zones",
                      tools["get_user_defined_firewall_policy_ordering"].inputSchema["properties"]["source_firewall_zone_id"]["description"])
        bare = [(t.name, arg) for t in tools.values() for arg, prop in t.inputSchema.get("properties", {}).items()
                if re.fullmatch(r"\w+Id \(uuid\)", prop.get("description", ""))]
        self.assertEqual(bare, [], "an ID argument says only its name; add it to ID_SOURCES")

    def test_named_sources_are_real_tools(self):
        names = {o["name"] for o in unifi_tools.OPERATIONS}
        for op in unifi_tools.OPERATIONS:
            for source in re.findall(r"from ([a-z_]+)\.", inspect.getsource(unifi_tools.FUNCTIONS[op["name"]]).split('"""')[0]):
                self.assertIn(source, names, op["name"])
        self.assertTrue(set(generate_tools.USE_INSTEAD) <= names)

    def test_gets_say_what_they_return(self):
        tools = self.tools()
        self.assertIn("Returns deviceId, id, lags", tools["get_switch_stack"].description)
        self.assertIn("One item in full: get_switch_stack.", tools["list_switch_stacks"].description)
        self.assertIn("search_site", tools["list_connected_clients"].description)

    def test_schemas_carry_no_titles(self):
        def titles(node, in_props=False):
            if isinstance(node, list):
                return sum(titles(n) for n in node)
            if not isinstance(node, dict):
                return 0
            return sum((k == "title" and isinstance(v, str) and not in_props) + titles(v, k == "properties") for k, v in node.items())
        self.assertEqual(sum(titles(t.inputSchema) for t in self.tools().values()), 0)

class HttpTransportTest(unittest.TestCase):
    TOKEN = "t" * 40

    def test_needs_a_long_token(self):
        from unifi_mcp import http_transport as ht
        for token in ("", "short", " " * 40):
            with mock.patch.dict(os.environ, {"UNIFI_MCP_AUTH_TOKEN": token}):
                with self.assertRaisesRegex(uc.UniFiConfigError, "needs UNIFI_MCP_AUTH_TOKEN"):
                    ht.settings()
        with mock.patch.dict(os.environ, {"UNIFI_MCP_AUTH_TOKEN": self.TOKEN, "UNIFI_MCP_HOST": "",
                                          "UNIFI_MCP_ALLOWED_HOSTS": "box.tailnet.ts.net:*"}):
            s = ht.settings()
        self.assertEqual((s["host"], s["port"]), ("127.0.0.1", ht.DEFAULT_PORT))
        self.assertIn("box.tailnet.ts.net:*", s["allowed_hosts"])
        with mock.patch.dict(os.environ, {"UNIFI_MCP_TRANSPORT": "carrier-pigeon"}):
            with self.assertRaises(uc.UniFiConfigError):
                ht.transport()

    def test_bearer_token_checked_on_every_request(self):
        from unifi_mcp import http_transport as ht
        seen = []
        async def app(scope, receive, send):
            seen.append(scope["path"])
        def call(headers):
            sent = []
            async def send(msg):
                sent.append(msg)
            asyncio.run(ht.BearerAuth(app, self.TOKEN)({"type": "http", "path": "/mcp", "headers": headers}, None, send))
            return sent[0]["status"] if sent else 200
        self.assertEqual(call([]), 401)
        self.assertEqual(call([(b"authorization", b"Bearer wrong")]), 401)
        self.assertEqual(call([(b"authorization", b"Basic " + self.TOKEN.encode())]), 401)
        self.assertEqual(call([(b"authorization", b"Bearer " + self.TOKEN.encode())]), 200)
        self.assertEqual(seen, ["/mcp"])

class DescriptionTest(unittest.TestCase):
    def test_filter_tables_move_to_describe_operation(self):
        for op in unifi_tools.OPERATIONS:
            doc = unifi_tools.FUNCTIONS[op["name"]].__doc__
            self.assertNotIn("|Name|Type|", doc, op["name"])
        fields = {f["name"]: f for f in main.describe_operation("list_acl_rules")["filterable_fields"]}
        self.assertIn("like", fields["name"]["functions"])
        self.assertEqual(fields["sourceFilter.prefixLength"]["type"], "INTEGER")

    def test_every_spec_filter_table_is_parsed(self):
        for api in SPECS:
            for method, path, op in spec_operations(api):
                if "Filterable properties" in (op.get("description") or ""):
                    name = next(o["name"] for o in unifi_tools.OPERATIONS if o["path"] == path and o["method"] == method)
                    self.assertTrue(main.describe_operation(name)["filterable_fields"], name)

    def test_tool_list_stays_small(self):
        tools = asyncio.run(main.mcp.list_tools())
        size = len(json.dumps([t.model_dump(mode="json") for t in tools]))
        # A ratchet: 123 KB before 2.3.1, 104 KB after. Raise it only for new tools, not longer text.
        # 3.9.0: +1 KB for cloud_get_api_key_access (Site Manager GET /v1/whoami), +1.4 KB for
        # clients_by_device and port_report. 3.11.0: schema titles dropped (-9 KB), which paid for each ID
        # argument naming its list call and each GET naming the fields it returns.
        self.assertLess(size, 109_500, "tool descriptions grew; the AI reads every byte on every turn")

class DocsTest(unittest.TestCase):
    """Counts and versions in the README and agent card follow the generated tools."""
    def counts(self):
        # From what the server actually registers (the tests run in write mode), not from the generator's lists
        tools = asyncio.run(main.mcp.list_tools())
        read_only = sum(bool(t.annotations.readOnlyHint) for t in tools)
        return {
            "total": len(tools),
            "network": sum(o["api"] == "network" for o in unifi_tools.OPERATIONS),
            "read_only_registered": read_only,
            "can_change": len(tools) - read_only,
        }

    def test_readme_counts_and_version(self):
        c, readme = self.counts(), (ROOT / "README.md").read_text()
        self.assertIn(f"badge/tools-{c['total']}-", readme)
        self.assertIn(f"Network%20API-{c['network']}%2F{c['network']}%20calls", readme)
        self.assertIn(f"every one of its {c['network']} calls", readme)
        self.assertIn(f"One tool for each of the {c['network']} operations in the UniFi Network API v{VERSIONS['network']}", readme)
        self.assertIn(f"**{c['can_change']} tools can change your network.**", readme)
        self.assertIn(f"registers only the {c['read_only_registered']} tools", readme)

    def test_server_instructions_reach_the_client(self):
        self.assertEqual(main.mcp._mcp_server.instructions, main.INSTRUCTIONS)
        for must in ("Read-only by default", "[REDACTED]", "can cut the connector", "The API can't reach"):
            self.assertIn(must, main.INSTRUCTIONS)
        self.assertLess(len(main.INSTRUCTIONS), 1500, "instructions are read every session; keep them short")

    def test_readme_lists_what_the_server_registers(self):
        self.assertEqual({str(r.uri) for r in asyncio.run(main.mcp.list_resources())} | {r.uriTemplate for r in asyncio.run(main.mcp.list_resource_templates())},
                         {u for u, _ in generate_tools.RESOURCES})
        self.assertEqual({p.name for p in asyncio.run(main.mcp.list_prompts())}, {n for n, _ in generate_tools.PROMPTS})
        readme = (ROOT / "README.md").read_text()
        for name in [n for n, _ in generate_tools.HELPERS + generate_tools.WRITE_HELPERS] + [o["name"] for o in unifi_tools.OPERATIONS]:
            self.assertIn(f"`{name}`", readme, name)

    def test_agent_card_confirmation_list_matches_destructive_tools(self):
        card = json.loads((ROOT / "docs/agent-card.json").read_text())
        destructive = {o["name"] for o in unifi_tools.OPERATIONS if o["destructive"]} | {n for n, _ in generate_tools.WRITE_HELPERS}
        self.assertEqual(set(card["safety"]["confirmation_required"]), destructive)

    def test_agent_card_counts_and_version(self):
        c, card = self.counts(), json.loads((ROOT / "docs/agent-card.json").read_text())
        self.assertIn(f"each of the {c['network']} UniFi Network API v{VERSIONS['network']} operations", card["description"])
        self.assertIn(f"https://developer.ui.com/network/v{VERSIONS['network']}/openapi.json", json.dumps(card))

if __name__ == "__main__":
    unittest.main()
