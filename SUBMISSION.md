# SUBMISSION.md — 科研绘图｜系列图的素材与风格统一（v3.3）

## 好任务

本 Skill 面向“系列图的素材与风格统一”中的**平面 2D 科研示意图系列**（流程图、机制图、反应/流程示意等含节点、连线与图标对象的图稿）：给定一组已有或待增补的图稿、统一样式规则（`style.json`）、可用素材与素材对应关系（`assets_map.json`）、术语规范（`terms.csv`），AI 需要把同类对象统一为同一画法、同一配色与同一字体，保持每张图的科学内容、节点数量、文字标签与版面完全不变，并在新增或替换图稿时沿用已确认的素材与样式规则。

- 已知输入结构（来自公开 manifest 的四个案例 01-01…01-04）：`/input/case.json` + `/input/task.md`；`/input/inputs/series/series_a.svg, series_b.svg[, series_c.svg]`；`style.json`（4/4 都有）；01-03 另有 `assets_map.json` + `sample_tube.svg / incubator.svg / plate_reader.svg`；01-04 另有 `terms.csv`。
- 期望产出：风格统一后的系列图稿（可编辑 SVG + PNG 预览）、可复用的 `style_config.json` 与 `asset_map.json`、符合 `output_contract` 的 `result.json`（含 `case_id` 与全部必填字段）。
- 明确不处理：实拍照片级修图、3D 场景重建、以“顶刊风格/去 AI 味”为唯一目标的自由重绘、以及任何需要自行创造科学内容的场景；不可辨认内容只如实标记。
- 为什么值得做：系列图一致性是论文与汇报配图的常见人工负担。v3 系列把“内容保真”与“风格统一”交给确定性矢量处理——直接改写输入 SVG 的样式层，几何/坐标/文字/节点数原样保留；style.json 规则经覆盖账本逐条落实，未知字段强制闭环（C14），可翻译为声明式 `custom_rules`（含 `shape` 动作）并由 C13 验证；素材以给定 SVG 原文件嵌入并按碰撞评分自动定位；PNG 由独立渲染器产出。v3.3 进一步提供受限规则翻译工作表、系统 FreeType/纯 Python TrueType 真字形 stdlib 渲染、CSS `<style>` 内联与方言审计。

## 好作品

入口 `SKILL.md` 定义“输入目录速查 + 阶段 0–6”的执行规程：

- **阶段 0 输入与环境发现**：核对 `/input` 与 `inputs/series/`；`probe_env.py` 一次探测 Python 模块、pip、转换器（rsvg/inkscape/resvg/magick/mutool/libreoffice）、无头浏览器、Node 模块、CJK 字体、FreeType 共享库与 stdlib 文字引擎，写 `tool_inventory.json` 并给出排序后的 PNG 后端命令模板（`builtin_stdlib` 永远可用）；读取 `task.md`、`case.json`、`style.json`、`assets_map.json`、`terms.csv`，记录 `output_contract`。
- **阶段 1 内容清单**：`inspect_case.py` 检测到 `inputs/series/` 时自动生成 `inventory.json`（逐字 `<text>`、各图元数量、源配色/字体/线宽/rx、素材引用、terms_required）；定义容器 `<defs>/<symbol>/<marker>` 不计入对象，背景矩形按覆盖 ≥95% 画布判定；人工复核。
- **阶段 2 样式体系**：`build_style_config.py` 以 style.json 为最高优先级归一化（英文/中文键、嵌套 object_rules、纯 HEX 列表、rgb()/rgba()/3-4-8 位 HEX、数值/布尔字符串、字体列表/角色字典）；输出 `coverage` 覆盖账本（每个叶子键 mapped/UNMAPPED；object_rules 内只把 restyle 真正消费的字段标 mapped，其余一律 UNMAPPED）、`constraints`、`source_style`、`color_map`、严格约束 `style_strict_palette/font/stroke_width/rx`（严格色集包含 style.json 中所有 HEX 叶）与 `unmapped_resolution`（每条带 suggestion）。对象色与 palette 自动同步，缺失角色从 style 色派生，避免模板默认色残留。
- **受限规则翻译工作表（v3.3）**：先跑首轮 restyle，`make_rule_worksheet.py` 从输出 SVG 提取每图候选（tag/id/class/data_role/aria_label/bbox/内部 labels）并为每个 UNMAPPED 条目给出 `kind_hint`（expressible/documentation/needs_redraw/asset_substitution/needs_review）与 `suggested_rule` 骨架，输出 JSON + Markdown；填写 `decision` 后 `apply_rule_worksheet.py` 严格校验 selector/attr/rule 词表、唯一 id 与必填字段，回写 `custom_rules` 与 `unmapped_resolution`；未知键/非法值/缺失字段退出码 1 且不修改原文件；`needs_redraw` 在 C14 保持未解决。
- **custom_rules 声明式规则层**：`rule_engine.py` 支持 `tag/class/id/data_role/aria_label/label_contains/label_regex` 选择器；带 label 条件且 tag 为形状时按“包含该标签的最小形状”匹配并同时定位标签文本；属性词表限定为 `fill/stroke/stroke_width/stroke_dasharray/stroke_linecap/stroke_linejoin/opacity/fill_opacity/stroke_opacity/rx/ry/font_family/font_size/font_weight/font_style/text_anchor`；`shape` 动作支持 `cylinder/document/parallelogram/hexagon/diamond/pill`（命中 `rect` → 叠加带 `data-rule-overlay` 的 `<path>` 并隐藏原矩形）；restyle 在基础重绘后应用并在 `restyle_report.json` 记录每条命中数；verify C13 逐条断言“至少命中一次（figures 指定时每图都命中）且属性/文本属性与期望一致，shape 规则还要求 overlay 存在且原 rect 隐藏”。
- **CSS 内联与 SVG 方言审计（v3.3）**：`svg_css.py` 解析 `<style>`（tag/`.class`/`#id` 复合选择器、逗号列表、特异性与顺序层叠、inline style 优先），内联受支持声明后移除 `<style>`；不支持的 selector/`@media` 不保留并计入 `svg_audit.css` 警告；每图 `svg_audit` 统计 `use/symbol/marker/clipPath/mask/pattern/tspan/image/filter/gradient`。
- **阶段 3 素材归一化**：`normalize_assets_map.py` 兼容 6 种 assets_map 形态并扫描 SVG 引用/标签补全图稿归属，输出 canonical `asset_map/v3`；`embed_assets.py` 支持占位槽、`<image href>`、id/class/aria-label/title 自绘图标按 bbox 替换、`asset_registry.<id>.placement/size/scale/xy` 显式放置，以及碰撞规避自动放置（节点标签匹配 → 节点框内按标签文字重叠评分选角，优先右上角；否则全系列一致四角中碰撞最少者），`--report` 记录 mode/corner/position/text_overlap。
- **阶段 4 生成**：
  - **路径 A（默认，SVG 输入）**：`restyle_series_svg.py` 先内联 CSS 并审计方言，再就地重绘，几何坐标、图元结构、节点数与 `<text>` 逐字保留，仅统一颜色（语义角色 + 显式 color_map + 最近调色板）、字体、线宽、rx，去阴影渐变；应用 `custom_rules`；`--terms` 在明确 old→new 映射时替换规范术语；输出 `restyle_report.json`（含 `svg_audit` 与 `custom_rules` 统计）供核对。
  - **PNG 渲染**：`render_svg_png.py --backend auto` 按 cairosvg→CLI（rsvg/inkscape/resvg/imagemagick/mutool/libreoffice）→无头浏览器→**内置 matplotlib**→**内置 Pillow（2× 超采样）**→**纯标准库后端**自动降级。stdlib 后端用 zlib/struct 自写 PNG 编码、扫描线多边形填充、粗折线描边、内置 ASCII 点阵字体；Unicode/中文优先 ctypes 调系统 FreeType（`freetype_ctext.py`），其次纯 Python TrueType 解析器（`ttf_raster.py`：TTC、cmap4/12、简单+复合 glyf、2× 超采样），都失败才画占位框并 WARN；支持 `--no-external`、`--no-cjk-font`、`--font-file`、`SVG2PNG_BACKEND`/`SVG2PNG_NO_EXTERNAL`/`SVG2PNG_TEXT_ENGINE`；`--report` 记录 backend/warnings/attempt_errors 与 `stdlib_info`（text_engine/font_file/real_glyphs/placeholder_glyphs/engine_warning）。
  - **生图回退**：仅当所有本地后端失败时才用生图模型；`svg_to_prompt_spec.py` 从最终 SVG 机械生成 STYLE BLOCK + CONTENT SPEC（节点 bbox/填充/描边、逐字标签、连线端点/颜色、素材 transform、参考图路径与严格保留指令）；notes 如实注明来源与限制。
  - **路径 B（位图输入/新增/替换图）**：保留 STYLE BLOCK + CONTENT SPEC + 参考图编辑 + `svg_from_inventory.py` 兜底。
- **阶段 5 定量校验**：`verify_figures.py` C1 节点数（嵌入素材内部图元、外部 `<image>`、定义容器与 `data-rule-overlay` 不计）、C2 标签逐字、C3 配色、C4 字体、C5 素材位置/次数（人工核对 placements）、C6 PNG 头部与朝向、C9 PNG 像素级配色（stdlib 解码，支持 8-bit 灰/RGB/RGBA/调色板 PNG，其余 SKIP）、C8 系列颜色并集（含素材原色）、C10 术语覆盖、C11 素材覆盖（canonical 映射逐图 + 系列级）、**C12 style.json 严格合规**、**C13 custom_rules 生效（含 shape overlay 校验）**、**C14 UNMAPPED 闭环（needs_redraw 视为未解决）**；C2v/C6v 视觉复核。
- **阶段 6 交付**：`build_result.py` 组装 result.json；交付 `figures/*.svg|png`、`style_config.json`、`asset_map.json`、`checks.json`、`diagnostics.json`（含 tool_inventory 摘要、coverage_summary、unmapped handling/worksheet、custom_rules 命中、render/embed reports、svg_audit 摘要）；notes 如实记录来源与限制。
- **预算硬线**：确定性路径 0 模型请求；PNG 每图至多重生成 2 次；第 20 次模型请求后禁止重生成；总请求 ≤64。
- **版本演进**：v3（SVG 就地重绘）→ v3.1（覆盖账本、C12、assets 归一化、probe_env、内置 matplotlib/Pillow、自动放置）→ v3.2（custom_rules/C13、unmapped_resolution/C14、纯标准库 PNG 后端、svg_to_prompt_spec、碰撞规避与显式 placement、probe 扩展与 fuzz/复杂夹具测试）→ v3.3（规则翻译工作表、stdlib 真字形 FreeType/纯 Python TTF、CSS 内联与方言审计、shape 动作、定义容器计数一致性修复、selfcheck4）。

复用方式：新案例重跑流水线；增补/替换图稿沿用既有 style_config/asset_map，仅增改相应条目。判定细则、已知坑与诚实性清单见 `docs/consistency_checklist.md`。包内全部为文本文件，不含凭证。

## 好效果

### 1. 专项与随机回归（`selfcheck3/` + `selfcheck4/`，全部本地实测）

- **schema 手工变体全部 PASS**：style.json 8 种（扁平键、中文键、嵌套 object_rules、rgb/简写 HEX、列表 palette、color_map、布尔字符串、角色字典）；assets_map 6 种；自动放置 3 种模式（节点标签、一致角落、id 替换）。
- **schema fuzz 全部 PASS**：24 组随机 style.json 构建（四种语法族 + 未知 `object_specific` 字段）——覆盖账本完整、UNMAPPED 全部进入 `unmapped_resolution` 且带 suggestion、严格色集包含 style 全部 HEX、字体/线宽/rx/阴影期望一致；其中 6 组跑完整 restyle+verify（模拟 Agent 填写 handling 后 rc=0、C12=True）。
- **复杂夹具专项（`complex_tests.py`）全部 PASS**：输入含 `linearGradient`、`feDropShadow` 滤镜、组 `translate` 变换、虚线、polygon 箭头；style.json 中 `object_specific.sample_box.dash / note / control_circle.dash` 3 条全部暴露为 UNMAPPED（带 suggestion）；翻译为 2 条 `custom_rules` 并填写 handling 后 restyle 保留全部文字、defs/渐变/滤镜全部扁平化；verify **C12/C13/C14 全 True**；反例对照 C13/C14 均按预期 FAIL；stdlib 渲染调色板 1.000。
- **放置专项（`placement_tests.py`）PASS**：右上角有文字时自动移到左上角且 `text_overlap=0`；`asset_registry.placement=bottom-left,size=56` 显式生效。
- **v3.3 专项（`selfcheck4/run_selfcheck4.py`，19/19 PASS）**：
  - 工作表流程（9 项）：3 条 UNMAPPED 生成工作表（dash 条目 `kind_hint=expressible`+`suggested_rule`，note 条目 `documentation`）；非法 attr 的工作表被拒（退出码 1，报 `unsupported attr`）；合法填写应用 → 2 条 custom_rules + ignored_with_reason 闭环 → restyle/verify **C12/C13/C14 全 True**；`needs_redraw` 填写后 C14=False（verify rc=1）且 apply 退出码 0；首轮 restyle 产物候选齐全。
  - stdlib 文字引擎（6 项）：`freetype` 与 `ttf_raster` 两引擎各自渲染 9 个中文/中英混排字形 → 均 `real_glyphs=9, placeholder_glyphs=0`、无告警、C9 像素调色板 1.000；`--font-file` 生效；`SVG2PNG_TEXT_ENGINE=bitmap` 与 `--no-cjk-font` 仍正确回退占位框并产生 WARN；`probe_env` 报告 `freetype.available=true` 与 `stdlib_text_engines=['freetype','ttf_raster','bitmap_ascii_plus_boxes']`。
  - CSS/审计（2 项）：夹具含 4 条 CSS 规则（class/id/不支持子组合器）与 1 条 `@media`、`<symbol>/<marker>/<use>`；restyle 后 `<style>` 移除、紫色/红/绿原 CSS 色均未残留；审计记录 `css_rules=4, applied=3, skipped=1, skipped_selectors=['.bad > rect'], at_rules_skipped=1, declarations_inlined=7, use=1, symbol=1, marker=1`；verify rc=0、C12=True。
  - shape 动作（2 项）：`cylinder/document/parallelogram/hexagon/diamond/pill` 6 种全部生成 overlay+隐藏原矩形，verify rc=0、C12/C13=True；反例（circle 目标）C13=False、verify rc=1。

### 2. 4 个合成案例完整流水线（`run_selfcheck3.py`）

结构与公开 manifest 一致（01-01 2 图、01-02 3 图、01-03 2 图+3 素材、01-04 2 图+terms 映射）：

- 全部 4 例 `verify_figures.py` **ALL PASS**（C1–C14 无 FAIL）；C12 全 True；C14 均为 True（no unmapped style.json fields）；inventory 自动校验 ALL PASS；
- 图稿颜色收敛为 `#1a1a1a, #2c6fbb, #5b6770, #eaf3fc, #ffffff`，字体/线宽 2/rx 6 与 style.json 一致，filter 数 0；8/8 图 `texts_preserved=true`；01-03 素材 3/3 嵌入且 C11 通过；01-04 术语映射替换 6 处；
- **PNG 四后端**：9 张图分别用 `auto`（本机自动选择无头 Edge）、强制 `matplotlib`、强制 `pil`、强制 `stdlib` 渲染 = **36 张 PNG 全部生成并通过 C6（800×600 头部）+ C9 像素调色板 ≥95%**（浏览器版 0.999–1.000；stdlib 抽样 1.000）；
- **极简容器模拟**：01-04 stdlib 默认自动使用 FreeType（`text_engine=freetype, real_glyphs=9, placeholder_glyphs=0`，无 placeholder 告警）；matplotlib `--no-cjk-font` 产生 "no CJK font" WARN 且仍出图；01-01 `--no-external` 自动降级到内置 matplotlib；
- **probe_env**：本机检出 PIL/matplotlib/numpy/tkinter、node/npm、pip、Edge、9 个 CJK 字体、FreeType DLL；回退顺序含 mutool/libreoffice/node_sharp/node_resvg/builtin_matplotlib/builtin_pil/builtin_stdlib；
- **开发中修复的缺陷**：object_rules 未知子字段被静默映射（白名单+UNMAPPED）、C13 反例设计、字体表三元组解包、placement 测试命名、工作表 note 被误判 expressible（新增 documentation 与路径 dash 骨架）、`needs_redraw` 未计入 C14、verify/inspect_case 对 `<defs>/<symbol>/<marker>` 计数口径不一致与 `(0,0)` 小矩形误判背景、CSS 夹具工作目录布局。

### 3. 已知限制（如实说明）

1. 自检样例为合成 fixture，真实隐藏案例的 `style.json` / `assets_map.json` 具体 schema 未公开；v3.3 用覆盖账本 + 工作表、C13/C14 强制闭环、8+6 手工变体 + 24 组 fuzz + 复杂夹具 + selfcheck4 降低风险，但超出 canonical、custom_rules 属性词表与 shape 动作（仅 rect 目标、示意多边形近似）的“非属性类画法”（如特定剖面/视角/构图重排、任意自绘图标换形）仍须运行时 Agent 手工落实并在 C14/diagnostics 记录或标 `needs_redraw`；
2. CSS `<style>` 仅支持 tag/`.class`/`#id` 复合选择器与有限属性词表，后代/子组合器与 `@media` 会被移除并记审计警告，不会静默保留旧样式；
3. 纯标准库 PNG 后端已能在本机用 FreeType 与纯 Python TTF 解析器渲染真实中文（实测 1.000 调色板、0 占位框），但若运行环境既无 FreeType 动态库又只有 CFF/OTTO 字体，`ttf_raster.py` 不支持 CFF，会回退占位框并 WARN（notes 必须注明）；仍应优先使用浏览器/matplotlib/Pillow；
4. 只有全部本地后端异常失败时才回退 `svg_to_prompt_spec.py` + 生图模型；
5. 平台端 v3.3 尚未提交实测，不声称任何新分数（历史提交：v1 74.25、v2 74.0）；GitHub 仓库仍为 v1 内容。
