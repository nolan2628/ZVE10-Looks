#!/usr/bin/env python3
"""
ZVE10-Looks 社区滤镜校验、解包与打包核心库 / CLI 工具。

严格对齐 ZVE10-Plugin `ZPLOOK01` 二进制规范：
  - Header : 24B (<8s I I I I: magic="ZPLOOK01", version=1, count, entry_size=2604, flags=0)
  - Entry  : 2604B (id[32], name[64], short[8], adjust[6]+pad[2], ch_mask, flags,
             photo_mat[9h], live_mat[9h], photo_coef[8h], live_coef[8h],
             lut_misc[4B], lut_words[405I], sub0_y96[96I], sub1_y96[96I],
             sub0_exps[9B], sub1_exps[9B], pad[2B], entry_crc32[I])
  - Footer : 4B IEEE CRC32 (header + all entries)
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import zlib
from pathlib import Path
from typing import Any

ZPLOOK_MAGIC = b"ZPLOOK01"
ZPLOOK_VERSION = 1
ZPLOOK_MAX_LOOKS = 64
ZPLOOK_HEADER_SIZE = 24
ZPLOOK_ENTRY_SIZE = 2604

FLAG_FORCE_LUT_WRITE = 1 << 0
FLAG_MATRIX_MUL = 1 << 1

CH_MATRIX = 1 << 0
CH_COEF8 = 1 << 1
CH_GAMMA96 = 1 << 2
CH_LUT3D = 1 << 3

LOOK_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,30}$")
ALLOWED_CATEGORIES = ("Film", "Cinema", "Portrait", "B&W", "Landscape", "Creative", "Other")
ALLOWED_INPUT_SPACES = ("srgb", "slog3", "linear", "prophoto18")
ALLOWED_LICENSES = ("CC0-1.0", "MIT", "CC-BY-4.0", "GPL-3.0-or-later")
FORBIDDEN_TRADEMARKS = (
    "fuji",
    "fujifilm",
    "provia",
    "velvia",
    "astia",
    "classicchrome",
    "classicneg",
    "reala",
    "nostalgicneg",
    "eterna",
    "pro neg",
    "proneghi",
    "pronegstd",
    "arri",
    "alexa",
    "kodak",
    "eastman",
    "portra",
    "gold200",
    "leica",
    "hasselblad",
    "ricoh",
    "pentax",
    "lumix",
    "panasonic",
    "sony",
    "canon",
    "nikon",
)


def _check_no_trademark(text: str, field_name: str) -> None:
    norm = re.sub(r"[^a-z0-9]+", "", text.lower()).replace("portrait", " ")
    for tm in FORBIDDEN_TRADEMARKS:
        tm_norm = re.sub(r"[^a-z0-9]+", "", tm.lower())
        if tm_norm and tm_norm in norm:
            raise ValueError(f"{field_name} 包含第三方品牌/商标词 {tm!r}，请改为中性风格描述名称")


def _pack_fixed_utf8(text: str, size: int, field_name: str) -> bytes:
    raw = text.encode("utf-8")
    if len(raw) == 0:
        raise ValueError(f"{field_name} 不能为空")
    if len(raw) >= size:
        raise ValueError(f"{field_name} UTF-8 字节长度超出上限 ({len(raw)} >= {size}): {text!r}")
    return raw + b"\x00" * (size - len(raw))


def _unpack_fixed_utf8(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("utf-8", errors="strict")


def _s7(val: int) -> int:
    v = val & 0x7F
    return v - 128 if v >= 64 else v


def decode_lut_word(word: int) -> tuple[int, int, int]:
    dy = _s7((word >> 16) & 0x7F)
    dcb = _s7((word >> 8) & 0x7F)
    dcr = _s7(word & 0x7F)
    return dy, dcb, dcr


def encode_lut_word(dy: int, dcb: int, dcr: int) -> int:
    return ((int(dy) & 0x7F) << 16) | ((int(dcb) & 0x7F) << 8) | (int(dcr) & 0x7F)


def validate_recipe(recipe: dict[str, Any]) -> None:
    if recipe.get("format") != "zvp-color-look-v1":
        raise ValueError(f"不支持的滤镜 JSON 格式: {recipe.get('format')!r}")

    for side in ("photo", "live"):
        mat = recipe[side]["mat3x3"]
        coef = recipe[side]["coef8"]
        if len(mat) != 9 or any(int(v) < -4096 or int(v) > 4096 for v in mat):
            raise ValueError(f"{side}.mat3x3 越界: {mat}")
        if len(coef) != 8:
            raise ValueError(f"{side}.coef8 长度必须为 8")
        if any(int(v) < -127 or int(v) > 127 for v in coef[:4]):
            raise ValueError(f"{side}.coef8[:4] 越界 [-127..127]: {coef[:4]}")
        if any(int(v) < 0 or int(v) > 255 for v in coef[4:]):
            raise ValueError(f"{side}.coef8[4:] 越界 [0..255]: {coef[4:]}")

    ec = recipe["ec_gamma"]
    for sub_k, exps_k in (("sub0_y96", "sub0_exps"), ("sub1_y96", "sub1_exps")):
        y = ec[sub_k]
        exps = ec[exps_k]
        if len(y) != 96 or any(int(v) < 0 or int(v) > 65500 for v in y):
            raise ValueError(f"ec_gamma.{sub_k} 越界 [0..65500]")
        if any(int(y[i]) < int(y[i - 1]) for i in range(1, 96)):
            raise ValueError(f"ec_gamma.{sub_k} 非单调递增")
        if len(exps) != 9 or sum(1 << int(e) for e in exps) != 96:
            raise ValueError(f"ec_gamma.{exps_k} 非法: {exps}")

    lut = recipe["lut3d"]
    words = lut["hw_words_permuted"]
    if len(words) != 405 or any((int(w) & ~0x007F7F7F) != 0 for w in words):
        raise ValueError("lut3d.hw_words_permuted 格式非法")


def validate_meta(meta: dict[str, Any]) -> None:
    lid = str(meta.get("id", ""))
    if not LOOK_ID_RE.match(lid):
        raise ValueError(f"非法 look id: {lid!r}（仅允许小写字母/数字/._-，长度 2..31）")
    _pack_fixed_utf8(lid, 32, "meta.id")
    _check_no_trademark(lid, "meta.id")

    name = str(meta.get("name", ""))
    _pack_fixed_utf8(name, 64, "meta.name")
    _check_no_trademark(name, "meta.name")

    short = str(meta.get("short", ""))
    _pack_fixed_utf8(short, 8, "meta.short")
    _check_no_trademark(short, "meta.short")

    cat = str(meta.get("category", ""))
    if cat not in ALLOWED_CATEGORIES:
        raise ValueError(f"非法 category: {cat!r}，可选: {ALLOWED_CATEGORIES}")

    for tag in meta.get("tags", []):
        _check_no_trademark(str(tag), "meta.tags")

    space = str(meta.get("input_space", "srgb"))
    if space not in ALLOWED_INPUT_SPACES:
        raise ValueError(f"非法 input_space: {space!r}，可选: {ALLOWED_INPUT_SPACES}")

    author = str(meta.get("author", "")).strip()
    if not author or len(author) > 48:
        raise ValueError(f"非法 author: {author!r}")

    lic = str(meta.get("license", ""))
    if lic not in ALLOWED_LICENSES:
        raise ValueError(f"非法 license: {lic!r}，可选: {ALLOWED_LICENSES}")

    adj = meta.get("adjust", [0, 0, 0, 0, 0, 10])
    if len(adj) != 6:
        raise ValueError(f"meta.adjust 长度必须为 6: {adj}")
    c, s, h, sh, f, st = [int(x) for x in adj]
    if not (-9 <= c <= 9 and -9 <= s <= 9 and -9 <= h <= 9 and -9 <= sh <= 9 and 0 <= f <= 9 and 1 <= st <= 20):
        raise ValueError(f"meta.adjust 越界: {adj}")


def extract_hw_fields(recipe: dict[str, Any]) -> dict[str, Any]:
    validate_recipe(recipe)
    ch = recipe.get("channels", {})
    ch_mask = (
        (CH_MATRIX if ch.get("matrix", True) else 0)
        | (CH_COEF8 if ch.get("coef8", True) else 0)
        | (CH_GAMMA96 if ch.get("gamma96", True) else 0)
        | (CH_LUT3D if ch.get("lut3d", True) else 0)
    )
    fl = recipe.get("flags", {})
    flags = (FLAG_MATRIX_MUL if fl.get("matrix_mul", True) else 0) | (
        FLAG_FORCE_LUT_WRITE if fl.get("force_lut_write", False) else 0
    )
    lut = recipe["lut3d"]
    ec = recipe["ec_gamma"]
    return {
        "ch_mask": ch_mask,
        "flags": flags,
        "photo_mat": [int(v) for v in recipe["photo"]["mat3x3"]],
        "live_mat": [int(v) for v in recipe["live"]["mat3x3"]],
        "photo_coef": [int(v) for v in recipe["photo"]["coef8"]],
        "live_coef": [int(v) for v in recipe["live"]["coef8"]],
        "lut_blend_y": int(lut.get("blend_y", 32)),
        "lut_blend_c": int(lut.get("blend_c", 32)),
        "lut_mode_flag": int(lut.get("mode_flag", 1)),
        "lut_bypass_hi": int(lut.get("bypass_hi", 0)),
        "lut_words": [int(w) for w in lut["hw_words_permuted"]],
        "sub0_y96": [int(v) for v in ec["sub0_y96"]],
        "sub1_y96": [int(v) for v in ec["sub1_y96"]],
        "sub0_exps": [int(v) for v in ec["sub0_exps"]],
        "sub1_exps": [int(v) for v in ec["sub1_exps"]],
    }


def pack_zplook_entry(
    recipe: dict[str, Any],
    look_id: str,
    name: str,
    short_name: str,
    default_adjust: tuple[int, int, int, int, int, int] = (0, 0, 0, 0, 0, 10),
) -> bytes:
    f = extract_hw_fields(recipe)
    contrast, saturation, highlights, shadows, fade, strength10 = default_adjust
    if not (
        -9 <= contrast <= 9
        and -9 <= saturation <= 9
        and -9 <= highlights <= 9
        and -9 <= shadows <= 9
        and 0 <= fade <= 9
        and 1 <= strength10 <= 20
    ):
        raise ValueError(f"default_adjust 参数越界: {default_adjust}")

    buf = bytearray(ZPLOOK_ENTRY_SIZE)
    buf[0:32] = _pack_fixed_utf8(look_id, 32, "look_id")
    buf[32:96] = _pack_fixed_utf8(name, 64, "name")
    buf[96:104] = _pack_fixed_utf8(short_name, 8, "short_name")
    struct.pack_into("<bbbbBB2B", buf, 104, contrast, saturation, highlights, shadows, fade, strength10, 0, 0)
    struct.pack_into("<II", buf, 112, f["ch_mask"], f["flags"])
    struct.pack_into("<9h", buf, 120, *f["photo_mat"])
    struct.pack_into("<9h", buf, 138, *f["live_mat"])
    struct.pack_into("<8h", buf, 156, *f["photo_coef"])
    struct.pack_into("<8h", buf, 172, *f["live_coef"])
    struct.pack_into("<4B", buf, 188, f["lut_blend_y"], f["lut_blend_c"], f["lut_mode_flag"], f["lut_bypass_hi"])
    struct.pack_into("<405I", buf, 192, *f["lut_words"])
    struct.pack_into("<96I", buf, 1812, *f["sub0_y96"])
    struct.pack_into("<96I", buf, 2196, *f["sub1_y96"])
    struct.pack_into("<9B9B2B", buf, 2580, *f["sub0_exps"], *f["sub1_exps"], 0, 0)

    entry_crc = zlib.crc32(buf[:2600]) & 0xFFFFFFFF
    struct.pack_into("<I", buf, 2600, entry_crc)
    return bytes(buf)


def pack_zplook_bundle(entries_bytes: list[bytes]) -> bytes:
    if not (1 <= len(entries_bytes) <= ZPLOOK_MAX_LOOKS):
        raise ValueError(f"条目数量必须介于 1..{ZPLOOK_MAX_LOOKS}，当前={len(entries_bytes)}")

    seen_ids: set[str] = set()
    body = bytearray()
    header = struct.pack("<8sIIII", ZPLOOK_MAGIC, ZPLOOK_VERSION, len(entries_bytes), ZPLOOK_ENTRY_SIZE, 0)
    assert len(header) == ZPLOOK_HEADER_SIZE
    body.extend(header)

    for eb in entries_bytes:
        if len(eb) != ZPLOOK_ENTRY_SIZE:
            raise ValueError(f"条目长度非法: {len(eb)}")
        lid = _unpack_fixed_utf8(eb[0:32])
        if lid in seen_ids:
            raise ValueError(f"重复 look_id: {lid!r}")
        seen_ids.add(lid)
        body.extend(eb)

    bundle_crc = zlib.crc32(body) & 0xFFFFFFFF
    body.extend(struct.pack("<I", bundle_crc))
    return bytes(body)


def unpack_zplook_bundle(
    blob: bytes,
    lut3d_perm: list[int] | None = None,
    default_license: str = "GPL-3.0-or-later",
) -> list[dict[str, Any]]:
    """校验并解包 ZPLOOK01 二进制，返回 [{id, name, short, adjust, entry_bytes, recipe}]。"""
    if len(blob) < ZPLOOK_HEADER_SIZE + ZPLOOK_ENTRY_SIZE + 4:
        raise ValueError(f".zplook 文件长度过短: {len(blob)}B")

    magic, ver, count, entry_sz, _hdr_flags = struct.unpack_from("<8sIIII", blob, 0)
    if magic != ZPLOOK_MAGIC or ver != ZPLOOK_VERSION or entry_sz != ZPLOOK_ENTRY_SIZE:
        raise ValueError(f".zplook 头非法: magic={magic!r} ver={ver} entry_sz={entry_sz}")
    if not (1 <= count <= ZPLOOK_MAX_LOOKS):
        raise ValueError(f".zplook 条目数越界: {count}")

    expected_size = ZPLOOK_HEADER_SIZE + count * ZPLOOK_ENTRY_SIZE + 4
    if len(blob) != expected_size:
        raise ValueError(f".zplook 长度不匹配: expected={expected_size}, got={len(blob)}")

    expected_crc = zlib.crc32(blob[:-4]) & 0xFFFFFFFF
    actual_crc = struct.unpack_from("<I", blob, len(blob) - 4)[0]
    if expected_crc != actual_crc:
        raise ValueError(f".zplook 包 CRC32 校验失败: {actual_crc:#x} != {expected_crc:#x}")

    results: list[dict[str, Any]] = []
    for i in range(count):
        off = ZPLOOK_HEADER_SIZE + i * ZPLOOK_ENTRY_SIZE
        eb = blob[off : off + ZPLOOK_ENTRY_SIZE]
        ecrc_exp = zlib.crc32(eb[:2600]) & 0xFFFFFFFF
        ecrc_act = struct.unpack_from("<I", eb, 2600)[0]
        if ecrc_exp != ecrc_act:
            raise ValueError(f"条目 #{i} CRC32 校验失败: {ecrc_act:#x} != {ecrc_exp:#x}")

        lid = _unpack_fixed_utf8(eb[0:32])
        name = _unpack_fixed_utf8(eb[32:96])
        short = _unpack_fixed_utf8(eb[96:104])
        c, s, h, sh, f, st, _, _ = struct.unpack_from("<bbbbBB2B", eb, 104)
        ch_mask, flags = struct.unpack_from("<II", eb, 112)
        photo_mat = list(struct.unpack_from("<9h", eb, 120))
        live_mat = list(struct.unpack_from("<9h", eb, 138))
        photo_coef = list(struct.unpack_from("<8h", eb, 156))
        live_coef = list(struct.unpack_from("<8h", eb, 172))
        blend_y, blend_c, mode_flag, bypass_hi = struct.unpack_from("<4B", eb, 188)
        lut_words = list(struct.unpack_from("<405I", eb, 192))
        sub0_y96 = list(struct.unpack_from("<96I", eb, 1812))
        sub1_y96 = list(struct.unpack_from("<96I", eb, 2196))
        exps = list(struct.unpack_from("<9B9B", eb, 2580))
        sub0_exps = exps[:9]
        sub1_exps = exps[9:18]

        grid_deltas: list[list[int]] = []
        if lut3d_perm is not None and len(lut3d_perm) == 405:
            for idx in range(405):
                dy, dcb, dcr = decode_lut_word(lut_words[lut3d_perm[idx]])
                grid_deltas.append([dy, dcb, dcr])

        recipe: dict[str, Any] = {
            "schema_version": 1,
            "format": "zvp-color-look-v1",
            "license": default_license,
            "name": name,
            "channels": {
                "matrix": bool(ch_mask & CH_MATRIX),
                "coef8": bool(ch_mask & CH_COEF8),
                "gamma96": bool(ch_mask & CH_GAMMA96),
                "lut3d": bool(ch_mask & CH_LUT3D),
            },
            "flags": {
                "matrix_mul": bool(flags & FLAG_MATRIX_MUL),
                "force_lut_write": bool(flags & FLAG_FORCE_LUT_WRITE),
            },
            "photo": {"mat3x3": photo_mat, "coef8": photo_coef},
            "live": {"mat3x3": live_mat, "coef8": live_coef},
            "ec_gamma": {
                "active_subtable": "sub1",
                "sub0_y96": sub0_y96,
                "sub1_y96": sub1_y96,
                "sub0_exps": sub0_exps,
                "sub1_exps": sub1_exps,
            },
            "lut3d": {
                "dims": [5, 9, 9],
                "blend_y": blend_y,
                "blend_c": blend_c,
                "mode_flag": mode_flag,
                "bypass_hi": bypass_hi,
                "hw_words_permuted": lut_words,
            },
        }
        if grid_deltas:
            recipe["lut3d"]["grid_deltas"] = grid_deltas
        validate_recipe(recipe)
        results.append(
            {
                "id": lid,
                "name": name,
                "short": short,
                "adjust": [c, s, h, sh, f, st],
                "entry_bytes": eb,
                "recipe": recipe,
            }
        )
    return results


def validate_looks_tree(looks_dir: Path) -> list[dict[str, Any]]:
    if not looks_dir.is_dir():
        raise FileNotFoundError(f"未找到 looks 目录: {looks_dir}")

    items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for d in sorted(p for p in looks_dir.iterdir() if p.is_dir()):
        meta_path = d / "meta.json"
        recipe_path = d / "recipe.json"
        if not meta_path.is_file():
            raise FileNotFoundError(f"缺少 {meta_path}")
        if not recipe_path.is_file():
            raise FileNotFoundError(f"缺少 {recipe_path}")

        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
        validate_meta(meta)
        validate_recipe(recipe)

        lid = str(meta["id"])
        if d.name != lid:
            raise ValueError(f"目录名 {d.name!r} 必须与 meta.id {lid!r} 一致")
        if lid in seen_ids:
            raise ValueError(f"发现重复 look_id: {lid!r}")
        seen_ids.add(lid)

        adj = tuple(int(x) for x in meta.get("adjust", [0, 0, 0, 0, 0, 10]))
        entry_bytes = pack_zplook_entry(recipe, lid, str(meta["name"]), str(meta["short"]), adj)  # type: ignore[arg-type]
        items.append({"dir": d, "meta": meta, "recipe": recipe, "entry_bytes": entry_bytes})
    return items


def main() -> int:
    parser = argparse.ArgumentParser(description="ZVE10-Looks 滤镜库校验与解包工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_val = sub.add_parser("validate", help="校验 looks/ 目录下全部滤镜配方与元数据")
    p_val.add_argument("--looks-dir", type=Path, default=Path("looks"))

    p_imp = sub.add_parser("import-zplook", help="将 .zplook 集合包解包导入到 looks/ 目录")
    p_imp.add_argument("bundle", type=Path)
    p_imp.add_argument("--looks-dir", type=Path, default=Path("looks"))
    p_imp.add_argument("--calib", type=Path, default=Path("calibration/zve10_calibrated_response.json"))
    p_imp.add_argument("--category", type=str, default="Other")
    p_imp.add_argument("--author", type=str, default="nolan2628")
    p_imp.add_argument("--license", type=str, default="GPL-3.0-or-later")
    p_imp.add_argument("--description", type=str, default="")
    p_imp.add_argument("--id-prefix", type=str, default="")

    args = parser.parse_args()
    if args.cmd == "validate":
        items = validate_looks_tree(args.looks_dir)
        print(f"OK validated {len(items)} look(s) in {args.looks_dir}")
        return 0

    if args.cmd == "import-zplook":
        calib = json.loads(args.calib.read_text(encoding="utf-8"))
        perm = list(calib["stock_reference"]["lut3d_perm"])
        entries = unpack_zplook_bundle(
            args.bundle.read_bytes(), lut3d_perm=perm, default_license=args.license
        )
        args.looks_dir.mkdir(parents=True, exist_ok=True)
        for ent in entries:
            lid = f"{args.id_prefix}{ent['id']}"
            out_dir = args.looks_dir / lid
            out_dir.mkdir(parents=True, exist_ok=True)
            cat = args.category
            meta = {
                "id": lid,
                "name": ent["name"],
                "short": ent["short"],
                "category": cat,
                "input_space": "srgb",
                "author": args.author,
                "license": args.license,
                "description": args.description or f"{ent['name']} 色彩滤镜（由 {args.bundle.name} 导入）",
                "tags": [cat.lower(), "starter"],
                "adjust": ent["adjust"],
            }
            validate_meta(meta)
            (out_dir / "meta.json").write_text(
                json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            (out_dir / "recipe.json").write_text(
                json.dumps(ent["recipe"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        print(f"OK imported {len(entries)} look(s) from {args.bundle} into {args.looks_dir}")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
