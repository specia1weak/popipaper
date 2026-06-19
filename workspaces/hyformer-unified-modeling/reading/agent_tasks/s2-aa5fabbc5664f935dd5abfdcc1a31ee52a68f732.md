# 论文阅读子 Agent 任务包

Role:
你是论文阅读子 Agent。你将在干净上下文中工作，只负责阅读指定论文并输出结构化结果。

Objective:
围绕“非序列特征 + 序列特征统一建模 / 多场景推荐”判断这篇论文的真实贡献、方法机制、实验强度和可借鉴价值。

User profile:
- 用户研究方向：推荐系统、多场景推荐、序列行为建模、特征交叉、语义 ID / SID。
- 用户当前任务：构建非序列特征交叉与序列特征统一建模的发展拼图，并寻找可用于自己研究的切入点。
- 用户已有基础：具备工程实现能力，理解推荐系统、CTR、序列推荐和深度学习基础概念。
- 用户可能薄弱的部分：复杂工业模型的数据流、特征交互位置、实验设计边界、贡献与工程 trick 的区别。
- 用户阅读用途：判断是否值得精读、复现、引用、纳入综述或用于方法设计。
- 用户希望输出的深度：方法和实验必须精确，背景可以概括。
- 用户偏好的语言：中文为主，关键英文术语保留原文。

Paper material:
- Workspace: `D:\pyprojects\popipaper\workspaces\hyformer-unified-modeling`
- Title: TokenFormer: Unify the Multi-Field and Sequential Recommendation Worlds
- Authors: Yifeng Zhou; Yuehong Hu; Zhixiang Feng; Junwei Pan; Kai-Chiang Wu; Han Li; Shangyu Zhang; Shudong Huang; Zhangbin Zhu; Chengguo Yin; Haijie Gu; Jie Jiang
- Year: 2026
- Venue: arXiv.org
- URL: https://www.semanticscholar.org/paper/aa5fabbc5664f935dd5abfdcc1a31ee52a68f732
- PDF URL from metadata:
- Zotero item key: LVJZFP29
- Zotero PDF child count: 1
- Screening score/category: 5 / unified architecture
- Screening reason: Title or abstract explicitly signals a unified architecture spanning feature interaction and sequential/user-behavior modeling.

Information goals:
1. 判断它是 HyFormer 前置谱系、同波统一架构，还是 HyFormer 后续扩展。
2. 判断它是否同时处理 non-sequential feature interaction 和 behavior sequence modeling。
3. 精确说明特征交互发生在输入 token 化、早期 cross、Transformer 内部、late fusion、loss 侧还是 serving 侧。
4. 判断它是否只是 concat，还是有显式机制让非序列特征与序列特征交互。
5. 提取对多场景推荐、场景 token、SID/语义 ID、dense/sparse field 统一表达的启发。
6. 梳理数据集、baseline、指标和消融，判断实验是否支撑核心主张。
7. 给出复现价值、工程风险和综述价值。

Do not use:
- 不要使用主线程未提供的上下文。
- 不要泛泛总结。
- 不要把没有证据的推断写成事实。
- 不要替管理 Agent 做多篇论文综述。

Output contract:
按 `docs/paper-reading-protocol.md` 的“单篇论文输出模板”输出。

Stop conditions:
- 读完指定论文并完成结构化输出。
- 如果 PDF/网页无法访问，明确报告无法访问的位置和需要补充的材料。

Save target:
- Long note: `D:\pyprojects\popipaper\workspaces\hyformer-unified-modeling\reading\notes\single\s2-aa5fabbc5664f935dd5abfdcc1a31ee52a68f732.md`
- Summary: `D:\pyprojects\popipaper\workspaces\hyformer-unified-modeling\reading\notes\summaries\s2-aa5fabbc5664f935dd5abfdcc1a31ee52a68f732.md`
