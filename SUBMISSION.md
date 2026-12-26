# SUBMISSION.md — 科研绘图｜系列图的素材与风格统一（v3.4.1）

## 好任务

本 Skill 面向“系列图的素材与风格统一”中的**平面 2D 科研示意图系列**（流程图、机制图、反应/流程示意等含节点、连线与图标对象的图稿）：给定一组已有或待增补的图稿、统一样式规则（`style.json`）、可用素材与素材对应关系（`assets_map.json`）、术语规范（`terms.csv`），AI 需要把同类对象统一为同一画法、同一配色与同一字体，保持每张图的科学内容、节点数量、文字标签与版面完全不变，并在新增或替换图稿时沿用已确认的素材与样式规则。

- 已知输入结构（来自公开 manifest 的四个案例 01-01…01-04）：`/input/case.json` + `/input/task.md`；`/input/inputs/series/series_a.svg, series_b.svg[, series_c.svg]`；`style.json`（4/4 都有）；01-03 另有 `assets_map.json` + `sample_tube.svg / incubator.svg / plate_reader.svg`；01-04 另有 `terms.csv`。
- 期望产出：风格统一后的系列图稿（可编辑 SVG + PNG 预览）、可复用的 `style_config.json` 与 `asset_map.json`、符合 `output_contract` 的 `result.json`（含 `case_id` 与全部必填字段）。
- 明确不处理：实拍照片级修图、3D 场景重建、以“顶刊风格/去 AI 味”为唯一目标的自由重绘、以及任何需要自行创造科学内容的场景；不可辨认内容只如实标记。
- 为什么值得做：系列图一致性是论文与汇报配图的常见人工负担。v3 系列把“内容保真”与“风格统一”交给确定性矢量处理——直接改写输入 SVG 的样式层，几何/坐标/文字/节点数原样保留；style.json 规则经覆盖账本逐条落实，未知字段强制闭环（C14），可翻译为声明式 `custom_rules`（含 `shape` 动作）并由 C13 验证；素材以给定 SVG 原文件嵌入并按碰撞评分自动定位；PNG 由独立渲染器产出。v3.3 进一步提供受限规则翻译工作表、系统 FreeType/纯 Python TrueType 真字形 stdlib 渲染、CSS `<style>` 内联与方言审计；v3.4 提供单入口 `run_case.py`、确定性自动规则翻译、对象专属作用域修复、`visual_qa.py` 后验、契约/结果别名回填、位图提示词兜底与箭头画法统一；v3.4 已提交平台得 78.5，v3.4.1 本地补齐 Path B 单命令收尾与更多规则/素材/QA 覆盖。

## 好作品

入口 `SKILL.md`（v3.4.1 约 15.9 KB）定义“黄金路径 + 阶段要点 + 路径 B + 边界”，默认一条命令：

```bash
SKILL_DIR=/skills/weekly-skill
python "$SKILL_DIR/scripts/run_case.py" /input /app/work /app/output
```

- **单入口编排（v3.4 P0）**：`run_case.py` 从任意 cwd 按脚本绝对路径依次执行 `inspect_case → extract_requirements → build_style_config → normalize_assets_map → auto_translate_rules → restyle_series_svg → embed_assets → render_svg_png → verify_figures → visual_qa → diagnostics → build_result`，输出全部交付物；无把握的 UNMAPPED 自动生成工作表并计入 warnings，不会静默猜测。
- **自动翻译与对象专属作用域（v3.4 P1）**：`auto_translate_rules.py` 将 dash/stroke_width/opacity/rx/fill/stroke/hex/角色色/bold/italic/font_size/font_family/text_anchor/6 种 shape 翻译为 `custom_rules`（`source_path` 溯源、token 匹配 id/class/aria_label/标签），documentation 键自动 ignored。`build_style_config.py` 对 `object_specific` 子树按叶子记 UNMAPPED，不再误合并进全局 `object_rules`；`verify_figures.py` C12 对 style.json 对象专属覆盖产生的线宽/rx/字体例外放行，避免合法覆盖被误判。
- **后验视觉 QA（v3.4 P1）**：`visual_qa.py` 逐图解码 PNG，检查存在/可读、像素调色板比例、空白、内容 bbox/边距、朝向、系列画幅一致性；读取 render 报告检测占位框（非 ASCII 标签时升级 error）与 svg_audit 警告，写 `visual_qa.json`。
- **契约与结果回填（v3.4 P1 / v3.4.1）**：`extract_requirements.py` 递归提取 output_contract 必填字段/必需文件/格式与 task.md 约束行/文件提及，写 `requirements.json`；`build_result.py` 按别名回填 `figures_svg/figures_png/verification_report/diagnostics_report` 等，并自动生成 `github_url/repo_url`、`summary_markdown`、`summary.md` 与 `outputs/artifacts`；`diagnostics.json.contract_check` 列出缺失字段/文件，未匹配项如实报告。
- **位图/新图与素材匹配（v3.4 P1 / v3.4.1）**：`inventory_to_prompt_spec.py` 从 inventory+style_config 机械生成 STYLE BLOCK + CONTENT SPEC（标签逐字）；`embed_assets.py` token 匹配支持 camelCase 拆分、中英文同义词、反向匹配、source-stem 与素材 SVG title/desc 语义提示，节点定位覆盖 rect/circle/ellipse/polygon，无标签语义匹配时使用一致角落并诚实 WARN；run_case 记录素材缺失/压字/语义警告。
- **箭头画法统一（v3.4 P1）**：`restyle_series_svg.py` 将 `marker-start/end` 转成一致尺寸显式多边形箭头（`data-rule-overlay="arrowhead"`，C1 不计，PNG 可渲染），记录 `arrowheads_created`。

### 分阶段设计

入口 `SKILL.md` 定义“输入目录速查 + 阶段 0–6”的执行规程：

- **阶段 0 输入与环境发现**：核对 `/input` 与 `inputs/series/`；`probe_env.py` 一次探测 Python 模块、pip、转换器（rsvg/inkscape/resvg/magick/mutool/libreoffice）、无头浏览器、Node 模块、CJK 字体、FreeType 共享库与 stdlib 文字引擎，写 `tool_inventory.json` 并给出排序后的 PNG 后端命令模板（`builtin_stdlib` 永远可用）；读取 `task.md`、`case.json`、`style.json`、`assets_map.json`、`terms.csv`，记录 `output_contract`。
- **阶段 1 内容清单**：`inspect_case.py` 检测到 `inputs/series/` 时自动生成 `inventory.json`（逐字 `<text>`、各图元数量、源配色/字体/线宽/rx、素材引用、terms_required）；定义容器 `<defs>/<symbol>/<marker>` 不计入对象，背景矩形按覆盖 ≥95% 画布判定；人工复核。
- **阶段 2 样式体系**：`build_style_config.py` 以 style.json 为最高优先级归一化（英文/中文键、嵌套 object_rules、纯 HEX 列表、rgb()/rgba()/3-4-8 位 HEX、数值/布尔字符串、字体列表/角色字典）；输出 `coverage` 覆盖账本（每个叶子键 mapped/UNMAPPED；object_rules 内只把 restyle 真正消费的字段标 mapped，其余一律 UNMAPPED）、`constraints`、`source_style`、`color_map`、严格约束 `style_strict_palette/font/stroke_width/rx`（严格色集包含 style.json 中所有 HEX 叶）与 `unmapped_resolution`（每条带 suggestion）。对象色与 palette 自动同步，缺失角色从 style 色派生，避免模板默认色残留。
- **受限规则翻译工作表（v3.3）**：先跑首轮 restyle，`make_rule_worksheet.py` 从输出 SVG 提取每图候选（tag/id/class/data_role/aria_label/bbox/内部 labels）并为每个 UNMAPPED 条目给出 `kind_hint`（expressible/documentation/needs_redraw/asset_substitution/needs_review）与 `suggested_rule` 骨架，输出 JSON + Markdown；填写 `decision` 后 `apply_rule_worksheet.py` 严格校验 selector/attr/rule 词表、唯一 id 与必填字段，回写 `custom_rules` 与 `unmapped_resolution`；未知键/非法值/缺失字段退出码 1 且不修改原文件；`needs_redraw` 在 C14 保持未解决。
- **custom_rules 声明式规则层**：`rule_engine.py` 支持 `tag/class/id/data_role/aria_label/label_contains/label_regex` 选择器；带 label 条件且 tag 为形状时按“包含该标签的最小形状”匹配并同时定位标签文本；属性词表限定为 `fill/stroke/stroke_width/stroke_dasharray/stroke_linecap/stroke_linejoin/opacity/fill_opacity/stroke_opacity/rx/ry/font_family/font_size/font_weight/font_style/text_anchor`；`shape` 动作支持 `cylinder/document/parallelogram/hexagon/diamond/pill`（命中 `rect` → 叠加带 `data-rule-overlay` 的 `<path>` 并隐藏原矩形）；restyle 在基础重绘后应用并在 `restyle_report.json` 记录每条命中数；verify C13 逐条断言“至少命中一次（figures 指定时每图都命中）且属性/文本属性与期望一致，shape 规则还要求 overlay 存在且原 rect 隐藏”。
- **CSS 内联与 SVG 方言审计（v3.3 / v3.4.1）**：`svg_css.py` 解析 `<style>`（tag/`.class`/`#id` 复合选择器、逗号列表、特异性与顺序层叠、inline style 优先），内联受支持声明后移除 `<style>`；不支持的 selector/`@media` 不保留并计入 `svg_audit.css` 警告；每图 `svg_audit` 统计 `use/symbol/marker/clipPath/mask/pattern/tspan/image/filter/gradient` 及 `textPath/foreignObject/nested_svg/rotate_transform`。
- **阶段 3 素材归一化**：`normalize_assets_map.py` 兼容 6 种 assets_map 形态并扫描 SVG 引用/标签补全图稿归属，输出 canonical `asset_map/v3`；`embed_assets.py` 支持占位槽、`<image href>`、id/class/aria-label/title 自绘图标按 bbox 替换、`asset_registry.<id>.placement/size/scale/xy` 显式放置，以及碰撞规避自动放置（节点标签匹配 → 节点框内按标签文字重叠评分选角，优先右上角；否则全系列一致四角中碰撞最少者），`--report` 记录 mode/corner/position/text_overlap。
- **阶段 4 生成**：
  - **路径 A（默认，SVG 输入）**：`restyle_series_svg.py` 先内联 CSS 并审计方言，再就地重绘，几何坐标、图元结构、节点数与 `<text>` 逐字保留，仅统一颜色（语义角色 + 显式 color_map + 最近调色板）、字体、线宽、rx，去阴影渐变；应用 `custom_rules`；`--terms` 在明确 old→new 映射时替换规范术语；输出 `restyle_report.json`（含 `svg_audit` 与 `custom_rules` 统计）供核对。
  - **PNG 渲染**：`render_svg_png.py --backend auto` 按 cairosvg→CLI（rsvg/inkscape/resvg/imagemagick/mutool/libreoffice）→无头浏览器→**内置 matplotlib**→**内置 Pillow（2× 超采样）**→**纯标准库后端**自动降级。stdlib 后端用 zlib/struct 自写 PNG 编码、扫描线多边形填充、粗折线描边、内置 ASCII 点阵字体；Unicode/中文优先 ctypes 调系统 FreeType（`freetype_ctext.py`），其次纯 Python TrueType 解析器（`ttf_raster.py`：TTC、cmap4/12、简单+复合 glyf、2× 超采样），都失败才画占位框并 WARN；支持 `--no-external`、`--no-cjk-font`、`--font-file`、`SVG2PNG_BACKEND`/`SVG2PNG_NO_EXTERNAL`/`SVG2PNG_TEXT_ENGINE`；`--report` 记录 backend/warnings/attempt_errors 与 `stdlib_info`（text_engine/font_file/real_glyphs/placeholder_glyphs/engine_warning）。
  - **生图回退**：仅当所有本地后端失败时才用生图模型；`svg_to_prompt_spec.py` 从最终 SVG 机械生成 STYLE BLOCK + CONTENT SPEC（节点 bbox/填充/描边、逐字标签、连线端点/颜色、素材 transform、参考图路径与严格保留指令）；notes 如实注明来源与限制。
  - **路径 B（位图输入/新增/替换图）**：保留 STYLE BLOCK + CONTENT SPEC + 参考图编辑；v3.4.1 提供 `path_b_finish.py` 一条命令收尾（inventory → svg_from_inventory 多形状/几何箭头 → embed_assets → render → verify → visual_qa → diagnostics/result），并支持 `--generated-png-dir` 接入生图结果。
- **阶段 5 定量校验**：`verify_figures.py` C1 节点数（嵌入素材内部图元、外部 `<image>`、定义容器与 `data-rule-overlay` 不计）、C2 标签逐字、C3 配色、C4 字体、C5 素材位置/次数（人工核对 placements）、C6 PNG 头部与朝向、C9 PNG 像素级配色（stdlib 解码，支持 8-bit 灰/RGB/RGBA/调色板 PNG，其余 SKIP）、C8 系列颜色并集（含素材原色）、C10 术语覆盖、C11 素材覆盖（canonical 映射逐图 + 系列级）、**C12 style.json 严格合规**、**C13 custom_rules 生效（含 shape overlay 校验）**、**C14 UNMAPPED 闭环（needs_redraw 视为未解决）**；C2v/C6v 视觉复核。
- **阶段 6 交付**：`build_result.py` 按别名回填 result.json；`run_case.py` 在 diagnostics 中对齐模板字段（environment/phases/style_coverage/svg_audit/budget/notes）并做契约核对；verify 失败、`visual_qa` error、必需文件/必填字段缺失时 result status=partial 并写 `status_reasons`；交付 `figures/*.svg|png`、`style_config.json`、`asset_map.json`、`checks.json`、`visual_qa.json`、`requirements.json`、`diagnostics.json`；notes 如实记录来源与限制。
- **预算硬线**：确定性路径 0 模型请求；PNG 每图至多重生成 2 次；第 20 次模型请求后禁止重生成；总请求 ≤64。
- **版本演进**：v3（SVG 就地重绘）→ v3.1（覆盖账本、C12、assets 归一化、probe_env、内置 matplotlib/Pillow、自动放置）→ v3.2（custom_rules/C13、unmapped_resolution/C14、纯标准库 PNG 后端、svg_to_prompt_spec、碰撞规避与显式 placement、probe 扩展与 fuzz/复杂夹具测试）→ v3.3（规则翻译工作表、stdlib 真字形 FreeType/纯 Python TTF、CSS 内联与方言审计、shape 动作、定义容器计数一致性修复、selfcheck4；平台评分 76.25）→ v3.4（run_case 单入口、auto_translate_rules、object_specific 作用域修复、visual_qa、requirements/build_result 别名、inventory_to_prompt_spec、素材同义词、箭头统一、selfcheck5；平台评分 78.5）→ v3.4.1（Path B path_b_finish + 模板、svg_from_inventory 9 形状与几何箭头、build_result summary/github/outputs 别名、auto_translate cap/join/opacity/font 规则与 text 候选、素材语义/形状标签定位、visual_qa labels_missing/复杂特性、restyle cap/join、svg_css 扩展审计、selfcheck7）。

复用方式：新案例重跑流水线；增补/替换图稿沿用既有 style_config/asset_map，仅增改相应条目。判定细则、已知坑与诚实性清单见 `docs/consistency_checklist.md`。包内全部为文本文件，不含凭证。

## 好效果

### 1. 专项与随机回归（`selfcheck3/` + `selfcheck4/` + `selfcheck5/`，全部本地实测）

- **schema 手工变体全部 PASS**：style.json 8 种（扁平键、中文键、嵌套 object_rules、rgb/简写 HEX、列表 palette、color_map、布尔字符串、角色字典）；assets_map 6 种；自动放置 3 种模式（节点标签、一致角落、id 替换）。
- **schema fuzz 全部 PASS**：24 组随机 style.json 构建（四种语法族 + 未知 `object_specific` 字段）——覆盖账本完整、UNMAPPED 全部进入 `unmapped_resolution` 且带 suggestion、严格色集包含 style 全部 HEX、字体/线宽/rx/阴影期望一致；其中 6 组跑完整 restyle+verify（模拟 Agent 填写 handling 后 rc=0、C12=True）。
- **复杂夹具专项（`complex_tests.py`）全部 PASS**：输入含 `linearGradient`、`feDropShadow` 滤镜、组 `translate` 变换、虚线、polygon 箭头；style.json 中 `object_specific.sample_box.dash / note / control_circle.dash` 3 条全部暴露为 UNMAPPED（带 suggestion）；翻译为 2 条 `custom_rules` 并填写 handling 后 restyle 保留全部文字、defs/渐变/滤镜全部扁平化；verify **C12/C13/C14 全 True**；反例对照 C13/C14 均按预期 FAIL；stdlib 渲染调色板 1.000。
- **放置专项（`placement_tests.py`）PASS**：右上角有文字时自动移到左上角且 `text_overlap=0`；`asset_registry.placement=bottom-left,size=56` 显式生效。
- **v3.3 专项（`selfcheck4/run_selfcheck4.py`，19/19 PASS）**：
  - 工作表流程（9 项）：3 条 UNMAPPED 生成工作表（dash 条目 `kind_hint=expressible`+`suggested_rule`，note 条目 `documentation`）；非法 attr 的工作表被拒（退出码 1，报 `unsupported attr`）；合法填写应用 → 2 条 custom_rules + ignored_with_reason 闭环 → restyle/verify **C12/C13/C14 全 True**；`needs_redraw` 填写后 C14=False（verify rc=1）且 apply 退出码 0；首轮 restyle 产物候选齐全。
  - stdlib 文字引擎（6 项）：`freetype` 与 `ttf_raster` 两引擎各自渲染 9 个中文/中英混排字形 → 均 `real_glyphs=9, placeholder_glyphs=0`、无告警、C9 像素调色板 1.000；`--font-file` 生效；`SVG2PNG_TEXT_ENGINE=bitmap` 与 `--no-cjk-font` 仍正确回退占位框并产生 WARN；`probe_env` 报告 `freetype.available=true` 与 `stdlib_text_engines=['freetype','ttf_raster','bitmap_ascii_plus_boxes']`。
  - CSS/审计（2 项）：夹具含 4 条 CSS 规则（class/id/不支持子组合器）与 1 条 `@media`、`<symbol>/<marker>/<use>`；restyle 后 `<style>` 移除、紫色/红/绿原 CSS 色均未残留；审计记录 `css_rules=4, applied=3, skipped=1, skipped_selectors=['.bad > rect'], at_rules_skipped=1, declarations_inlined=7, use=1, symbol=1, marker=1`；verify rc=0、C12=True。
  - shape 动作（2 项）：`cylinder/document/parallelogram/hexagon/diamond/pill` 6 种全部生成 overlay+隐藏原矩形，verify rc=0、C12/C13=True；反例（circle 目标）C13=False、verify rc=1。
- **v3.4 专项（`selfcheck5/run_selfcheck5.py`，41/41 PASS）**：
  - 单入口/布局（9 项）：01-01/01-03/01-04 从临时 cwd 跑 `run_case.py --render-backend stdlib`，全部 rc=0、verify ALL PASS、visual_qa ok、result status=completed、diagnostics/v3.4 与全套交付物；01-03 嵌入 3 素材；01-04 FreeType `real_glyphs=9, placeholder_glyphs=0`；模拟 Harness 复制 Skill 到 `skills/weekly-skill` 从 `app/work` 跑通 01-02，`probe_env` 正常。
  - 自动翻译（7 项）：10 个对象专属叶子 → 9 条 `custom_rules` + 1 条 documentation ignored，0 unresolved；全局 `object_rules.box.rx` 保持 6（对象专属 12 未泄漏），输出同时含 rx=6 与 rx=12、对象专属 fill/stroke-width 生效；verify ALL PASS 且 C12/C13/C14 全 True；`shape=diamond` 自动规则生成 overlay 且 C13 PASS。
  - 保护/QA/契约/兜底（8 项）：无匹配对象 `mystery_widget.dash` 不猜 → auto_rules=0、unresolved=1、生成 worksheet、C14 FAIL、result status=partial；`visual_qa` 分别检出 blank_png、palette_drift（ratio 0.0）、placeholder_glyphs（CJK 标签升级 error）并 rc=1；契约测试提取 10 字段/5 文件/`task.md` 约束，result 回填 `figures_svg/figures_png/verification_report/diagnostics_report/summary_markdown` 并生成 `summary.md`，diagnostics 报 `missing_optional.json`；`inventory_to_prompt_spec` 输出含 STYLE BLOCK/CONTENT SPEC 与 4 个逐字中文标签；`marker-end` 转 1 个 `data-rule-overlay="arrowhead"` 多边形且 verify ALL PASS。
  - 包健康（4 项）：SKILL.md 约 15.2 KB；全部脚本可编译；模板 JSON 有效；包内无 token 字符串。
  - 耗时（本机 stdlib 强制）：首次冷启动 01-01 7.4 s、01-03 8.4 s、01-04 11.1 s、auto_case 9.4 s；再次运行 2.7–3.0 s/案例（仍远低于 900 s）。
- **v3.4 提交前加固（`selfcheck6/run_selfcheck6.py`，11/11 PASS）**：
  - diagnostics 模板对齐（environment/phases/style_coverage/svg_audit/budget/notes/started_at/finished_at）且干净案例 status=completed；
  - 非标准契约变体（deliverables dict/list、properties、中文键）均正确提取字段与必需文件；
  - 中文对象属性（虚线/填充色/线宽/加粗/斜体/字号）→ 6 条自动规则、C12/C13/C14 全 True；
  - assets_map 嵌套变体端到端 mapping=3/all_pass；`asset_consistency_warnings` 对空 mapping 与缺失 asset 给出明确 warning；
  - raster-only 输入 `run_case.py` rc=2，写 `path_b_next_steps.json`/style_config/requirements 并保留清晰诊断；随后手工 inventory → `inventory_to_prompt_spec.py` → `svg_from_inventory.py` → stdlib render → `visual_qa.py` 全通过（SVG 含真实 `<text>`、无 `<image>`）；
  - POSIX 静态审计：无 `os.startfile`/powershell/cmd 硬编码，probe/render 均含 Linux 字体与浏览器路径分支；全部脚本可编译。
- **v3.4.1 本地加固（`selfcheck7/run_selfcheck7.py`，9/9 PASS）**：build_result github_url/repo_url/summary_markdown/outputs/artifacts 别名与 summary.md；auto_translate cap/join/fill-opacity/title_size/font_weight/letter_spacing + text 候选；embed_assets 圆/椭圆/多边形标签定位 + source-stem 语义匹配 + corner 警告；svg_from_inventory diamond/cylinder/document 与几何箭头 + visual_qa；raster 模板 → path_b_finish 完整收尾（verify all_pass、visual_qa ok、result completed）；visual_qa labels_missing/svg_feature；restyle cap/join + svg_css 新方言审计；全脚本 POSIX 审计。

### 2. 4 个合成案例完整流水线（`run_selfcheck3.py`）

结构与公开 manifest 一致（01-01 2 图、01-02 3 图、01-03 2 图+3 素材、01-04 2 图+terms 映射）：

- 全部 4 例 `verify_figures.py` **ALL PASS**（C1–C14 无 FAIL）；C12 全 True；C14 均为 True（no unmapped style.json fields）；inventory 自动校验 ALL PASS；
- 图稿颜色收敛为 `#1a1a1a, #2c6fbb, #5b6770, #eaf3fc, #ffffff`，字体/线宽 2/rx 6 与 style.json 一致，filter 数 0；8/8 图 `texts_preserved=true`；01-03 素材 3/3 嵌入且 C11 通过；01-04 术语映射替换 6 处；
- **PNG 四后端**：9 张图分别用 `auto`（本机自动选择无头 Edge）、强制 `matplotlib`、强制 `pil`、强制 `stdlib` 渲染 = **36 张 PNG 全部生成并通过 C6（800×600 头部）+ C9 像素调色板 ≥95%**（浏览器版 0.999–1.000；stdlib 抽样 1.000）；
- **极简容器模拟**：01-04 stdlib 默认自动使用 FreeType（`text_engine=freetype, real_glyphs=9, placeholder_glyphs=0`，无 placeholder 告警）；matplotlib `--no-cjk-font` 产生 "no CJK font" WARN 且仍出图；01-01 `--no-external` 自动降级到内置 matplotlib；
- **probe_env**：本机检出 PIL/matplotlib/numpy/tkinter、node/npm、pip、Edge、9 个 CJK 字体、FreeType DLL；回退顺序含 mutool/libreoffice/node_sharp/node_resvg/builtin_matplotlib/builtin_pil/builtin_stdlib；
- **开发中修复的缺陷**：object_rules 未知子字段被静默映射（白名单+UNMAPPED）、C13 反例设计、字体表三元组解包、placement 测试命名、工作表 note 被误判 expressible（新增 documentation 与路径 dash 骨架）、`needs_redraw` 未计入 C14、verify/inspect_case 对 `<defs>/<symbol>/<marker>` 计数口径不一致与 `(0,0)` 小矩形误判背景、CSS 夹具工作目录布局。

### 3. 已知限制（如实说明）

1. 自检样例为合成 fixture，真实隐藏案例的 `style.json` / `assets_map.json` 具体 schema 未公开；v3.4/v3.4.1 用覆盖账本 + 自动翻译/工作表、C13/C14 强制闭环、8+6 手工变体 + 24 组 fuzz + 复杂夹具 + selfcheck4/5/6/7 降低风险，但超出 canonical / auto_translate / custom_rules 属性词表与 shape 动作（仅 rect 目标、示意多边形近似）的“非属性类画法”（如特定剖面/视角/构图重排、任意自绘图标换形）仍须运行时 Agent 手工落实并在 C14/diagnostics 记录或标 `needs_redraw`；auto_translate 对无正向 token 匹配的对象保守留 unresolved 交工作表；
2. CSS `<style>` 仅支持 tag/`.class`/`#id` 复合选择器与有限属性词表，后代/子组合器与 `@media` 会被移除并记审计警告，不会静默保留旧样式；
3. 纯标准库 PNG 后端已能在本机用 FreeType 与纯 Python TTF 解析器渲染真实中文（实测 1.000 调色板、0 占位框），但若运行环境既无 FreeType 动态库又只有 CFF/OTTO 字体，`ttf_raster.py` 不支持 CFF，会回退占位框并 WARN（notes 必须注明）；仍应优先使用浏览器/matplotlib/Pillow；
4. 只有全部本地后端异常失败时才回退 `svg_to_prompt_spec.py` + 生图模型；
5. 平台端 v3.4 已提交并得 **78.5/100**（attempt 182247，`scoreIsFinal=true`，`harbor_errors=0`，`harbor_status=scored`；平台仅返回总分、无分项）；历史：v1 74.25（163980）、v2 74.0（164801）、v3.3 76.25（172202）。GitHub 公开仓库已更新为 v3.4（commit `a71e0934ecc3377dd0e022bed4ad8db0652898ef`，匿名可读）；v3.4.1 为本地加固版，尚未提交平台。
