import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wechat_article_clipper import clipper


ARTICLE_HTML = """<!doctype html>
<html>
  <head>
    <meta property="og:title" content="公开文章测试">
    <meta property="og:description" content="离线测试摘要">
    <meta property="og:image" content="https://mmbiz.qpic.cn/cover?wx_fmt=png">
  </head>
  <body>
    <span id="js_name">测试公众号</span>
    <span id="publish_time">2026-07-27</span>
    <div id="js_content">
      <p><strong>测试标题</strong></p>
      <p>这是公开文章正文。</p>
      <img data-src="https://mmbiz.qpic.cn/body?wx_fmt=webp">
    </div>
  </body>
</html>
"""


class FakeResponse:
    def __init__(self, *, text="", content=b"", content_type="text/html"):
        self.text = text
        self.content = content
        self.headers = {"content-type": content_type}
        self.encoding = "utf-8"

    def raise_for_status(self):
        return None


def fake_get(url, **_kwargs):
    if url.startswith("https://mp.weixin.qq.com/"):
        return FakeResponse(text=ARTICLE_HTML)
    return FakeResponse(content=b"fake-image", content_type="image/webp")


class ClipperTests(unittest.TestCase):
    def test_rejects_non_wechat_urls(self):
        with self.assertRaisesRegex(ValueError, "mp.weixin.qq.com"):
            clipper.validate_article_url("https://example.com/article")

    @patch.object(clipper.requests, "get", side_effect=fake_get)
    def test_offline_end_to_end_bundle(self, _mock_get):
        with tempfile.TemporaryDirectory() as tmp:
            markdown_path = clipper.clip(
                "https://mp.weixin.qq.com/s/OFFLINE_TEST",
                Path(tmp),
            )
            article_dir = markdown_path.parent

            self.assertTrue(markdown_path.exists())
            self.assertTrue((article_dir / "page.html").exists())

            metadata = json.loads((article_dir / "metadata.json").read_text("utf-8"))
            manifest = json.loads((article_dir / "image_manifest.json").read_text("utf-8"))
            self.assertEqual(metadata["og:title"], "公开文章测试")
            self.assertEqual(len(manifest), 2)
            self.assertTrue(all(item["download_status"] == "ok" for item in manifest))

            image_refs = []
            missing = []
            for line in markdown_path.read_text("utf-8").splitlines():
                if line.startswith("![") and "](" in line and line.endswith(")"):
                    relative_path = line.rsplit("](", 1)[1][:-1]
                    image_refs.append(relative_path)
                    if not (article_dir / relative_path).exists():
                        missing.append(relative_path)

            self.assertEqual(len(image_refs), 2)
            self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
