from __future__ import annotations

import json
import struct
import sys
import zlib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.build_site import build_site  # noqa: E402
from scripts.process_issue_submission import build_submission_payload  # noqa: E402
from scripts.zplook_tool import (  # noqa: E402
    ZPLOOK_ENTRY_SIZE,
    ZPLOOK_HEADER_SIZE,
    pack_zplook_bundle,
    pack_zplook_entry,
    unpack_zplook_bundle,
    validate_looks_tree,
    validate_meta,
)

CALIB_PATH = REPO_ROOT / "calibration" / "zve10_calibrated_response.json"


def test_pack_unpack_roundtrip_matches_starter_bundles() -> None:
    calib = json.loads(CALIB_PATH.read_text(encoding="utf-8"))
    perm = list(calib["stock_reference"]["lut3d_perm"])

    plugin_lut_dir = REPO_ROOT.parent / "ZVE10-Plugin" / "assets" / "lut"
    if not plugin_lut_dir.is_dir():
        pytest.skip("sibling ZVE10-Plugin assets/lut not present")

    for name in ("zvp_fuji12.zplook", "zvp_arri10.zplook"):
        raw = (plugin_lut_dir / name).read_bytes()
        unpacked = unpack_zplook_bundle(raw, lut3d_perm=perm)
        repacked_entries = [
            pack_zplook_entry(
                u["recipe"],
                u["id"],
                u["name"],
                u["short"],
                tuple(u["adjust"]),  # type: ignore[arg-type]
            )
            for u in unpacked
        ]
        repacked = pack_zplook_bundle(repacked_entries)
        assert repacked == raw, f"round-trip mismatch for {name}"


def test_corrupt_crc_is_rejected() -> None:
    items = validate_looks_tree(REPO_ROOT / "looks")
    assert len(items) > 0
    bundle = bytearray(pack_zplook_bundle([it["entry_bytes"] for it in items[:2]]))
    bundle[-1] ^= 0xFF
    with pytest.raises(ValueError, match="CRC32"):
        unpack_zplook_bundle(bytes(bundle))

    # Corrupt single entry byte and recompute footer to verify per-entry CRC check
    bundle2 = bytearray(pack_zplook_bundle([items[0]["entry_bytes"]]))
    bundle2[ZPLOOK_HEADER_SIZE + 120] ^= 0x01
    new_footer = zlib.crc32(bundle2[:-4]) & 0xFFFFFFFF
    struct.pack_into("<I", bundle2, len(bundle2) - 4, new_footer)
    with pytest.raises(ValueError, match="条目 #0 CRC32"):
        unpack_zplook_bundle(bytes(bundle2))


def test_looks_tree_is_valid_and_unique() -> None:
    items = validate_looks_tree(REPO_ROOT / "looks")
    assert len(items) >= 21
    assert all(len(it["entry_bytes"]) == ZPLOOK_ENTRY_SIZE for it in items)


def test_meta_rejects_trademark_names() -> None:
    bad = {
        "id": "demo-fuji-provia",
        "name": "Demo Look",
        "short": "DEMO",
        "category": "Film",
        "input_space": "srgb",
        "author": "alice",
        "license": "CC0-1.0",
        "tags": ["film"],
        "adjust": [0, 0, 0, 0, 0, 10],
    }
    with pytest.raises(ValueError, match="商标"):
        validate_meta(bad)
    bad["id"] = "demo-clean-film"
    bad["name"] = "Classic Leica Look"
    with pytest.raises(ValueError, match="商标"):
        validate_meta(bad)


def test_build_site_outputs_valid_catalog_and_bundles() -> None:
    build_site(REPO_ROOT)
    cat = json.loads((REPO_ROOT / "site" / "data" / "catalog.json").read_text(encoding="utf-8"))
    assert cat["count"] >= 21
    assert len(cat["looks"]) == cat["count"]
    assert len(cat["samples"]) == 4
    assert (REPO_ROOT / "site" / "data" / "calibration.json").is_file()
    for sc in cat["samples"]:
        assert (REPO_ROOT / "site" / sc["image"]).is_file()
    for lk in cat["looks"]:
        assert set(lk["previews"].keys()) == {"landscape", "portrait", "night", "street"}
        for rel in lk["previews"].values():
            assert (REPO_ROOT / "site" / rel).is_file()
    for b in cat["bundles"]:
        raw = (REPO_ROOT / "site" / b["file"]).read_bytes()
        unpacked = unpack_zplook_bundle(raw)
        assert len(unpacked) == b["count"]


def test_process_issue_submission_json_and_zplook_attachment(tmp_path: Path) -> None:
    sample_recipe = json.loads(
        (REPO_ROOT / "looks" / "film-std-slide" / "recipe.json").read_text(encoding="utf-8")
    )
    body_json = f"""### 滤镜唯一 ID (look_id)
alice-soft-amber

### 显示名称 (Name)
Soft Amber

### 相机短名 (Short Name)
SAMB

### 风格分类 (Category)
Film

### 训练输入域 (Input Space)
srgb

### 开源再分发协议 (License)
CC0-1.0

### 风格特点与使用建议
柔和暖调胶片色彩。

### 配方文件 (recipe.json / .zplook 附件)
```json
{json.dumps(sample_recipe)}
```
"""
    tdir, meta, recipe = build_submission_payload(
        body=body_json,
        looks_dir=REPO_ROOT / "looks",
        calib_path=CALIB_PATH,
        issue_author="alice-dev",
    )
    assert tdir == REPO_ROOT / "looks" / "alice-soft-amber"
    assert meta["author"] == "alice-dev"
    assert meta["license"] == "CC0-1.0"
    assert recipe["name"] == "Soft Amber"

    # 测试通过 .zplook 单条目附件链接提交
    single_entry = pack_zplook_entry(sample_recipe, "alice-soft-amber", "Soft Amber", "SAMB")
    single_bundle = pack_zplook_bundle([single_entry])
    body_url = body_json.split("### 配方文件")[0] + "### 配方文件 (recipe.json / .zplook 附件)\n[soft.zplook](https://github.com/user-attachments/files/123/soft.zplook)\n"
    _, meta2, recipe2 = build_submission_payload(
        body=body_url,
        looks_dir=tmp_path,
        calib_path=CALIB_PATH,
        issue_author="alice-dev",
        fetcher=lambda url: single_bundle,
    )
    assert meta2["id"] == "alice-soft-amber"
    assert recipe2["license"] == "CC0-1.0"

    # 已存在 ID 与商标词均应被拒绝
    with pytest.raises(ValueError, match="已存在"):
        build_submission_payload(
            body=body_json.replace("alice-soft-amber", "film-std-slide"),
            looks_dir=REPO_ROOT / "looks",
            calib_path=CALIB_PATH,
            issue_author="alice-dev",
        )
    with pytest.raises(ValueError, match="商标"):
        build_submission_payload(
            body=body_json.replace("Soft Amber", "Classic Fuji Look"),
            looks_dir=tmp_path,
            calib_path=CALIB_PATH,
            issue_author="alice-dev",
        )
