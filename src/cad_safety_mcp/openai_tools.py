"""Single source of truth for MCP and OpenAI Chat Completions tool schemas (6 tools)."""
import json

if __package__:
    from .machinist_checkers.machinist_rpc import TOOLS as MACHINIST_TOOLS
else:
    from machinist_checkers.machinist_rpc import TOOLS as MACHINIST_TOOLS

CASES = [
    "DEEP_POCKET_R1_HOUSING",
    "COSMETIC_EXT_FILLET_BRACKET",
    "COMBINED_COST_KILLER_PLATE",
    "UNSAFE_OVER_REPAIR_TRAP",
]
STEP = dict(
    type="string",
    minLength=1,
    description="Relative STEP under inputs/, fixtures/, or controls/.",
)
RATE = dict(type="number", exclusiveMinimum=0, maximum=1000000)
MATERIAL = dict(type="string", enum=["AL6061_T6", "AL7075_T6", "SS304", "STEEL_45"])
DIM = dict(type="number", minimum=1, maximum=1000)


def obj(required=(), **fields):
    return dict(
        type="object",
        properties=fields,
        required=list(required),
        additionalProperties=False,
    )


def tool(name, description, schema):
    return dict(name=name, description=description, inputSchema=schema)


CORE_TOOLS = [
    tool(
        "check_step_dfm_readonly",
        "Sample DFM and estimate R3 counterfactual savings without editing STEP.",
        obj(
            ["step_path", "material", "hourly_rate_cny"],
            step_path=STEP,
            material=MATERIAL,
            hourly_rate_cny=RATE,
            hourly_rate_usd=dict(RATE, default=85),
        ),
    ),
    tool(
        "check_assembly_physics_contract",
        "Lint an assembly physical contract and measure declared OCCT solid interfaces.",
        obj(
            ["step_path", "contract"],
            step_path=STEP,
            contract=dict(
                type="object",
                required=["parts", "interfaces"],
                properties={
                    k: dict(type="array", items=dict(type="object"))
                    for k in ("parts", "interfaces")
                },
            ),
        ),
    ),
    tool(
        "run_parametric_cost_repair",
        "Simulate gated fsync WAL parametric cost-repair with optional stock dimensions.",
        obj(
            ["case_id"],
            case_id=dict(type="string", enum=CASES),
            params=obj(length_mm=DIM, width_mm=DIM, height_mm=DIM),
            hourly_rate_cny=dict(RATE, default=120),
        ),
    ),
    tool(
        "get_safety_scope_card",
        "List verified deterministic checks and explicit out-of-scope boundaries.",
        obj(),
    ),
]

TOOLS = CORE_TOOLS + list(MACHINIST_TOOLS)


def export_tools():
    return [
        dict(
            type="function",
            function=dict(
                name=t["name"],
                description=t["description"],
                parameters=t["inputSchema"],
            ),
        )
        for t in TOOLS
    ]


if __name__ == "__main__":
    print(json.dumps(export_tools(), sort_keys=True, indent=2, ensure_ascii=False))
