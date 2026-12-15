# figure-series-style-unifier — 使用说明

## 用途

面向「科研绘图·系列图的素材与风格统一」任务的可复用 Skill。指导 AI Agent 对一组科研插图（示意图 / 流程图 / 机制图等含节点与图标对象的图稿）执行：素材复用、画法与配色统一、字体统一、科学内容保真，并交付可编辑 SVG、PNG 预览、可复用的样式配置（style_config.json）、素材对应关系（asset_map.json）与 result.json。

## 调用方式

平台测试时，本包根目录的 `SKILL.md` 被挂载为 Agent 的 Skill（`/skills/weekly-skill`），Agent 按其中规程执行；运行时输入为 `/input/case.json` 与 `/input/task.md`，工作目录 `/app/work`，交付目录 `/app/output`。人工复用时：把本目录作为 Skill 包交给支持 SKILL.md 的 Agent，并提供同等结构的输入目录。

## 输入 / 输出

- 输入（由案例提供）：图稿文件（SVG 或 PNG/JPG）、对象说明、素材文件、参考图或样式要求、output_contract。
- 输出（由 Agent 在测试时生成）：
  - `figures/<id>.svg`（可编辑矢量，文字为真实 text 元素）与 `figures/<id>.png`（预览）；
  - `style_config.json`：配色、字体、线型、对象画法、素材渲染规则的统一配置；
  - `asset_map.json`：素材到图稿/位置/次数的对应关系；
  - `result.json`：含 case_id 及 output_contract 全部必填字段，附带逐图校验结果。

## 包内结构

- `SKILL.md`：入口与完整执行规程（六阶段流水线 + 复用规则 + 边界）；
- `templates/`：style_config / asset_map / result 模板与统一提示词模板（STYLE BLOCK）；
- `scripts/`：仅标准库的 Python 3 辅助脚本（inspect_case / build_style_config / verify_figures / build_result）；
- `docs/consistency_checklist.md`：一致性判定细则、重试规则与诚实性清单；
- `SUBMISSION.md`：任务选择、设计与验证说明。

## 适用与限制

适用：平面 2D 科研示意图系列的新建、替换与增补；案例已给定各对象的科学含义、素材与样式要求。不处理：实拍照片级修图、3D 场景重建、以"顶刊风格"为唯一目标的自由重绘、需要自行创造科学内容的场景；输入不可辨认处如实标记，不猜测。脚本依赖 Python 3（仅标准库）；无 Python 时按 SKILL.md 的人工等效步骤执行并如实记录。
