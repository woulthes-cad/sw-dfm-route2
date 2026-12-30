"""Line-delimited JSON-RPC 2.0 MCP server over UTF-8 stdio (6 deterministic tools)."""
import json
import math
from pathlib import Path
import subprocess
import sys

if __package__:
    from .machinist_checkers.machinist_rpc import HANDLERS as MACHINIST_HANDLERS
    from .openai_tools import TOOLS
else:
    from machinist_checkers.machinist_rpc import HANDLERS as MACHINIST_HANDLERS
    from openai_tools import TOOLS

ROOT = Path(__file__).resolve().parents[2]
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
CARD = dict(
    verified_checks=[
        "Sampled STEP DFM, setups and MRR proxy (USD)",
        "Read-only R3 deep-fillet counterfactual proxy (CNY)",
        "Assembly plan contract lint and declared pair OCCT distances and common volumes",
        "Parametric template B-Rep gates, keep-out interference trap and WAL rollback hashes",
        "Blind-hole cutting-tap clearance screening (lead + chip reserve + optional drill tip)",
        "Pre-plating machining target band back-calculation for coating thickness shift",
    ],
    out_of_scope=[
        "Wild STEP geometry edits",
        "Native CAD feature-tree persistence",
        "Undeclared assembly interfaces",
        "FEA or manufacturing certification",
        "Full swept toolpath proof",
        "Binding ERP quote",
        "Form-tap / masking / edge-buildup physics",
    ],
)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def valid(v, schema):
    kind = schema["type"]
    if kind == "object":
        props = schema.get("properties", {})
        return (
            isinstance(v, dict)
            and all(k in v for k in schema.get("required", ()))
            and all(
                valid(x, props[k]) if k in props else schema.get("additionalProperties", True)
                for k, x in v.items()
            )
        )
    if kind == "array":
        return isinstance(v, list) and all(valid(x, schema["items"]) for x in v)
    if kind == "string":
        return (
            isinstance(v, str)
            and len(v) >= schema.get("minLength", 0)
            and ("enum" not in schema or v in schema["enum"])
        )
    if kind == "boolean":
        return isinstance(v, bool)
    if kind == "integer":
        if type(v) is not int:
            return False
        if "enum" in schema and v not in schema["enum"]:
            return False
        if "minimum" in schema and v < schema["minimum"]:
            return False
        if "maximum" in schema and v > schema["maximum"]:
            return False
        if "exclusiveMinimum" in schema and v <= schema["exclusiveMinimum"]:
            return False
        return True
    if kind == "number":
        if type(v) not in (float, int) or not math.isfinite(float(v)):
            return False
        if "minimum" in schema and v < schema["minimum"]:
            return False
        if "maximum" in schema and v > schema["maximum"]:
            return False
        if "exclusiveMinimum" in schema and v <= schema["exclusiveMinimum"]:
            return False
        return True
    return False


def call(name, args):
    if name == "get_safety_scope_card":
        value = CARD
    elif name in MACHINIST_HANDLERS:
        value = MACHINIST_HANDLERS[name](**args)
    else:
        try:
            proc = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).with_name("backend.py"))],
                cwd=ROOT,
                input=encode([name, args]).encode("utf-8"),
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=120,
            )
            value = json.loads(proc.stdout.decode("utf-8"))
        except (OSError, ValueError, subprocess.SubprocessError):
            return dict(
                isError=True,
                content=[
                    dict(
                        type="text",
                        text="CAD operation failed. Check allowed STEP path, geometry, dimensions and local engines.",
                    )
                ],
            )
    return dict(
        isError=False,
        structuredContent=value,
        content=[dict(type="text", text=encode(value))],
    )


def handle_request(q, session):
    rid = q.get("id") if isinstance(q, dict) else None

    def error(code, message):
        return dict(jsonrpc="2.0", id=rid, error=dict(code=code, message=message))

    if (
        not isinstance(q, dict)
        or q.get("jsonrpc") != "2.0"
        or not isinstance(q.get("method"), str)
        or ("id" in q and type(rid) not in (int, str))
    ):
        rid = None
        return error(-32600, "Invalid request")
    method, p = q["method"], q.get("params", {})
    if "id" not in q:
        return None
    if not isinstance(p, dict):
        return error(-32602, "Invalid params")
    if method == "initialize":
        version = p.get("protocolVersion")
        if (
            not isinstance(version, str)
            or not isinstance(p.get("capabilities"), dict)
            or not isinstance(p.get("clientInfo"), dict)
        ):
            return error(-32602, "Invalid initialize params")
        session["version"] = version if version in VERSIONS else VERSIONS[0]
        result = dict(
            protocolVersion=session["version"],
            capabilities=dict(tools={}),
            serverInfo=dict(name="cad-safety", version="1.0.0"),
        )
    elif method == "ping":
        result = {}
    elif method not in ("tools/list", "tools/call"):
        return error(-32601, "Method not found")
    elif not session:
        return error(-32002, "Initialize first")
    elif method == "tools/list":
        result = dict(tools=TOOLS)
    else:
        name, args = p.get("name"), p.get("arguments", {})
        tool = next((t for t in TOOLS if t["name"] == name), None)
        if not tool or not valid(args, tool["inputSchema"]):
            return error(-32602, "Unknown tool or invalid arguments")
        if name in MACHINIST_HANDLERS:
            try:
                result = call(name, args)
            except (TypeError, ValueError, ArithmeticError):
                return error(-32602, "Check required fields, units, ranges and paired bounds")
        else:
            result = call(name, args)
    return dict(jsonrpc="2.0", id=rid, result=result)


def reject(_):
    raise ValueError


def number(raw):
    x = float(raw)
    return x if math.isfinite(x) else reject(raw)


def main():
    session = {}
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        try:
            q = json.loads(line.decode("utf-8"), parse_constant=reject, parse_float=number)
        except (ValueError, RecursionError):
            response = dict(jsonrpc="2.0", id=None, error=dict(code=-32700, message="Parse error"))
        else:
            try:
                response = handle_request(q, session)
            except Exception:
                response = dict(
                    jsonrpc="2.0",
                    id=q.get("id") if isinstance(q, dict) else None,
                    error=dict(code=-32603, message="Internal error"),
                )
        if response is not None:
            sys.stdout.buffer.write(encode(response).encode("utf-8") + b"\n")
            sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
