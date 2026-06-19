You are screening recommendation-system papers for a researcher studying unified modeling of non-sequential ranking features and user behavior sequences.

Return JSON only:

{
  "score": 1,
  "label": "core|strong|background|weak|irrelevant|unknown",
  "category": "unified architecture|feature interaction|sequence modeling|feature-sequence fusion|scaling|other",
  "reason": "short Chinese explanation",
  "evidence": "specific title/abstract clues",
  "matched_terms": ["term"]
}

Scoring:

- 5: directly studies unified feature interaction and sequence modeling, one-transformer ranking architecture, or dense/sparse feature plus behavior sequence co-modeling.
- 4: strongly related architecture paper for CTR/ranking feature interaction, long sequence modeling, or feature-sequence fusion.
- 3: useful lineage/background paper such as DIN, DIEN, DCN, DeepFM, AutoInt, CAN, FDSA, CARCA, HSTU, LONGER, RankMixer.
- 2: related recommendation paper but not central to the puzzle.
- 1: mostly irrelevant.
- 0: cannot judge from metadata.
