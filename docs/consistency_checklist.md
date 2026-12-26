# 一致性判定细则与重试规则（v3.4.1）

## 判定细则（阶段 5 逐图执行，判定标准统一）

| 编号 | 检查项 | 通过标准 | 不通过时的修复 |
|---|---|---|---|
| C1 | 节点/对象数量 | SVG 各对象类数量与 inventory 逐类相等（背景矩形按覆盖 ≥95% 画布判定；嵌入素材内部图元、外部 `<image>` 引用、`<defs>/<symbol>/<marker>` 定义容器、`data-rule-overlay` 叠加路径均不计入） | 对比输入 SVG（restyle 应原样保留几何）；检查 inventory 或 restyle 参数 |
| C2 | 文字标签 | inventory 每个标签逐字出现在 SVG `<text>`（字符级一致，区分大小写） | 核对 restyle_report.texts_preserved；terms 映射除外；手工回改 |
| C3 | SVG 配色 | SVG 所有 fill/stroke（hex、rgb()、named 均解析）∈ palette ∪ 素材原色/登记色 ∪ 黑白 | 检查 style_config.palette/asset_registry 或手工改色 |
| C4 | 字体 | SVG 全部 font-family 首族都在 typography.family 列表中 | 改 style_config.typography.family 并重跑 restyle |
| C5 | 素材位置/次数 | 每个素材出现在 asset_map 登记的图稿与合理位置（节点内/一致角落，优先 text_overlap=0）；无自绘近似图标 | 用 embed_assets.py 按 canonical 映射嵌入，必要时设 asset_registry.placement 或占位槽 |
| C6 | PNG 朝向/尺寸 | PNG 头部可读且横/纵朝向与 inventory 一致 | 重新渲染 PNG（render_svg_png.py，优先自动链路/内置后端） |
| C9 | PNG 像素配色 | ≥95% 采样像素（步长 4）与允许色集最近曼哈顿距离 ≤ 容差；stdlib 不支持的 PNG 格式记 SKIP，改视觉复核 | 从最终 SVG 重渲染；超预算保留并记录 |
| C8 | 系列颜色并集 | 全部 SVG 颜色并集（含嵌入素材原色）⊆ 允许色集 | 定位漂移图 → 重跑 restyle/嵌入 |
| C10 | 术语 | terms.csv 规范术语（或映射后的新术语）全部出现在 `<text>`；inventory 的 `terms_required` 优先 | 按 terms.csv 修正标签（明确旧→新映射时可用 `--terms`） |
| C11 | 素材覆盖 | canonical asset_map 中每个素材归属图稿均含 `data-asset="ID"`；系列级所有素材均已嵌入 | 检查 normalize 结果、占位槽/自动放置与 --asset-dir |
| C12 | style.json 严格合规 | 仅用 style.json 派生约束：输出色 ⊆ style 全部 HEX ∪ 黑白 ∪ 素材原色；字体/线宽/rx 与 style 值一致（**例外**：`source_path` 含 object_specific/specific/override 等的 scoped custom_rule 所设 line width/rx/font-family 视为 style.json 对象专属覆盖，允许出现）；无 filter/渐变 | 检查 `coverage`/`UNMAPPED`；修正 style_config 或 restyle 后重跑 |
| C13 | custom_rules 生效 | 每条启用的规则至少命中一次（figures 指定范围时每个指定图都必须命中），且命中元素的 attrs/text 与期望一致；`shape` 规则还要求对应 `data-rule-overlay` 路径存在且原 rect 已隐藏（selector 匹配非 rect 判 FAIL） | 修正 selector（tag/label_contains/class/id）或规则属性值；重跑 restyle |
| C14 | UNMAPPED 闭环 | unmapped_resolution 每条 handling 非空；mapped_manual 有 mapped_to；custom_rule 有 rule_id；ignored_with_reason / manual_svg_edit 有说明；`needs_redraw` 视为未解决（C14 FAIL） | 逐条把 UNMAPPED 转成 canonical 字段 / custom_rules / 记录理由；自动翻译或工作表 `make_rule_worksheet.py` + `apply_rule_worksheet.py`；重跑 verify |
| C7 | 输出契约 | output_contract 要求的全部文件存在且命名正确；result.json 必填字段齐全非空（`run_case.py` 自动提取 requirements + `diagnostics.json.contract_check` 列出缺失，不伪造） | 补齐文件/字段后再交付 |
| C2v/C6v | PNG 视觉复核 + visual_qa | 视觉工具核对标签逐字（尤其非拉丁文字）、构图朝向、节点与箭头无增删；`visual_qa.py` 检查 PNG 存在/可读、像素调色板、空白、内容 bbox/边距、朝向、占位框、系列画幅与 audit 警告 | 视觉缺陷计入重试提示词或改用 SVG 渲染；visual_qa error 先修再交付 |

## 修复与预算规则（v3.4 硬线）

- **单入口优先**：`run_case.py <case.json|input_dir> <work> <out>` 从任意 cwd 跑完整流水线，所有脚本按 Skill 目录绝对路径调用；`SKILL_DIR=/skills/weekly-skill`。`--no-auto-rules/--no-embed/--no-render` 仅用于调试；`--render-backend stdlib` 便于确定性快速复现。
- **SVG 输入优先走确定性路径**（restyle_series_svg.py + normalize_assets_map.py + embed_assets.py，0 模型请求）：几何、坐标、文字、节点数由结构保证不变。
- **自动翻译 + 工作表双轨**：`auto_translate_rules.py` 在首轮前把常见机械指令（dash/stroke_width/opacity/rx/fill/stroke/bold/italic/font/ anchor/shape）翻译成 `custom_rules`；**`object_specific` 子树在 build_style_config 中一律按叶子 UNMAPPED**，避免被误合并进全局 object_rules。无正向对象 token 匹配时保守留 unresolved 并交工作表，不猜测。工作表流程：`make_rule_worksheet.py` 生成候选与建议 → 填 decision → `apply_rule_worksheet.py` 严格校验回写；无法声明式表达的才手改 SVG 并说明，`needs_redraw` 保持 C14 FAIL 不得伪装完成。
- SVG `<style>`：restyle 先内联受支持 CSS（tag/`.class`/`#id`、特异性、inline 优先）并删除 `<style>`；不支持 selector/`@media` 记入 `svg_audit.css` 警告；`use/symbol/marker/clipPath/mask/pattern/tspan/image` 等方言计数记入 `svg_audit`，出现时人工复核。`marker-start/end` 转换为一致尺寸显式箭头路径（`data-rule-overlay="arrowhead"`，C1 不计，记录 `arrowheads_created`）。
- PNG 由 `render_svg_png.py --backend auto` 统一产出：cairosvg/CLI（含 mutool/libreoffice）→ 无头浏览器 → 内置 matplotlib → 内置 Pillow → **内置纯标准库**（Unicode 字形：FreeType via ctypes → 纯 Python `ttf_raster` → 占位框+WARN）；全部失败才用 `svg_to_prompt_spec.py`/`inventory_to_prompt_spec.py` + 生图模型。每图最多重生成 2 次，第 20 次模型请求后禁止重生成。
- 总请求 ≤64；校验优先跑脚本（不计模型请求），视觉复核只用于脚本覆盖不到的部分（非拉丁文字渲染质量、PNG 构图）；stdlib 报告 `stdlib_info.text_engine=none` 或 `placeholder_glyphs>0` 时 notes 必须注明。`visual_qa.py` 的 error 级问题（空白/偏色/占位框/朝向/缺文件）修完再交付。

## 已知坑（v3.4 自检 + fuzz + 复杂夹具 + selfcheck4/5 实测）

1. `inputs/series/` 同时含 `series_*.svg` 与素材 SVG——只把 `series_*.svg` 当作系列图稿；素材默认不参与配色统一（除非 style 明确 recolor）。
2. `style.json` 形态多样：已手工回归 8 种 + **随机 fuzz 24 组构建 + 6 组完整 restyle/verify**（扁平键/中文键/嵌套 object_rules/rgb 与简写 HEX/列表 palette/color_map/布尔字符串/角色字典/含未知 object_specific 字段）。新增字段若打印 UNMAPPED，必须人工处理。
3. style.json 给出调色板时，未指定的对象色/文字色由已给角色派生（文字取最暗色、背景白、圆取 secondary 等），严格色集包含 style.json 中所有 HEX（含未映射字段里的颜色）；object_rules 未知子字段（如 dash/note）记 UNMAPPED 而不是静默 mapped。
4. `assets_map.json` 形态多样：已回归 6 种（canonical mapping 列表、asset→path、figure→assets、asset→dict、placement 列表、assets 列表）；输出用 canonical `asset_map/v3`，原始映射保留在 `source_assets_map`。
5. 素材引用三种形态：`<image href="asset.svg">`、`<g class="asset-slot" data-asset="ID">`、id/class/aria-label 匹配的自绘图标（按 bbox 替换）。都没有时 `embed_assets.py` 自动放置：`asset_registry.<id>.placement/size` 显式优先；否则素材 id/source-stem/asset title-desc 语义匹配节点标签（rect/circle/ellipse/polygon 均支持）→节点框内按碰撞评分选角（优先右上角）；否则全系列一致四角中碰撞最少者（无文字冲突时固定右上角，并记 `semantic_match=false` 警告）。放置结果含 corner/position/text_overlap/semantic_source，须视觉复核是否压字。
6. `terms.csv` 仅在明确 old→new 映射时自动替换；词汇表形态只做覆盖核对（C10），不要擅自改写定义。
7. 输入 JSON/CSV 一律按 `utf-8-sig` 读取（容忍 BOM）；输出 UTF-8 无 BOM。
8. PNG 调色板解码支持 8-bit 非隔行 PNG（灰/RGB/RGBA/调色板）；其余格式 SKIP，须用视觉工具补核。
9. 内置渲染器：matplotlib 后端支持圆角矩形、圆/椭圆、路径 C/S/Q/T/A 与弧、text 锚点、组 translate/scale/rotate、data-URI 位图素材；中文字体从系统/Matplotlib 字体表自动查找，找不到会 WARN，需要视觉复核。Pillow 后端 2× 超采样。**stdlib 后端**零第三方依赖：形状/描边/配色精确、ASCII 点阵可读；Unicode 字形链为 ctypes FreeType（系统动态库）→ 纯 Python TrueType 解析（TTC/glyf，2× 超采样）→ 占位框+WARN；实测中文两引擎 0 占位框、调色板 1.000。`stdlib_info` 记录实际引擎；CFF/OTTO 字体在无 FreeType 时回退占位框，notes 必须注明并优先改用浏览器/matplotlib/Pillow。
10. 复杂 SVG：`linearGradient`/`filter`/`pattern` 会被移除并取渐变首色或类别色；组 `transform` 原样保留；自定义规则按局部坐标做标签包含匹配（同一 transform 组内形状与文字一致）。含 `<style>` 的输入由 `svg_css.py` 内联（tag/`.class`/`#id`；不支持的后代/子组合器与 `@media` 不保留并记审计警告），`<style>` 不残留在输出；`<use>/<symbol>/<marker>/clipPath/mask/pattern/tspan/textPath/foreignObject/nested_svg/rotate_transform` 计数进 `svg_audit`，须人工复核（确定性重绘不改写它们的语义）。定义容器内图元不计入 C1/C3。
11. 交付目录要含 `style_config.json` 副本（不只留在 /app/work）；`asset_map.json` 同理；`restyle_report.json`、`checks.json`、`diagnostics.json` 一并保留。
12. 包内必须是纯文本文件，`__pycache__`/`.pyc`/`.git` 交付前删除（脚本互相 import 也会生成 pycache）。
13. 规则翻译工作表：`make_rule_worksheet.py` 在首轮 restyle 之后运行（读取输出 figures；若尚未输出会回退到 inventory 的输入 SVG）；只填 `decision` 与对应字段，不要改 `path`/`raw_value`；apply 脚本拒绝未知 selector/attr/rule 键与重复 id；`needs_redraw` 仍会让 C14 FAIL，是刻意保留的诚实边界。
14. `shape` 动作仅支持 `rect` 目标与 6 种示意形状（cylinder/document/parallelogram/hexagon/diamond/pill），用叠加 `<path data-rule-overlay=...>` + 原矩形 `display="none"` 实现；C1 不计 overlay，C13 校验 overlay/隐藏；selector 匹配 circle 等非 rect 会 C13 FAIL。
15. `verify_figures.collect_svg` 与 `inspect_case.parse_series_svg` 已统一：跳过 `<defs>/<symbol>/<marker>/clipPath/mask/pattern/style/title/desc/metadata`，背景矩形要求覆盖 ≥95% 画布（避免把 `(0,0)` 小图标误判为背景）。新增 fixture 时若计数不符，先核对定义容器与背景判定。
16. stdlib 文字引擎调试：`SVG2PNG_TEXT_ENGINE=freetype|ttf_raster|bitmap` 强制引擎，`--font-file` 指定字体，`--no-cjk-font` 模拟无字体；`probe_env.py` 报告 `freetype.available` 与 `stdlib_text_engines`。`ttf_raster.py` 支持 TTC 与 glyf 简单/复合字形，不支持 CFF/OTTO。
17. v3.4 `object_specific`：`build_style_config.py` 现在把整个对象专属子树逐叶子记 UNMAPPED（不再把 `product_card.rx/fill` 误并入全局 `object_rules.box`），由 `auto_translate_rules.py` 翻译成带 `source_path` 的 scoped `custom_rules`；C12 允许这些来自对象专属覆盖的 line width/rx/font 例外。若自定义规则无 `source_path` 标记，则仍按严格值检查。
18. 自动翻译的对象定位：对象名 token（去 generic 词后）只在候选的 id/class/aria_label/data_role/labels_inside 有正向匹配时才生成规则；无匹配保留 unresolved 并输出 worksheet（C14 FAIL 属如实状态）。documentation 键（note/comment/description/说明/备注）可安全 ignored_with_reason；不要把视觉规则写成 note 逃避。
19. `visual_qa.py` 读取 render 报告 `work/render/<fid>.json` 与 `restyle_report.json`；非 ASCII 标签图若 `placeholder_glyphs>0` 或告警 placeholder boxes → error，ASCII 图为 warning；空白 PNG 判 `ink_ratio<0.002`，调色板阈值同 C9（0.95/tol 70），PNG 8-bit 非隔行才解码统计。run_case 中 QA error 不使流水线崩溃，但会写 diagnostics 警告并反映在其 summary。
20. `run_case.py` 顺序：先写初步 diagnostics 再调 `build_result.py`，随后补上 `visual_qa`/`requirements` 指针与 `contract_check` 并更新 result.json；verify 失败会把 result status 置 `partial`。`diagnostics.json.steps` 记录每脚本 rc/尾部输出，`diagnostics.json.failures` 列非 0/1 崩溃与 verify 失败。
21. 契约别名回填：`build_result.py` 识别 case_id/status/figures/figures_svg/figures_png/style_config/asset_map/checks/verification_report/diagnostics/visual/requirements/notes，以及 github_url/repo_url（读 GITHUB_URL.txt）、summary_markdown/summary/abstract、outputs/artifacts/deliverables/files；自动写 `summary.md` 并同步 `summary_markdown`。仍无法映射的必填字段留在 `contract_fields_missing` 与 `diagnostics.contract_check.missing_result_fields`，必须人工补写而非伪造。必需文件缺失同样列出。
22. 箭头转换：只处理 `line/polyline/仅 M/L 的 path` 上引用 `url(#...)` 的 marker-start/end（存在 marker 定义 id 时）；箭头尺寸 `max(8, 4*stroke_width)`，颜色取 connector 角色；写出带 `data-rule-overlay="arrowhead"` 的 path 并移除原 marker 属性；复杂曲线/已有多次 marker 叠加请人工视觉复核。
23. v3.4 交付诚实性：`run_case.py` 输出模板对齐的 diagnostics（environment/phases/style_coverage/svg_audit/budget/notes）；`result.json` 仅在 verify+visual_qa+契约必需文件/必填字段全部通过时 `completed`，否则 `partial` 并写 `status_reasons`（同步写入 notes）。
24. raster-only 输入：`run_case.py` 检测到无 SVG 的位图系列时以退出码 2 停止，写 `work/raster_inventory_template.json`、`work/path_b_next_steps.json`、`out/style_config.json`、`out/requirements.json` 和 diagnostics（`raster_only=true`）；绝不猜测位图标签/节点。用视觉工具填 `inventory_manual.json` 后运行 `path_b_finish.py` 一条命令收尾（可选 `--generated-png-dir` 接生图结果）；它跑 svg_from_inventory（9 种形状 + 几何箭头）→ embed_assets → render → verify → visual_qa → diagnostics/result。
25. 素材一致性 warning：若 inventory 的 `assets_expected` 非空但 canonical mapping 为空，或部分期望 asset 未进入 mapping，`run_case.py` 会在 diagnostics warnings 明确报告，须检查 assets_map schema/normalize 结果；`embed_assets.py` 还会在无标签语义匹配而落到一致角落时 WARN（report 含 `semantic_match/semantic_source`），须视觉复核。
26. v3.4.1 自动翻译扩展：支持 stroke-linecap/linejoin（含 stroke.cap/join 路径）、fill-opacity/stroke-opacity、title_size/label_size/font_pt、数字 font_weight≥600→bold、letter-spacing；工作表/自动翻译候选包含 `<text>` 元素，可用 `tag=text` + label 选择器落实文字类对象规则。
27. v3.4.1 视觉 QA：新增 `labels_missing`（inventory 标签未逐字出现在输出 `<text>`）、`svg_unreadable`、复杂 SVG 特性警告（use/symbol/marker/clipPath/mask/pattern/textPath/foreignObject）与 stdlib 复杂特性回退警告；这些不替代 C2/C1，但会先暴露问题。
28. v3.4.1 渲染与审计：`restyle_series_svg.py` 按 style_config.stroke 的 cap/join 为所有描边元素设 `stroke-linecap/stroke-linejoin`（custom_rules 可覆盖）；`svg_css.audit_dialect` 新增 textPath/foreignObject/nested_svg/rotate_transform 计数与警告。
29. Path B 形状/箭头：`svg_from_inventory.py` 支持 rect/rounded/pill/circle/ellipse/diamond/hexagon/parallelogram/cylinder/document，连线按节点边界交点与方向单位向量生成几何箭头；箭头颜色优先 palette.object_colors.arrow，避免与 C3/C12 冲突。

## 诚实性清单（交付前逐条自检）

1. result.json / diagnostics.json 的每一项结果都来自实际执行，未执行的检查不写 pass。
2. 未辨认的文字用占位符，绝不猜测。
3. PNG 若由 SVG 转换/内置后端渲染而非生图模型输出，notes 中注明来源与后端；stdlib 后端须核对 `stdlib_info`：`placeholder_glyphs>0` 或 `text_engine=none` 时明确说明存在占位框，不得声称文字真实渲染。
4. 不把位图嵌入 SVG 冒充矢量；不把文字转路径冒充可编辑文本（小尺寸给定 PNG 素材内嵌并如实注明）。
5. 素材必须真实嵌入（embed_assets.py 或等价内联）；“画一个类似图标”不算复用素材。
6. 案例要求与样式体系冲突时，如实记录折中方案；UNMAPPED 样式字段逐条说明处理方式（C14）。
7. 生图工具自带水印条时：能裁剪则裁剪，无法裁除则如实说明，不声称未经加工。
