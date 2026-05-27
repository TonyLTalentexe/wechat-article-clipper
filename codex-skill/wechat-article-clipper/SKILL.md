---
name: wechat-article-clipper
description: |
  印象笔记式微信公众号剪藏。Use when the user provides a mp.weixin.qq.com 微信公众号文章链接 and wants it saved, clipped, converted, 本地化, 离线保存, 生成 Markdown/文档包, or asks for “印象笔记式剪藏”. This skill turns public WeChat article links into local document bundles with original HTML, metadata, downloaded images, and an offline Markdown note. It is not for publishing or formatting drafts for the WeChat backend.
---

# WeChat Article Clipper

## 定位

把公开微信公众号文章链接转换成本地化文档包，类似“印象笔记剪藏”：

- 保存公开页面源码，便于之后核验。
- 解析正文容器 `#js_content`。
- 提取标题、公众号、发布时间、摘要、封面图。
- 下载正文图片和封面图到本地。
- 重写 Markdown 图片路径，生成离线可读文档。
- 输出 `metadata.json` 和 `image_manifest.json`，保留可追溯证据。

这个 skill 的目标是“保存成知识资产”，不是简单摘要，也不是公众号发布排版。

## 触发条件

使用本 skill 当用户说：

- “把这个微信公众号链接保存成本地文档”
- “印象笔记式剪藏”
- “微信公众号文章转 Markdown”
- “把 mp.weixin.qq.com 链接本地化”
- “保存微信文章，图片也保存”
- “这个公众号链接转成离线文档包”

如果用户要把已有 Markdown/长文排成可上传微信公众平台的 DOCX，使用 `wechat-article-packager`，不要用本 skill。

## 硬边界

1. 只处理用户给出的公开链接或本地已保存 HTML。
2. 不绕过登录、付费、权限、验证码或浏览器安全限制。
3. 不用 Computer Use 或 Chrome 插件强行访问被策略拒绝的 `mp.weixin.qq.com` 页面。
4. 若公开 HTML 无法读取正文，说明限制并请求用户提供页面源码、另存网页或复制内容。
5. 默认输出本地文档包，不主动上传到云端或发送给第三方。
6. Markdown 可以包含原文正文和本地图片，用于用户个人归档；最终回答只给文件路径和状态，不长篇复述全文。

## 标准输出

默认输出根目录：

```text
~/Desktop/wechat-clips/
```

每篇文章生成一个独立目录：

```text
文章标题-短哈希/
├── 文章标题-剪藏版.md
├── page.html
├── metadata.json
├── image_manifest.json
└── images/
    ├── 01-cover.webp
    └── 02-article.webp
```

其中：

- `*-剪藏版.md`：离线 Markdown 笔记，正文图片路径已改成本地相对路径。
- `page.html`：公开页面源码。
- `metadata.json`：标题、摘要、公众号、发布时间等元信息。
- `image_manifest.json`：图片原始 URL、本地路径、下载状态和大小。
- `images/`：本地图片资产。

## 工作流

1. 识别 URL 是否为 `mp.weixin.qq.com`。
2. 运行剪藏脚本。
3. 检查输出目录是否生成。
4. 校验 Markdown 图片引用是否都能对应本地文件。
5. 报告结果：Markdown 路径、原始页面路径、图片数量、失败项。

## 首选命令

```bash
python3 ~/.codex/skills/wechat-article-clipper/scripts/wechat_clipper.py \
  "https://mp.weixin.qq.com/s/ARTICLE_ID" \
  --out-root ~/Desktop/wechat-clips
```

脚本成功时会打印生成的 Markdown 路径。

## 验证命令

将 `$ARTICLE_DIR` 替换为脚本生成的文章目录：

```bash
python3 - <<'PY'
from pathlib import Path
article_dir = Path("$ARTICLE_DIR")
mds = sorted(article_dir.glob("*-剪藏版.md"))
if not mds:
    raise SystemExit("missing markdown")
md = mds[0]
missing = []
refs = []
for line in md.read_text("utf-8").splitlines():
    if line.startswith("![") and "](" in line and line.endswith(")"):
        rel = line.rsplit("](", 1)[1][:-1]
        refs.append(rel)
        if not (article_dir / rel).exists():
            missing.append(rel)
print({"markdown": str(md), "image_refs": len(refs), "missing": missing})
PY
```

## 失败处理

常见失败：

- `未找到微信公众号正文容器 #js_content`：页面不是标准公众号文章，或公开 HTML 只返回错误页。
- 图片下载失败：保留原始 URL 和失败原因在 `image_manifest.json`，不要谎称完整保存。
- 公开抓取失败：报告状态码/错误原因，请用户提供页面源码或另存网页。

如果只有 Chrome 插件访问失败，但公开 HTML 可读，继续用脚本剪藏；不要把 Chrome 插件失败当作任务失败。

## 输出口径

最终回复保持简短：

- “已生成本地剪藏版”
- 给出 Markdown、原始页面、图片清单路径
- 说明图片数量、是否有缺失

不要在聊天里粘贴全文。
