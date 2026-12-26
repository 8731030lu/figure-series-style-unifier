---
name: figure-series-style-unifier
description: 指导 AI 对一组科研插图做素材复用与风格统一。读取案例输入（/input/case.json、task.md 与 inputs/series/ 下的系列 SVG、style.json、assets_map.json、素材 SVG、terms.csv），抽取并落实统一风格体系（配色、字体、线型、对象画法、素材规范），建立素材对应关系，优先确定性 SVG 就地重绘保持几何/文字/节点不被篡改，再产出 SVG 与 PNG 预览；逐图校验节点数量、文字标签、术语、配色、字体与布局后，交付可复用 style_config.json、asset_map.json 与符合 output_contract 的 result.json。适用于含节点与图标对象的科研示意图、流程图、机制图系列的新建、替换与增补。
---

# 科研绘图｜系列图的素材与风格统一（执行规程 v3.4.1）

核心原则：**内容保真优先，风格统一其次，结论可核查，绝不虚构科学内容。**

## 0. 先定位 SKILL 目录（所有命令用绝对路径）

Skill 挂载目录通常是 `/skills/weekly-skill`；若不确定，先找 `SKILL.md`：

```bash
SKILL_DIR=/skills/weekly-skill     # 若实际挂载点不同，改成包含 SKILL.md 的目录
ls "$SKILL_DIR/scripts/run_case.py" || echo "adjust SKILL_DIR"
```

**不要假设当前目录就是 Skill 目录**（运行时 cwd 多为 `/app/work`）。

## 1. 黄金路径：一条命令跑完 90% 流程

```bash
python "$SKILL_DIR/scripts/probe_env.py" /app/work
python "$SKILL_DIR/scripts/run_case.py" /input /app/work /app/output
```

`run_case.py` 接受 `case.json` 或输入目录，所有脚本按绝对路径调用，任意 cwd 可运行；依次执行 inspect_case → extract_requirements → build_style_config → normalize_assets_map → auto_translate_rules → restyle_series_svg → embed_assets → render_svg_png → verify_figures → visual_qa → diagnostics → build_result，并打印 `run_case summary: case=... figures=N auto_rules=K unresolved=U verify_all_pass=... visual_qa_ok=...`。

默认交付：`figures/<id>.svg`、`figures/<id>.png`、`style_config.json`、`asset_map.json`、`checks.json`、`visual_qa.json`、`requirements.json`、`diagnostics.json`、`result.json`；目录与字段以 `case.json.output_contract`/`task.md` 为准。选项：`--render-backend auto|stdlib|matplotlib|pil|browser`、`--no-render`、`--no-embed`、`--no-auto-rules`、`--report PATH`。

### 跑完后只处理这三件事

1. **看摘要与 `checks.json`**：`verify_all_pass=True` 且 `visual_qa_ok=True` 时，核对 `task.md` 特殊要求后交付；失败项按阶段 5 修复后重跑对应脚本。
2. **仍有 `unresolved`**：`$WORK/worksheet.json`（及 `.md`）已生成；按 2.3 填 `decision` 后用 `apply_rule_worksheet.py` 回写并重跑。
3. **task.md 特殊要求**：`$WORK/requirements.json` 已摘录契约字段、必需文件与约束行，逐条核对补齐。

## 2. 输入速查（一切以实际读到的文件为准）

```text
/input/case.json                   契约：case_id、output_contract
/input/task.md                     任务说明；特殊约束须逐条核对
/input/inputs/series/
  series_a.svg, series_b.svg ...   系列图稿（SVG）；**文字逐字保留**
  style.json                       统一风格规则（最高优先级；每个案例都有）
  assets_map.json?                 素材↔图稿/阶段映射
  sample_tube.svg 等?              给定素材原文件（真实嵌入，不重画）
  terms.csv?                       术语：old→new 映射或需原样出现的清单
```

未找到 `inputs/series` 时 `inspect_case.py` 会在输入目录附近自动搜索包含 SVG 的目录。无 SVG 的位图/新增图走第 4 节路径 B。

## 3. 分阶段要点（细节与常见坑见 `docs/consistency_checklist.md`）

### 阶段 0–1｜环境与 inventory
- `probe_env.py /app/work` 写 `$WORK/tool_inventory.json`：Python 模块、pip、CLI 转换器（rsvg/inkscape/resvg/mutool/libreoffice）、无头浏览器、Node、CJK 字体、FreeType/stdlib 文字引擎、排序后的 PNG 后端。
- 读 `task.md`、`case.json`（`output_contract` 字段/文件/格式/目录）、`style.json`、`assets_map.json`、`terms.csv`。
- `inspect_case.py <case.json> <work>` 写 `inventory.json`：每图逐字 `<text>` 标签、图元数量、朝向/比例/viewBox、源配色/字体/线宽/rx、素材引用、`terms_required`。`<defs>/<symbol>/<marker>` 等非渲染容器不计入对象，背景矩形需覆盖 ≥95% 画布；人工复核标签逐字无误。位图输入用视觉工具盘点后写入同结构 inventory（可含 `nodes`/`connections`）。

### 阶段 2｜style_config 与规则闭环
`build_style_config.py` 以 `style.json` 为最高优先级归一化，输出：
- `source_style` 原文、`color_map` 显式旧→新色映射；
- `coverage` / `coverage_summary`：每个叶子键 mapped/UNMAPPED；object_rules 只把 restyle 真正消费的字段标 mapped；
- `style_strict_palette/font/stroke_width/rx`（严格色集含 style.json 全部 HEX 叶）；
- `unmapped_resolution`：每条 UNMAPPED 含 `suggestion`。**`object_specific` 等对象专属块一律按叶子记 UNMAPPED**，不会被错误合并进全局 object_rules。

**2.2 自动翻译（v3.4.1）**：`auto_translate_rules.py` 首轮前把常见 UNMAPPED 指令（dash、stroke_width、opacity/fill-opacity/stroke-opacity、rx/圆角、fill/stroke 颜色/角色色、bold/italic/font_weight、font_size/title_size/label_size/letter_spacing、font_family、text-anchor、stroke-linecap/linejoin、6 种 shape）翻译为带 `source_path` 的 `custom_rules`，用对象名 token 匹配候选 id/class/aria_label/标签（含 text 候选）；无把握则留 UNRESOLVED 不猜测。note/comment/description/说明/备注 等文档键自动 `ignored_with_reason`。

**2.3 受限工作表（需要人工时）**：
```bash
python "$SKILL_DIR/scripts/make_rule_worksheet.py" "$WORK/style_config.json" "$WORK/inventory.json" /app/output "$WORK/worksheet.json" --md "$WORK/worksheet.md"
# 填每个 entry 的 decision: custom_rule(填 rule) / mapped_manual(填 mapped_to) /
# ignored_with_reason 或 manual_svg_edit(填 note 或 mapped_to) / needs_redraw(填 note；C14 仍 FAIL)
python "$SKILL_DIR/scripts/apply_rule_worksheet.py" "$WORK/worksheet.json" "$WORK/style_config.json" --out "$WORK/style_config_closed.json"
```
工作表列出候选对象（tag/id/class/data_role/aria_label/bbox/labels_inside）、`kind_hint`、`suggested_rule`；apply 严格校验词表、唯一 id 与必填字段，非法输入退出码 1 且不改原文件。

`custom_rules` 规则形如：
```json
{"id": "sample_dash", "source_path": "style.object_specific.sample_box.dash", "raw": "6 3",
 "figures": ["series_a", "series_b"],
 "selector": {"tag": "rect", "label_contains": "Sample"},
 "attrs": {"stroke-dasharray": "6 3"}, "text": {"font-weight": "bold"}}
```
- selector：`tag`（rect/circle/ellipse/polygon/polyline/line/path/g/text，或列表）、`class`、`id`、`data_role`、`aria_label`、`label_contains`、`label_regex`；带 label 的 shape 条件匹配“包含该标签的最小形状”，同时定位标签 text；`figures` 限定作用图。
- 属性词表：`fill/stroke/stroke-width/stroke-dasharray/stroke-linecap/stroke-linejoin/opacity/fill-opacity/stroke-opacity/rx/ry/font-family/font-size/font-weight/font-style/text-anchor/letter-spacing`；`shape` 支持 `cylinder/document/parallelogram/hexagon/diamond/pill`（仅 rect，生成 `data-rule-overlay` 路径并隐藏原 rect）。restyle 在基础重绘后应用，C13 逐条断言命中与属性一致。

### 阶段 3｜素材归一化与嵌入
```bash
python "$SKILL_DIR/scripts/normalize_assets_map.py" /input/inputs/series/assets_map.json /input/inputs/series /app/output/asset_map.json --case-id <id> --style-config "$WORK/style_config.json"
```
（无输入 assets_map 时第一参数传 `-`。）输出 canonical `asset_map/v3`，保留原始映射于 `source_assets_map`，按 `<image href>`、`asset-slot`、id/class/aria-label/标签匹配补全图稿归属。`embed_assets.py`（run_case 自动调用）处理 ① 占位槽 ② `<image href>` ③ id/class/aria-label/title 匹配的自绘图标按 bbox 替换 ④ 自动放置：显式 `asset_registry.<id>.placement/size/scale/xy` 优先 → 标签匹配（token+同义词+中英文，碰撞评分选角）→ 全系列一致四角中碰撞最少者。嵌入块带 `data-asset`；`--report` 记 placements/`text_overlap`。素材保留原色，除非 `recolor` 指定；不得重画素材。

### 阶段 4｜生成（路径 A：SVG 输入，默认）
`restyle_series_svg.py` 就地重绘：保留全部几何坐标、图元结构、节点数与 `<text>`；统一背景/文字/方框/圆/连线/路径颜色（语义角色+color_map+最近色）、`font-family`、`stroke-width`、`rx`，去 filter/阴影/渐变/pattern；先内联 `<style>` CSS（tag/`.class`/`#id`、特异性、inline 优先；删除 `<style>`，不支持的 selector/@media 记 `svg_audit` 警告）；`marker-start/end` 转为一致尺寸显式多边形箭头（`data-rule-overlay=arrowhead`，C1 不计，PNG 可渲染）；`<text>`/`<tspan>` 均统一；`--terms` 仅按明确 old→new 映射替换。输出 `restyle_report.json`（per-figure `custom_rules`、`arrowheads_created`、`svg_audit`：use/symbol/marker/clipPath/mask/pattern/tspan/image/filter/gradient 计数与 warnings）。

**PNG 渲染**（`render_svg_png.py --backend auto`）：cairosvg → CLI（rsvg/inkscape/resvg/imagemagick/mutool/libreoffice）→ 无头浏览器 → **matplotlib** → **Pillow** → **纯标准库 stdlib**（零第三方依赖：PNG 编码、扫描线填充、粗折线、ASCII 点阵；非 ASCII 字形优先 ctypes 系统 FreeType，其次纯 Python TrueType 解析器 `ttf_raster.py`（TTC/cmap4+12/简单+复合 glyf/2× 超采样），都失败才画占位框并 WARN）。开关：`--font-file`、`--no-external`、`--no-cjk-font`、`--backend`，环境变量 `SVG2PNG_BACKEND`/`SVG2PNG_NO_EXTERNAL`/`SVG2PNG_TEXT_ENGINE=auto|freetype|ttf_raster|bitmap`。`--report` 记 backend/warnings/attempt_errors 与 `stdlib_info`（text_engine/font_file/real_glyphs/placeholder_glyphs/engine_warning）。

### 路径 B｜位图输入 / 新增或替换图
1. 用视觉工具盘点原图（对象数量、逐字标签、朝向、布局、素材引用）。若 `run_case.py` 检测到无 SVG 的纯位图输入，会以退出码 2 停止并写 `$WORK/raster_inventory_template.json`、`$WORK/path_b_next_steps.json`、`$OUT/style_config.json`、`$OUT/requirements.json`；它不会猜测位图内容。
2. 将模板复制为 `$WORK/inventory_manual.json`，填 orientation/canvas/labels/nodes/connections/assets_used（标签逐字，不虚构）；可选机械提示词：
   ```bash
   python "$SKILL_DIR/scripts/inventory_to_prompt_spec.py" "$WORK/inventory_manual.json" "$WORK/style_config.json" "$WORK/prompt_spec.txt" --figure <id> --reference <ref.png>
   ```
   STYLE BLOCK + CONTENT SPEC 直接来自 style_config 与 inventory；标签逐字保留。
3. 填完 inventory 后一条命令收尾：
   ```bash
   python "$SKILL_DIR/scripts/path_b_finish.py" "$WORK/inventory_manual.json" "$WORK/style_config.json" /app/output --work-dir "$WORK" --source-dir <series_dir>
   ```
   它依次跑 svg_from_inventory（支持 rect/circle/ellipse/diamond/hexagon/parallelogram/cylinder/document/pill + 几何箭头）→ embed_assets → render → verify_figures → visual_qa → diagnostics/result；有生图工具产出的 PNG 时加 `--generated-png-dir <dir>`。
4. 生成结果都须核对 checks/visual_qa；notes 如实注明来源与限制，禁止位图整体嵌入 SVG、禁止文字转路径。

### 阶段 5｜定量与视觉校验
`run_case.py` 自动运行并写 `checks.json` / `visual_qa.json`：
- **C1 数量**、**C2 标签逐字**、**C3 SVG 配色**、**C4 字体**、**C5 素材位置/次数（人工核对 placements）**、**C6 PNG 朝向/尺寸**、**C9 PNG 像素配色 ≥95%**、**C8 系列颜色并集**、**C10 术语**、**C11 素材覆盖**、**C12 style.json 严格合规**（允许来自 style.json 对象专属覆盖的 custom_rule 线宽/rx/字体例外）、**C13 custom_rules 生效**（含 shape overlay 与原 rect 隐藏校验）、**C14 UNMAPPED 闭环**（`needs_redraw` 视为未解决）。C1 不计素材内部图元、外部 `<image>`、定义容器与 `data-rule-overlay` 路径。
- **visual_qa.py**：逐图 PNG 存在/可读、palette ratio、空白检测、内容 bbox/边距、朝向、render 报告占位框（非 ASCII 标签时升级为 error）、系列画幅一致性、svg_audit 警告；写 `visual_qa.json`，有 error 先修再交付。
- 有界修复：确定性脚本问题改参数/规则重跑，不耗模型请求；生图每图最多 2 次；总请求 ≤64、总时长 ≤900 秒；第 20 次后不再重生成。无法修复则保留最佳结果并在 notes/diagnostics 如实记录。

### 阶段 6｜交付检查
1. `/app/output` 含：`figures/*.svg` + `figures/*.png`、`style_config.json`、`asset_map.json`、`checks.json`、`visual_qa.json`、`requirements.json`、`diagnostics.json`、`result.json`。
2. `result.json`：`case_id` + 契约必填字段；`build_result.py` 按别名回填 figures/style_config/asset_map/checks/diagnostics/github_url/repo_url/summary_markdown/outputs 等并写 `summary.md`；`diagnostics.json.contract_check` 列出缺失字段/文件，交付前应为空或如实说明。verify 失败、`visual_qa` error、必需文件或必填字段缺失时 `run_case.py` 会把 `status` 置 `partial` 并写 `status_reasons`。
3. `diagnostics.json` 记 coverage、auto_translation、worksheet、C13、svg_audit、embed placements、render backend/stdlib_info、visual_qa、契约检查、失败/警告。
4. `notes` 如实写路径（就地重绘/生图/兜底）、PNG 后端与文字引擎（`placeholder_glyphs>0` 或 `text_engine=none` 必须说明占位框）、UNMAPPED 处理与未达标项；不写未执行检查。
5. 清理临时文件；包内只留文本（≤50 文件/单文件 ≤500KB/合计 ≤2MB，无 `__pycache__`、无凭据）。

## 4. 复用到新案例
- 直接重跑 `run_case.py`：输入发现 → inventory → style_config（style.json 最高优先）→ asset_map/embed → restyle/render → verify/visual_qa → result/diagnostics。
- 仅增补图：不改其他图；新图沿用同一 style_config/STYLE BLOCK 与 asset_map。仅替换图：保持原朝向、节点数与必须保留的科学内容。
- 需要手写自定义规则时先查工作表候选对象，优先 `custom_rules`（含 shape）而非手改 SVG；无法声明式表达的标 `needs_redraw`/`manual_svg_edit` 并说明。

## 5. 边界与限制
- 不创造科学内容：不补画输入中不存在的过程/箭头/标注；不可辨认处如实标记。
- 不处理：实拍照片级修图、3D 场景重建、以“顶刊风格/去 AI 味”为唯一目标的自由重绘、超大信息量海报式排版。
- 已知技术边界：CSS 仅支持 tag/`.class`/`#id` 复合选择器（后代/子组合器、`@media` 移除并记审计）；`ttf_raster.py` 只支持 TrueType glyf（CFF/OTTO 且无 FreeType 时回退占位框并 WARN）；stdlib 渲染器对 clipPath/mask/use/tspan 等复杂 SVG 特性支持有限，`svg_audit` 会标出需复核项；请优先浏览器/matplotlib/Pillow，必要时按路径 B 用生图/手工矢量补齐并如实记录。
- 无 Python/无法读输入/无生图工具且脚本失败时：停止并产出如实说明问题的 result.json（status 如实标注），不伪造结果。

参考：`docs/consistency_checklist.md`（C1–C14 细则、修复策略、常见坑、诚实性清单）、`README.md`、`SUBMISSION.md`、`templates/`。
