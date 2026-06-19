# Zotero PDF 附件补全说明

本文档说明 PopiPaper 如何把 PDF 挂到 Zotero 条目下，以及为什么对“已经存在但没有 PDF 的旧条目”不能原地补附件。

## 背景

最初的 `popipaper zotero sync` 只调用 Zotero Connector 的 `saveItems` 创建元数据条目，没有继续调用 `saveAttachment`，所以 Zotero 中能看到论文条目，但看不到 PDF 子附件。

修复后的策略是：

1. 新导入条目时，在同一个 Zotero Connector session 里创建条目并立即挂 PDF。
2. 如果 Zotero 里已有同名条目且已有 PDF，则跳过。
3. 如果 Zotero 里已有同名条目但没有 PDF，则默认跳过；只有显式传 `--reimport-missing-pdf` 时，才重新导入一份带 PDF 的条目。

第 3 点会产生重复条目，这是 Zotero 本地接口限制导致的有意识取舍。

## 为什么不能直接给旧条目补 PDF

Zotero 本地有两个接口：

- Local API: `http://127.0.0.1:23119/api/...`
- Connector API: `http://127.0.0.1:23119/connector/...`

在当前使用的 Zotero 9 本地接口中，Local API 适合读取条目、查重、读取 children，但不能稳定用于创建子附件。

Connector API 的 `saveAttachment` 也不是“给任意 Zotero item key 补附件”的通用接口。它要求附件挂到同一个 Connector session 中刚刚由 `saveItems` 创建的临时 `connector_item_id` 上。

实测如果直接把已有 Zotero item key 作为 `parentItemID` 调用：

```text
POST /connector/saveAttachment
```

会返回：

```text
SESSION_NOT_FOUND
```

所以正确方式不是“原地给旧条目补附件”，而是：

- 新条目：`saveItems` 后立刻用同一个 `sessionID` + `connector_item_id` 调 `saveAttachment`。
- 旧条目无 PDF：重新导入一份带 PDF 的条目，然后后续在 Zotero 里人工合并或清理旧条目。

## PDF URL 解析顺序

实现位置：[src/popipaper/zotero/client.py](../src/popipaper/zotero/client.py)

PopiPaper 会按以下顺序解析 PDF：

1. `paper.pdf_url`
2. `KNOWN_PDF_BY_TITLE` 中的人工补充映射
3. `paper.arxiv_id` 推导为 `https://arxiv.org/pdf/<arxiv_id>`
4. DOI 形如 `10.48550/arXiv.<id>` 时推导为 arXiv PDF
5. 仍然没有 PDF URL，则记录到 `pdf_unavailable`

例如 CAN 这篇：

```text
CAN: Revisiting Feature Co-Action for Click-Through Rate Prediction
```

Semantic Scholar 元数据没有给出可用 PDF URL/arXiv ID，但 DBLP 记录为 CoRR `abs/2011.05625`：

```text
https://dblp.org/rec/journals/corr/abs-2011-05625.html
```

因此代码中补了标题到 PDF 的映射：

```text
https://arxiv.org/pdf/2011.05625
```

## 同步命令

默认同步会尝试挂 PDF：

```powershell
uv run popipaper zotero sync hyformer-unified-modeling --min-score 3
```

如果只想导入元数据，不要 PDF：

```powershell
uv run popipaper zotero sync hyformer-unified-modeling --min-score 3 --no-pdf
```

如果 Zotero 中已有同名条目但缺 PDF，并且接受重新导入一份带 PDF 的重复条目：

```powershell
uv run popipaper zotero sync hyformer-unified-modeling --min-score 3 --reimport-missing-pdf
```

这次 HyFormer workspace 的补 PDF 使用的是最后一条命令。

## 同步结果字段

同步结果写入：

```text
workspaces/<workspace>/zotero/zotero_sync_results.json
```

重要字段：

- `imported`: 本轮新导入的条目。
- `imported_with_pdf`: 本轮新导入且成功挂 PDF 的条目。
- `reimported_with_pdf`: Zotero 已有同名条目但无 PDF，本轮重新导入了带 PDF 的条目。
- `skipped_existing`: Zotero 已有同名条目，本轮跳过。
- `skipped_existing_with_pdf`: 已有条目且已经有 PDF。
- `skipped_existing_without_pdf`: 已有条目但无 PDF，且本轮没有设置 `--reimport-missing-pdf` 或无法解析 PDF。
- `pdf_unavailable`: 没有可用 PDF URL。
- `pdf_failed`: 有 PDF URL，但下载或挂载失败。
- `failed`: 非 PDF 相关失败。

## 验证方法

不要只看同步日志，应该用 Zotero Local API 读取每个条目的 children 来验证 PDF 是否真的存在。

本项目会把验证结果写入：

```text
workspaces/<workspace>/zotero/zotero_pdf_verification.json
```

验证逻辑：

1. 读取 workspace 中 `score >= 3` 的论文。
2. 用 Zotero Local API 按标题查找父条目。
3. 调用：

```text
GET /api/users/0/items/<itemKey>/children
```

4. 统计 `contentType == application/pdf` 的子附件数量。

HyFormer workspace 当前验证结果：

```json
{
  "selected_count": 36,
  "with_pdf_count": 36,
  "without_pdf_count": 0
}
```

## 注意事项

- `--reimport-missing-pdf` 会制造重复条目；它是为了绕过 Zotero 本地接口不能原地补附件的限制。
- PopiPaper 不会自动删除旧的 metadata-only 条目，避免误删用户 Zotero 库中的手工笔记、标签或关系。
- PDF URL 可能失效、被出版社拦截、返回 HTML 页面或需要权限；这类情况会进入 `pdf_failed`。
- 对 ACM/AAAI/IJCAI 等站点，能否下载 PDF 取决于公开链接是否直接返回 PDF。
- 如果后续配置 Zotero Web API key，可以另做一条“按 item key 上传附件”的实现路径，但这不属于当前本地 Connector-only 方案。
