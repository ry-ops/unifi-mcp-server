# unifi_mcp/apply_setup.py
# apply_network_setup and undo_network_setup: run a plan from plan_network_setup, and take it back.
#
# - A plan only runs with its plan_code. The plan is rebuilt from the live site first; if anything changed (a network
#   appeared, a VLAN got taken), the code no longer matches and nothing is created.
# - Steps run in order (zones, networks, policies, Wi-Fi); "$ref:<ref>.id" is filled in with the id an earlier step
#   created. It stops at the first error and reports what was created so far.
# - Wi-Fi passphrases are generated here with the secrets module and never returned, so they never reach the AI.
#   The UniFi app shows them.
# - Every run is recorded in setup-runs.json (git-ignored) with the ids it created. undo_network_setup takes only a
#   run id, so it can delete exactly what that run made and nothing else, newest first, after checking each object
#   still has the name the run gave it.

import json, re, secrets, time

_sleep = time.sleep  # tests replace it
from pathlib import Path
from typing import Any, Dict, List, Optional

from unifi_mcp import client as uc
from unifi_mcp import paths
from unifi_mcp import tools as t
from unifi_mcp.guards import UniFiGuardError, _code
from unifi_mcp.redact import redact_text
from unifi_mcp.setup_plan import GENERATED, plan, plan_code

RUNS = paths.state_file("setup-runs.json")
REF = re.compile(r"\$ref:([\w-]+)\.id")

# Looked up by name when called, so the generated functions are always the current ones.
CREATE = ("create_custom_firewall_zone", "create_network", "create_firewall_policy", "create_wifi_broadcast")
UNDO = {  # create tool -> (getter, deleter, id parameter)
    "create_custom_firewall_zone": ("get_firewall_zone", "delete_custom_firewall_zone", "firewall_zone_id"),
    "create_network": ("get_network_details", "delete_network", "network_id"),
    "create_firewall_policy": ("get_firewall_policy", "delete_firewall_policy", "firewall_policy_id"),
    "create_wifi_broadcast": ("get_wifi_broadcast_details", "delete_wifi_broadcast", "wifi_broadcast_id"),
}


def _runs() -> Dict[str, Any]:
    return json.loads(RUNS.read_text()) if RUNS.exists() else {}


def _save(runs: Dict[str, Any]) -> None:
    RUNS.parent.mkdir(parents=True, exist_ok=True)
    RUNS.write_text(json.dumps(runs, indent=2) + "\n")


def _fill(value: Any, ids: Dict[str, str], made: List[str]) -> Any:
    if isinstance(value, dict):
        return {k: _fill(v, ids, made) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, ids, made) for v in value]
    if isinstance(value, str):
        if value == GENERATED:
            made.append(secrets.token_urlsafe(18))  # 24 characters, never returned
            return made[-1]
        m = REF.fullmatch(value)
        if m:
            if m.group(1) not in ids:
                raise UniFiGuardError(f"step refers to {m.group(1)!r}, which no earlier step created")
            return ids[m.group(1)]
    return value


def run_steps(steps: List[Dict[str, Any]], site_id: Optional[str], tier: str) -> Dict[str, Any]:
    """Create each step in order and record the run. Returns what was created; never the bodies or passphrases."""
    run_id = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)
    ids: Dict[str, str] = {}
    made: List[str] = []  # generated passphrases, scrubbed from any error text
    created: List[Dict[str, Any]] = []
    runs = _runs()
    record = {"site_id": site_id, "tier": tier, "created": created, "finished": False}
    runs[run_id] = record
    _save(runs)
    try:
        for s in steps:
            body = _fill(s["body"], ids, made)
            if s["tool"] not in CREATE:
                raise UniFiGuardError(f"step {s['step']} uses {s['tool']}; a setup plan only creates")
            out = getattr(t, s["tool"])(body=body, site_id=site_id)
            ids[s["ref"]] = out["id"]
            created.append({"step": s["step"], "ref": s["ref"], "tool": s["tool"], "id": out["id"], "name": out.get("name", body.get("name"))})
            _save(runs)
    except uc.UniFiHTTPError as e:
        text = redact_text(str(e))
        for secret in made:
            text = text.replace(secret, "[REDACTED]")
        record["error"] = text[:500]
        _save(runs)
        raise UniFiGuardError(
            f"Stopped at step {len(created) + 1} of {len(steps)}: {record['error']}. Created so far: "
            f"{json.dumps(created)}. undo_network_setup with run_id={run_id!r} removes them.") from None
    record["finished"] = True
    _save(runs)
    return {"run_id": run_id, "created": created,
            "note": "Wi-Fi was created turned off; turn it on in the UniFi app or with update_wifi_broadcast when "
                    "you're ready. Its passphrase is only in the UniFi app. undo_network_setup with this run_id "
                    "removes everything this run created."}


def apply(tier: str, plan_code_given: str, site_id: Optional[str] = None) -> Dict[str, Any]:
    current = plan(site_id, tier)
    if not current["steps"]:
        return {"run_id": None, "created": [], "note": "Nothing to create: the site already has every segment this tier adds."}
    code = plan_code(current["steps"])
    if plan_code_given != code:
        raise UniFiGuardError(
            "Not applied: plan_code doesn't match the plan for this site now (it changed, or the code is wrong). Show "
            f"the user this plan, and if they agree call again with plan_code={code!r}. Steps: "
            + json.dumps([{"step": s["step"], "tool": s["tool"], "ref": s["ref"], "why": s["why"]} for s in current["steps"]]))
    return run_steps(current["steps"], site_id, tier)


def undo(run_id: str, site_id: Optional[str] = None) -> Dict[str, Any]:
    runs = _runs()
    if run_id not in runs:
        raise UniFiGuardError(f"No setup run {run_id!r} is recorded here. Recorded runs: {sorted(runs)}")
    record = runs[run_id]
    site = site_id or record.get("site_id")
    removed, skipped = [], []
    for item in reversed(record["created"]):
        if item.get("removed"):
            continue
        getter_name, deleter_name, param = UNDO[item["tool"]]
        getter, deleter = getattr(t, getter_name), getattr(t, deleter_name)
        now, gone, error = None, False, None
        for attempt in range(2):  # right after a delete the console can briefly fail lookups of related objects
            try:
                now = getter(**{param: item["id"], "site_id": site})
                break
            except uc.UniFiHTTPError as e:
                if re.search(r"-> 404\b", str(e)):
                    gone = True
                    break
                error = e
                _sleep(2)
        if gone:
            item["removed"] = True
            skipped.append({**item, "why": "already gone"})
            continue
        if now is None:
            skipped.append({**item, "why": f"couldn't check it ({redact_text(str(error))[:200]}); run undo again"})
            continue
        if now.get("name") != item["name"]:
            skipped.append({**item, "why": f"renamed to {now.get('name')!r} since the run, so it was left alone"})
            continue
        try:
            deleter(**{param: item["id"], "site_id": site})
        except uc.UniFiHTTPError as e:
            skipped.append({**item, "why": f"delete failed ({redact_text(str(e))[:200]}); run undo again"})
            continue
        item["removed"] = True
        removed.append(item)
        _save(runs)
    record["undone"] = all(i.get("removed") for i in record["created"])
    _save(runs)
    return {"run_id": run_id, "removed": removed, "left_alone": skipped}
