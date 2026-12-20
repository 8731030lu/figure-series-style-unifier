---
name: figure-series-style-unifier
description: 指导 AI 对一组科研插图做素材复用与风格统一。读取案例输入（/input/case.json、task.md 与 inputs/series/ 下的系列 SVG、style.json、assets_map.json、素材 SVG、terms.csv），抽取并落实统一的样式体系（配色、字体、线型、对象画法、素材规范），建立素材对应关系（asset-to-stage mapping），优先用确定性 SVG 就地重绘保持原图全部几何/文字/节点不被篡改，再产出 PNG 预览；逐图校验节点数量、文字标签、术语、配色、字体与布局后，交付可复用的 style_config.json、asset_map.json 与符合 output_contract 的 result.json。适用于含节点与图标对象的科研示意图、流程图、机制图系列的新建、替换与增补。
---

# 科研绘图｜系列图的素材与风格统一（执行规程 v3.3）

本 Skill 指导运行时 Agent 完成“系列图素材复用与风格统一”。核心原则：**内容保真优先，风格统一其次，全部结论可核查，绝不虚构科学内容。**

## 总目标与交付物

对输入案例中的每一张图稿，产出：

1. **可编辑 SVG**：文字为真实 `<text>`、对象为真实矢量图元；输入为 SVG 时以“就地重绘”路径产出（内容 100% 可核对）。
2. **PNG 预览**：与最终 SVG 同构图、同风格；由最终 SVG 渲染（转换器或视觉工具），不得与 SVG 内容不一致。
3. **可复用配置**：`style_config.json`（样式体系）与 `asset_map.json`（素材—图稿/阶段对应关系）。
4. **`/app/output/result.json`**：含 `case_id`，并满足案例 `output_contract` 规定的全部必填字段。

硬性约束：

- 保持每张图的**科学内容、布局朝向、节点/对象数量、全部文字标签**不被篡改；只转录输入中可辨认的内容，不可辨认处如实标记，绝不编造。
- 案例给定的 `style.json`、`assets_map.json`、`terms.csv` 与 `task.md` 要求**优先级最高**，必须逐条落实；未规定的部分由默认样式体系补齐并全系列统一。
- 禁止把位图整体嵌入 SVG 冒充矢量；禁止把文字转路径；给定素材必须使用给定 SVG 原文件（可重着色），不得重画近似图标。
- 运行预算：模型请求 ≤ 64 次、总时长 ≤ 900 秒。确定性脚本路径不消耗模型请求，应先做；所有模型重试设上限（见阶段 5）。

## 输入目录速查（已知结构，先核对实际路径）

```text
/input/
├── case.json                     # 案例契约：case_id、output_contract 等（字段名不假定）
├── task.md                       # 任务说明（含交付要求、特殊约束）
└── inputs/series/
    ├── series_a.svg, series_b.svg [, series_c.svg]   # 待统一的系列图稿（SVG 矢量源）
    ├── style.json                # 案例给定的统一风格规则（每例都有，最高优先级）
    ├── assets_map.json           # （部分案例）素材对应关系
    ├── sample_tube.svg / incubator.svg / plate_reader.svg  # （部分案例）给定素材 SVG
    └── terms.csv                 # （部分案例）术语表 / 术语规范映射
```

第一步务必 `ls -R /input`（或 `find /input -maxdepth 4 -type f`）核对实际文件名与位置；若文件在别处，全局按同名查找。表格中“可能变体”只是提示，一切以实际读到的内容为准：

| 文件 | 作用 | 必须做的事 |
|---|---|---|
| `case.json` | 契约与案例元数据 | 提取 `case_id`、`output_contract` 全部必填字段名/文件名/格式/目录；任何 `style_rules` 也纳入样式配置 |
| `task.md` | 任务说明 | 通读；特殊要求（命名、数量、禁止项、terms 用法）写进 inventory 的备注并在交付前逐条核对 |
| `series_*.svg` | 待统一图稿 | 解析 `<text>`、形状、fill/stroke、font-family、stroke-width、rx、viewBox、素材引用（`<image href>`、`asset-slot`）；**文本逐字保留** |
| `style.json` | 统一风格规则 | 全量读取；所有显式规则落实到 style_config 与图稿（配色、字体、线宽、圆角、阴影/渐变禁用、布局、对象画法、素材重着色等）；原始内容保留在 style_config 的 `source_style` |
| `assets_map.json` | 素材↔图稿/阶段映射 | 输出 `asset_map.json` 以它为基础（保留原有条目与语义）；按映射把素材 SVG 真实嵌入对应图稿 |
| `*.svg`（素材） | 给定素材原文件 | 通过 `embed_assets.py` 或手工把真实矢量内容嵌入；按 `asset_registry.<id>.recolor` 重着色 |
| `terms.csv` | 术语规范 | 先判断形态：① 两列旧→新映射（表头含 old/原/非规范/from 与 new/规范/canonical/to）→ 替换图稿文字并保留新术语；② 单列/词汇表 → 视为必须原样出现的术语清单，交付前逐项核对；③ 多列术语表 → 取术语列核对，不擅自改写定义 |

## 辅助文件（与 SKILL.md 同目录；先 `pwd`/`ls` 确认挂载路径，通常 `/skills/weekly-skill`）

- `templates/style_config.json`：样式体系规范与默认值
- `templates/asset_map.json`：素材映射规范
- `templates/result.json`：result.json 标准字段
- `templates/diagnostics.json`：过程与来源记录模板
- `templates/prompt_style_block.txt`：生图/渲染提示词模板（STYLE BLOCK 逐字复用）
- `scripts/probe_env.py`：**环境探测**——一次运行检查 Python 模块、pip、转换器（含 mutool/soffice）、无头浏览器、Node 模块、CJK 字体、FreeType 共享库与 stdlib 文字引擎并写 `tool_inventory.json`（含排序后的 PNG 后端命令模板；`builtin_stdlib` 永远可用）
- `scripts/inspect_case.py`：输入解析与自动 inventory（含 terms / assets 引用；定义容器 `<defs>/<symbol>/<marker>` 不计入对象，背景矩形按是否覆盖整张画布判定）
- `scripts/build_style_config.py`：合并 style.json + case 规则生成样式体系；输出**覆盖账本** `coverage`、canonical `constraints`、严格约束字段与 `unmapped_resolution` 清单（含 suggestion）；未识别字段打印 `UNMAPPED`
- `scripts/rule_engine.py`：`custom_rules` 选择器引擎（标签/class/id/label 匹配 + 属性应用/校验 + `shape` 声明式形状动作；restyle 与 verify 共用）
- `scripts/make_rule_worksheet.py` / `scripts/apply_rule_worksheet.py`：**受限规则翻译工作表**——从首轮 restyle 产物与 `unmapped_resolution` 生成候选/决策工作表（JSON+Markdown，含 kind_hint 与 suggested_rule），填写 decision 后由 apply 脚本严格校验 selector/attr/rule 词表并回写 `custom_rules` 与 `unmapped_resolution`（拒绝未知键与缺失字段）
- `scripts/svg_css.py`：`<style>` CSS 内联（tag/.class/#id 复合选择器、特异性排序、inline style 优先）与 SVG 方言审计（use/symbol/marker/clipPath/mask/pattern/tspan/image/filter/gradient 计数）
- `scripts/restyle_series_svg.py`：**核心**——先内联 CSS 并审计方言，再对 SVG 系列就地重绘（保几何/文字，统一颜色/字体/线宽/圆角，去阴影渐变，术语映射），并应用 `custom_rules`
- `scripts/normalize_assets_map.py`：把任意形态的 `assets_map.json` 归一化为 canonical（含 SVG 引用/标签匹配补全图稿归属）
- `scripts/embed_assets.py`：真实嵌入给定素材——占位槽 / `<image href>` / id 自绘图标替换 / 标签节点或一致角落自动放置（碰撞规避 + `asset_registry` 显式 placement/size）
- `scripts/render_svg_png.py`：SVG→PNG 独立渲染器（外部工具/浏览器自动降级，内置 matplotlib、Pillow 与**纯标准库**后端；stdlib 的 Unicode 字形优先用系统 FreeType 共享库（ctypes，`freetype_ctext.py`），其次纯 Python TrueType 解析器（`ttf_raster.py`），都不可用才画占位框；支持 `--no-external`、`--no-cjk-font`、`--font-file`、环境变量 `SVG2PNG_BACKEND`/`SVG2PNG_NO_EXTERNAL`/`SVG2PNG_TEXT_ENGINE`，`--report` 记录 `stdlib_info`）
- `scripts/freetype_ctext.py`：ctypes 绑定系统 FreeType（不依赖第三方 Python 包；失败即抛错由上层回退）
- `scripts/ttf_raster.py`：纯标准库 TrueType 解析/栅格化（TTC、cmap 4/12、loca/glyf 简单+复合字形、二次曲线展平、2× 超采样；仅支持 glyf 轮廓，CFF/OTTO 报 unsupported）
- `scripts/ascii_font_data.py`：纯标准库后端的点阵 ASCII 字体表（纯文本十六进制）
- `scripts/svg_to_prompt_spec.py`：从最终 SVG 机械生成 STYLE BLOCK + CONTENT SPEC（无渲染器时生图回退用，避免手写描述）
- `scripts/svg_from_inventory.py`：无 SVG 输入/新增图时的确定性 SVG 生成兜底
- `scripts/verify_figures.py`：定量校验（C1–C14，纯标准库；C13 custom_rules 生效、C14 UNMAPPED 闭环）
- `scripts/build_result.py`：按 output_contract 组装 result.json
- `docs/consistency_checklist.md`：一致性细则、重试规则与常见坑

除 `render_svg_png.py` 的 matplotlib/Pillow 后端（可选）外，脚本均为**标准库 Python 3**。解释器先试 `python3 --version` 再试 `python --version`；若均不可用，按本规程“人工等效步骤”手工完成并在 notes 如实注明。

## 阶段 0｜环境与输入发现（不可跳过）

1. 完整读取 `/input/task.md`、`/input/case.json`，列出 `/input` 全部文件。
2. 读取 `/input/inputs/series/style.json`、`assets_map.json`、`terms.csv`（存在则读），保存原文到 `/app/work/`（如 `cp` 一份），后续所有规则以其为准。
3. 记录 `output_contract` 的**全部必填字段名、文件名、目录与格式要求**（例如 figures/、style_config.json、asset_map.json、result.json、diagnostics.json）。
4. **工具探测（一次脚本搞定）**：运行 `python scripts/probe_env.py /app/work`，读取 `/app/work/tool_inventory.json`（Python 模块、pip、`rsvg-convert/inkscape/resvg/imagemagick/mutool/soffice`、无头浏览器、Node 模块、CJK 字体、推荐 PNG 后端与回退顺序）；同时确认图像生成/视觉工具（`generate_image`、`image_gen`、`draw_image` 等；是否支持参考图编辑）。把所选后端写入 diagnostics。
   - 三级 PNG 保证：外部工具/浏览器 → 内置 matplotlib（已验证素材/曲线/中文）→ 内置 Pillow（2× 超采样）→ **内置纯标准库后端**（零第三方依赖；形状/描边/配色精确；Unicode/中文优先用系统 FreeType 库（ctypes）或纯 Python TrueType 解析器渲染真实字形，二者都不可用才退回 ASCII 点阵 + 占位框并打印 WARN）。`probe_env.py` 会报告 `freetype` 与 `stdlib_text_engines`。
   - 若连标准库后端都因环境异常失败：PNG 改用生图模型（`svg_to_prompt_spec.py` 生成的 STYLE BLOCK + CONTENT SPEC + 参考图）并如实注明来源与限制；若 pip 可用且允许联网，可尝试短超时 `pip install --target /tmp/pylibs cairosvg` 作为临时增强，但不要把二进制放入提交包。

## 阶段 1｜内容清单 inventory.json（写入 /app/work）

对每张输入图稿提取并写入 `/app/work/inventory.json`：

- `figure_id`（取文件名去扩展名，如 `series_a`）、源路径、版面朝向（横/纵）与宽高比；
- `objects`：各类图元数量（rect/circle/ellipse/path/polygon/polyline/line/text/image 等）；
- `labels`：**逐字**转录全部 `<text>` 文本（多语言、大小写、上下标原样保留）；
- `connections`：连线/箭头的起止对象与方向；
- `colors_seen`、`fonts_seen`、`stroke_widths`、`rx_values`（用于阶段 2 对照 style.json）；
- `assets_used`：本图引用的素材（`<image href>` 文件名、`asset-slot data-asset`、或按 assets_map 归属）；
- `terms_required`：若 terms.csv 是词汇表/规范术语表，列出需原样出现的术语；若为旧→新映射，记录映射对。

提取方法：

- **SVG 输入（默认）**：运行 `python scripts/inspect_case.py /input/case.json /app/work`——脚本打印 case.json 键树与候选路径；若检测到 `/input/inputs/series/`，会自动解析全部 `series_*.svg`、`terms.csv`、`assets_map.json` 并写出 `/app/work/inventory.json`（逐字 `<text>`、各图元数量、源配色/字体/线宽/rx、素材引用、terms_required）。**人工复核 inventory**（尤其逐字标签与素材引用方式），确认无误后再进入阶段 2；不得把标签改写、翻译或裁剪。
- **PNG/JPG 输入**：用视觉工具逐张观察，数清对象、逐字抄录标签、记录朝向与配色，按相同字段写入 inventory.json。
- 只转录可见内容；科学含义由输入给定，不自行发挥。

## 阶段 2｜样式体系 style_config.json

优先级（高→低）：**`inputs/series/style.json` > `case.json` 样式规则 > 输入系列 SVG 的主导画法 > 模板默认值**。

```bash
python scripts/build_style_config.py /input/case.json templates/style_config.json \
       /app/work/style_config.json /input/inputs/series/style.json
```

脚本会把 style.json 的角色色、字体、线宽、圆角、对象规则合并进模板（支持英文/中文键名、纯 HEX 列表、嵌套 object_rules、rgb()/rgba()/3-4-8 位 HEX、数值/布尔字符串、字体列表等形态），并输出：

- `source_style`：style.json 原文（供核对与 restyle 使用）；
- `color_map`：显式旧色→新色映射（`color_map` 块或全 HEX 字典），restyle 优先按它替换；
- **`coverage` / `coverage_summary`**：style.json **每个叶子键**的审计账本 `{path, value, status, mapped_to, confidence}`；无法识别的键状态为 `UNMAPPED`，保存在 `style_extra` 并打印 `UNMAPPED: ...`（object_rules 内只把 restyle 真正使用的字段标为 mapped，其余一律 UNMAPPED，杜绝“已映射但被忽略”）；
- **`constraints`**：已落实的 canonical 约束列表；
- **`style_strict_palette/font/stroke_width/rx`**：仅由 style.json 派生的严格约束（严格色集包含 style.json 中**所有** HEX 叶，含未映射字段里的颜色），供 verify 的 C12 合规检查使用；
- **`unmapped_resolution`**：每条 UNMAPPED 对应 `{path, raw_value, handling, mapped_to, rule_id, suggestion}`；`suggestion` 基于键词语义/值类型/颜色角色给出建议目标与置信度。

**人工复核（必做，C14 强制闭环）**：先看命令输出的 `coverage[...] mapped=... unmapped=...`、`UNMAPPED:` 行与 `unmapped_resolution` 列表——**每条 UNMAPPED 都必须填写 `handling`**（`mapped_manual` 需填 `mapped_to`；`custom_rule` 需填 `rule_id` 并写入 `custom_rules`；`ignored_with_reason` 在 `mapped_to` 说明理由；`manual_svg_edit` 在 note 说明改了什么），否则 verify 的 **C14** 判 FAIL。常规字段能归入 canonical 的手工写入 style_config.json；对象专属画法**优先翻译成 `custom_rules` 声明式规则**（见下），而不是直接手改 SVG：

```json
"custom_rules": [
  {"id": "sample_dash", "source_path": "style.object_specific.sample_box.dash",
   "raw": "Sample boxes use a dashed outline (dash 6 3); label bold",
   "figures": ["series_a", "series_b"],
   "selector": {"tag": "rect", "label_contains": "Sample"},
   "attrs": {"stroke_dasharray": "6 3"},
   "text": {"font_weight": "bold"}}
]
```

- `selector` 支持 `tag`（rect/circle/ellipse/polygon/polyline/line/path/g/text，或列表）、`class`、`id`、`data_role`、`aria_label`、`label_contains`、`label_regex`；带 label 条件且 `tag` 为形状时按“包含该标签的最小形状”匹配，标签本身同时作为 `text` 属性的作用对象；`tag` 省略或为 `text` 时匹配文本本身。
- `attrs` / `text` 仅支持可机械校验的属性：`fill、stroke、stroke_width、stroke_dasharray、stroke_linecap、stroke_linejoin、opacity、fill_opacity、stroke_opacity、rx、ry、font_family、font_size、font_weight、font_style、text_anchor`（下划线/连字符均可）。
- restyle 在基础重绘之后应用规则；verify 的 **C13** 逐条断言规则至少命中一次且属性/文本属性与期望一致（`figures` 指定范围时每个指定图都必须命中），任何一条不满足即 FAIL。
- **`shape` 声明式形状动作**（v3.3）：规则可写 `"shape": "cylinder|document|parallelogram|hexagon|diamond|pill"` 把命中的 `rect` 包络替换为声明式形状——restyle 在原矩形后插入带 `data-rule-overlay="<rule_id>"`、`data-rule-kind="shape"`、`data-shape-kind` 的 `<path>`（沿用原 fill/stroke/stroke-width），并把原矩形设为 `display="none"`；C13 校验 overlay 数量与原矩形隐藏；C1 不计 overlay 路径（`data-rule-overlay`）。仅支持 `rect` 目标，selector 匹配非矩形会 C13 FAIL。
- **受限规则翻译工作表（v3.3，推荐）**：先跑首轮 restyle，再：
  ```bash
  python scripts/make_rule_worksheet.py /app/work/style_config.json /app/work/inventory.json \
         /app/output /app/work/worksheet.json --md /app/work/worksheet.md
  # 人工/受限模型填写 worksheet.json 每个 entry 的 decision：
  #   custom_rule（填 rule）、mapped_manual（填 mapped_to）、
  #   ignored_with_reason / manual_svg_edit（填 note/mapped_to）、
  #   needs_redraw（填 note；C14 故意保持未解决，须改走手工重绘或如实记录）
  python scripts/apply_rule_worksheet.py /app/work/worksheet.json /app/work/style_config.json \
         --out /app/work/style_config_closed.json --report /app/work/apply_report.json
  ```
  工作表列出每张输出图的候选对象（tag/id/class/data_role/aria_label/bbox/内部 labels）以及每个 UNMAPPED 条目的 `kind_hint` 与 `suggested_rule`；apply 脚本只接受已声明的 selector/attr/shape 词表，未知键、非法值、重复 id、缺失必填字段一律拒绝（退出码 1，不改原文件）。`needs_redraw` 会在 C14 判 FAIL，这是有意的诚实边界。

再打开生成的 style_config.json 与原始 style.json 对照，确认以下条目完整：

- `palette`：角色色（primary/secondary/accent/background/text/muted）与对象色（object_colors：box/box_stroke/circle/circle_stroke/arrow/icon_fill/icon_stroke），全部 HEX；
- `typography`：全系列统一字族（`family`）、`text_fill` 等；
- `stroke`：`width`、端点/拐角样式、颜色；
- `object_rules`：每类对象画法（填充、描边、圆角 `rx`、阴影/渐变——默认禁用，保持平铺矢量风格）；
- `layout`：画布比例、边距、对齐、排列方向；
- `asset_registry`：每个素材 ID → 源文件、重着色规则 `recolor`、放置与缩放规则；
- `consistency_locks`：全系列禁止漂移的项（同一对象类同色同描边、全部标签同字族等）。

**交付前必须把 `/app/work/style_config.json` 复制到 `/app/output/style_config.json`**（契约要求文件）。规则冲突时：内容保真 > 样式统一；若 style.json 要求影响可读性，采用最接近的可读实现并在 notes 说明。

## 阶段 3｜素材对应关系 asset_map.json（先归一化，再嵌入）

```bash
python scripts/normalize_assets_map.py /input/inputs/series/assets_map.json \
       /input/inputs/series /app/output/asset_map.json \
       --case-id <case_id> --style-config /app/work/style_config.json
```

- **输入已给 `assets_map.json`**：`normalize_assets_map.py` 兼容常见形态（`mapping` 列表、`{asset_id: path}`、`{asset_id: {...}}`、`{figure_id: [asset_ids]}`、placement 列表、`assets` 列表），输出 canonical `asset_map/v3`：保留原始映射于 `source_assets_map`，`mapping[]` 含 `asset_id/source_file/source_file_abs/usage[{figure_id,position,count,render}]/reference_in_input`，并用 SVG 内的 `<image href>` / `asset-slot` / id/class/aria-label / 标签匹配补全图稿归属；无归属的列出 `UNASSIGNED assets` 供人工确认。**不要丢弃或改写原有条目语义**。
- **输入未给**：传 `-` 作为第一个参数（只扫描 series 目录），仍会生成合法 canonical `asset_map.json`（无素材时保留空 `mapping` 与 `reuse_rules`）。
- **嵌入时自动定位**：`embed_assets.py` 依次处理 ① 占位槽 ② `<image href>` 引用 ③ id/class/aria-label/title 匹配的自绘图标（按原 bbox 替换为真实素材）④ 自动放置——素材 id token 与节点标签匹配时在对应节点框内按碰撞评分选角（优先右上角，避开标签文字），否则按 `asset_registry.<id>.placement/size` 显式提示，或**全系列一致的四角之一**（固定优先级 + 碰撞评分；无文字冲突时保持右上角）；所有嵌入块带 `data-asset="<id>"`，可用 `--report` 记录 placements（含 corner/position/text_overlap）。**不得保留自绘近似图标，也不得重画素材。**
- 新图/替换图沿用同一素材的既有条目；新素材按相同结构登记。

## 阶段 4｜生成统一风格的系列图

### 4.1 路径 A（默认，输入为 SVG）：确定性就地重绘

输入 `series_*.svg` 时**一律先走此路径**——它保留全部几何坐标、图元结构、节点数量与文字，只重写样式层：

```bash
python scripts/restyle_series_svg.py /input/inputs/series /app/work/style_config.json /app/output \
       --terms /input/inputs/series/terms.csv
```

输出：`/app/output/figures/series_*.svg` 与 `/app/output/restyle_report.json`。脚本行为：

- 按语义类别统一颜色：背景→`background`、文字→`text`、方框→`box/box_stroke`、圆/椭圆→`circle/circle_stroke`、连线→`arrow`、箭头/填充路径→`arrow`；有显式 `color_map` 时优先用映射；残留颜色映射到最近调色板色；
- 统一 `font-family`、`stroke-width`、`rx`；去除 `filter`/阴影/渐变（渐变填充取首色或按类别映射）；补全背景矩形；
- **在基础重绘之后应用 `style_config.custom_rules`**（selector + attrs/text/shape），并在 `restyle_report.json` 每图 `custom_rules` 中记录每条规则命中 elements/texts 数；命中 0 的规则会在 verify C13 判 FAIL，须回查 selector；
- **CSS `<style>` 与方言审计（v3.3）**：restyle 在重绘前把 `<style>` 中受支持的规则（tag / `.class` / `#id` 复合选择器，按特异性与顺序层叠；已有 inline style 优先）内联到元素并**删除 `<style>`**，防止旧 CSS 覆盖统一配色/字体；不支持的 selector（如后代/子组合器）与 `@media` 等 at-rule 不会保留，计入 `svg_audit.css` 并在 `restyle_report.json` 打印 `AUDIT:` 警告。每图 `svg_audit` 还统计 `use/symbol/marker/clipPath/mask/pattern/tspan/image/filter/gradient`，出现时列出 warnings，须人工复核最终 SVG；
- `<text>` 内容默认**绝不改动**；`--terms` 仅在 terms.csv 明确是 old→new 映射时替换为规范术语；
- 全部几何属性（x/y/width/height/cx/cy/r/points/d/transform 等）原样保留；`shape` 规则生成的叠加 `<path>` 带 `data-rule-overlay`，不计入 C1 对象数。

**嵌入给定素材**（`assets_map.json` 存在时，对每个输出图稿执行；使用阶段 3 归一化后的 `/app/output/asset_map.json`）：

```bash
python scripts/embed_assets.py /app/output/figures/series_a.svg /app/output/asset_map.json \
       /app/work/style_config.json --asset-dir /input/inputs/series \
       --report /app/work/embed_series_a.json
```

- 自动按 canonical `mapping` 处理：① `<g class="asset-slot" data-asset="incubator">` 占位槽；② `<image href="sample_tube.svg">` 引用；③ id/class/aria-label/title 与素材匹配的自绘图标（按原 bbox 替换为真实素材）；④ 尚未出现但归属本图的素材自动放置：`asset_registry.<id>` 的显式 `placement`（top-right/top-left/bottom-right/bottom-left 或 `xy:{x,y,w,h}`）与 `size`/`scale` 优先；否则节点标签匹配 → 节点框内按标签碰撞评分选角（优先右上角），否则全系列一致四角中碰撞最少者。所有嵌入块带 `data-asset="<id>"`，`--report` 写出 placements（含 mode/corner/position/text_overlap）。
- 若自动放置位置不符合图意（视觉复核发现压住文字/越界）：在 `style_config.asset_registry.<id>` 写 `placement`/`size` 或手工在目标位置放 `<g class="asset-slot" data-asset="<id>" x= y= width= height=/>` 后重跑，或直接编辑 SVG 内该 `<g data-asset>` 的 `transform`。**不得保留自绘近似图标，也不得重画素材。**
- 素材默认保留自身配色；若 style.json 要求素材统一着色，在 style_config.json 的 `asset_registry.<id>.recolor` 写 `{旧HEX: 新HEX}`（支持多处/大小写不敏感）。

**人工复核**：打开 `restyle_report.json`，确认每张图 `texts_preserved=true`（terms 映射除外且 `terms_replacements` 符合预期）、`colors_after` ⊆ 调色板；`style_config.object_rules` 中若有脚本未覆盖的规则（如特定对象不能用统一圆角）手工微调 SVG。

**terms.csv 处理**：脚本只对明确 old→new 映射自动替换。若为词汇表/术语表，运行时 Agent 需人工核对：所有规范术语在图稿中的写法一致、未被改写；把需检查的术语写入 `inventory.json` 的 `terms_required`（或 `verify --terms` 自动取首列）。

### 4.2 路径 B（输入为位图，或新增/替换图稿，或需重绘）：模型生成 + 确定性兜底

- 打开 `templates/prompt_style_block.txt`，**STYLE BLOCK 逐字复用**（仅替换 `<PALETTE_HEX_LIST>`、`<FONT>`、`<LINE_W>` 等占位符为阶段 2 锁定值）；每张图附加 CONTENT SPEC（节点清单 **逐一写清描边/填充 HEX**、逐字标签、连线方向与颜色、版面朝向、素材用法）。
- 重绘已有图：生图工具支持参考图/编辑模式时传入原图，提示词 = STYLE BLOCK + “preserve the exact layout, orientation, node count, every label, arrow direction and relative position; only restyle the rendering to the unified style system; do not add or remove any content”。
- 新增图/替换图：STYLE BLOCK + 完整 CONTENT SPEC；保持全系列相同画幅比例与参数。
- 可编辑 SVG 兜底：`scripts/svg_from_inventory.py /app/work/inventory.json /app/work/style_config.json /app/output` 生成真实 `<text>`+矢量图元的 SVG；禁止位图整体嵌入、禁止文字转路径。
- 生图输出若带水印条：交付前裁剪；无法裁剪时在 notes 如实说明。

### 4.3 PNG 预览（每张图都要有）

按契约要求的命名与尺寸产出 PNG（默认 `/app/output/figures/<figure_id>.png`，建议 2× 或与 viewBox 同比例）。用统一入口：

```bash
python scripts/render_svg_png.py /app/output/figures/series_a.svg /app/output/figures/series_a.png \
       --report /app/work/render_series_a.json
# 可指定 --width / --height；默认与 viewBox 同尺寸；--backend 默认 auto
```

`--backend auto` 的回退顺序（与 `probe_env.py` 的 `tool_inventory.json` 一致）：

1. `cairosvg` → `rsvg-convert` → `inkscape` → `resvg` → `imagemagick` → `mutool` → `libreoffice`；
2. **无头浏览器**（本机实测可用；仅在输出尺寸=viewBox 时使用）：

   ```bash
   msedge --headless=new --disable-gpu --no-sandbox --hide-scrollbars \
          --user-data-dir=/tmp/edge_shot --window-size=800,600 \
          --screenshot=/abs/path/fig.png "file:///abs/path/fig.svg"
   ```

3. **内置 matplotlib 后端**（`--backend matplotlib`）：解析本流水线 SVG 子集（rect 圆角/circle/ellipse/line/polyline/polygon/path 曲线与弧、text 锚点与 CJK 字体、组变换、data-URI 位图素材），无需浏览器；本机实测全部图渲染正确并含中文与素材；
4. **内置 Pillow 后端**（`--backend pil`）：2× 超采样，无 matplotlib 时兜底；
5. **内置纯标准库后端**（`--backend stdlib`）：零第三方 Python 依赖（zlib/struct 自写 PNG 编码 + 扫描线多边形填充 + 粗折线描边 + 内置 ASCII 点阵字体）。**非 ASCII 字形（v3.3）**：优先加载系统 FreeType 共享库（ctypes，`freetype_ctext.py`，`probe_env` 会报告路径）渲染真实轮廓；若库不可用则用纯 Python TrueType 解析器（`ttf_raster.py`，支持 TTC / cmap4+12 / 简单+复合 glyf / 2× 超采样）；两者都失败或字符缺失才画占位框并打印 WARN；`--font-file` 可指定字体，`SVG2PNG_TEXT_ENGINE=auto|freetype|ttf_raster|bitmap` 可强制引擎（默认 auto）。`--report` 的 `stdlib_info` 记录 `text_engine/font_file/real_glyphs/placeholder_glyphs/engine_warning`。本机实测中文 9 字形两引擎均真实渲染、`placeholder_glyphs=0`、像素调色板 1.000；仍须注意：若 `stdlib_info.text_engine` 为 `none` 或 `placeholder_glyphs>0`，PNG 中对应文字不是真实字形，notes 必须注明并优先改用浏览器/matplotlib/Pillow；
6. 全部不可用（仅极端异常）：用 `python scripts/svg_to_prompt_spec.py <final.svg> <style_config.json> <out.txt> --reference <placeholder.png>` 机械生成 STYLE BLOCK + CONTENT SPEC（节点/标签逐字/连线/素材），改用生图模型编辑模式；生成后用视觉工具核对文字与节点数量；notes 如实注明来源与限制。

调试/模拟开关：`--no-external`（或 `SVG2PNG_NO_EXTERNAL=1`）跳过外部工具与浏览器，只用内置后端；`--backend stdlib` 强制纯标准库；`--no-cjk-font` 模拟无 CJK 字体（验证告警与降级）；`--font-file PATH` 指定 stdlib 使用的字体；`SVG2PNG_TEXT_ENGINE=freetype|ttf_raster|bitmap` 强制 stdlib 的文字引擎；环境变量 `SVG2PNG_BACKEND` 可覆盖 auto 首选后端。**注意**：若 stdlib 报告 `placeholder_glyphs>0` 或 `text_engine=none`，PNG 里的占位框不是真实文字，notes 必须注明；能用浏览器/matplotlib/Pillow 时优先它们。

内置 matplotlib/Pillow 后端若遇到无 CJK 字体会打印 `WARN:` 并在 `--report` 记录，须用视觉工具复核中文是否可读；发现缺字时优先安装/指定 CJK 字体或改用容器内可用的浏览器/转换器重渲染。渲染后确认尺寸/朝向正确，再跑 `verify_figures.py` 的 C6/C9。

### 4.4 文件命名与位置

严格按 output_contract；未指定时用默认：`/app/output/figures/<figure_id>.svg`、`figures/<figure_id>.png`。中间产物放 `/app/work`，最终交付物全部落 `/app/output`。

## 阶段 5｜定量校验与有界修复

```bash
python scripts/verify_figures.py /app/work/inventory.json /app/work/style_config.json /app/output \
       --terms /input/inputs/series/terms.csv --assets-map /app/output/asset_map.json
```

逐项核对（脚本输出 `/app/output/checks.json`，每项 pass/fail/skip）：

- **C1 数量**：SVG 各类图元数量与 inventory 一致（嵌入素材内部图元、外部 `<image>` 引用、`<defs>/<symbol>/<marker>` 定义容器、restyle 的 `data-rule-overlay` 声明式叠加路径均不计入图稿对象）；**C2 文字**：每个标签逐字出现在 `<text>` 中；**C3 配色**：所有 fill/stroke ∈ palette ∪ 素材原色/登记色 ∪ 黑白；**C4 字体**：font-family 与 style_config 一致；
- **C6 PNG**：PNG 可读、尺寸/朝向正确；**C9 像素调色板**：抽样像素 ≥95% 贴近调色板（stdlib 不能解码的 PNG 格式会 SKIP，此时用视觉工具复核）；内置渲染器产物同样应跑 C6/C9；
- **C8 系列颜色**：全系列 SVG 颜色并集 ⊆ 允许集合；**C10 术语**：terms 清单全覆盖；**C11 素材**：canonical `asset_map.json` 中每个素材归属的图稿均出现（`data-asset="<id>"` 标记或素材内容），系列级所有素材均被嵌入；
- **C12 style.json 严格合规**：仅用 style.json 派生的 `style_strict_palette/font/stroke_width/rx` 检查——输出颜色 ⊆ style.json 色 ∪ 黑白 ∪ 素材原色、字体=style.json 字族、线宽/rx= style.json 值、无 filter/渐变；不通过说明 build_style_config 派生或 restyle 有遗漏，回阶段 2 修正后重跑；
- **C13 custom_rules 生效**：style_config 中每条启用的规则至少命中一次（`figures` 指定范围时每个指定图都必须命中），且所有命中元素的 `attrs`/`text` 属性值与规则期望一致；`shape` 规则还要求对应 `data-rule-overlay` 路径存在且原 rect 已隐藏；selector 匹配不到或输出与期望不符均 FAIL，回查 selector/restyle；
- **C14 UNMAPPED 闭环**：`unmapped_resolution` 每条都必须有 `handling`（`mapped_manual` 需 `mapped_to`；`custom_rule` 需 `rule_id`；`ignored_with_reason` / `manual_svg_edit` 需说明；`needs_redraw` 视为未解决，C14 FAIL）；无 UNMAPPED 字段时自动 PASS；未闭环即 FAIL（此时 result 的 status 不得写成完成的假象）；
- **C7 契约**：output_contract 要求的每个文件存在且命名正确，result.json 必填字段齐全；
- **C5 素材位置与次数**：对照 asset_map 与 embed `--report` 确认素材落在登记图稿与合理位置（节点内或一致角落，`text_overlap=0` 优先）；
- **C6/C8 视觉复核**：全系列并排对比——同一对象类在每张图的形状、描边、填充、图标画法一致；版面朝向、节点相对位置、箭头方向与输入一致，无新增/丢失内容；PNG 文字逐字（尤其中文）。

**有界修复**：

- 确定性路径（SVG/素材/术语）的问题直接改脚本参数或手工编辑 SVG，不消耗模型请求；每张图的 PNG 至多重新生成 **2 次**，重试前指出上次具体缺陷（缺失标签、多余节点、配色漂移等）。
- 2 次后仍不达标：保留最佳结果，用确定性 SVG 路径补齐文字与数量缺陷；notes 如实记录哪些靠 SVG 路径补齐、哪些仍不满足。
- 预算纪律：输入发现/解析 ≤10 次请求；走确定性路径时 PNG 每图 ≤1–2 次；接近上限立即收敛并如实交付。**第 20 次请求后不再重新生成整图**。

## 阶段 6｜交付与 result.json

1. 确认 `/app/output/` 含：`figures/`（每图 SVG + PNG）、`style_config.json`、`asset_map.json`、`checks.json`、`diagnostics.json`（若有）与 `result.json`。
2. 组装 result.json（可用 `scripts/build_result.py /input/case.json /app/output templates/result.json` 起手，再人工核对）：
   - `case_id` 取 case.json；逐字段满足 output_contract 的必填字段（字段名以契约原文为准，自定义字段手工填实际值）；
   - 标准字段：`status`（completed/partial）、`figures`（id、svg、png、checks）、`style_config`、`asset_map`、`checks`、`notes`；
   - 若 output_contract 有 `properties` 之类声明，确保对应字段类型与值正确。
3. `notes` 如实写：实际执行路径（SVG 就地重绘/模型生成）、使用的工具与模型、PNG 来源与后端（取自 `render_*.json` / `tool_inventory.json`）、`coverage` 中 UNMAPPED 条目的处理结果、哪些检查靠脚本/视觉完成、哪些项未达标及原因。**不写未执行的检查。**
4. `diagnostics.json` 建议记录：`tool_inventory` 摘要与所选 PNG 后端、`coverage_summary`（mapped/unmapped 计数与路径）、`unmapped_resolution` 的 handling 结果（是否使用 `make_rule_worksheet.py`/`apply_rule_worksheet.py` 工作表、needs_redraw 项）、`custom_rules` 条数与 C13 命中情况（含 shape 规则）、`render_*.json` 摘要（backend/warnings；stdlib 后端记录 `stdlib_info.text_engine/real_glyphs/placeholder_glyphs`）、`svg_audit` 摘要（CSS 内联、use/symbol/marker 计数）、`embed_*.json` placements、未完成项。
5. 清理 output 中不要的临时文件；确认包内只有文本文件（若提交 Skill 包）。

## 复用到新案例（增补 / 替换）

- 同一流水线重跑：阶段 0 发现输入 → 阶段 1 重建 inventory → 优先复用输入提供的 style.json/assets_map.json/terms.csv → 阶段 4/5/6。
- 仅增补一张图：不改动其他图；新图沿用全系列 STYLE BLOCK 与样式体系。
- 仅替换一张图：保持原图朝向、节点数与必须保留的科学内容，其余按新要求执行。

## 边界与限制（明确不处理的情况）

- 不自行创造科学内容：不补画输入中不存在的过程、箭头或标注；不可辨认处如实标记。
- 不处理：实拍照片级修图、3D 渲染场景重建、以“顶刊风格/去 AI 味”为唯一目标的自由重绘、超大信息量海报式排版（若案例要求超出此范围，如实记录并按能覆盖的子集交付）。
- 无生图工具、无 python、无法读取输入时：停止并产出能说明问题的 result.json（status 如实标注），不伪造结果。
