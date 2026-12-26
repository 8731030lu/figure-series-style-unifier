# figure-series-style-unifier (v3.4.1) — 使用说明

## 用途

面向「科研绘图·系列图的素材与风格统一」任务的可复用 Skill（v3.4.1）。在 v3.3 的覆盖账本/工作表/C13/C14/素材归一化/真字形兜底基础上，v3.4 按 P0/P1 计划补齐单入口运行时与自动规则闭环；v3.4 已提交平台得 **78.5**（attempt 182247，终分），v3.4.1 在不改已得分交付的前提下继续补齐 GitHub/摘要别名、Path B 单命令收尾、文本与 stroke 规则、素材语义词、复杂 SVG 审计与视觉 QA。

1. **单入口运行时（P0）**：新增 `run_case.py`，接受 `case.json` 或输入目录，从任意 cwd（含模拟 `/app/work` 的 Harness 布局）按绝对路径串联全部阶段，输出 `figures/*.svg|png`、`style_config.json`、`asset_map.json`、`checks.json`、`visual_qa.json`、`requirements.json`、`diagnostics.json`、`result.json`；`SKILL.md` 压缩为约 15 KB 的黄金路径 + 回退/边界，不再要求 Agent 手抄长流程。
2. **自动风格翻译与作用域修复（P1）**：新增 `auto_translate_rules.py`，把常见对象专属指令（dash、stroke_width、opacity、rx/圆角、fill/stroke 颜色/角色色、bold/italic、font_size/family、text-anchor、6 种 shape）确定性翻译为带 `source_path` 的 `custom_rules`（对象名 token 匹配候选 id/class/aria_label/标签；无把握留 unresolved 不猜测），documentation 键自动 `ignored_with_reason`。修复 `build_style_config.py`：`object_specific` 块按叶子记 UNMAPPED，不再把对象专属 `rx/fill/stroke_width` 误合并成全局 `object_rules`；`verify_figures.py` C12 允许来自 style.json 对象专属覆盖的 custom_rule 线宽/rx/字体例外。
3. **视觉 QA（P1）**：新增 `visual_qa.py`，逐图检查 PNG 存在/可读、像素调色板比例、空白检测、内容 bbox/边距、朝向、系列画幅一致性，并结合 render 报告检测占位框（含非 ASCII 标签升级为 error）与 `svg_audit` 警告，输出 `visual_qa.json`。
4. **契约提取与结果回填（P1）**：新增 `extract_requirements.py`，递归提取 `output_contract` 必填字段/必需文件/格式 + `task.md` 约束行与文件名，写 `requirements.json`；`run_case.py` 在 `diagnostics.json.contract_check` 核对缺失字段/文件；`build_result.py` 按别名回填 `figures_svg/figures_png/verification_report/diagnostics_report` 等契约字段，未匹配项如实列缺不伪造。
5. **位图/新图与素材匹配（P1）**：新增 `inventory_to_prompt_spec.py`，从 inventory+style_config 机械生成 STYLE BLOCK + CONTENT SPEC（标签逐字），供位图输入/新增图生图或 `svg_from_inventory.py` 兜底；`embed_assets.token_match` 增加 token 拆分、中英文同义词与反向匹配，`run_case.py` 记录素材缺失/压字警告。
6. **画法统一（P1）**：`restyle_series_svg.py` 将 `marker-start/marker-end` 箭头转换为一致尺寸显式多边形箭头（`data-rule-overlay="arrowhead"`，C1 不计，PNG 可渲染），并在 `restyle_report.json` 记录 `arrowheads_created`。
7. **回归与自检**：原有 `selfcheck3`（schema 变体 8+6、fuzz 24+6、复杂夹具、放置、4 案例 × 4 PNG 后端）与 `selfcheck4`（19/19）保持 ALL OK；`selfcheck5/run_selfcheck5.py` **41/41 PASS**（任意 cwd/模拟 Harness、自动规则 9 条+1 文档键、shape、无猜测保护、visual_qa 空白/偏色/占位框、契约别名、位图提示词、箭头转换、耗时 3.4–11.1 s/案例）；`selfcheck6/run_selfcheck6.py` **11/11 PASS**（diagnostics 模板字段与 completed 状态、非标准契约 dict/list/中文变体、中文属性 6 条自动规则、assets_map 嵌套变体与空 mapping/缺失 warning、raster-only 退出码 2 + Path B 诊断、手工 inventory→prompt_spec→svg_from_inventory→render→visual_qa 端到端、POSIX 静态审计）。
8. **提交前加固（v3.4）**：`run_case.py` 输出与模板对齐的 diagnostics（environment/phases/style_coverage/svg_audit/budget/notes）；verify 失败、`visual_qa` error、必需文件或必填字段缺失时 result status 置 `partial` 并写 `status_reasons`；raster-only 输入退出码 2 写 `path_b_next_steps.json`，不猜位图内容；新增 `asset_consistency_warnings` 检查 inventory 期望素材与归一化 mapping 不一致。
9. **v3.4.1 本地加固（未提交）**：`build_result.py` 自动写 `github_url/repo_url`、`summary_markdown`、`summary.md` 与 `outputs`/`artifacts` 等别名；`run_case.py` raster-only 写 `raster_inventory_template.json` 与绝对路径步骤，新增 `path_b_finish.py` 一条命令收尾（svg_from_inventory→embed_assets→render→verify→visual_qa→diagnostics/result）；`svg_from_inventory.py` 支持 9 种形状与几何箭头；`auto_translate_rules.py` 支持 stroke linecap/linejoin、fill/stroke opacity、title/label size、letter-spacing、font-weight 数字与 text 候选；`embed_assets.py` 支持圆/椭圆/多边形标签定位与 source-stem/asset-metadata 语义匹配、无匹配时如实 WARN；`visual_qa.py` 新增 labels_missing 与复杂 SVG 特性警告；`restyle_series_svg.py` 落实 stroke cap/join，`svg_css.py` 增加 textPath/foreignObject/nested_svg/rotate 审计；`selfcheck7` 覆盖上述回归。
10. **平台结果**：v3.4 在 attempt `182247` 得 **78.5/100**（`scoreIsFinal=true`、`harbor_errors=0`、`harbor_status=scored`；平台只返回总分与通用评语，无分项）；历史：v1 74.25、v2 74.0、v3.3 76.25。GitHub 公开仓库已同步到 **v3.4**（commit `a71e0934ecc3377dd0e022bed4ad8db0652898ef`，匿名可读）。

## 调用方式

平台测试时本包根目录 `SKILL.md` 被挂载为 Agent 的 Skill（通常 `/skills/weekly-skill`）；黄金路径：

```bash
python "$SKILL_DIR/scripts/probe_env.py" /app/work
python "$SKILL_DIR/scripts/run_case.py" /input /app/work /app/output
```

运行时输入 `/input/case.json` + `/input/task.md` + `/input/inputs/series/*`，工作目录 `/app/work`，交付目录 `/app/output`；`run_case.py` 内部使用脚本绝对路径，不依赖 cwd。

## 输入 / 输出

- 输入（已知结构）：`/input/case.json`、`/input/task.md`、`/input/inputs/series/{series_*.svg, style.json, assets_map.json?, *.svg 素材?, terms.csv?}`。
- 输出（运行时生成）：`figures/<id>.svg` + `figures/<id>.png`、`style_config.json`（含 `custom_rules` 与已闭环 `unmapped_resolution`）、`asset_map.json`（canonical）、`checks.json`（C1–C14）、`restyle_report.json`、`visual_qa.json`、`requirements.json`、`diagnostics.json`、`result.json`。

## 包内结构

- `SKILL.md`：精简黄金路径 + 阶段要点 + 路径 B + 边界（约 15 KB）；
- `templates/`：style_config（schema v3.4，含 custom_rules/unmapped_resolution/default_handling_policy）/ asset_map / result / diagnostics（schema v3.4，含 auto_translation/visual_qa/contract_check）与统一提示词模板；
- `scripts/`：
  - `run_case.py`：**v3.4 单入口编排器**（任意 cwd → 全流水线 + diagnostics/契约核对）；
  - `probe_env.py`：环境探测与 PNG 后端排序（FreeType 库与 stdlib_text_engines）；
  - `inspect_case.py`：case.json / inventory 解析（定义容器跳过、背景判定、SVG 目录自动搜索）；
  - `build_style_config.py`：覆盖账本 + suggestion + 严格约束 + 容错归一化（object_specific 按叶子 UNMAPPED）；
  - `auto_translate_rules.py`：**v3.4 自动规则翻译/文档键闭环/对象定位**（无把握不猜）；
  - `rule_engine.py`：custom_rules 选择器匹配 / 应用 / 校验 + shape 叠加动作；
  - `make_rule_worksheet.py` / `apply_rule_worksheet.py`：受限规则翻译工作表生成与严格回写；
  - `svg_css.py`：`<style>` CSS 内联与 SVG 方言审计；
  - `restyle_series_svg.py`：SVG 系列就地重绘 + CSS 内联 + custom_rules + 箭头统一 + svg_audit；
  - `normalize_assets_map.py`：assets_map 多形态归一化 + SVG 引用扫描；
  - `embed_assets.py`：素材真实嵌入（槽/引用/替换/碰撞规避自动放置/显式 placement；同义词匹配）；
  - `render_svg_png.py`：SVG→PNG 独立渲染器（外部工具/浏览器自动降级 + matplotlib + Pillow + 纯标准库；stdlib 真字形引擎链与 `stdlib_info`）；
  - `freetype_ctext.py` / `ttf_raster.py` / `ascii_font_data.py`：stdlib 字形引擎与点阵字库；
  - `visual_qa.py`：**v3.4 定量+报告视觉 QA**（空白/调色板/边距/朝向/占位框/audit）；
  - `extract_requirements.py`：**v3.4 契约/任务约束提取**；
  - `inventory_to_prompt_spec.py`：**v3.4 位图/新图提示词机械生成**；
  - `svg_to_prompt_spec.py`：最终 SVG → 机械 STYLE BLOCK + CONTENT SPEC；
  - `svg_from_inventory.py`：位图输入/新增图的确定性 SVG 兜底（多形状 + 几何箭头）；
  - `path_b_finish.py`：**v3.4.1 Path B 单命令收尾**（inventory → svg/embed/render/verify/visual_qa/result）；
  - `verify_figures.py`：C1–C14 定量校验（C12 支持对象专属覆盖例外）；
  - `build_result.py`：按 output_contract 组装 result.json + 别名回填 + summary.md；
- `docs/consistency_checklist.md`：判定细则、预算规则、已知坑与诚实性清单；
- `SUBMISSION.md`：任务选择、设计与实测说明。

## 适用与限制

适用：平面 2D 科研示意图系列（流程图、机制图、反应/流程示意等含节点、连线与图标对象）的新建、替换与增补，尤其针对 SVG 输入 + style.json + assets_map/terms 的系列统一。不处理：实拍照片级修图、3D 场景重建、以“顶刊风格”为唯一目标的自由重绘、需自行创造科学内容的场景。

已知限制：真实隐藏案例的 `style.json`/`assets_map.json` schema 未公开——用覆盖账本、自动翻译+工作表、C13/C14、fuzz 与复杂夹具降低风险，但超出 canonical / auto_translate / custom_rules 词表与 shape 动作（仅 rect 目标、示意多边形近似）的“非属性类画法”（剖面/视角/构图重排、任意图标重绘）仍需运行时 Agent 手工落实并在 C14/diagnostics 记录或标 `needs_redraw`；自动翻译对无标签/无语义对象的条目会保守留 unresolved 并交工作表，不会猜测；CSS 只支持 tag/`.class`/`#id` 复合选择器，后代/子组合器与 `@media` 会被移除并记入审计警告；`ttf_raster.py` 仅支持 TrueType glyf 轮廓（CFF/OTTO 回退占位框并 WARN）；当 FreeType 与 TTF 解析均不可用时 stdlib 后端非 ASCII 文字仍为占位框（有 WARN，notes 必须注明）；PNG 像素检查仅支持 8-bit 非隔行 PNG。平台最新有效分数：v3.4 78.5（attempt 182247，终分）；GitHub 公开仓库为 v3.4（commit a71e0934…）；v3.4.1 为本地加固版，尚未提交平台。
