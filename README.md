# teachlint · 教学设计一致性审计器

> 给 AI 生成的教学设计做质检的那一层。
> 判定是确定性的，LLM 只负责抽取与写修复建议 —— 所以同一份设计，永远得到同一份报告。

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

---

## 为什么做这个

现在有 30+ 个开源项目能用 LLM 生成教学设计（[Instructional Agents](https://github.com/DaRL-GenAI/instructional_agents) 497★、
[OpenMAIC](https://github.com/THU-MAIC/OpenMAIC) 47.5k★、[DeepTutor](https://github.com/HKUDS/DeepTutor) 67.7k★ 等）。
它们把「大纲、课件、练习、评价材料」都生成了。

但几乎**没有工具会告诉你：这份设计哪里对不上。**

典型的失配长这样：

| 现象 | 后果 |
|---|---|
| 目标写了三条，评价只覆盖了两条 | 第三条目标无人检验，学习结果不可评 |
| 加涅五类里「认知策略」类没有评价方式 | 教学偏向记忆，思维训练落空 |
| 教学活动没有反馈环节 | 活动不构成可验证的学习经历 |
| 智能化工具只登记在资源清单里 | 「资源与内容两张皮」，工具没有真正落地 |
| 没写清工具与师评、互评的分工 | AI 反馈被当成结论，评价主体权责不清 |

teachlint 把这些变成**可执行检查项**，输出定位到具体条目的问题清单与修复建议。

## 它怎么工作

```
教学设计文档 (.docx / .md / .txt)
        │
        ├─ 抽取层 ────────────────────────────────────────┐
        │   LLM 路径：llm.chat_json()  通用文档          │  产出
        │   规则路径：heuristic.extract_heuristic() 零依赖 │  DesignSpec
        │                                                │  （目标/活动/评价/工具）
        ▼                                                │
   ┌──────────────┐                                     │
   │  规则引擎     │  rules.py —— 纯确定性，零模型调用      │
   │  7 条一致性规则 │  可复现 · 可单元测试 · 可配置权重      │
   └──────┬───────┘                                     │
          │                                             │
          ▼                                             │
   审计报告（得分 + 问题清单 + 规则覆盖率）◄──────────────┘
          │
          └─ 修复建议层：LLM 针对每条确定性问题给出具体动作
```

**关键设计**：抽取器只做「搬运」，不做「修复」。
文档里写错的目标引用、漏写的反馈环节，都必须被如实抽出来 ——
否则规则引擎永远查不出问题，审计也就失去了意义。

完整的系统设计（需求、架构、数据结构、规则设计、实验与局限）见 [DESIGN.md](DESIGN.md)。

## 七条规则

| 规则 | 名称 | 检查什么 |
|---|---|---|
| R1 | 目标—评价对齐 | 每条具体目标是否都有评价方式覆盖；评价是否指向不存在的目标 |
| R2 | 加涅五类目标覆盖 | 言语信息／智慧技能／认知策略／动作技能／态度，各类是否都有目标且有评价 |
| R3 | 活动—目标对齐 | 每个目标是否被至少一个教学活动承载 |
| R4 | 活动—反馈对齐 | 每个活动是否有反馈环节 |
| R5 | 工具—内容回灌 | 工具是否回灌到具体内容与评价，而非只挂资源清单 |
| R6 | 评价主体回灌 | 是否写明工具只作辅助证据、不替代师评与互评 |
| R7 | 活动—支架落地 | 声明了支架技术支持的活动是否有落地载体 |

规则权重与启停写在 `rules_config.json`，社区可提案修改。

## 快速开始

```bash
pip install -e .

# 复制配置并填入 API Key
cp .env.example .env

# 审计一份教学设计文档
teachlint audit 教学设计方案.docx --provider deepseek --out 报告.md

# 只抽取结构（之后可离线审计）
teachlint extract 教学设计方案.docx -o spec.json

# 对已有 spec 审计，不需要 API Key
teachlint check spec.json

# 查看全部规则
teachlint rules
```

零依赖声明：`requests` + `click` 两个依赖，docx 解析用标准库 `zipfile` + `xml` 自己实现，不需要 `python-docx`。

## 真实样例

以一份**经过人工多轮精修**的师范生培训课程设计方案（含 20 张表）为例：

```
得分 88.9/100   目标 5 / 活动 18 / 评价 21 / 工具 7
OK R1 目标—评价对齐      覆盖 100.0%  问题 0
OK R2 加涅五类目标覆盖   覆盖 100.0%  问题 0
OK R3 活动—目标对齐      覆盖 100.0%  问题 0
OK R4 活动—反馈对齐      覆盖 100.0%  问题 0
!! R5 工具—内容回灌      覆盖 100.0%  问题 5
     [中等] 工具「T2」未回灌到评价设计
     [中等] 工具「T3」未回灌到评价设计
     [中等] 工具「T5」未回灌到评价设计
     [中等] 工具「T6」未回灌到评价设计
     [中等] 工具「T7」未回灌到评价设计
OK R6 评价主体回灌      覆盖 100.0%  问题 0
OK R7 活动—支架落地      覆盖 100.0%  问题 0
```

这份文档本身已经修得很干净，但仍有 5 个工具只登记在资源清单里、没有进入评价设计 ——
**这正是人工评审容易漏、机器检查不会漏的地方。**

### 复现这份对照实验

对照实验是**程序化**的：降级动作写死在脚本里，不依赖 LLM 的随机性，所以每次运行得到的三个分数完全一致。

```bash
# 指到任意一份教学设计文档
python demo_experiment.py --doc 你的教学设计方案.docx

# 或用环境变量
set TEACHLINT_SAMPLE_DOC=你的教学设计方案.docx
python demo_experiment.py
```

结果写到 `out/`：`demo_report_original.md`（原始精修稿）、`demo_report_degraded.md`（AI 裸生成形态）、
`demo_report_fixed.md`（按建议修复后）、`demo_comparison.md`（三状态对照汇总）。

## 与相关工作的区别

| 工作 | 做什么 | 与 teachlint 的关系 |
|---|---|---|
| [Instructional Agents](https://github.com/DaRL-GenAI/instructional_agents)（EACL'26） | 用 ADDIE 多智能体自动生成课程材料 | **互补**：teachlint 审它生成的东西 |
| [OpenMAIC](https://github.com/THU-MAIC/OpenMAIC)（JCST'26） | 多智能体互动课堂生成 | **互补**：学生侧课堂，teachlint 管教师侧设计质量 |
| [DeepTutor](https://github.com/HKUDS/DeepTutor) | 个性化学习助手（三层记忆） | **互补**：学生侧学习，teachlint 管设计侧一致性 |
| [AI-PAL](https://www.mdpi.com/2076-3417/16/23/11954)（Appl. Sci. 2026） | BKT 掌握度驱动自适应学习 | 同源理念（确定性决策层 + LLM 只做表达），**但面向学生侧辅导** |
| [ES-LLMs](https://github.com/nizamkadirteach/aied2026-es-llms)（AIED 2026） | 确定性编排器 + BKT + LLM 渲染器 | 同源理念，**同为教学设计侧尚无实现**；teachlint 把「决策归规则」用在设计一致性上 |

**一句话定位**：

> teachlint 是教学设计流水线上的**质检环节**。
> 生成器负责产出，它负责判定产出是否自洽 —— 并且它的判定不依赖任何模型。

## 路线图

- [x] v0.1 确定性规则引擎（7 条规则）
- [x] v0.1 双抽取路径（LLM 通用 / 规则化零依赖）
- [ ] v0.2 规则集配置文件化 + 社区提案流程
- [ ] v0.3 评测集：跨多个生成器的 before/after 对照实验
- [ ] v0.4 自动修复闭环：问题 → 修复建议 → 回灌重生成 → 复审
- [ ] v0.5 接入 Instructional Agents 等生成器作为下游检查器

## 引用

如果这个工具对你的研究或教学有用，欢迎引用。引用信息见 `CITATION.cff`。

## License

MIT
