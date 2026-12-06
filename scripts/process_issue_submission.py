#!/usr/bin/env python3
"""
解析并校验 GitHub Issue Form（submit_look.yml）提交的滤镜投稿，
支持从 Issue 正文中提取粘贴的 JSON 配方或附件链接（.json / .zplook），
并写出 looks/<look_id>/meta.json 与 recipe.json。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.zplook_tool import (  # noqa: E402
    unpack_zplook_bundle,
    validate_meta,
    validate_recipe,
)

MAX_ATTACHMENT_BYTES = 512 * 1024
URL_RE = re.compile(r"https://[^\s)\]>\"']+")
CODE_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)


def parse_issue_form(body: str) -> dict[str, str]:
    """解析 GitHub Issue Form 生成的 `### Heading` 分段内容。"""
    sections: dict[str, list[str]] = {}
    current_key: str | None = None
    for line in body.splitlines():
        if line.startswith("### "):
            current_key = line[4:].strip()
            sections[current_key] = []
        elif current_key is not None:
            sections[current_key].append(line)
    return {k: "\n".join(v).strip() for k, v in sections.items()}


def _find_section(sections: dict[str, str], keyword: str) -> str:
    kw = keyword.lower()
    for k, v in sections.items():
        if kw in k.lower():
            return v.strip()
    return ""


def _default_url_fetcher(url: str) -> bytes:
    if not (
        url.startswith("https://github.com/")
        or url.startswith("https://raw.githubusercontent.com/")
        or url.startswith("https://objects.githubusercontent.com/")
    ):
        raise ValueError(f"仅允许从 GitHub 官方附件域名拉取文件: {url}")

    headers = {"User-Agent": "ZVE10-Looks-Bot/1.0"}
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token and url.startswith("https://github.com/"):
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = resp.read(MAX_ATTACHMENT_BYTES + 1)
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise ValueError(f"附件体积超出 512KB 上限: {url}")
    return data


def _extract_recipe_object(
    field_text: str,
    calib_perm: list[int],
    default_license: str,
    fetcher: Callable[[str], bytes],
) -> dict[str, Any]:
    # 1. 优先尝试解析正文中的 ```json ... ``` 或裸 JSON
    m_code = CODE_BLOCK_RE.search(field_text)
    if m_code:
        recipe = json.loads(m_code.group(1))
        validate_recipe(recipe)
        return recipe

    stripped = field_text.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        recipe = json.loads(stripped)
        validate_recipe(recipe)
        return recipe

    # 2. 尝试解析上传到 GitHub 的附件链接（.json 或单条目 .zplook）
    urls = URL_RE.findall(field_text)
    for url in urls:
        raw = fetcher(url)
        if raw.startswith(b"ZPLOOK01"):
            entries = unpack_zplook_bundle(raw, lut3d_perm=calib_perm, default_license=default_license)
            if len(entries) != 1:
                raise ValueError(f"Issue 投稿的 .zplook 必须恰好包含 1 款滤镜（当前 {len(entries)} 款）")
            return entries[0]["recipe"]
        try:
            recipe = json.loads(raw.decode("utf-8"))
        except Exception:
            continue
        if isinstance(recipe, dict) and recipe.get("format") == "zvp-color-look-v1":
            validate_recipe(recipe)
            return recipe

    raise ValueError("未在投稿正文中找到有效的 `zvp-color-look-v1` JSON 或 `.zplook` 附件")


def build_submission_payload(
    body: str,
    looks_dir: Path,
    calib_path: Path,
    issue_author: str,
    fetcher: Callable[[str], bytes] | None = None,
) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    sections = parse_issue_form(body)
    look_id = _find_section(sections, "look_id")
    name = _find_section(sections, "Name")
    short_name = _find_section(sections, "Short Name")
    category = _find_section(sections, "Category")
    input_space = _find_section(sections, "Input Space") or "srgb"
    lic = _find_section(sections, "License") or "CC0-1.0"
    desc = _find_section(sections, "风格特点")
    recipe_field = _find_section(sections, "配方文件")

    author = re.sub(r"[^A-Za-z0-9_.-]+", "", issue_author.strip()) or "community"
    meta: dict[str, Any] = {
        "id": look_id,
        "name": name,
        "short": short_name,
        "category": category,
        "input_space": input_space,
        "author": author,
        "license": lic,
        "description": desc,
        "tags": [category.lower(), input_space.lower()],
        "adjust": [0, 0, 0, 0, 0, 10],
    }
    validate_meta(meta)

    target_dir = looks_dir / look_id
    if target_dir.exists():
        raise ValueError(f"look_id={look_id!r} 已存在，请更换唯一 ID")

    calib = json.loads(calib_path.read_text(encoding="utf-8"))
    perm = list(calib["stock_reference"]["lut3d_perm"])
    recipe = _extract_recipe_object(
        recipe_field,
        calib_perm=perm,
        default_license=lic,
        fetcher=fetcher or _default_url_fetcher,
    )
    recipe["name"] = name
    recipe["license"] = lic
    validate_recipe(recipe)
    return target_dir, meta, recipe


def main() -> int:
    parser = argparse.ArgumentParser(description="解析并校验 GitHub Issue 滤镜投稿")
    parser.add_argument("--body-file", type=Path, required=True)
    parser.add_argument("--author", type=str, required=True)
    parser.add_argument("--looks-dir", type=Path, default=Path("looks"))
    parser.add_argument("--calib", type=Path, default=Path("calibration/zve10_calibrated_response.json"))
    parser.add_argument("--write", action="store_true", help="将校验通过的 meta.json 与 recipe.json 写入 looks/<id>/")
    parser.add_argument("--out-id-file", type=Path, default=None, help="写入解析出的 look_id")
    args = parser.parse_args()

    body = args.body_file.read_text(encoding="utf-8")
    target_dir, meta, recipe = build_submission_payload(
        body=body,
        looks_dir=args.looks_dir,
        calib_path=args.calib,
        issue_author=args.author,
    )

    if args.write:
        target_dir.mkdir(parents=True, exist_ok=False)
        (target_dir / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (target_dir / "recipe.json").write_text(
            json.dumps(recipe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    if args.out_id_file:
        args.out_id_file.write_text(str(meta["id"]), encoding="utf-8")

    print(f"OK validated submission: {meta['id']} ({meta['name']}, {meta['category']}, {meta['license']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
