# 变更记录

## v3.1.0（2026-11-26）

> 新增卷面姓名考号自动识别，解决"批量阅卷不能靠人工改名"的实际痛点。

### 新增

- `scripts/identify_student.py`：从卷首身份区 OCR 识别姓名/考号，与 `roster.csv` 匹配，生成 `identity_map.json`。
  - 扫描件保持机器文件名（如 `IMG_0001.jpg`），**不需要人工改成考号姓名**
  - 考号优先于姓名（数字 OCR 更可靠）；标签 OCR 误读时用名册姓名反向交叉确认
  - 未匹配 / 重名 / 低置信一律 `needs_review=true`，交教师确认，不猜测
  - 兼容 PaddleOCR 3.x（`predict()` + `enable_mkldnn=False`）与 2.x（`ocr()`）

### 修改

- `scripts/parse_layout.py`：建模板时输出 `identity_zone` 占位（人工标定一次）。
- `SKILL.md`：材料清点改为"文件名随意 + 必须有 roster.csv"；步骤 2 增加身份区标定与批量识别两个子步骤；脚本表/目录结构更新。
- `references/workflow-details.md`：新增 `identity_zone` 与 `identity_map.json` 格式与匹配纪律。
- `references/batch-mode.md`：删除"文件名按考号_姓名_页码规范"的人工要求，改为自动绑定。
- `安装说明.md`：新增"扫描件要不要改名"常见问题；材料清单加入 roster.csv。
- `scripts/selftest.py`：新增身份匹配纪律测试（考号命中/不猜测/姓名回退），共 11 项。

### 验证

- 合成卷首图实测：姓名"张三"、考号"20260115" → 自动绑定 conf 0.99、needs_review=false；
  即使 OCR 把标签读成"生名/号号"，也能用名册反向确认。
- 名册外的学生（王五/20260999）→ needs_review=true、reason="无匹配"，不猜测。
- 自检 11/11 通过。

---

## v3.0.0 正式版（2026-11-26）

> 在 P1 基础上补齐"安装即用"能力：环境检测、自检、安装说明，并打包为 `.skill`。

### 新增

- `scripts/env_check.py`：环境检测。必需项（Python 3.9–3.13 / PIL / numpy / sympy）缺失则阻断并打印安装命令；可选项（paddlepaddle+paddleocr、xparse-cli）缺失只提示降级路线，不阻断。**只提示不自动安装**。
- `scripts/selftest.py`：10 项虚构数据自检（环境、目录结构、脚本编译、等价链 8 例、给分点图、裁决、评测指标、漏看硬门槛、脱敏校验、字体回退），不涉及真实试卷，全通过退出码 0。
- `安装说明.md`：面向教师的安装与首次启动说明（必需/可选依赖、降级路线、七步流程、常见问题、合规提醒）。
- `SKILL.md` 新增"启动前必做：环境检测与自检"章节；脚本表扩到 11 个。

### 决策记录（用户确认）

- 评测集（20 份脱敏已批卷）**不作为运行前提**，仅为回归对比时的建议项；
- 环境检测**只提示不自动安装**；
- 本机实测安装 PaddlePaddle 3.3.0（Python 3.13.14 兼容）。

### 实测安装与兼容性修复

- 本机安装 `paddlepaddle==3.3.0`（官方 CPU 源）+ `paddleocr==3.7.0`（官方 PyPI），Python 3.13.14 可用。
- 发现两个兼容性问题并修复：
  1. PaddleOCR 3.7 移除 `show_log` 参数、改用 `predict()`；
  2. i5-12450H 上 oneDNN 执行器报 `ConvertPirAttribute2RuntimeAttribute not support`。
- `blind_transcribe.py` 与 `parse_layout.py` 改为兼容 3.x（`predict()` + `enable_mkldnn=False`）
  与 2.x（`ocr()`）两条路径。
- 合成数字图实测 OCR 正确识别 `1234567890`，置信度 1.0。

### 验证

- `selftest.py` **10/10 通过**（安装 PaddleOCR 后复测仍通过）；官方 `quick_validate.py` 校验 SKILL.md 通过；
- `env_check.py` 验证：可选项缺失时退出码 0 并打印降级路线；安装后正确识别 PaddleOCR 为 OK；
- `eval/golden/` 与 `eval/reports/` 为空，无真实试卷随包分发。

---

## v3.0.0-P1（2026-11-26）

> 阶段：P1（流程与文档同步）。依据 `P1改动逐文件预览_待过目.md`，用户四个确认问题全部同意。

### 修改文件

- `SKILL.md`：六步 → 七步，插入"步骤2 感知与盲转写"；目录新增 perception/judge/eval；脚本表扩到 9 个并标注联网属性；description 升级到 v3.0。
- `references/workflow-details.md`：目录新增第 8 节；`task.json` 增 `tolerance_px`（registration 30 / mark_verification 35）；`template.json` 增 `source/desensitized/review_required/reviewed_by`；新增 `registration.json` 与 `adjudication.json` 格式；rubric 增 `match/depends_on/carry_forward/alt_solutions/form_rules/verify`；新增感知层验收清单。
- `references/batch-mode.md`：统一为"模板建一次、坐标每卷重算"；超差闸门；双评只在高风险题启用；统计新增 κ 与公平性缺口；记录路线 C 出域量（1 页 vs 400 页）。
- `scripts/calibrate_grid.py`：`load_font(sz, path)` 支持 `--font` 与 `EXAM_GRADER_FONT`，跨平台候选路径，找不到退默认字体。
- `scripts/verify_marks.py`：默认容差统一 35px；新增 `--zones` / `--json-out`；双栏区间从 `marks.json` 读取不再写死；输出结构化 JSON。
- `scripts/annotate_grading.py`：字体配置化；新增 `verify_mask()` 脱敏区深色像素检查（只警告不阻断），支持 `--mask-report` 写 `output/脱敏校验记录.md`；修掉 `RED, )` 多余逗号。

### 新增文件

- `references/tool-policy.md`：默认本地云端 opt-in 对照表、xParse 五道闸门、额度口径（100 页/天 vs 第三方 1000 页转述）、四家工具许可、失败降级纪律、合规边界。

### 验证

- 全部脚本 `py_compile` 通过；`get_font` 找不到字体时退到默认字体不崩溃；
  `verify_marks.py` 结构化输出字段完整；`annotate_grading.py` 的 `verify_mask` 对白矩形覆盖区返回空列表。
- 原包 `exam-grader-inspect/` 仍未改动。

### 剩余待办

- 真实试卷实测：补齐 `eval/annotations.json` 到 20 份，安装 PaddleOCR 与 xparse-cli。
- 技能目前仍是"文件形式"，未重新打包成 `.skill`。

---

## v3.0.0-P0（2026-11-26）

> 阶段：P0（感知层与裁决层基础）。工作副本首次改造，原包 `exam-grader-inspect/` 未动。
> 依据：`exam-grader_v3_改进方案_待确认.md`（五个决策点已确认）、`P0改动逐文件预览_待过目.md`（四个确认问题已同意）。

### 新增文件

- `scripts/parse_layout.py`：双模式定位。`template` 模式一次性调 xParse（强制脱敏标志 + 实时额度检查 + fail-closed），`batch` 模式每卷本地配准（PaddleOCR 锚点检测 + 中位数平移估计 + ±30px 超差闸门）。工具不可用时优雅降级并标 `needs_review`。
- `scripts/blind_transcribe.py`：盲转写。函数签名中**没有**题目/答案参数；支持 OCR 与 VLM 两路并做一致性检查。
- `scripts/rubric_graph.py`：评分标准 → 给分点图（依赖关系、延续分、替代解法、形式要求、最小给分单元）。
- `scripts/adjudicate.py`：双评合并 + 六类外部风险信号 + 转人工清单。不读模型自报置信度；权重未拟合前保守策略。
- `scripts/run_eval.py`：六项指标回归（转写忠实度、判分一致率、漏看率、总分一致率、Cohen's κ、公平性缺口）；compare 模式相对基线下降或漏看率 >0 时退出码 1。
- `eval/标注指南.md`、`eval/annotations.json`：评测集标注规范与示例（1 条脱敏样例，目标 20–50 份）。
- `eval/golden/`、`eval/reports/`：评测集与报告目录。

### 修改文件

- `scripts/answer_key.py`：保留旧 CLI（`--key/--sheet/--demo`），新增 `verify_answer()` 四级等价链（SymPy 化简 → 随机采样 → 解集比对 → 显式容差），三态返回 `equal/not_equal/unknown`；删除无差别的 `replace("人","")`，改为按题型显式声明忽略后缀；新增 `--demo-equivalence` 与 `--use-chain`。
- `references/accuracy-rules.md`：
  - 标题"14条"改为"16条"；
  - 规则 11 重写为"答案假设只在裁决阶段使用"，引用过度校正证据（arXiv:2604.22774）；
  - 规则 10 改为外部可校准信号驱动，禁用模型自报置信度；
  - 第四节坐标策略统一为"复用模板但不复用坐标 + 每卷配准 + 超差闸门"；
  - 删除硬编码的双栏 x 区间；
  - 新增第八节"工具使用约定"。

### 验证结果

- `sympy 1.14.0` 安装成功（官方 PyPI；清华镜像源无该包）。
- 等价链演示 **8/8 通过**：分母有理化、小数与分数、因式分解、解集顺序无关、不等式与区间、形似但不等价（`3√10/4` vs `5π/4`）、原样、自然语言转人工。
- 旧 `--demo` 行为保持不变。
- `parse_layout.py`：缺 `--desensitized` 拒绝运行；PaddleOCR 未装时输出 `needs_review=True` 降级而非崩溃。
- `blind_transcribe.py`：OCR 未装时返回 `status=unknown` 而非崩溃。
- `rubric_graph.py`：正确生成 3 个给分点并保留 `carry_forward`。
- `adjudicate.py`：干净配准下自动放行 2/3、双引擎不一致的 1 题转人工；超差卷全卷转人工。
- `run_eval.py`：完美预测六项指标全 1.0；注入漏看后 `miss_rate=0.25` 且退出码 1（硬门槛生效）。
- 全部脚本 `py_compile` 通过。

### 已知限制 / 待办（P1）

- `SKILL.md` 仍是六步流程，尚未插入新步骤 2"感知与盲转写"；脚本表未更新。
- `references/workflow-details.md`、`batch-mode.md` 尚未同步新目录结构与模板复用口径。
- `calibrate_grid.py` / `verify_marks.py` / `annotate_grading.py` 的字体路径与硬编码区间尚未配置化。
- `references/tool-policy.md` 尚未创建。
- 评测集仅 1 条示例，需教师补齐到 20 份后才能建立可信基线。
- 风险权重尚未在评测集上拟合，当前为保守策略。

### 依赖

- 新增 Python 依赖：`sympy==1.14.0`（已安装在 WorkBuddy Python 3.13）。
- 可选依赖：`paddleocr` + `paddlepaddle`（未安装；缺失时全部走降级 + 人工）。
- 可选依赖：`xparse-cli`（未安装；仅建模板时需要）。
