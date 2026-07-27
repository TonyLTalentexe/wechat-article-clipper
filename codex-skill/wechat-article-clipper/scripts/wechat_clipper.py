#!/usr/bin/env python3
"""
Local WeChat article clipper.

Input: a public mp.weixin.qq.com article URL.
Output: offline Markdown note, original HTML, local images, metadata, image manifest.
"""

from __future__ import annotations

import argparse
import hashlib
import html as html_lib
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import requests
from lxml import html


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36 "
        "MicroMessenger/8.0.50"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,image/apng,*/*;q=0.8"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

IMAGE_HEADERS = {
    **HEADERS,
    "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
    "Referer": "https://mp.weixin.qq.com/",
}

DEFAULT_OUT_ROOT = Path.home() / "Desktop" / "wechat-clips"


def slugify(text: str, max_len: int = 48) -> str:
    text = normalize_text(text)
    text = re.sub(r'[\\/:*?"<>|]+', "-", text)
    text = re.sub(r"\s+", "", text)
    return text[:max_len] or "wechat-article"


def normalize_text(text: str) -> str:
    text = html_lib.unescape(text or "")
    text = text.replace("\u200b", "").replace("\ufeff", "")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n+", "\n", text)
    return text.strip()


def compact_text(text: str) -> str:
    return re.sub(r"\s+", " ", normalize_text(text))


def validate_article_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or (parsed.hostname or "").lower() != "mp.weixin.qq.com":
        raise ValueError("仅支持公开的 mp.weixin.qq.com 文章链接")
    return url


def fetch_html(url: str) -> str:
    response = requests.get(url, headers=HEADERS, timeout=45)
    response.raise_for_status()
    response.encoding = response.encoding or "utf-8"
    return response.text


def parse_metadata(raw: str, doc: html.HtmlElement) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    for prop in ["og:title", "og:description", "og:image"]:
        vals = doc.xpath(f'//meta[@property="{prop}"]/@content')
        if vals:
            metadata[prop] = html_lib.unescape(vals[0]).strip()

    for element_id in ["js_name", "publish_time"]:
        vals = doc.xpath(f'//*[@id="{element_id}"]//text()')
        vals = [normalize_text(v) for v in vals if normalize_text(v)]
        if vals:
            metadata[element_id] = " ".join(vals)

    for key in ["msg_title", "nickname", "createTime", "ct", "oriCreateTime"]:
        match = re.search(
            r"var\s+" + re.escape(key) + r"\s*=\s*['\"](.*?)['\"]",
            raw,
            flags=re.S,
        )
        if match:
            metadata[key] = html_lib.unescape(match.group(1)).strip()

    if "createTime" not in metadata:
        ct = metadata.get("ct") or metadata.get("oriCreateTime")
        if ct and str(ct).isdigit():
            try:
                metadata["createTime"] = datetime.fromtimestamp(int(ct)).strftime(
                    "%Y-%m-%d %H:%M"
                )
            except Exception:
                pass
    return metadata


def is_hidden(element: html.HtmlElement) -> bool:
    style = (element.get("style") or "").replace(" ", "").lower()
    return "display:none" in style or "visibility:hidden" in style


def image_ext_from_url(url: str, content_type: str | None = None) -> str:
    if content_type:
        mapped = {
            "image/jpeg": "jpg",
            "image/png": "png",
            "image/gif": "gif",
            "image/webp": "webp",
        }.get(content_type.split(";")[0].strip().lower())
        if mapped:
            return mapped
    fmt = (parse_qs(urlparse(url).query).get("wx_fmt", [""])[0] or "").lower()
    return {"jpeg": "jpg", "jpg": "jpg", "png": "png", "gif": "gif", "webp": "webp"}.get(
        fmt, "img"
    )


def normalize_url(url: str | None) -> str | None:
    if not url:
        return None
    url = html_lib.unescape(url).strip()
    if not url:
        return None
    if url.startswith("//"):
        url = "https:" + url
    return url


def collect_images(
    content: html.HtmlElement, metadata: dict[str, Any]
) -> list[dict[str, Any]]:
    images: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(source: str, url: str | None, attrs: dict[str, Any] | None = None) -> None:
        normalized = normalize_url(url)
        if not normalized or normalized in seen:
            return
        seen.add(normalized)
        record = {"source": source, "url": normalized}
        if attrs:
            record.update(attrs)
        images.append(record)

    add("cover", metadata.get("og:image"))
    for img in content.xpath(".//img"):
        add(
            "article",
            img.get("data-src") or img.get("src"),
            {
                "data_type": img.get("data-type"),
                "data_w": img.get("data-w"),
                "data_ratio": img.get("data-ratio"),
            },
        )
    return images


def download_images(
    images: list[dict[str, Any]],
    image_dir: Path,
) -> dict[str, str]:
    image_dir.mkdir(parents=True, exist_ok=True)
    url_to_rel: dict[str, str] = {}
    for idx, record in enumerate(images, 1):
        url = record["url"]
        ext = image_ext_from_url(url)
        name = f"{idx:02d}-{record['source']}.{ext}"
        path = image_dir / name
        try:
            response = requests.get(url, headers=IMAGE_HEADERS, timeout=45)
            response.raise_for_status()
            content_type = response.headers.get("content-type", "").split(";")[0].strip()
            actual_ext = image_ext_from_url(url, content_type)
            if actual_ext != ext:
                path = image_dir / f"{idx:02d}-{record['source']}.{actual_ext}"
            path.write_bytes(response.content)
            record["download_status"] = "ok"
            record["content_type"] = content_type
            record["bytes"] = len(response.content)
            record["relative_path"] = f"images/{path.name}"
            record["local_path"] = str(path)
            url_to_rel[url] = record["relative_path"]
        except Exception as exc:
            record["download_status"] = "failed"
            record["error"] = str(exc)
    return url_to_rel


def classify_paragraph(element: html.HtmlElement, text: str) -> str:
    if text in {"GL Ventures", "GLV划重点"}:
        return "label"
    has_strong = bool(element.xpath(".//strong"))
    no_sentence_end = not text.endswith(("。", "；", "，", "：", ".", ";", ",", ":"))
    if len(text) <= 34 and no_sentence_end:
        return "heading"
    if len(text) <= 46 and has_strong and no_sentence_end:
        return "heading"
    return "paragraph"


def extract_items(
    content: html.HtmlElement,
    url_to_rel: dict[str, str],
) -> list[dict[str, str]]:
    for el in content.xpath(".//script|.//style|.//mp-style-type"):
        parent = el.getparent()
        if parent is not None:
            parent.remove(el)

    items: list[dict[str, str]] = []
    last_text = ""
    last_image = ""
    for element in content.iter():
        if not isinstance(element.tag, str) or is_hidden(element):
            continue
        tag = element.tag.lower()
        if tag == "img":
            src = normalize_url(element.get("data-src") or element.get("src"))
            rel = url_to_rel.get(src or "", src or "")
            if rel and rel != last_image:
                items.append({"type": "image", "value": rel})
                last_image = rel
            last_text = ""
            continue
        if tag == "p":
            text = compact_text("".join(element.itertext()))
            if not text or text == last_text:
                continue
            items.append(
                {
                    "type": classify_paragraph(element, text),
                    "value": text,
                }
            )
            last_text = text
            last_image = ""
    return items


def write_markdown(
    output_path: Path,
    metadata: dict[str, Any],
    source_url: str,
    items: list[dict[str, str]],
    images: list[dict[str, Any]],
    content_text: str,
) -> None:
    title = metadata.get("msg_title") or metadata.get("og:title") or "微信文章剪藏"
    account = metadata.get("js_name") or metadata.get("nickname") or ""
    created = metadata.get("createTime") or ""

    lines: list[str] = [
        f"# {title}",
        "",
        "> 本地剪藏版：按“印象笔记式”流程生成，保存公开页面源码、正文结构、本地图片和原文链接。",
        "",
        "## 元信息",
        "",
        f"- 来源：{account}",
        f"- 原文：{source_url}",
        f"- 发布时间：{created}",
        f"- 页面摘要：{metadata.get('og:description', '')}",
        f"- 正文字数粗略统计：{len(compact_text(content_text))} 字符",
        f"- 图片数量：{len(images)}",
        "- 原始页面：`page.html`",
        "- 图片清单：`image_manifest.json`",
        "",
        "## 正文剪藏",
        "",
    ]

    cover = next((img.get("relative_path") for img in images if img.get("source") == "cover"), None)
    if cover:
        lines.extend([f"![封面图]({cover})", ""])

    image_index = 0
    for item in items:
        kind = item["type"]
        value = item["value"]
        if kind == "image":
            if value == cover:
                continue
            image_index += 1
            lines.extend([f"![图片 {image_index:02d}]({value})", ""])
        elif kind == "heading":
            lines.extend([f"### {value}", ""])
        elif kind == "label":
            if value:
                lines.extend([f"*{value}*", ""])
        else:
            lines.extend([value, ""])

    lines.extend(["## 图片资产", ""])
    for idx, image in enumerate(images, 1):
        lines.append(
            f"- 图片 {idx:02d}：`{image.get('relative_path', '')}`，"
            f"来源位置：{image.get('source', '')}，状态：{image.get('download_status', '')}"
        )
    lines.append("")
    output_path.write_text("\n".join(lines), encoding="utf-8")


def clip(url: str, out_root: Path) -> Path:
    validate_article_url(url)
    raw = fetch_html(url)
    doc = html.fromstring(raw)
    metadata = parse_metadata(raw, doc)
    title = metadata.get("msg_title") or metadata.get("og:title") or "微信文章剪藏"
    short_hash = hashlib.sha1(url.encode("utf-8")).hexdigest()[:8]
    article_dir = out_root / f"{slugify(title)}-{short_hash}"
    article_dir.mkdir(parents=True, exist_ok=True)

    page_path = article_dir / "page.html"
    page_path.write_text(raw, encoding="utf-8")

    try:
        content = doc.get_element_by_id("js_content")
    except KeyError:
        raise RuntimeError("未找到微信公众号正文容器 #js_content")

    content_text = "".join(content.itertext())
    images = collect_images(content, metadata)
    url_to_rel = download_images(images, article_dir / "images")
    items = extract_items(content, url_to_rel)

    (article_dir / "metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (article_dir / "image_manifest.json").write_text(
        json.dumps(images, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    output_path = article_dir / f"{slugify(title)}-剪藏版.md"
    write_markdown(output_path, metadata, url, items, images, content_text)
    return output_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Clip a public WeChat article locally.")
    parser.add_argument("url", help="mp.weixin.qq.com article URL")
    parser.add_argument(
        "--out-root",
        default=str(DEFAULT_OUT_ROOT),
        help="Output root directory",
    )
    args = parser.parse_args()

    try:
        output_path = clip(args.url, Path(args.out_root).expanduser())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(output_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
