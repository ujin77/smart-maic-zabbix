#!/usr/bin/env python3
"""Generate Zabbix templates (YAML export) for smart-MAIC energy meters over MQTT.

One source of truth produces templates for several Zabbix versions:

    python3 tools/generate.py            # writes templates/<version>/*.yaml

UUIDs are derived deterministically from object names, so regenerating the
templates does not change them and re-import updates existing objects.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import uuid
from pathlib import Path

import yaml

TEMPLATE = "smart-MAIC D103 by MQTT"
GROUP = "Templates/Power"
PHASES = (1, 2, 3)

# Host Wizard macro sections (Zabbix 7.4+)
SECTION_CONN = "MQTT connection"
SECTION_THRESH = "Thresholds"


def make_uuid(*parts: str) -> str:
    """Stable UUIDv4-shaped hex id (Zabbix requires the v4 layout)."""
    digest = hashlib.sha256("|".join((TEMPLATE,) + parts).encode()).digest()[:16]
    return uuid.UUID(bytes=digest, version=4).hex


def mqtt_key(suffix: str) -> str:
    """mqtt.get key for smart-maic/<sn>/<suffix>, all connection data in macros."""
    return (
        'mqtt.get["{$SMARTMAIC.MQTT.URL}",'
        f'"{{$SMARTMAIC.MQTT.TOPIC.PREFIX}}/{{$SMARTMAIC.SN}}/{suffix}",'
        '"{$SMARTMAIC.MQTT.USER}","{$SMARTMAIC.MQTT.PASSWORD}"]'
    )


KEY_JSON = mqtt_key("JSON")
KEY_AVAIL = mqtt_key("availability")
KEY_OUT = mqtt_key("OUT")
# Home Assistant device discovery config (retained, published by the device)
KEY_HA = (
    'mqtt.get["{$SMARTMAIC.MQTT.URL}",'
    '"{$SMARTMAIC.HA.PREFIX}/device/smart-maic/{$SMARTMAIC.SN}/config",'
    '"{$SMARTMAIC.MQTT.USER}","{$SMARTMAIC.MQTT.PASSWORD}"]'
)


def ref(key: str) -> str:
    """Item reference for trigger expressions."""
    return f"/{TEMPLATE}/{key}"


def tags(**kw: str) -> list[dict]:
    return [{"tag": k, "value": v} for k, v in kw.items()]


# --------------------------------------------------------------------------
# Items
# --------------------------------------------------------------------------

def jsonpath_item(name, key, path, units, component, *, value_type="FLOAT",
                  multiplier=None, description="", phase=None):
    steps = [{
        "type": "JSONPATH",
        "parameters": [path],
        # A missing key in one message must not turn the item unsupported
        "error_handler": "DISCARD_VALUE",
    }]
    if multiplier is not None:
        steps.append({"type": "MULTIPLIER", "parameters": [str(multiplier)]})
    item_tags = {"component": component}
    if phase is not None:
        item_tags["phase"] = str(phase)
    return {
        "uuid": make_uuid("item", key),
        "name": name,
        "type": "DEPENDENT",
        "key": key,
        "delay": "0",
        "value_type": value_type,
        "units": units,
        "description": description,
        "preprocessing": steps,
        "master_item": {"key": KEY_JSON},
        "tags": tags(**item_tags),
    }


def ha_meta_item(name, key, path, inventory_link=None, description="", script=None):
    """Device metadata from the Home Assistant discovery config."""
    if script:
        first = {"type": "JAVASCRIPT", "parameters": [script]}
    else:
        first = {"type": "JSONPATH", "parameters": [path], "error_handler": "DISCARD_VALUE"}
    item = {
        "uuid": make_uuid("item", key),
        "name": name,
        "type": "DEPENDENT",
        "key": key,
        "delay": "0",
        "value_type": "CHAR",
        "trends": "0",
        "inventory_link": inventory_link,
        "description": description or f"Field {path} of the Home Assistant discovery config.",
        "preprocessing": [
            first,
            {"type": "DISCARD_UNCHANGED_HEARTBEAT", "parameters": ["1d"]},
        ],
        "master_item": {"key": KEY_HA},
        "tags": tags(component="inventory"),
    }
    if not inventory_link:
        del item["inventory_link"]
    return item


def js_sum_item(name, key, fields, units, component, description=""):
    script = (
        "// Sum of per-channel values from the telemetry JSON\n"
        "var d = JSON.parse(value);\n"
        f"var keys = {json.dumps(fields)};\n"
        "var s = 0;\n"
        "for (var i = 0; i < keys.length; i++) {\n"
        "    if (typeof d[keys[i]] !== 'number') {\n"
        "        throw 'Key ' + keys[i] + ' is missing in the message';\n"
        "    }\n"
        "    s += d[keys[i]];\n"
        "}\n"
        "return s;"
    )
    return {
        "uuid": make_uuid("item", key),
        "name": name,
        "type": "DEPENDENT",
        "key": key,
        "delay": "0",
        "value_type": "FLOAT",
        "units": units,
        "description": description,
        "preprocessing": [{
            "type": "JAVASCRIPT",
            "parameters": [script],
        }],
        "master_item": {"key": KEY_JSON},
        "tags": tags(component=component, phase="total"),
    }


def build_items():
    items = [
        {
            "uuid": make_uuid("item", "json"),
            "name": "Raw telemetry (JSON)",
            "type": "ZABBIX_ACTIVE",
            "key": KEY_JSON,
            "delay": "0",
            # Short history: nodata() does not work with history disabled
            "history": "1h",
            "value_type": "TEXT",
            "trends": "0",
            "description": (
                "Raw JSON message from topic {$SMARTMAIC.MQTT.TOPIC.PREFIX}/{$SMARTMAIC.SN}/JSON. "
                "Collected by the MQTT plugin of Zabbix agent 2 (active checks only). "
                "The agent subscribes to the topic; every published message becomes a new value, "
                "the update interval is ignored."
            ),
            "tags": tags(component="raw"),
        },
        {
            "uuid": make_uuid("item", "availability"),
            "name": "Device availability",
            "type": "ZABBIX_ACTIVE",
            "key": KEY_AVAIL,
            "delay": "0",
            "value_type": "CHAR",
            "trends": "0",
            "description": (
                "Payload of topic {$SMARTMAIC.MQTT.TOPIC.PREFIX}/{$SMARTMAIC.SN}/availability "
                "(Home Assistant style: online/offline, published as MQTT last will)."
            ),
            "tags": tags(component="health"),
        },
        {
            "uuid": make_uuid("item", "out"),
            "name": "Output relay state",
            "type": "ZABBIX_ACTIVE",
            "key": KEY_OUT,
            "delay": "0",
            "value_type": "UNSIGNED",
            "description": (
                "State of the built-in relay from topic "
                "{$SMARTMAIC.MQTT.TOPIC.PREFIX}/{$SMARTMAIC.SN}/OUT (1 - on, 0 - off). "
                "The device is switched by publishing 1/0 to .../SETOUT."
            ),
            "valuemap": {"name": "smart-MAIC relay state"},
            "tags": tags(component="relay"),
        },
        {
            "uuid": make_uuid("item", "ha.config"),
            "name": "Home Assistant discovery config",
            "type": "ZABBIX_ACTIVE",
            "key": KEY_HA,
            "delay": "0",
            "history": "7d",
            "value_type": "TEXT",
            "trends": "0",
            "description": (
                "Retained Home Assistant device discovery message from topic "
                "{$SMARTMAIC.HA.PREFIX}/device/smart-maic/{$SMARTMAIC.SN}/config. "
                "Device metadata (name, manufacturer, model, serial number, hardware) "
                "is taken from its dev object. The message is retained, so it arrives "
                "when the agent subscribes and whenever the device republishes it."
            ),
            "tags": tags(component="raw"),
        },
        ha_meta_item("Device name", "smartmaic.device.name", "$.dev.name", "NAME"),
        ha_meta_item("Manufacturer", "smartmaic.device.manufacturer", "$.dev.mf", "VENDOR"),
        ha_meta_item("Model", "smartmaic.device.model", "$.dev.mdl", "MODEL"),
        ha_meta_item("Serial number", "smartmaic.device.serial", "$.dev.sn", "SERIALNO_A"),
        ha_meta_item("Hardware version", "smartmaic.device.hw", "$.dev.hw", "HARDWARE"),
        ha_meta_item("Discovered components", "smartmaic.device.components", "$.cmps",
                     script=(
                         "// Names of components announced in the discovery config\n"
                         "return Object.keys(JSON.parse(value).cmps || {}).join(', ');"
                     ),
                     description=(
                         "Comma separated list of components (sensors and switches) "
                         "announced in the discovery config."
                     )),
        jsonpath_item("Device temperature", "smartmaic.temperature", "$.Temp", "°C",
                      "temperature",
                      description="Internal temperature of the device (Temp key of the JSON)."),
    ]

    for p in PHASES:
        items += [
            jsonpath_item(f"Phase {p}: Voltage", f"smartmaic.voltage[{p}]", f"$.V{p}", "V",
                          "voltage", phase=p),
            jsonpath_item(f"Phase {p}: Current", f"smartmaic.current[{p}]", f"$.A{p}", "A",
                          "current", phase=p),
            jsonpath_item(f"Phase {p}: Active power", f"smartmaic.power[{p}]", f"$.W{p}", "W",
                          "power", phase=p),
            jsonpath_item(f"Phase {p}: Energy", f"smartmaic.energy[{p}]", f"$.Wh{p}", "Wh",
                          "energy", phase=p,
                          description="Cumulative energy counter of the channel (total increasing)."),
            jsonpath_item(f"Phase {p}: Power factor", f"smartmaic.pf[{p}]", f"$.PF{p}", "%",
                          "power-factor", phase=p, multiplier=100,
                          description="Device reports PF as 0..1, stored in percent."),
        ]

    items += [
        js_sum_item("Total: Current", "smartmaic.current.total",
                    [f"A{p}" for p in PHASES], "A", "current"),
        js_sum_item("Total: Active power", "smartmaic.power.total",
                    [f"W{p}" for p in PHASES], "W", "power"),
        js_sum_item("Total: Energy", "smartmaic.energy.total",
                    [f"Wh{p}" for p in PHASES], "Wh", "energy",
                    description="Sum of all channel energy counters (total increasing)."),
        {
            "uuid": make_uuid("item", "energy.today"),
            "name": "Total: Energy today",
            "type": "CALCULATED",
            "key": "smartmaic.energy.today",
            "delay": "5m",
            "value_type": "FLOAT",
            "units": "Wh",
            "params": (
                "last(//smartmaic.energy.total)"
                "-first(//smartmaic.energy.total,1d:now/d+1d)"
            ),
            "description": "Energy consumed since local midnight (Zabbix server time zone), "
                           "counted from the first value collected today.",
            "tags": tags(component="energy", phase="total"),
        },
        {
            "uuid": make_uuid("item", "energy.month"),
            "name": "Total: Energy this month",
            "type": "CALCULATED",
            "key": "smartmaic.energy.month",
            "delay": "15m",
            "value_type": "FLOAT",
            "units": "Wh",
            "params": (
                "last(//smartmaic.energy.total)"
                "-trendmin(//smartmaic.energy.total,1M:now/M+1M)"
            ),
            "description": (
                "Energy consumed since the first day of the current month. "
                "Based on trends (hourly data), so it starts working one full hour "
                "after the first value of the month is collected."
            ),
            "tags": tags(component="energy", phase="total"),
        },
    ]
    return items


# --------------------------------------------------------------------------
# Triggers (all multi-item or plain; kept on the template level)
# --------------------------------------------------------------------------

def trig(name, expression, priority, *, description="", opdata="", depends=(),
         manual_close=False, event_name=None, extra_tags=None):
    t = {
        "uuid": make_uuid("trigger", name),
        "expression": expression,
        "name": name,
        "priority": priority,
        "description": description,
    }
    if event_name:
        t["event_name"] = event_name
    if opdata:
        t["opdata"] = opdata
    if manual_close:
        t["manual_close"] = "YES"
    if depends:
        t["dependencies"] = [{"name": n, "expression": e} for n, e in depends]
    t["tags"] = tags(scope="availability" if priority in ("HIGH", "DISASTER") else "notice",
                     **(extra_tags or {}))
    return {k: v for k, v in t.items() if v != ""}


def build_triggers():
    out = []

    offline_name = "smart-MAIC: Device is offline"
    offline_expr = f'last({ref(KEY_AVAIL)})="offline"'
    out.append(trig(
        offline_name, offline_expr, "HIGH",
        description="The device published 'offline' to its availability topic "
                    "(usually the broker sends the last will when the device disconnects).",
    ))

    nodata_name = "smart-MAIC: No telemetry for {$SMARTMAIC.NODATA.TIMEOUT}"
    nodata_expr = f"nodata({ref(KEY_JSON)},{{$SMARTMAIC.NODATA.TIMEOUT}})=1"
    out.append(trig(
        nodata_name, nodata_expr, "AVERAGE",
        description="No messages in the JSON telemetry topic. Check the device, the broker "
                    "and that Zabbix agent 2 active checks are working.",
        depends=[(offline_name, offline_expr)],
    ))

    for p in PHASES:
        v = ref(f"smartmaic.voltage[{p}]")
        a = ref(f"smartmaic.current[{p}]")
        ctx = f':"{p}"'
        loss_name = f"smart-MAIC: Phase {p}: Voltage is lost"
        loss_expr = f"last({v})<{{$SMARTMAIC.VOLTAGE.LOSS{ctx}}}"
        out.append(trig(
            loss_name, loss_expr, "HIGH",
            description=f"Voltage on phase {p} dropped below {{$SMARTMAIC.VOLTAGE.LOSS{ctx}}} V. "
                        "To disable for an unused channel set the macro with context "
                        f'{{$SMARTMAIC.VOLTAGE.LOSS:"{p}"}} to 0.',
            opdata="Voltage: {ITEM.LASTVALUE1}",
            extra_tags={"phase": str(p)},
        ))
        out.append(trig(
            f"smart-MAIC: Phase {p}: Low voltage",
            f"max({v},{{$SMARTMAIC.VOLTAGE.PERIOD}})<{{$SMARTMAIC.VOLTAGE.MIN{ctx}}}",
            "WARNING",
            description=f"Voltage on phase {p} was below {{$SMARTMAIC.VOLTAGE.MIN{ctx}}} V "
                        "during {$SMARTMAIC.VOLTAGE.PERIOD}.",
            opdata="Voltage: {ITEM.LASTVALUE1}",
            depends=[(loss_name, loss_expr)],
            extra_tags={"phase": str(p)},
        ))
        out.append(trig(
            f"smart-MAIC: Phase {p}: High voltage",
            f"min({v},{{$SMARTMAIC.VOLTAGE.PERIOD}})>{{$SMARTMAIC.VOLTAGE.MAX{ctx}}}",
            "AVERAGE",
            description=f"Voltage on phase {p} was above {{$SMARTMAIC.VOLTAGE.MAX{ctx}}} V "
                        "during {$SMARTMAIC.VOLTAGE.PERIOD}.",
            opdata="Voltage: {ITEM.LASTVALUE1}",
            extra_tags={"phase": str(p)},
        ))
        out.append(trig(
            f"smart-MAIC: Phase {p}: High current",
            f"min({a},{{$SMARTMAIC.CURRENT.PERIOD}})>{{$SMARTMAIC.CURRENT.MAX{ctx}}}",
            "AVERAGE",
            description=f"Current on phase {p} was above {{$SMARTMAIC.CURRENT.MAX{ctx}}} A "
                        "during {$SMARTMAIC.CURRENT.PERIOD}.",
            opdata="Current: {ITEM.LASTVALUE1}",
            extra_tags={"phase": str(p)},
        ))

    out.append(trig(
        "smart-MAIC: Total power is too high",
        f"min({ref('smartmaic.power.total')},{{$SMARTMAIC.CURRENT.PERIOD}})>{{$SMARTMAIC.POWER.MAX}}",
        "WARNING",
        description="Total active power was above {$SMARTMAIC.POWER.MAX} W "
                    "during {$SMARTMAIC.CURRENT.PERIOD}.",
        opdata="Power: {ITEM.LASTVALUE1}",
    ))

    out.append(trig(
        "smart-MAIC: Device temperature is too high",
        f"min({ref('smartmaic.temperature')},5m)>{{$SMARTMAIC.TEMP.MAX}}",
        "AVERAGE",
        description="Internal temperature of the device was above {$SMARTMAIC.TEMP.MAX} °C for 5 minutes.",
        opdata="Temperature: {ITEM.LASTVALUE1}",
    ))

    out.append(trig(
        "smart-MAIC: Output relay state has changed",
        f"change({ref(KEY_OUT)})<>0",
        "INFO",
        description="The built-in relay was switched on or off.",
        opdata="Current state: {ITEM.LASTVALUE1}",
        manual_close=True,
    ))
    return out


# --------------------------------------------------------------------------
# Graphs and dashboard
# --------------------------------------------------------------------------

PHASE_COLORS = {1: "F4B400", 2: "4CAF50", 3: "E53935", "total": "1A73E8"}


def graph(name, keys, *, ymin_zero=True):
    g = {
        "uuid": make_uuid("graph", name),
        "name": name,
        "graph_items": [],
    }
    if not ymin_zero:
        g["ymin_type_1"] = "CALCULATED"
    for i, (key, color) in enumerate(keys):
        gi = {"color": color, "item": {"host": TEMPLATE, "key": key}}
        if i:
            gi["sortorder"] = str(i)
        g["graph_items"].append(gi)
    return g


def build_graphs():
    def per_phase(prefix, with_total=None):
        keys = [(f"{prefix}[{p}]", PHASE_COLORS[p]) for p in PHASES]
        if with_total:
            keys.append((with_total, PHASE_COLORS["total"]))
        return keys

    return [
        graph("smart-MAIC: Voltage", per_phase("smartmaic.voltage")),
        graph("smart-MAIC: Current", per_phase("smartmaic.current", "smartmaic.current.total")),
        graph("smart-MAIC: Active power", per_phase("smartmaic.power", "smartmaic.power.total")),
        graph("smart-MAIC: Power factor", per_phase("smartmaic.pf")),
        graph("smart-MAIC: Energy counters", per_phase("smartmaic.energy", "smartmaic.energy.total")),
    ]


def build_dashboard():
    refs = iter(f"SM{c}{d}" for c in "ABCDEFGH" for d in "ABCDEFGH")

    def item_widget(name, key, x, y, w=18, h=3):
        return {
            "type": "item",
            "name": name,
            "x": str(x), "y": str(y), "width": str(w), "height": str(h),
            "fields": [
                {"type": "ITEM", "name": "itemid.0", "value": {"host": TEMPLATE, "key": key}},
                {"type": "STRING", "name": "reference", "value": next(refs)},
            ],
        }

    def graph_widget(gname, x, y, w=36, h=5):
        return {
            "type": "graph",
            "name": gname.removeprefix("smart-MAIC: "),
            "x": str(x), "y": str(y), "width": str(w), "height": str(h),
            "fields": [
                {"type": "GRAPH", "name": "graphid.0", "value": {"host": TEMPLATE, "name": gname}},
                {"type": "STRING", "name": "reference", "value": next(refs)},
            ],
        }

    widgets = [
        item_widget("Total power", "smartmaic.power.total", 0, 0),
        item_widget("Total current", "smartmaic.current.total", 18, 0),
        item_widget("Energy today", "smartmaic.energy.today", 36, 0),
        item_widget("Energy this month", "smartmaic.energy.month", 54, 0),
        graph_widget("smart-MAIC: Voltage", 0, 3),
        graph_widget("smart-MAIC: Active power", 36, 3),
        graph_widget("smart-MAIC: Current", 0, 8),
        graph_widget("smart-MAIC: Power factor", 36, 8),
    ]
    return [{
        "uuid": make_uuid("dashboard", "overview"),
        "name": "smart-MAIC overview",
        "pages": [{"widgets": widgets}],
    }]


# --------------------------------------------------------------------------
# Macros
# --------------------------------------------------------------------------

MACROS = [
    # (macro, value, description, type, wizard section, wizard label)
    ("{$SMARTMAIC.MQTT.URL}", "tcp://localhost:1883",
     "MQTT broker URL as seen from Zabbix agent 2: tcp://, ws:// or tls://host:port.",
     "TEXT", SECTION_CONN, "Broker URL"),
    ("{$SMARTMAIC.MQTT.USER}", "",
     "MQTT user name (leave empty for anonymous access).",
     "TEXT", SECTION_CONN, "User name"),
    ("{$SMARTMAIC.MQTT.PASSWORD}", "",
     "MQTT password.",
     "SECRET_TEXT", SECTION_CONN, "Password"),
    ("{$SMARTMAIC.MQTT.TOPIC.PREFIX}", "smart-maic",
     "Topic prefix configured on the device.",
     "TEXT", SECTION_CONN, "Topic prefix"),
    ("{$SMARTMAIC.HA.PREFIX}", "homeassistant",
     "Home Assistant discovery prefix (device metadata is read from <prefix>/device/smart-maic/<sn>/config).",
     "TEXT", SECTION_CONN, "Home Assistant discovery prefix"),
    ("{$SMARTMAIC.SN}", "",
     "Device serial number, the middle part of the topic (smart-maic/<sn>/JSON).",
     "TEXT", SECTION_CONN, "Device serial number"),
    ("{$SMARTMAIC.NODATA.TIMEOUT}", "5m",
     "Time without telemetry after which a problem is raised.",
     "TEXT", SECTION_THRESH, "No data timeout"),
    ("{$SMARTMAIC.VOLTAGE.MIN}", "207",
     "Low voltage threshold, V (230 V -10%). Use context for a phase: {$SMARTMAIC.VOLTAGE.MIN:\"2\"}.",
     "TEXT", SECTION_THRESH, "Low voltage, V"),
    ("{$SMARTMAIC.VOLTAGE.MAX}", "253",
     "High voltage threshold, V (230 V +10%). Use context for a phase.",
     "TEXT", SECTION_THRESH, "High voltage, V"),
    ("{$SMARTMAIC.VOLTAGE.LOSS}", "50",
     "Below this voltage the phase is treated as lost, V. Set to 0 with context to ignore an unused phase.",
     "TEXT", SECTION_THRESH, "Phase loss voltage, V"),
    ("{$SMARTMAIC.VOLTAGE.PERIOD}", "2m",
     "Period during which voltage must stay out of range to raise a problem.",
     "TEXT", SECTION_THRESH, "Voltage evaluation period"),
    ("{$SMARTMAIC.CURRENT.MAX}", "32",
     "Phase current threshold, A. Use context for a phase: {$SMARTMAIC.CURRENT.MAX:\"1\"}.",
     "TEXT", SECTION_THRESH, "Max phase current, A"),
    ("{$SMARTMAIC.CURRENT.PERIOD}", "5m",
     "Period during which current/power must stay above the threshold to raise a problem.",
     "TEXT", SECTION_THRESH, "Current evaluation period"),
    ("{$SMARTMAIC.POWER.MAX}", "15000",
     "Total active power threshold, W.",
     "TEXT", SECTION_THRESH, "Max total power, W"),
    ("{$SMARTMAIC.TEMP.MAX}", "60",
     "Device internal temperature threshold, °C.",
     "TEXT", SECTION_THRESH, "Max device temperature, °C"),
]


def build_macros(with_wizard: bool):
    out = []
    for prio, (macro, value, descr, mtype, section, label) in enumerate(MACROS, start=1):
        m = {"macro": macro}
        if mtype != "TEXT":
            m["type"] = mtype
        if value:
            m["value"] = value
        m["description"] = descr
        if with_wizard:
            m["config"] = {
                "type": "TEXT",
                "priority": str(prio),
                "section_name": section,
                "label": label,
            }
            if macro == "{$SMARTMAIC.SN}":
                m["config"]["required"] = "YES"
                m["config"]["regex"] = "^[0-9A-Za-z_-]+$"
        out.append(m)
    return out


# --------------------------------------------------------------------------
# Assembly
# --------------------------------------------------------------------------

DESCRIPTION = """\
smart-MAIC D103 3-channel energy meter (and compatible models) publishing telemetry to MQTT.

Requires Zabbix agent 2 with the MQTT plugin; all items are active checks.
Topics used (prefix/serial are macros):
  smart-maic/<sn>/JSON          - telemetry: V1..3, A1..3, W1..3, Wh1..3, PF1..3, Temp
  smart-maic/<sn>/availability  - online/offline
  smart-maic/<sn>/OUT           - relay state 1/0
  homeassistant/device/smart-maic/<sn>/config - HA discovery: device name, model, sn, hw

Set {$SMARTMAIC.SN} and {$SMARTMAIC.MQTT.URL} on the host (and credentials if needed).
Source: https://github.com/ujin77/smart-maic-zabbix"""


VERSIONS = {
    # export version -> template vendor version, Host Wizard support
    "7.0": {"vendor": "7.0-1", "wizard": False},
    "8.0": {"vendor": "8.0-1", "wizard": True},
}


def build(version: str) -> dict:
    cfg = VERSIONS[version]
    tpl = {
        "uuid": make_uuid("template"),
        "template": TEMPLATE,
        "name": TEMPLATE,
        "description": DESCRIPTION,
    }
    if cfg["wizard"]:
        tpl["wizard_ready"] = "YES"
        tpl["readme"] = (
            "Set the device serial number and the MQTT broker URL. "
            "The host must be monitored by Zabbix agent 2 with active checks enabled; "
            "the agent connects to the broker itself."
        )
    tpl.update({
        "vendor": {"name": "smart-MAIC community", "version": cfg["vendor"]},
        "groups": [{"name": GROUP}],
        "items": build_items(),
        "tags": [{"tag": "class", "value": "power"}, {"tag": "target", "value": "smart-maic"}],
        "macros": build_macros(cfg["wizard"]),
        "dashboards": build_dashboard(),
        "valuemaps": [{
            "uuid": make_uuid("valuemap", "relay"),
            "name": "smart-MAIC relay state",
            "mappings": [
                {"value": "0", "newvalue": "Off"},
                {"value": "1", "newvalue": "On"},
            ],
        }],
    })
    return {
        "zabbix_export": {
            "version": version,
            "template_groups": [{"uuid": make_uuid("group", GROUP), "name": GROUP}],
            "templates": [tpl],
            "triggers": build_triggers(),
            "graphs": build_graphs(),
        }
    }


class _Dumper(yaml.SafeDumper):
    """Block style for multi-line strings, no aliases."""

    def ignore_aliases(self, data):
        return True


def _str_presenter(dumper, data):
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_Dumper.add_representer(str, _str_presenter)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path,
                        default=Path(__file__).resolve().parent.parent / "templates")
    args = parser.parse_args()
    for version in VERSIONS:
        path = args.out / version / "template_smart_maic_mqtt.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.dump(build(version), Dumper=_Dumper, sort_keys=False,
                                  allow_unicode=True, width=1000))
        print(f"written {path}")


if __name__ == "__main__":
    main()
