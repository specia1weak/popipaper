# HyFormer 引用扩展与统一建模拼图报告

## 0. 结论先行

本报告基于 PopiPaper v0 的 workspace 流程生成：从 HyFormer 作为 seed paper 出发，查询 Semantic Scholar 的前向引用和二跳前向引用，同时补充 seed references 与一组可追踪的领域锚点，最后用规则筛选构建“非序列特征交叉 + 序列特征建模 + 统一架构”的方法拼图。

需要明确：这里的判断主要来自标题、摘要、公开元数据和引用关系，不等同于全文精读结论。后续如果要写论文综述或设计模型，应按 `docs/论文阅读协议.md` 对高优先级论文派发单篇精读。

## 1. Seed Paper

- Title: [HyFormer: Revisiting the Roles of Sequence Modeling and Feature Interaction in CTR Prediction](https://www.semanticscholar.org/paper/78ce8ef1b42eb62feb376c44e09831ea797118fe)
- Authors: Yunwen Huang; Shiyong Hong; Xijun Xiao; Jinqiu Jin; Xuanyuan Luo; Zhe Wang; Zheng Chai; Shikang Wu; Yuchao Zheng; Jingjian Lin
- Year/Venue: 2026 / arXiv.org
- DOI/arXiv/S2: `10.48550/arXiv.2601.12681` / `2601.12681` / `78ce8ef1b42eb62feb376c44e09831ea797118fe`
- Citation count from metadata: 14

## 2. Citation Expansion 结果

- Workspace: `D:\pyprojects\popipaper\workspaces\hyformer-unified-modeling`
- Paper nodes: 55
- Edges: 62
- Hop 1 forward citations: 14
- Hop 2 forward citations: 8
- Seed references: 24
- Curated topic-anchor edges: 16

## 3. 高相关论文池

| score | category | year | title | reason |
|---:|---|---:|---|---|
| 5 | unified architecture | 2026 | [DeRes: Decoupling Residual Stability and Adaptivity for Scalable CTR Prediction](https://www.semanticscholar.org/paper/1a7ab47953ce345fcbd25d1c874d7641ab0fbf44) | Title or abstract explicitly signals a unified architecture spanning feature interaction and sequential/user-behavior modeling. |
| 5 | unified architecture | 2026 | [HyFormer: Revisiting the Roles of Sequence Modeling and Feature Interaction in CTR Prediction](https://www.semanticscholar.org/paper/78ce8ef1b42eb62feb376c44e09831ea797118fe) | Seed paper: directly frames CTR prediction as sequence modeling plus feature interaction. |
| 5 | unified architecture | 2026 | [MDL: A Unified Multi-Distribution Learner in Large-scale Industrial Recommendation through Tokenization](https://www.semanticscholar.org/paper/af6ad532a98b968c7a457fbd9b1848ef004b664b) | Title or abstract explicitly signals a unified architecture spanning feature interaction and sequential/user-behavior modeling. |
| 5 | unified architecture | 2026 | [MixFormer: Co-Scaling Up Dense and Sequence in Industrial Recommenders](https://www.semanticscholar.org/paper/e5f520602ba5f3f156cb9a29eb7a5afe2cc1ff68) | Title or abstract explicitly signals a unified architecture spanning feature interaction and sequential/user-behavior modeling. |
| 5 | unified architecture | 2025 | [OneTrans: Unified Feature Interaction and Sequence Modeling with One Transformer in Industrial Recommender](https://www.semanticscholar.org/paper/cb97e4dc6d68285b02c656a9a9a305c21af282e6) | Title or abstract explicitly signals a unified architecture spanning feature interaction and sequential/user-behavior modeling. |
| 5 | unified architecture | 2026 | [Query-Mixed Interest Extraction and Heterogeneous Interaction: A Scalable CTR Model for Industrial Recommender Systems](https://www.semanticscholar.org/paper/d581d84494a9422b834a23ed758544539bdcdc2d) | Title or abstract explicitly signals a unified architecture spanning feature interaction and sequential/user-behavior modeling. |
| 5 | unified architecture | 2026 | [Sample Is Feature: Beyond Item-Level, Toward Sample-Level Tokens for Unified Large Recommender Models](https://www.semanticscholar.org/paper/543ac591524d4a4470e75fde46ad2547904aa625) | Title or abstract explicitly signals a unified architecture spanning feature interaction and sequential/user-behavior modeling. |
| 5 | unified architecture | 2026 | [TokenFormer: Unify the Multi-Field and Sequential Recommendation Worlds](https://www.semanticscholar.org/paper/aa5fabbc5664f935dd5abfdcc1a31ee52a68f732) | Title or abstract explicitly signals a unified architecture spanning feature interaction and sequential/user-behavior modeling. |
| 4 | feature-sequence fusion | 2026 | [Bridging Sequential and Contextual Features with a Dual-View of Fine-grained Core-Behaviors and Global Interest-Distribution](https://www.semanticscholar.org/paper/d566c5a4f65e8f394da126b0187a1d337e3b7773) | Metadata contains both feature-interaction and sequence-modeling signals in a ranking/recommendation context. |
| 4 | feature-sequence fusion | 2017 | [DeepFM: A Factorization-Machine based Neural Network for CTR Prediction](https://www.semanticscholar.org/paper/1d122a074c936fcfd95faf44608e377a9d1799c8) | Metadata contains both feature-interaction and sequence-modeling signals in a ranking/recommendation context. |
| 4 | feature-sequence fusion | 2026 | [RankUp: Towards High-rank Representations for Large Scale Advertising Recommender Systems](https://www.semanticscholar.org/paper/24261fd493ec289a59602e5b934b874f2e57719e) | Metadata contains both feature-interaction and sequence-modeling signals in a ranking/recommendation context. |
| 3 | sequence modeling | 2024 | [Actions Speak Louder than Words: Trillion-Parameter Sequential Transducers for Generative Recommendations](https://www.semanticscholar.org/paper/a1a05b4c7e8adfe15345885da40c73c12f189e39) | Relevant CTR/ranking/recommendation paper that covers one side of the puzzle. |
| 3 | feature interaction | 2018 | [AutoInt: Automatic Feature Interaction Learning via Self-Attentive Neural Networks](https://www.semanticscholar.org/paper/08588a4e596b02f22ac77dc8300aaabc27cb66b4) | Recognized lineage/background paper for the unified modeling puzzle. |
| 3 | sequence modeling | 2019 | [Behavior sequence transformer for e-commerce recommendation in Alibaba](https://www.semanticscholar.org/paper/5eda6d680dc1360e6d1b835c236a91f9dd1918fc) | Relevant CTR/ranking/recommendation paper that covers one side of the puzzle. |
| 3 | sequence modeling | 2026 | [Bending the Scaling Law Curve in Large-Scale Recommendation Systems](https://www.semanticscholar.org/paper/abda063ddc44a79f86650196daa45aab6f1728a1) | Relevant CTR/ranking/recommendation paper that covers one side of the puzzle. |
| 3 | sequence modeling | 2026 | [Beyond Item IDs: Scaling Short-Form-Video Recommendation via Semantic-Native Long Sequence Modeling](https://www.semanticscholar.org/paper/5222a25d58fae5a5641cffd96538cdf994011e0f) | Recognized lineage/background paper for the unified modeling puzzle. |
| 3 | sequence modeling | 2026 | [Beyond Positive Signals: Unlocking Implicit Negative Behaviors for Enhanced Sequential User Modeling](https://www.semanticscholar.org/paper/49614a161c0a5de8de745f072e2563ba3b6bd399) | Recognized lineage/background paper for the unified modeling puzzle. |
| 3 | feature interaction | 2020 | [CAN: Revisiting Feature Co-Action for Click-Through Rate Prediction](https://www.semanticscholar.org/paper/4e63451672ba22e1b28cce1efd73d81b5e82d2c4) | Recognized lineage/background paper for the unified modeling puzzle. |
| 3 | sequence modeling | 2022 | [Context and Attribute-Aware Sequential Recommendation via Cross-Attention](https://www.semanticscholar.org/paper/27a4f7b4ca8cf704a71e8b6291fba9ddfdf32082) | Recognized lineage/background paper for the unified modeling puzzle. |
| 3 | feature interaction | 2020 | [DCN V2: Improved Deep & Cross Network and Practical Lessons for Web-scale Learning to Rank Systems](https://www.semanticscholar.org/paper/e7744bd79b314a59686344515fa471e5acdc5eb4) | Recognized lineage/background paper for the unified modeling puzzle. |
| 3 | feature interaction | 2017 | [Deep & Cross Network for Ad Click Predictions](https://www.semanticscholar.org/paper/ca870d3dbfdddaef4a92e60f53d2077dbe0fdd0a) | Recognized lineage/background paper for the unified modeling puzzle. |
| 3 | sequence modeling | 2018 | [Deep Interest Evolution Network for Click-Through Rate Prediction](https://www.semanticscholar.org/paper/70d5ceb59118334e1a6eed33a149234413147b92) | Recognized lineage/background paper for the unified modeling puzzle. |
| 3 | sequence modeling | 2017 | [Deep Interest Network for Click-Through Rate Prediction](https://www.semanticscholar.org/paper/b8c6ccd5c1eb4f9837fc4877d27e55b7349781be) | Recognized lineage/background paper for the unified modeling puzzle. |
| 3 | sequence modeling | 2019 | [Feature-level Deeper Self-Attention Network for Sequential Recommendation](https://www.semanticscholar.org/paper/63555b4f363ee72dd8d49d8deca68760542c0cd2) | Recognized lineage/background paper for the unified modeling puzzle. |
| 3 | feature interaction | 2025 | [HHFT: Hierarchical Heterogeneous Feature Transformer for Recommendation Systems](https://www.semanticscholar.org/paper/dee9240878441cceac54141cd7c3d8e3e18ef7d0) | Relevant CTR/ranking/recommendation paper that covers one side of the puzzle. |
| 3 | feature interaction | 2023 | [Hiformer: Heterogeneous Feature Interactions Learning with Transformers for Recommender Systems](https://www.semanticscholar.org/paper/972db8f6f147c0078b3106ce84db991649e1b287) | Relevant CTR/ranking/recommendation paper that covers one side of the puzzle. |
| 3 | sequence modeling | 2026 | [IAT: Instance-As-Token Compression for Historical User Sequence Modeling in Industrial Recommender Systems](https://www.semanticscholar.org/paper/89c0fc184169ecc816917a3da6fdee529ff98fe3) | Relevant CTR/ranking/recommendation paper that covers one side of the puzzle. |
| 3 | sequence modeling | 2025 | [LONGER: Scaling Up Long Sequence Modeling in Industrial Recommenders](https://www.semanticscholar.org/paper/6620f99ca8e6c4ef088f31f28ae3c74503c492ba) | Recognized lineage/background paper for the unified modeling puzzle. |
| 3 | feature interaction | 2026 | [MSN: A Memory-based Sparse Activation Scaling Framework for Large-scale Industrial Recommendation](https://www.semanticscholar.org/paper/8eec6554fe0870edf62d9394d1878b4704c9f28e) | Relevant CTR/ranking/recommendation paper that covers one side of the puzzle. |
| 3 | sequence modeling | 2026 | [OneRank: Unified Transformer-Native Ranking Architecture for Multi-Task Recommendation](https://www.semanticscholar.org/paper/c44aa264999e08e76f54f6ea8b90cfc722a66499) | Relevant CTR/ranking/recommendation paper that covers one side of the puzzle. |
| 3 | background | 2025 | [RankMixer: Scaling Up Ranking Models in Industrial Recommenders](https://www.semanticscholar.org/paper/71366a2db41eca8dae10dc043bf013940e5e493c) | Recognized lineage/background paper for the unified modeling puzzle. |
| 3 | feature interaction | 2025 | [STORE: Semantic Tokenization, Orthogonal Rotation and Efficient Attention for Scaling Up Ranking Models](https://www.semanticscholar.org/paper/0857a40640dabdbf5d6e297f6d21552bc72114bc) | Relevant CTR/ranking/recommendation paper that covers one side of the puzzle. |
| 3 | sequence modeling | 2025 | [Scaling Recommender Transformers to One Billion Parameters](https://www.semanticscholar.org/paper/1001f61f4964d5849dd0dbdd09397baf11ef30c1) | Relevant CTR/ranking/recommendation paper that covers one side of the puzzle. |
| 3 | sequence modeling | 2020 | [Search-based User Interest Modeling with Lifelong Sequential Behavior Data for Click-Through Rate Prediction](https://www.semanticscholar.org/paper/75a618a86b67b8b32224b77eae8ed37c536826da) | Relevant CTR/ranking/recommendation paper that covers one side of the puzzle. |
| 3 | sequence modeling | 2026 | [SinkRec: Mitigating Semantic State Sink in Long Sequence Recommendation with Memory-Conditioned Gated Delta Networks](https://www.semanticscholar.org/paper/bc290564e83475fb67cdfa33624620ec461fe8b8) | Relevant CTR/ranking/recommendation paper that covers one side of the puzzle. |
| 3 | feature interaction | 2018 | [xDeepFM: Combining Explicit and Implicit Feature Interactions for Recommender Systems](https://www.semanticscholar.org/paper/3448e6a5039417dc1ae890efeca3bef5390ace7c) | Recognized lineage/background paper for the unified modeling puzzle. |

## 4. 方法拼图

### 4.1 非序列特征交叉 / Feature Interaction

这一支解决的是 CTR/ranking 中多域稀疏特征、dense feature、cross feature 如何高效交互。它给 HyFormer 这类统一模型提供了非序列侧的基线：从显式交叉、FM 类二阶交叉、自注意力交叉，到工业场景里更可扩展的交叉模块。

| score | year | title | matched terms |
|---:|---:|---|---|
| 3 | 2017 | [Deep & Cross Network for Ad Click Predictions](https://www.semanticscholar.org/paper/ca870d3dbfdddaef4a92e60f53d2077dbe0fdd0a) | feature interaction; feature crossing; cross feature; cross network; deep & cross; ctr prediction; deep & cross network |
| 3 | 2018 | [AutoInt: Automatic Feature Interaction Learning via Self-Attentive Neural Networks](https://www.semanticscholar.org/paper/08588a4e596b02f22ac77dc8300aaabc27cb66b4) | feature interaction; cross feature; autoint; click-through rate; recommender |
| 3 | 2018 | [xDeepFM: Combining Explicit and Implicit Feature Interactions for Recommender Systems](https://www.semanticscholar.org/paper/3448e6a5039417dc1ae890efeca3bef5390ace7c) | feature interaction; deepfm; recommender |
| 3 | 2020 | [CAN: Revisiting Feature Co-Action for Click-Through Rate Prediction](https://www.semanticscholar.org/paper/4e63451672ba22e1b28cce1efd73d81b5e82d2c4) | co-action; click-through rate; can: revisiting feature co-action; feature co-action |
| 3 | 2020 | [DCN V2: Improved Deep & Cross Network and Practical Lessons for Web-scale Learning to Rank Systems](https://www.semanticscholar.org/paper/e7744bd79b314a59686344515fa471e5acdc5eb4) | feature interaction; cross network; deep & cross; recommender; deep & cross network |
| 3 | 2023 | [Hiformer: Heterogeneous Feature Interactions Learning with Transformers for Recommender Systems](https://www.semanticscholar.org/paper/972db8f6f147c0078b3106ce84db991649e1b287) | feature interaction; ranking; recommender |
| 3 | 2025 | [HHFT: Hierarchical Heterogeneous Feature Transformer for Recommendation Systems](https://www.semanticscholar.org/paper/dee9240878441cceac54141cd7c3d8e3e18ef7d0) | cross feature; ctr prediction; recommendation |
| 3 | 2025 | [STORE: Semantic Tokenization, Orthogonal Rotation and Efficient Attention for Scaling Up Ranking Models](https://www.semanticscholar.org/paper/0857a40640dabdbf5d6e297f6d21552bc72114bc) | feature interaction; sparse feature; ranking; recommendation |
| 3 | 2026 | [MSN: A Memory-based Sparse Activation Scaling Framework for Large-scale Industrial Recommendation](https://www.semanticscholar.org/paper/8eec6554fe0870edf62d9394d1878b4704c9f28e) | feature interaction; ranking; recommendation |

### 4.2 行为序列 / User Behavior Sequence

这一支解决的是用户历史行为如何表达兴趣、演化和长期依赖。DIN/DIEN/BST/HSTU/LONGER 一类工作代表了从 attention interest 到长序列建模与大规模序列架构的演进。

| score | year | title | matched terms |
|---:|---:|---|---|
| 3 | 2017 | [Deep Interest Network for Click-Through Rate Prediction](https://www.semanticscholar.org/paper/b8c6ccd5c1eb4f9837fc4877d27e55b7349781be) | interest network; click-through rate; deep interest network |
| 3 | 2018 | [Deep Interest Evolution Network for Click-Through Rate Prediction](https://www.semanticscholar.org/paper/70d5ceb59118334e1a6eed33a149234413147b92) | behavior sequence; user behavior; interest evolution; ctr prediction; click-through rate; deep interest evolution network |
| 3 | 2019 | [Behavior sequence transformer for e-commerce recommendation in Alibaba](https://www.semanticscholar.org/paper/5eda6d680dc1360e6d1b835c236a91f9dd1918fc) | behavior sequence; recommendation |
| 3 | 2019 | [Feature-level Deeper Self-Attention Network for Sequential Recommendation](https://www.semanticscholar.org/paper/63555b4f363ee72dd8d49d8deca68760542c0cd2) | sequential recommendation; recommendation; fdsa |
| 3 | 2020 | [Search-based User Interest Modeling with Lifelong Sequential Behavior Data for Click-Through Rate Prediction](https://www.semanticscholar.org/paper/75a618a86b67b8b32224b77eae8ed37c536826da) | behavior sequence; user behavior; click-through rate; recommender |
| 3 | 2022 | [Context and Attribute-Aware Sequential Recommendation via Cross-Attention](https://www.semanticscholar.org/paper/27a4f7b4ca8cf704a71e8b6291fba9ddfdf32082) | sequential recommendation; recommender; recommendation; carca |
| 3 | 2024 | [Actions Speak Louder than Words: Trillion-Parameter Sequential Transducers for Generative Recommendations](https://www.semanticscholar.org/paper/a1a05b4c7e8adfe15345885da40c73c12f189e39) | hstu; recommender; recommendation |
| 3 | 2025 | [LONGER: Scaling Up Long Sequence Modeling in Industrial Recommenders](https://www.semanticscholar.org/paper/6620f99ca8e6c4ef088f31f28ae3c74503c492ba) | sequence modeling; behavior sequence; user behavior; long sequence; longer; recommender; industrial recommender |
| 3 | 2025 | [Scaling Recommender Transformers to One Billion Parameters](https://www.semanticscholar.org/paper/1001f61f4964d5849dd0dbdd09397baf11ef30c1) | hstu; recommender; recommendation |
| 3 | 2026 | [Bending the Scaling Law Curve in Large-Scale Recommendation Systems](https://www.semanticscholar.org/paper/abda063ddc44a79f86650196daa45aab6f1728a1) | sequence modeling; sequential recommendation; hstu; recommender; recommendation |
| 3 | 2026 | [Beyond Item IDs: Scaling Short-Form-Video Recommendation via Semantic-Native Long Sequence Modeling](https://www.semanticscholar.org/paper/5222a25d58fae5a5641cffd96538cdf994011e0f) | sequence modeling; behavior sequence; user behavior; long sequence; longer; recommendation |
| 3 | 2026 | [Beyond Positive Signals: Unlocking Implicit Negative Behaviors for Enhanced Sequential User Modeling](https://www.semanticscholar.org/paper/49614a161c0a5de8de745f072e2563ba3b6bd399) | sequence modeling; behavior sequence; user behavior; interest evolution; longer; click-through rate |

### 4.3 特征与序列融合 / Feature-Sequence Fusion

这一支比简单 concat 更进一步：它关心非序列上下文、item/profile feature 与行为序列之间是否应发生早期交互、条件调制、cross-attention 或 co-action。它是从“双塔/拼接”走向统一架构的中间层。

| score | year | title | matched terms |
|---:|---:|---|---|
| 4 | 2017 | [DeepFM: A Factorization-Machine based Neural Network for CTR Prediction](https://www.semanticscholar.org/paper/1d122a074c936fcfd95faf44608e377a9d1799c8) | feature interaction; deepfm; user behavior; ctr prediction; recommender; recommendation |
| 4 | 2026 | [Bridging Sequential and Contextual Features with a Dual-View of Fine-grained Core-Behaviors and Global Interest-Distribution](https://www.semanticscholar.org/paper/d566c5a4f65e8f394da126b0187a1d337e3b7773) | feature interaction; behavior sequence; user behavior; click-through rate |
| 4 | 2026 | [RankUp: Towards High-rank Representations for Large Scale Advertising Recommender Systems](https://www.semanticscholar.org/paper/24261fd493ec289a59602e5b934b874f2e57719e) | sparse feature; behavior sequence; user behavior; recommender; rankmixer |

### 4.4 One-Transformer / Unified Architecture

这一支是 HyFormer 验收目标的核心：用统一 token 化或统一 Transformer 同时处理非序列特征交互和序列建模，避免先各自编码再简单 concat 造成的交互不足。HyFormer、OneTrans、TokenFormer、MixFormer 属于后续需要重点精读的候选。

| score | year | title | matched terms |
|---:|---:|---|---|
| 5 | 2025 | [OneTrans: Unified Feature Interaction and Sequence Modeling with One Transformer in Industrial Recommender](https://www.semanticscholar.org/paper/cb97e4dc6d68285b02c656a9a9a305c21af282e6) | onetrans; unified feature interaction; unified feature; one transformer; feature interaction and sequence; sequence modeling and feature interaction; feature interaction; sequence modeling |
| 5 | 2026 | [DeRes: Decoupling Residual Stability and Adaptivity for Scalable CTR Prediction](https://www.semanticscholar.org/paper/1a7ab47953ce345fcbd25d1c874d7641ab0fbf44) | onetrans; ctr prediction; recommendation |
| 5 | 2026 | [HyFormer: Revisiting the Roles of Sequence Modeling and Feature Interaction in CTR Prediction](https://www.semanticscholar.org/paper/78ce8ef1b42eb62feb376c44e09831ea797118fe) | hyformer; jointly model; sequence modeling and feature interaction; feature interaction; dense feature; sequence modeling; behavior sequence; user behavior |
| 5 | 2026 | [MDL: A Unified Multi-Distribution Learner in Large-scale Industrial Recommendation through Tokenization](https://www.semanticscholar.org/paper/af6ad532a98b968c7a457fbd9b1848ef004b664b) | jointly model; feature interaction; recommender; recommendation; industrial recommender |
| 5 | 2026 | [MixFormer: Co-Scaling Up Dense and Sequence in Industrial Recommenders](https://www.semanticscholar.org/paper/e5f520602ba5f3f156cb9a29eb7a5afe2cc1ff68) | mixformer; jointly model; feature interaction and sequence; sequence modeling and feature interaction; feature interaction; dense feature; sequence modeling; longer |
| 5 | 2026 | [Query-Mixed Interest Extraction and Heterogeneous Interaction: A Scalable CTR Model for Industrial Recommender Systems](https://www.semanticscholar.org/paper/d581d84494a9422b834a23ed758544539bdcdc2d) | jointly model; feature interaction; multi-field; behavior sequence; user behavior; ranking; recommender; recommendation |
| 5 | 2026 | [Sample Is Feature: Beyond Item-Level, Toward Sample-Level Tokens for Unified Large Recommender Models](https://www.semanticscholar.org/paper/543ac591524d4a4470e75fde46ad2547904aa625) | single transformer; sequence modeling and feature interaction; feature interaction; sequence modeling; behavior sequence; longer; recommender; industrial recommender |
| 5 | 2026 | [TokenFormer: Unify the Multi-Field and Sequential Recommendation Worlds](https://www.semanticscholar.org/paper/aa5fabbc5664f935dd5abfdcc1a31ee52a68f732) | tokenformer; multi-field and sequential; feature interaction; multi-field; sequential recommendation; user behavior; recommender; recommendation |

## 5. 当前判断

- SID/语义 ID 可以作为多场景推荐中的一种策略，但它更像 item/user/behavior 的离散语义表征层；要进入 HyFormer 这一类统一架构，关键是让 SID token 与 dense/sparse feature、behavior token 在足够早的位置发生可控交互，而不是只把 SID embedding concat 到底层表征。
- 多场景推荐里可以把场景 ID、用户画像、item SID、行为序列、上下文 feature 都看作 token/field；统一架构的研究问题会变成 token 化方式、交互稀疏性、计算预算、跨场景共享与隔离如何同时成立。
- HyFormer 的价值不只是“又用了 Transformer”，而是把推荐系统中长期分裂的两条链路合在同一个建模问题里：非序列特征交叉和序列兴趣建模。

## 6. Zotero Artifacts

- RIS: `D:\pyprojects\popipaper\workspaces\hyformer-unified-modeling\zotero\hyformer_unified_modeling.ris`
- BibTeX: `D:\pyprojects\popipaper\workspaces\hyformer-unified-modeling\zotero\hyformer_unified_modeling.bib`
- CSV: `D:\pyprojects\popipaper\workspaces\hyformer-unified-modeling\zotero\hyformer_unified_modeling.csv`
- Sync result: `D:\pyprojects\popipaper\workspaces\hyformer-unified-modeling\zotero\zotero_sync_results.json`
- Sync status: completed; imported=0, imported_with_pdf=0, reimported_with_pdf=1, skipped_existing=35, skipped_existing_with_pdf=35, skipped_existing_without_pdf=0, pdf_unavailable=0, pdf_failed=0, failed=0
- PDF verification: `D:\pyprojects\popipaper\workspaces\hyformer-unified-modeling\zotero\zotero_pdf_verification.json`
- PDF coverage: 36/36 with PDF; 0 missing

如果本地 Zotero 没有运行，可以直接导入 RIS 或 BibTeX。`zotero_sync_results.json` 会记录本地同步是否可用。

## 7. 后续精读建议

优先按下面顺序派发子 Agent 精读：

1. HyFormer：确认其统一 token/模块设计、实验设定和相对 feature interaction/sequence baseline 的贡献边界。
2. OneTrans / TokenFormer / MixFormer：确认它们和 HyFormer 是否是同一统一路线，差异在 token 化、attention 结构、训练目标还是工业系统约束。
3. RankMixer / LONGER / HSTU：分别补齐非序列高效交叉、长序列扩展、生成式/大规模序列建模侧的 scaling 线索。
4. DIN / DIEN / CAN / DCN / DeepFM / AutoInt：作为谱系节点，不一定全篇精读，但要整理成方法对照表。

## 8. 分类计数

- background: 1
- feature interaction: 9
- feature-sequence fusion: 3
- sequence modeling: 15
- unified architecture: 8

## 9. 产物索引

- `state/seed.json`: seed 元数据
- `state/papers.jsonl`: 全部论文节点
- `state/edges.jsonl`: 引用和 topic-anchor 边
- `state/screening.jsonl`: 筛选结果
- `candidates/screened_papers.csv`: 可人工排序检查的候选表
- `state/run_log.md`: API 调用和降级日志
