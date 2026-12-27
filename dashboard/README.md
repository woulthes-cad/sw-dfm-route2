# Route 2 盲测验货看板（`swagent_dashboard.html`）

100% 离线单文件 HTML 工程看板，无需任何外部 CDN、字体或后端服务，双击 `swagent_dashboard.html` 即可在本地浏览器直接打开使用。

## 快速使用

1. **双击打开**：直接双击 `swagent_dashboard.html`，默认加载内置 `mock_sample.json` 演示数据与矢量对比渲染图。
2. **加载本地盲测结果**：
   - 点击顶部 **「加载 JSON / 图片」** 多选文件，或点击 **「加载文件夹」** 一次性导入整个输出目录；
   - 或直接将 `route2_summary.json`、`*_e2e.json`、`*_denoised_plan.json` 与对应对比 `PNG/JPG` 文件夹拖拽到页面任意位置。
3. **快速排错与导出**：
   - 点击 **「仅看回滚/拦截/异常」** 一键过滤出 `ROLLBACK`、`OUT_OF_SCOPE`、保护面漂移 `> 0` 或存在特征门禁拦截的零件；
   - 点击 **「导出筛选 JSON」** 或 **「导出 CSV」** 导出当前筛选视图。

## 支持的文件类型与自动合并规则

| 文件模式 | 识别方式 | 合并规则 |
| :--- | :--- | :--- |
| `route2_summary.json`（或任意数组 / 含 `parts`/`results`/`items`/`cases` 的 JSON） | 批量汇总文件 | 按 `part_id` 建立零件记录 |
| `*_e2e.json` | 单件端到端结果 | 自动剥离 `_e2e` 后缀作为回退 `part_id`，与同零件记录合并指标 |
| `*_denoised_plan.json` / `*_plan.json` | 单件特征降噪裁决表 | 自动剥离后缀并合并 `features` / `decisions` 审计列表 |
| `*.png` / `*.jpg` / `*.jpeg` / `*.webp` | 对比渲染图 | 按文件名与 `part_id` 最长子串/词干匹配；同零件支持多图标签切换 |

## JSON 字段兼容规则（字段缺失不报错）

所有字段均内置防御性归一化逻辑，缺失、`null`、或字符串化数值（如 `"18.5%"`、`"$120.00"`）均安全降级为 `—` 或 `0`，不会导致页面崩溃：

- **零件标识**：`part_id` → `part_name` → `name` → `id` → `case_id` → 文件名词干
- **开源协议**：`license` → `spdx_license` → `open_source_license`（缺省 `UNKNOWN`）
- **闭环状态**：`status` → `final_status` → `outcome`（自动归一 `PASSED/SUCCESS/OK`→`PASS`，`ROLLED_BACK/REVERTED/FAILED`→`ROLLBACK`，`OOS/UNSUPPORTED`→`OUT_OF_SCOPE`）
- **Before / After 指标**：兼容嵌套 `before.*` / `after.*`、`baseline.*` / `optimized.*`、`metrics.before.*` / `metrics.after.*` 以及扁平字段：
  - 警报数：`alerts` / `alert_count` / `before_alerts` / `after_alerts`
  - 装夹数：`setups` / `setup_count` / `set_cover_setups` / `before_setups` / `after_setups`
  - EDM 状态：`edm_status` / `edm_required`（布尔值自动转 `REQUIRED` / `NONE`，若 Before 为 `REQUIRED` 且 After 为 `NONE` 自动标为 `ELIMINATED`）
  - 报价与降幅：`quote_usd` / `quote` / `cost_usd` / `price`；若缺失 `cost_reduction_pct` / `reduction_pct` / `savings_pct`，自动由 Before/After 报价反算
  - 保护面漂移数：`after.protected_face_drift` / `protected_face_drift` / `drift_count` / `protected_drift`（缺省 `0`）
  - API 成本：`api_cost_usd` / `api_cost` / `total_api_cost` / `usage.cost_usd`（缺省 `0`）
- **特征裁决数组**：兼容 `features` / `feature_decisions` / `decisions` / `plan` / `audit_items` / `actions` / `denoised_plan.features`：
  - 特征名：`feature_id` / `feature_name` / `feature` / `name` / `id`
  - 触发规则：`triggered_rule` / `rule_id` / `rule` / `dfm_rule` / `alert_type`
  - 裁决：`decision` / `verdict` / `action_type` / `llm_decision`
  - LLM 理由：`llm_reason` / `rationale` / `reason` / `explanation` / `comment`
  - 实际动作：`executed_action` / `action` / `cad_action` / `applied_edit`
  - 门禁/回滚状态：`gate_status` / `intercept_status` / `rollback_status` / `execution_status` / `status`

## 本地无头验证

```powershell
node dashboard/verify_dashboard.mjs
```

验证脚本会自动执行：
1. 离线合规扫描（确认零外部 CDN/API 请求）；
2. HTML 内嵌 `<script>` 语法编译校验；
3. 调用本机 Microsoft Edge 无头模式打开 `swagent_dashboard.html`，校验零控制台错误、零未捕获异常、全局 KPI / 左侧列表 / 右侧详情渲染正常、异常过滤交互正常，以及注入缺失字段的稀疏 JSON 时不崩溃。
