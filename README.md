# figure-series-style-unifier (v3.3) — 使用说明

## 用途

面向「科研绘图·系列图的素材与风格统一」任务的可复用 Skill（v3.3）。在 v3.2 的覆盖账本/C13/C14/素材归一化/自动放置基础上，v3.3 补齐三处 P0 短板并扩展动作层与文字兜底：

1. **受限规则翻译工作表**：新增 `make_rule_worksheet.py` + `apply_rule_worksheet.py`。首轮 restyle 后，工作表从输出 SVG 与 `unmapped_resolution` 生成候选对象（tag/id/class/data_role/aria_label/bbox/内部 labels）、`kind_hint`（expressible/documentation/needs_redraw/asset_substitution/needs_review）与 `suggested_rule` 骨架（JSON + Markdown）；填写 `decision`（custom_rule/mapped_manual/ignored_with_reason/manual_svg_edit/needs_redraw）后由 apply 严格校验 selector/attr/shape 词表、唯一 id、必填字段并回写 `custom_rules` 与 `unmapped_resolution`；未知键/非法值/缺失字段退出码 1 且不改原文件。`needs_redraw` 在 C14 保持未解决（有意边界）。
2. **stdlib 后端真实 Unicode/CJK 字形**：新增 `freetype_ctext.py`（ctypes 绑定系统 FreeType 共享库，无第三方 Python 依赖）与 `ttf_raster.py`（纯 Python TrueType 解析：TTC、cmap 4/12、loca/glyf 简单+复合字形、二次曲线展平、2× 超采样）。`render_svg_png.py --backend stdlib` 自动选择 freetype → ttf_raster → 占位框；支持 `--font-file`、`SVG2PNG_TEXT_ENGINE`，`--report` 记录 `stdlib_info`（text_engine/font_file/real_glyphs/placeholder_glyphs/engine_warning）。本机中文测试两引擎均 9/9 真字形、0 占位框、像素调色板 1.000。
3. **SVG `<style>` CSS 内联与方言审计**：`svg_css.py` 解析 tag/`.class`/`#id` 复合选择器（逗号列表、特异性与顺序层叠、inline style 优先），把 `fill/stroke/stroke-width/font-*` 等内联到元素并移除 `<style>`，防止旧 CSS 覆盖统一配色；不支持的 selector/`@media` 不保留并写入 `svg_audit.css` 警告。每图 `svg_audit` 统计 `use/symbol/marker/clipPath/mask/pattern/tspan/image/filter/gradient`。
4. **声明式 `shape` 动作**：custom_rule 可指定 `shape` 为 `cylinder/document/parallelogram/hexagon/diamond/pill`，对命中 `rect` 插入带 `data-rule-overlay` 的叠加 `<path>` 并隐藏原矩形（`display="none"`）；C13 校验 overlay 与隐藏，C1 不计 overlay，C12 配色照常通过；selector 匹配非 rect 时 C13 FAIL。
5. **一致性修复**：`verify.collect_svg` 与 `inspect_case.parse_series_svg` 统一跳过 `<defs>/<symbol>/<marker>/clipPath/mask/pattern/style` 定义容器；背景矩形仅按“覆盖 ≥95% 画布”判定；`needs_redraw` 计入 C14 未解决。
6. **回归**：新增 `selfcheck4/run_selfcheck4.py`（19 项全 PASS）；原有 `selfcheck3` 全套（schema 变体 8+6、fuzz 24+6、复杂夹具、放置、4 案例 × 4 PNG 后端 36 张）保持 ALL OK。

## 调用方式

平台测试时本包根目录 `SKILL.md` 被挂载为 Agent 的 Skill，Agent 按阶段 0–6 执行；运行时输入 `/input/case.json` + `/input/task.md` + `/input/inputs/series/*`，工作目录 `/app/work`，交付目录 `/app/output`。

## 输入 / 输出

- 输入（已知结构）：`/input/case.json`、`/input/task.md`、`/input/inputs/series/{series_*.svg, style.json, assets_map.json?, *.svg 素材?, terms.csv?}`。
- 输出（运行时生成）：`figures/<id>.svg` + `figures/<id>.png`、`style_config.json`（含 `custom_rules` 与已闭环 `unmapped_resolution`）、`asset_map.json`（canonical）、`checks.json`（C1–C14）、`restyle_report.json`（含 `svg_audit`）、`diagnostics.json`、`result.json`。

## 包内结构

- `SKILL.md`：入口，输入速查 + 阶段 0–6 + 预算硬线与边界；
- `templates/`：style_config（schema v3.3，含 custom_rules/unmapped_resolution/default_handling_policy）/ asset_map / result / diagnostics（schema v3.3，含 stdlib_text_engine/svg_audit/worksheet 字段）与统一提示词模板；
- `scripts/`：
  - `probe_env.py`：环境探测与 PNG 后端排序（新增 FreeType 库与 stdlib_text_engines 探测）；
  - `inspect_case.py`：case.json / inventory 解析（跳过定义容器、全画布背景判定）；
  - `build_style_config.py`：覆盖账本 + suggestion + 严格约束 + 容错归一化；
  - `rule_engine.py`：custom_rules 选择器匹配 / 应用 / 校验 + shape 叠加动作；
  - `make_rule_worksheet.py` / `apply_rule_worksheet.py`：受限规则翻译工作表生成与严格回写；
  - `svg_css.py`：`<style>` CSS 内联与 SVG 方言审计；
  - `restyle_series_svg.py`：SVG 系列就地重绘 + CSS 内联 + custom_rules + svg_audit；
  - `normalize_assets_map.py`：assets_map 多形态归一化 + SVG 引用扫描；
  - `embed_assets.py`：素材真实嵌入（槽/引用/替换/碰撞规避自动放置/显式 placement）；
  - `render_svg_png.py`：SVG→PNG 独立渲染器（外部工具/浏览器自动降级 + matplotlib + Pillow + 纯标准库；stdlib 真字形引擎链与 `stdlib_info`）；
  - `freetype_ctext.py`：ctypes FreeType 字形接口；
  - `ttf_raster.py`：纯 Python TrueType glyf 解析/栅格化；
  - `ascii_font_data.py`：纯标准库后端的 ASCII 点阵字库（纯文本）；
  - `svg_to_prompt_spec.py`：最终 SVG → 机械 STYLE BLOCK + CONTENT SPEC；
  - `svg_from_inventory.py`：位图输入/新增图的确定性 SVG 兜底；
  - `verify_figures.py`：C1–C14 定量校验（定义容器与 overlay 不计 C1；ignored 定义一致性）；
  - `build_result.py`：按 output_contract 组装 result.json；
- `docs/consistency_checklist.md`：判定细则、预算规则、已知坑与诚实性清单；
- `SUBMISSION.md`：任务选择、设计与实测说明。

## 适用与限制

适用：平面 2D 科研示意图系列（流程图、机制图、反应/流程示意等含节点、连线与图标对象）的新建、替换与增补，尤其针对 SVG 输入 + style.json + assets_map/terms 的系列统一。不处理：实拍照片级修图、3D 场景重建、以“顶刊风格”为唯一目标的自由重绘、需自行创造科学内容的场景。

已知限制：真实隐藏案例的 `style.json`/`assets_map.json` schema 未公开——用覆盖账本、工作表、C13/C14、fuzz 与复杂夹具降低风险，但超出 canonical / custom_rules 词表与 shape 动作（仅 rect 目标、示意多边形近似）的“非属性类画法”（剖面/视角/构图重排、任意图标重绘）仍需运行时 Agent 手工落实并在 C14/diagnostics 记录或标 `needs_redraw`；CSS 只支持 tag/`.class`/`#id` 复合选择器，后代/子组合器与 `@media` 会被移除并记入审计警告；`ttf_raster.py` 仅支持 TrueType glyf 轮廓（CFF/OTTO 回退占位框并 WARN）；当 FreeType 与 TTF 解析均不可用时 stdlib 后端非 ASCII 文字仍为占位框（有 WARN，notes 必须注明）；PNG 像素检查仅支持 8-bit 非隔行 PNG。v3.3 尚未提交平台评分（历史：v1 74.25、v2 74.0）。
