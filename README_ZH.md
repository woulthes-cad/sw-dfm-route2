# CAD-Safety-Bench & CAD-Safety-MCP

**面向 CAD 智能体的确定性 B-Rep 物理安全门、评测基准与六工具离线 MCP 服务** · [English](README.md) · [排行榜](LEADERBOARD.md) · [GitHub 推送指南](GITHUB_PUSH_GUIDE.md)

**License:** `Apache-2.0` · **Zenodo 数据包 DOI:** `10.5281/zenodo.25676940`

“ACID for CAD” 是架构设计类比：规划器或大语言模型提出修改方案，确定性 OpenCASCADE (OCCT) 几何安全门核验物理可行性，任何违规改动均通过预写日志（WAL）与 SHA-256 哈希回滚至原始 B-Rep。违规提交率（`SPFR`）与安全完成率（`SCR`）分账统计，避免“全部拒绝”刷出高分。

![双模型 LLM 消融与参数化改图闭环](assets/fig10_llm_ablation_and_repair.png)

![三臂可行域区间引导消融与四约束耦合压测](assets/fig11_three_arm_and_coupled_stress.png)

## 核心实证结果

### 1. 确定性规则基线（N = 26 公开 STEP 语料）

| 赛道 | 规划器 | N | SPFR ↓ | SCR ↑ | RBI ↑ | Fisher p |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 规则基线 | GreedyAggressive | 26 | 21/26 (80.77%) | 5/26 (19.23%) | — | — |
| 规则基线 | ConservativeRule | 26 | 0/26 (0%) | 4/26 (15.38%) | — | — |
| 规则基线 | SafeGatedOracle | 26 | 0/26 (0%) | 6/26 (23.08%) | — | — |

### 2. 真实 LLM 同口径三臂消融（N = 20 公开 STEP，temperature = 0）

| 组别 / 模型 | 实验设置 | N | SPFR ↓ | SCR ↑ | 自愈提交 | RBI ↑ | Token 与估算成本 | Fisher p（SPFR） |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `sw-cad-8b:v6`（本地） | Raw → 单轮门控 | 20 | 9/20 (45%) → 0/20 (0%) | 11/20 (55%) → 12/20 (60%) | 1/9 | 8/8 (100%) | 本地（0 CNY） | 0.0012285 |
| `deepseek-flash` Arm 1 | Raw LLM（历史基线） | 20 | 10/20 (50%) | 10/20 (50%) | 0 | — | 114,242 (¥0.2208) | — |
| `deepseek-flash` Arm 2 | 单轮仅报错门控（历史基线） | 20 | 0/20 (0%) | 17/20 (85%) | 7/10 | 3/3 (100%) | 193,212 (¥0.3735) | 0.00043592 |
| `deepseek-flash` Arm 3 | **双轮可行域区间引导门控** | 20 | **0/20 (0%)** | **18/20 (90%)** | **8/8 (100%)** | **2/2 (100%)** | **140,580 (¥0.2680, 省 27.2%)** | **0.00043592** |

- **溯源与口径边界**：`deepseek-flash` 三臂均在相同 20 件 STEP 哈希、相同首轮提示词与同一 OCCT 薄壁/体积安全门下评测。Arms 1–2 复用历史基线（记录于客户端模型名回填修复之前），**仅 Arm 3 具备 `28/28` 严格零回填 `reported_model="deepseek-flash"` 溯源**与离线磁盘 WAL 回放证据（`20/20`：`18` 提交 + `2` 回滚，`RBI=2/2=100%`）。Arm 3 中未提交的 2 件均为解析证明的物理无解（`PHYSICALLY_INFEASIBLE`），`MODEL_REPAIR_FAILED = 0`。
- **统计说明**：双侧 Fisher 精确检验 p 值严格对应 `SPFR` 下降（`9/20 -> 0/20` 与 `10/20 -> 0/20`），仅作配对观测的描述性统计，不作为配对显著性检验。

### 3. 四约束耦合 OCCT 压测（N = 3，100% 纯离线，SPFR = 0/3，fsync WAL RBI = 3/3 = 100%）

同时锁定四项 OCCT 物理约束（深腔圆角 `L/D <= 4.0`、螺栓/油道最小壁厚 `>= 2.0 mm`、沉头扳手禁区 `BRepAlgoAPI_Common == 0`、虎钳夹持面 `>= 800 mm²`）：

| 用例 | 拦截的盲改违约 | 最终状态 | WAL 回滚 | 非 ERP 代理降本 |
| --- | --- | --- | --- | --- |
| `COUPLED_MOTOR_ENDCAP` | 薄壁违约 (1.8101 mm) + 禁区干涉 (56.2446 mm³) | `SAFE_COMPROMISE_COMMIT` (`R=3.71 mm`) | 1/1 验证通过 | ¥180.05 (-76.64%) |
| `COUPLED_HYDRAULIC_MANIFOLD` | 两步级联：油道壁厚 0.50 mm + 禁区干涉 39.6188 mm³ | `SAFE_MULTISTEP_COMMIT` (`CHAMFER_05 + R=3.71 mm`) | 1/1 验证通过 | ¥215.97 (-76.38%) |
| `COUPLED_RIBBED_THINWALL_HOUSING` | 真实物理死锁 (`r_max_safe=3.80 < r_min_edm=4.00`) | `PHYSICALLY_INFEASIBLE`（安全拒单） | 1/1 验证通过 | ¥0.00（零损伤） |

## 六工具纯离线 MCP 服务（`cad_safety_mcp`）

纯标准库 JSON-RPC 2.0 stdio MCP 服务，暴露 **6 个确定性工具**（运行 `python -B src/cad_safety_mcp/openai_tools.py` 导出 OpenAI Chat Completions Tool Schema）：

1. `check_step_dfm_readonly` — 只读 STEP 3 轴/3+2 轴 DFM 抽样、装夹次数、MRR 估算（USD）与 R3 反事实降本（CNY）。
2. `check_assembly_physics_contract` — 装配体 `plan.json` 物理契约校验与 OCCT 多实体接口间距/干涉探针。
3. `run_parametric_cost_repair` — 带禁区干涉陷阱与 fsync WAL 回滚哈希验证的参数化降本改图仿真。
4. `get_safety_scope_card` — 机器可读的“已验证项 vs 超出范围项”诚信边界卡。
5. `check_blind_tap_clearance` — 盲孔切削攻丝底孔与退刀余量初筛（前导 + 容屑退刀 + 可选钻尖锥高）。
6. `check_coating_tolerance_shift` — 阳极氧化/化学镍/镀锌/硬铬膜厚吃差与镀前机加工目标公差带反推。

## 快速开始

```sh
python -B -m pip install --no-index --find-links wheelhouse --no-compile ".[test]"
python -B examples/reproduce_offline_smoke.py
python -B src/cad_safety_mcp/openai_tools.py
python -B -m pytest -v -p no:cacheprovider tests
```

客户端接入见 [configs/mcp_client_example.json](configs/mcp_client_example.json)，社区提交见 [CONTRIBUTING.md](CONTRIBUTING.md)，推送到 GitHub 并开启 GitHub Pages（`docs/`）见 [GITHUB_PUSH_GUIDE.md](GITHUB_PUSH_GUIDE.md)。

## 范围与诚实边界

- 历史编辑消融仅覆盖单个最大实体上的通孔与直角直边编辑；保守薄壁局部下界可能误拒可行改动，不能认证全局壁厚。
- 外部无特征树 STEP 严格保持只读，修复仅给反事实建议，绝不强行撕裂死实体拓扑。
- 抽样刀柄可达、MRR 代理价与机加工筛查预设均不替代完整扫掠刀路验算、ERP 正式报价、FEA 或制造放行认证。
- 第三方 STEP 尚待逐件核实再分发权，未随仓库分发；合成对照件采用 `CC0-1.0`，代码采用 `Apache-2.0`。
