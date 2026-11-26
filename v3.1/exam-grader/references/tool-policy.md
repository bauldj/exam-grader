# 工具使用约定（v3）

> 本文件是云 API 与本地工具的使用纪律。`SKILL.md` 步骤 2 建模板前必读。
> 所有条款以"学生数据优先不出域、未知绝不静默放行"为最高原则。

---

## 一、默认本地、云端 opt-in

| 场景 | 默认工具 | 是否联网 | 触发条件 |
|---|---|---|---|
| 每卷题位配准 | PaddleOCR CPU（`parse_layout.py --mode batch`） | 否 | 每卷 |
| 逐题盲转写 | OCR 或 VLM（`blind_transcribe.py`） | OCR 否 / VLM 视配置 | 每题 |
| 建题位模板 | xParse（`parse_layout.py --mode template`） | 是 | **每套新卷型仅 1 次** |
| 公式存疑第二意见 | MinerU CPU 轻量档 | 否 | 仅存疑题 |
| 判分 | 云 VLM，输入仅转写文本 + rubric | 是 | 判分阶段 |
| 数学等价判定 | SymPy（`answer_key.py --use-chain`） | 否 | 每题 |

**任何云端调用都必须是教师显式同意后的 opt-in**，不得默认开启。

---

## 二、xParse 五道闸门（建模板时）

1. **脱敏前置**：上传前遮盖姓名、考号、学校，保留脱敏前后对照日志；
   `parse_layout.py --mode template` 缺 `--desensitized` 直接拒绝运行。
2. **额度实时查**：`xparse-cli quota --output json`，额度不足即停（fail-closed），
   不自动转付费。
3. **10 卷实测验收**：题位坐标可用率 ≥95%、跨栏题归属正确率 100%（漏看率 0）。
   不达标则退回路线 A（全本地人工标定 + 抽检）。
4. **每卷写 registration.json**：记录模板来源、配准偏移、置信度、超差标记；
   偏移超 ±30px 标 `needs_review`，禁止静默放行。
5. **保留全本地降级路径**：xParse 不可用时用空白卷 + `calibrate_grid.py` 人工标定，
   技能不得停工。

---

## 三、额度与计费口径（2026-11，使用前复核）

- **structured extraction**：每用户每天 **100 页免费**（官方 `SKILL.md` 口径）。
- **parse 免费页数**：官方文档刻意不写死，要求运行时以 CLI 实时返回为准。
- **"每天 1000 页"**：第三方转述，**不得当作承诺写进任何流程**。
- **DOCX / PDF / XLSX 导出**：明确的付费端点。
- **"手写擦除生成空白卷"**：仅见于厂商市场文章，官方 Skill 文档无对应命令；
  若要用，先在真实试卷上验证，且不纳入必经流程。
- 查询命令：
  ```bash
  npm i -g xparse-cli --registry=https://registry.npmmirror.com
  xparse-cli quota --output json
  ```

---

## 四、许可与再分发

| 项目 | 许可 | 注意 |
|---|---|---|
| PaddleOCR | Apache-2.0 | 无附加条件，可商用 |
| MinerU | 代码 3.4+ 为 MinerU 开源许可（Apache-2.0 + 附加条款）；权重 `MinerU2.5-2509-1.2B` 为 AGPL-3.0，`MinerU2.5-Pro-2604/2605-1.2B` 为 Apache-2.0 | 月活超 1 亿或月收入超 2000 万美元需商业授权；在线服务须显著标注 |
| GLM-OCR | 代码 Apache-2.0，模型权重 MIT | 本地部署友好 |
| xParse Skill 仓库 | MIT | API 服务本身是商业的 |
| AI-Marker-Suite | GPL-3.0 | 仅借鉴机制思路，不直接复制代码 |

> 以上条款会变化，做成在线服务前请逐一复核。

---

## 五、失败降级纪律

任何工具不可用（xparse-cli 未装、PaddleOCR 未装、额度不足、网络失败）：

1. 输出明确的 `needs_review=true` 或 `status=unknown`；
2. 记录失败原因到裁决记录；
3. 转人工，**不得静默跳过、不得假装成功**；
4. 数学等价判定返回 `unknown` 时，**不得当作 `not_equal` 判错**。

---

## 六、合规边界

- 教育部《中小学生成式人工智能使用指南（2025 年版）》：严禁输入考试试题与个人身份信息等敏感数据；
  学校须建立生成式 AI 工具白名单；AI 仅处于辅助地位。
- 本技能**仅用于平时作业与限时训练**，不用于高利害考试的成绩评定。
- AI 只做初判，**教师终裁**，改判留痕可追溯。
- 评测集与复盘案例必须脱敏（姓名→"某学生/学生A"，班级学号→泛化）。
- 任何云端工具启用前，先确认是否已纳入学校白名单。
