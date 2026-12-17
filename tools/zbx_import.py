#!/usr/bin/env python3
"""Import a template file into Zabbix via the JSON-RPC API (for testing).

    python3 tools/zbx_import.py http://localhost:8080 templates/7.0/template_smart_maic_mqtt.yaml

Credentials: ZBX_USER / ZBX_PASSWORD env vars (default Admin/zabbix) or ZBX_TOKEN.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request


def call(url: str, method: str, params, auth: str | None = None):
    headers = {"Content-Type": "application/json-rpc"}
    if auth:
        headers["Authorization"] = f"Bearer {auth}"
    body = json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": 1}).encode()
    req = urllib.request.Request(f"{url.rstrip('/')}/api_jsonrpc.php", body, headers)
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.load(resp)
    if "error" in data:
        raise SystemExit(f"{method}: {data['error']}")
    return data["result"]


def main() -> None:
    url, path = sys.argv[1], sys.argv[2]
    token = os.environ.get("ZBX_TOKEN") or call(url, "user.login", {
        "username": os.environ.get("ZBX_USER", "Admin"),
        "password": os.environ.get("ZBX_PASSWORD", "zabbix"),
    })
    rule = {"createMissing": True, "updateExisting": True}
    rules = {
        "template_groups": rule,
        "templates": rule,
        "items": {**rule, "deleteMissing": True},
        "triggers": {**rule, "deleteMissing": True},
        "graphs": {**rule, "deleteMissing": True},
        "discoveryRules": {**rule, "deleteMissing": True},
        "templateDashboards": {**rule, "deleteMissing": True},
        "valueMaps": {**rule, "deleteMissing": True},
    }
    with open(path, encoding="utf-8") as fh:
        source = fh.read()
    call(url, "configuration.import", {"format": "yaml", "rules": rules, "source": source}, token)
    print(f"imported {path} into {call(url, 'apiinfo.version', {})}")


if __name__ == "__main__":
    main()
