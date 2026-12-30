"""UTF-8 newline JSON-RPC. TOOLS and HANDLERS can also be imported."""
import json
import sys

if __package__:
    from .blind_tap_clearance import THREADS, TAPS, check_blind_tap_clearance
    from .coating_tolerance_shift import PROCESSES, check_coating_tolerance_shift
else:
    from blind_tap_clearance import THREADS, TAPS, check_blind_tap_clearance
    from coating_tolerance_shift import PROCESSES, check_coating_tolerance_shift

NUM = dict(type="number")
POS = dict(type="number", exclusiveMinimum=0)
FILM = dict(type="number", minimum=0)


def choice(values):
    return dict(type="string", enum=list(values))


def schema(fn, desc, count, **props):
    return dict(name=fn.__name__, description=desc, inputSchema=dict(
        type="object", additionalProperties=False, properties=props, required=list(props)[:count]))


HANDLERS = {f.__name__: f for f in (check_blind_tap_clearance, check_coating_tolerance_shift)}
TOOLS = [
    schema(check_blind_tap_clearance, "盲孔切削攻丝余量初筛，默认含钻尖，前导及退刀单位为螺距。", 3,
           thread=choice(THREADS), hole_depth_mm=POS, thread_depth_mm=POS,
           tap_type=dict(choice(TAPS), default="blind_spiral"),
           include_drill_tip=dict(type="boolean", default=True),
           point_angle_deg=dict(type="integer", enum=[118,140], default=118),
           lead_pitches=dict(POS, maximum=100), reserve_pitches=dict(POS, maximum=100)),
    schema(check_coating_tolerance_shift, "镀后直径与镀前目标带。膜厚及镀前偏差上下限各须成对输入。", 5,
           feature=choice(["bore","shaft"]), nominal_mm=POS, lower_dev_mm=NUM, upper_dev_mm=NUM,
           process=choice(PROCESSES), film_min_um=FILM, film_max_um=FILM,
           penetration_ratio=dict(NUM, minimum=0, maximum=1),
           pre_lower_dev_mm=NUM, pre_upper_dev_mm=NUM)
]


def encode(data):
    return json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":"))


def dispatch(q):
    rid = None

    def error(code, msg):
        return dict(jsonrpc="2.0", id=rid, error=dict(code=code, message=msg))

    if (not isinstance(q, dict) or q.get("jsonrpc")!="2.0" or not isinstance(q.get("method"), str)
            or ("id" in q and type(q["id"]) not in (int,str))):
        return error(-32600, "Invalid request")
    if "id" not in q:
        return None
    rid = q["id"]
    method, p = q["method"], q.get("params", {})
    if not isinstance(p, dict):
        return error(-32602, "Invalid params")
    if method == "initialize":
        versions = ("2025-11-25","2025-06-18","2025-03-26","2024-11-05")
        ver = p.get("protocolVersion")
        result = dict(protocolVersion=ver if ver in versions else versions[0],
                      serverInfo=dict(name="machinist-checkers", version="1.0.0"),
                      capabilities=dict(tools={}))
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = dict(tools=TOOLS)
    elif method == "tools/call":
        name, args = p.get("name"), p.get("arguments", {})
        if (not isinstance(name,str) or name not in HANDLERS or not isinstance(args,dict)
                or None in args.values()):
            return error(-32602, "Unknown tool or invalid arguments")
        try:
            value = HANDLERS[name](**args)
        except (TypeError, ValueError, ArithmeticError):
            return error(-32602, "Check required fields, units, ranges and paired bounds")
        result = dict(isError=False, structuredContent=value, content=[dict(type="text", text=encode(value))])
    else:
        return error(-32601, "Method not found")
    return dict(jsonrpc="2.0", id=rid, result=result)


def invalid(_):
    raise ValueError


def main():
    for line in sys.stdin.buffer:
        try:
            q = json.loads(line.decode(), parse_constant=invalid)
            reply = dispatch(q)
        except (ValueError, RecursionError):
            reply = dict(jsonrpc="2.0",id=None,error=dict(code=-32700,message="Parse error"))
        except Exception:
            reply = dict(jsonrpc="2.0",id=None,error=dict(code=-32603,message="Internal error"))
        if reply is not None:
            print(encode(reply),flush=True)


if __name__ == "__main__":
    main()
