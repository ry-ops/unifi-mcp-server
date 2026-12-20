#!/usr/bin/env python3
"""Write the Claude Code plugin's skills (plugin/skills/<name>/SKILL.md) from the server's playbooks.

The playbooks in unifi_mcp/server.py are the one source: each skill is a playbook's text plus a description that
tells Claude when to load it. Run after changing a playbook:

    uv run python scripts/generate_skills.py          # write
    uv run python scripts/generate_skills.py --check  # exit 1 if a skill is out of date (the tests run this)
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("UNIFI_KEYCHAIN", "false")
from unifi_mcp import server  # noqa: E402

SKILLS_DIR = ROOT / "plugin" / "skills"

# playbook -> (skill name, when to use it). Every playbook needs an entry; a test checks.
SKILLS = {
    "check_unifi_health": ("check-network-health",
        "Check whether a UniFi network is healthy: API key, console, offline devices, pending firmware, client counts. "
        "Use when the user asks if anything is down, how the network is doing, or for a quick UniFi status."),
    "troubleshoot_client": ("troubleshoot-client",
        "Find out why one UniFi client (a laptop, phone, TV, server) is slow, dropping or offline: its access point or "
        "switch, that device's load, its port speed. Use when the user names a device with a connection problem."),
    "find_physical_problems": ("find-physical-problems",
        "Look for UniFi hardware and cabling problems: offline devices, cables linked at 100 Mbps, power-limited PoE, "
        "overloaded or idle access points, firmware waiting. Use for 'is anything wrong with my network gear'."),
    "check_api_key": ("check-api-key",
        "Explain what the UniFi API key can reach: type, expiry, scopes, and which tools need another scope. Use when "
        "tools fail with 401 or 403, or the user asks what the key can do or when it expires."),
    "restart_device": ("restart-device",
        "Restart a UniFi device safely: find it, show what else would go down, confirm, restart. Use when the user "
        "asks to restart, reboot or power-cycle an access point, switch or other UniFi device. Needs write mode."),
    "change_firewall_safely": ("change-firewall",
        "Add or change a UniFi firewall policy safely: read zones and policies, get the exact schema, confirm the JSON "
        "with the user, create, then check where it landed. Use for any firewall or zone change. Needs write mode."),
    "guest_access": ("guest-access",
        "Manage UniFi guest Wi-Fi: authorize a guest, make vouchers, see who is on the hotspot, end access, issue "
        "personal Wi-Fi passwords. Use for anything about guests or hotspot vouchers. Changes need write mode."),
    "audit_network": ("audit-network",
        "Review a UniFi network's security against a tier (Essentials, Recommended or Hardened) and explain each gap "
        "and its fix, changing nothing. Use when the user asks for a security review, audit or hardening advice."),
    "report_internet_outages": ("report-internet-outages",
        "Report on a UniFi site's internet connection: downtime, packet loss and latency from ISP metrics, grouped into "
        "incidents with a timeline. Use when the user asks if the internet went down, was slow, or for proof for the ISP."),
    "whats_new": ("whats-new",
        "Show what is new on a UniFi network: devices waiting for adoption, recently adopted devices, clients that "
        "joined today. Use when the user asks what's new, what joined, or about an unknown device."),
    "monthly_review": ("monthly-review",
        "Monthly UniFi review: firmware, security audit gaps, stale or unlogged firewall rules, VPNs, vouchers, API key "
        "expiry and internet outages, as one action list. Use for a routine check-up or monthly maintenance."),
    "troubleshoot_camera": ("troubleshoot-camera",
        "Find out why a UniFi Protect camera is offline or unreliable: its switch port, PoE power, cable or access "
        "point, then a snapshot. Use when a camera is down or flaky. Needs UNIFI_APIS=protect (or the angry profile)."),
    "check_cameras": ("check-cameras",
        "List UniFi Protect cameras and their state, then a snapshot of the one asked about. Use for camera questions. "
        "Needs UNIFI_APIS=protect (or the angry profile) and a console running Protect."),
    "arm_protect": ("arm-protect",
        "Arm or disarm UniFi Protect: show the arm profiles, confirm, then arm or disarm. Use when the user asks to arm "
        "or disarm the alarm. Needs UNIFI_APIS=protect (or the angry profile) and write mode."),
    "check_doorbell": ("check-doorbell",
        "UniFi Protect doorbell: its state, a snapshot, and rings from the live feed. Use for doorbell questions. Needs "
        "UNIFI_APIS=protect (or the angry profile)."),
}

PLAYBOOKS = {**server.PROMPTS, **server.PROTECT_PROMPTS}


def render(playbook: str) -> str:
    name, when = SKILLS[playbook]
    text = PLAYBOOKS[playbook]()
    return (f"---\nname: {name}\ndescription: {when}\n---\n\n"
            f"<!-- Generated by scripts/generate_skills.py from the {playbook} playbook in unifi_mcp/server.py. "
            "Don't edit by hand. -->\n\n"
            f"Use the `unifi` MCP server's tools (from this plugin) for this. {text}\n\n"
            "If a tool named here isn't available, the server's profile or read-only mode leaves it out: say which "
            "setting would add it (UNIFI_PROFILE=mean or angry, UNIFI_APIS, UNIFI_READ_ONLY=false) instead of "
            "working around it. Confirm with the user before anything that deletes, replaces, restarts or blocks.\n")


def files() -> dict:
    missing = set(PLAYBOOKS) - set(SKILLS)
    if missing:
        sys.exit(f"no skill entry for playbook(s): {', '.join(sorted(missing))}")
    return {SKILLS_DIR / SKILLS[p][0] / "SKILL.md": render(p) for p in PLAYBOOKS}


def main() -> int:
    want = files()
    if "--check" in sys.argv:
        stale = [str(f.relative_to(ROOT)) for f, text in want.items() if not f.exists() or f.read_text() != text]
        extra = [str(d.relative_to(ROOT)) for d in SKILLS_DIR.glob("*") if d / "SKILL.md" not in want]
        if stale or extra:
            print("skills out of date:", ", ".join(stale + extra), "- run uv run python scripts/generate_skills.py")
            return 1
        return 0
    for f, text in want.items():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    print(f"wrote {len(want)} skills in {SKILLS_DIR.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
