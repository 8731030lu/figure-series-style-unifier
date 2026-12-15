---
name: figure-series-style-unifier
description: 指导 AI 对一组科研插图做素材复用与风格统一。读取案例输入（case.json + task.md）中的图稿、对象说明、可用素材、参考图与样式要求，抽取统一的样式体系（配色、字体、线型、对象画法、图标规范），建立素材对应关系（asset-to-stage mapping），调用生图模型按统一提示词模板逐图生成风格一致的系列图稿（可编辑 SVG + PNG 预览），并逐图校验节点数量、文字标签、配色与布局是否保持；最后交付可复用的 style_config.json、asset_map.json 与符合 output_contract 的 result.json。适用于含节点与图标对象的科研示意图、流程图、机制图系列的新建、替换与增补。
---

# 科研绘图｜系列图的素材与风格统一（执行规程）

本 Skill 指导运行时 Agent 完成"系列图素材复用与风格统一"。核心原则：**内容保真优先，风格统一其次，全部结论可核查，绝不虚构科学内容。**

## 总目标与交付物

对输入案例中的每一张图稿，产出：

1. 风格统一后的系列图稿：每张图同时交付**可编辑 SVG**（文字为真实 `<text>` 元素、数据对象为真实矢量图元）与 **PNG 预览**（以案例 output_contract 要求为准）；
2. 可继续复用的 **style_config.json**（样式配置）与 **asset_map.json**（素材对应关系）；
3. `/app/output/result.json`：包含 `case_id`，并满足案例 `output_contract` 规定的全部必填字段。

硬性约束：

- 保持每张图的**科学内容、布局朝向与节点/对象数量**不被篡改；只转录输入中可辨认的内容，不可辨认处如实标记，绝不编造。
- 遵守案例给定的素材对应关系与样式规则；案例未规定的部分由本 Skill 的默认样式体系补齐，并**全系列统一**。
- 运行预算：模型请求 ≤ 64 次、总时长 ≤ 900 秒。所有修复重试必须设上限（见"阶段 5"）。
- 诚实性：result.json 与所有记录只写实际执行过的操作与实测结果。

## 辅助文件（与本 SKILL.md 同目录，运行时先确认实际挂载路径）

Skill 被平台挂载后，辅助文件与 SKILL.md 在同一目录（通常为 `/skills/weekly-skill`，提交源位于 `/app/submission`）。**第一步用 `pwd` / `ls` 确认本文件实际所在目录**，后续相对路径均以此目录为基准：

- `templates/style_config.json`：样式体系规范（含默认值）
- `templates/asset_map.json`：素材映射规范
- `templates/result.json`：result.json 标准字段模板
- `templates/prompt_style_block.txt`：生成提示词模板（STYLE BLOCK 必须逐字复用）
- `scripts/inspect_case.py`：案例输入解析与清单生成（仅标准库）
- `scripts/build_style_config.py`：合并案例样式规则生成样式体系
- `scripts/verify_figures.py`：SVG/PNG 与交付物的定量校验（仅标准库）
- `scripts/build_result.py`：按 output_contract 组装 result.json
- `docs/consistency_checklist.md`：一致性判定细则与重试规则

脚本均为**标准库 Python 3** 编写的辅助工具。运行前先确认解释器可用（先试 `python3 --version`，再试 `python --version`）；若均不可用，按本规程中"人工等效步骤"逐条手工执行相同检查，并在 result.json 的 notes 中如实注明。

## 阶段 0｜环境与输入发现（不可跳过）

1. 完整读取 `/input/task.md` 与 `/input/case.json`；列出 `/input` 目录全部文件（含子目录）。
2. 若存在 `environment/resources.yaml` 或 `/app` 下的环境说明，读它，弄清可用工具与生图模型入口。
3. **生图工具发现**：列出当前可用工具。生图工具名可能为 `generate_image`、`image_gen`、`draw_image` 等；确认其能力：是否支持参考图/编辑模式（reference/edit）、是否支持直接输出 SVG 文本、输出图片格式与宽高比参数。
4. 解析 case.json：字段名不假定（中英文都可能出现）。用 `scripts/inspect_case.py /input/case.json /app/work`（或人工等效方式）归纳出以下**规范概念**的对应字段，缺项填空并记录：

| 规范概念 | 常见字段名（示例） |
|---|---|
| 案例 ID | case_id / id |
| 图稿列表 | figures / panels / stages / 图稿 / 图组 |
| 每张图：待统一/替换/新增 | replace / add / new / modify / action |
| 素材 | assets / materials / 素材 / icons / 图标 |
| 素材对应关系 | asset_mapping / mapping / 对应关系 |
| 样式要求 | style / style_rules / palette / font / 参考样式 |
| 参考图 | reference / 参考图 / style_ref |
| 输出契约 | output_contract / outputs / required_outputs / 交付要求 |

5. 记录 output_contract 的**全部必填字段名与文件命名要求**（文件名、目录、格式），后续交付严格按此执行。

## 阶段 1｜建立内容清单 inventory.json（写入 /app/work）

对每张输入图稿，逐张提取并写入 `/app/work/inventory.json`：

- `figure_id`、源文件路径、角色（已有/替换/新增）、版面朝向（横向/纵向）、宽高比；
- `node_count`：节点/对象总数（按类别细分：方框、圆、图标、箭头等）；
- `labels`：**逐字**转录全部文字（多语言原样保留，区分大小写）；若某处文字不可辨认，记为 `"<unreadable@figX-Y>"`，全系列使用同一占位符，不得猜测；
- `connections`：箭头/连线的起点→终点、方向、有无箭头；
- `assets_used`：本图用到的素材 ID 及出现次数；
- `colors_seen`、`fonts_seen`：输入图中观察到的配色与字体（用于阶段 2）。

提取方法：

- 输入图为 **SVG**：直接读取文件，抽取 `<text>` 内容、形状图元类别与数量、fill/stroke 颜色、font-family。可用 `python3` 脚本辅助解析。
- 输入图为 **PNG/JPG 位图**：用可用的图像读取/视觉工具逐张观察，数清节点与对象、逐字抄录标签、记录朝向与配色。
- 只转录**可见内容**。科学含义由输入给定，不自行发挥。

## 阶段 2｜建立统一样式体系 style_config.json

样式体系决定全系列图的画法、配色、字体。写入 `/app/work/style_config.json`（模板见 `templates/style_config.json`），完成后复制到 `/app/output/`。

取值优先级（高→低）：

1. 案例给定的样式规则 / 参考图样式（**必须遵守**）；
2. 系列已有图稿中占主导的画法与配色；
3. 模板默认值。

必须包含并锁定以下条目：

- `palette`：角色色（主色/辅色/强调色/背景色/文字色）+ 每类对象的颜色，全部用 **HEX 值**；对象类颜色与素材颜色成对登记；
- `typography`：字族、标题/标签/注释字号、字重；全系列同一字族；
- `stroke`：线宽、端点与拐角样式（round）、描边颜色；
- `object_rules`：每类对象（框、圆、箭头、图标载体等）的画法规则：形状、填充、描边、圆角、阴影（默认禁用阴影/渐变/3D 效果，保持平铺矢量风格）；
- `layout`：画布比例、边距、对齐方式、排列方向；
- `asset_registry`：每个素材 ID → 源文件、渲染规则（描边色、底色、放置方式、缩放规则）；
- `consistency_locks`：列出"全系列禁止逐图漂移"的锁项（如"同一对象类全系列同一填充色""所有标签同一字号"）。

规则冲突时：**内容保真 > 样式统一**。若案例样式要求会破坏文字可读性，采用最接近的可读实现并在 result.json notes 说明。

## 阶段 3｜建立素材对应关系 asset_map.json

- 以案例给定的映射为准；案例未给出的，按"同一素材在每张图的位置与画法一致"原则建立。
- 每条记录：素材 ID → 所属图稿 ID、所在位置（面板/阶段/槽位）、出现次数、渲染方式、源文件。
- 模板见 `templates/asset_map.json`。写入 `/app/work/asset_map.json`，完成校验后复制到 `/app/output/`。
- **增补/替换图稿**时：新图沿用同一素材的既有映射条目；新素材按相同结构登记；已有条目不改动（除非案例要求）。

## 阶段 4｜生成统一风格的系列图

### 4.1 统一提示词（核心规则）

- 打开 `templates/prompt_style_block.txt`。其中的 **STYLE BLOCK 必须逐字原样复制**进该系列**每一张图**的生成提示词，只允许替换其中的 `<PALETTE_HEX_LIST>`、`<FONT>`、`<LINE_W>` 等占位符为阶段 2 锁定的值——替换后全系列保持**完全相同**的 STYLE BLOCK 文本。
- 每张图再附加 **CONTENT SPEC**（来自 inventory）：节点清单（**每个节点明确写出描边色与填充色的 HEX 值**，保证同一对象类跨图渲染一致）、逐字标签、连线方向与颜色、版面朝向、素材用法。
- 全系列使用相同的画幅比例设置、相同的画质参数；不逐图更换模型或风格参数。
- 若生图工具输出自带水印条：交付前用环境可用的图像处理能力裁掉水印区域；无法裁除时在 result.json notes 如实说明。

### 4.2 三种生成场景

- **重绘已有图（restyle）**：若生图工具支持参考图/编辑模式，把原图作为参考图传入，提示词 = STYLE BLOCK + "preserve the exact layout, orientation, node count, every label, arrow direction and relative position; only restyle the rendering to the unified style system; do not add or remove any content"。不支持参考图时，用 CONTENT SPEC 从零生成，随后用校验兜底。
- **新增图（new）**：提示词 = STYLE BLOCK + 完整 CONTENT SPEC。
- **替换图（replace）**：先按"重绘已有图"处理被替换图位，再按"新增图"处理替换内容；保持两者版面朝向与画幅一致。

### 4.3 可编辑 SVG（必交，每张图一份）

生图模型输出 PNG 后，**必须**为每张图产出可编辑 SVG：

- 若工具/模型可直接输出 SVG 代码：取用，并规范化（补全 `xmlns` 与 `viewBox`，文字必须是真实 `<text>`，图形必须是真实矢量图元）。
- 否则：**按 inventory 用脚本/手工写 SVG**——以阶段 2 样式体系精确着色、排布节点与文字。这是确定性路径，文字与配色必然准确。
- 禁止把位图整体嵌进 SVG 冒充矢量；禁止把文字转路径（outline）冒充可编辑文本。

### 4.4 PNG 预览

优先使用生图模型生成的 PNG（与 SVG 同尺寸/同构图）；若无生图工具或工具不可用，用环境中可用的转换器（如 rsvg-convert、inkscape、cairosvg）把 SVG 导出为 PNG，并在 result.json notes 如实说明 PNG 来源。

### 4.5 文件命名与位置

- 严格按 output_contract 的命名与目录要求；未指定时用默认：`/app/output/figures/<figure_id>.svg` 与 `figures/<figure_id>.png`。
- 生成过程中间产物放 `/app/work`，最终交付物全部落 `/app/output`。

## 阶段 5｜定量校验与有界修复

对每张图执行校验（优先 `python3 scripts/verify_figures.py <inventory> <style_config> <output_dir>`；无 python 则人工逐条执行）：

- **C1 数量**：SVG 中各对象类数量与 inventory 一致（节点数不变）；
- **C2 文字**：inventory 中每个标签逐字出现在 SVG `<text>` 中（不增不改）；
- **C3 配色**：SVG 中所有 fill/stroke 颜色 ∈ palette ∪ 已登记素材颜色（允许多空或黑白）；
- **C4 字体**：SVG 的 font-family 与 style_config 一致；
- **C5 素材**：每个素材只出现在 asset_map 登记的位置，出现次数吻合；
- **C6 朝向与构图**：PNG 用视觉工具复核：版面朝向、节点相对位置、箭头方向与原图一致；无新增/丢失内容；
- **C8 系列级一致性**（视觉复核，全系列对比）：同一对象类在所有图中渲染一致（形状、描边色、填充色、图标画法）；任一图出现漂移即按 4.1 的"逐节点颜色"强化提示词重生成该图；
- **C7 契约**：output_contract 要求的每个文件存在、命名正确；result.json 必填字段齐全。

修复策略（有界）：

- 每张图最多重新生成 **2 次**；每次重试前在提示词中**具体指出**上次的缺陷（如"标签 XX 缺失""节点多了一个"）。
- 2 次后仍不达标：保留最佳结果，按"内容优先"原则用 SVG 确定性路径补齐文字与数量缺陷，并在 result.json notes 记录哪些条目靠 SVG 路径补齐、哪些仍不满足。
- 全局请求预算纪律：发现/解析 ≤ 10 次请求；每图生成 ≤ 3 次；校验与修复合计 ≤ 15 次；剩余留给必要调整。接近上限时立即收敛并如实交付。

## 阶段 6｜交付与 result.json

1. 将 `/app/work/` 中的 style_config.json、asset_map.json 与全部图稿复制到 `/app/output/` 的契约位置。
2. 组装 `/app/output/result.json`（模板 `templates/result.json`，可用 `scripts/build_result.py <case.json> <output_dir>` 起手，再人工核对）：
   - 必须包含 `case_id`（取案例输入中的 ID）；
   - 逐字段满足 output_contract 的必填字段（字段名以契约原文为准）；
   - 标准字段建议包含：`status`（completed/partial）、`figures`（文件名、格式、尺寸、来源）、`style_config`、`asset_map`、`checks`（阶段 5 各项结果）、`notes`。
3. 如实填写 `notes`：实际用的生图工具与模型、PNG 来源、哪些检查靠脚本/视觉完成、哪些项未达标及原因。**不写未执行的检查。**

## 复用到新案例（增补 / 替换）

- 新案例 = 同一流水线重跑：阶段 0 重新发现输入 → 阶段 1 重建 inventory → 复用已有 style_config.json 与 asset_map.json（若输入提供了，先于重建）→ 阶段 4/5/6。
- 仅增补一张图：不改动其他图；新图沿用全系列 STYLE BLOCK 与样式体系。
- 仅替换一张图：保持原图的朝向、节点数与必须保留的科学内容，其余按新要求执行。

## 边界与限制（明确不处理的情况）

- 不自行创造科学内容：不补画输入中不存在的过程、箭头或标注；不可辨认处如实标记。
- 不处理：实拍照片级修图、3D 渲染场景重建、以"顶刊风格/去 AI 味"为唯一目标的自由重绘、超大信息量海报式排版（若案例要求超出此范围，如实记录并按能覆盖的子集交付）。
- 无生图工具、无 python、无法读取输入时：停止并产出能说明问题的 result.json（status 如实标注），不伪造结果。
