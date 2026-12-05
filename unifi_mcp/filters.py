# unifi_mcp/filters.py
# The Network spec documents each list endpoint's filterable fields as a markdown table in the
# operation description. Tool descriptions keep only the field names (to save the AI's context);
# describe_operation returns the whole table. No imports from the rest of the package, so
# scripts/generate_tools.py can use it too.

import re
from typing import Dict, List

_TABLE = re.compile(r"<details>\s*<summary>Filterable properties[^<]*</summary>(.*?)</details>", re.S)
_ROW = re.compile(r"^\|`([^`]+)`\|`([^`]+)`\|(.*)\|\s*$")

def filter_table(description: str) -> List[Dict[str, object]]:
    """[{"name", "type", "functions"}] from an operation description; [] when it has no table."""
    m = _TABLE.search(description or "")
    if not m:
        return []
    rows = []
    for line in m.group(1).splitlines():
        r = _ROW.match(line.strip())
        if r:
            rows.append({"name": r.group(1), "type": r.group(2), "functions": re.findall(r"`([^`]+)`", r.group(3))})
    return rows

def strip_filter_table(description: str) -> str:
    """The description without its filter table, plus a one-line list of the filterable fields."""
    rows = filter_table(description)
    text = _TABLE.sub(" ", description or "")
    if rows:
        text += " Filterable: " + ", ".join(r["name"] for r in rows) + " (functions: describe_operation)."
    return text
