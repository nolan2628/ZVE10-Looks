#!/usr/bin/env python3
"""
构建 ZVE10-Looks GitHub Pages 静态站点数据与预览图：
  1. 校验 looks/ 目录下所有滤镜配方与元数据（含全局 ID 唯一性）。
  2. 生成标准色彩参考底图 site/assets/sample.jpg。
  3. 使用实机标定四通道前向物理模型（docs/zve10_calibrated_response.json）
     为每款滤镜生成标准对比预览图 site/previews/<id>.jpg。
  4. 生成分类快速合集包 site/bundles/*.zplook 与前端目录清单 site/data/catalog.json。
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.zplook_tool import (  # noqa: E402
    ZPLOOK_MAX_LOOKS,
    decode_lut_word,
    pack_zplook_bundle,
    validate_looks_tree,
)

SAMPLE_W = 640
SAMPLE_H = 400
SAMPLE_SCENES: list[dict[str, str]] = [
    {"id": "landscape", "name": "风光色卡", "name_en": "Sunset & Chart"},
    {"id": "portrait", "name": "人像肤色", "name_en": "Portrait & Skin"},
    {"id": "night", "name": "城市夜景", "name_en": "Night & Neon"},
    {"id": "street", "name": "街拍建筑", "name_en": "Street & Arch"},
]


def build_ec_x_coords(seg_start: list[int], seg_width: list[int], exps: list[int]) -> np.ndarray:
    xs = [0.0]
    for s in range(9):
        ns = 1 << int(exps[s])
        step = seg_width[s] / ns
        for j in range(1, ns + 1):
            xs.append(seg_start[s] + j * step)
    return np.array(xs, dtype=np.float64)


class Zve10ForwardRenderer:
    """基于实机标定数据的 NumPy 向量化 ZV-E10 四通道前向预览器。"""

    def __init__(self, calib_data: dict[str, Any]):
        sr = calib_data["stock_reference"]
        cm = calib_data["channel_models"]

        self.ec_x1 = build_ec_x_coords(sr["ec_seg_start"], sr["ec_seg_width"], sr["ec_sub1_exps"])
        self.ec_y1_stock = np.array([0.0] + list(sr["ec_sub1_y96"]), dtype=np.float64)

        mm = cm["matrix_3x3"]
        t_arr = np.asarray(mm.get("space_transform_t", np.eye(3)), dtype=np.float64)
        self.t_mat = t_arr
        self.t_mat_inv = np.linalg.inv(t_arr)
        m_stk = np.asarray(sr["matrix_q10_6500k"], dtype=np.float64).reshape(3, 3) / 1024.0
        self.stock_mat_inv = np.linalg.inv(m_stk)

        c8m = cm["coef_8"]
        self.stock_coef8 = list(sr["coef8_6500k"])
        self.s_cb2cr = float(c8m["cross_denom_cb2cr"])
        self.s_cr2cb = float(c8m["cross_denom_cr2cb"])
        cam = c8m.get("cross_axis_map", {})
        self.c8_cr_pos_idx = int(cam.get("cr_pos_to_cb_idx", 0))
        self.c8_cb_neg_idx = int(cam.get("cb_neg_to_cr_idx", 1))
        self.c8_cr_neg_idx = int(cam.get("cr_neg_to_cb_idx", 2))
        self.c8_cb_pos_idx = int(cam.get("cb_pos_to_cr_idx", 3))
        self.c8_cr2cb_sign = float(cam.get("cr_pos_to_cb_sign", 1))
        self.c8_cb2cr_sign = float(cam.get("cb_pos_to_cr_sign", 1))

        lm = cm["lut3d_5x9x9"]
        self.lut_nl_mode = str(lm.get("nl_mode", "linear"))
        self.lut_grid_scale = float(lm.get("grid_scale", 4.0))
        self.lut_c_scale = float(lm.get("c_scale", 0.75))
        self.lut_y_shift = float(lm.get("y_axis_shift", 0.0))
        self.lut_scale_y = float(lm.get("scale_y_with_shift", lm["scale_y"]))
        self.lut_scale_cb = float(lm["scale_cb"])
        self.lut_scale_cr = float(lm["scale_cr"])
        self.lut3d_perm = list(sr["lut3d_perm"])

        if self.lut_nl_mode == "nl_both" and "lut3d_nl_fwd_129" in sr and "lut3d_nl_inv_513" in sr:
            fwd = np.asarray(sr["lut3d_nl_fwd_129"], dtype=np.float64)
            inv = np.asarray(sr["lut3d_nl_inv_513"], dtype=np.float64)
            self.lut_nl_fwd_sym = np.concatenate([-fwd[:0:-1], fwd])
            self.lut_nl_inv_sym = np.concatenate([-inv[:0:-1], inv])
            self.lut_nl_active = True
        else:
            self.lut_nl_active = False

    def srgb_to_pre_ec_linear(self, srgb01: np.ndarray) -> np.ndarray:
        rgb255 = np.clip(srgb01, 0.0, 1.0) * 255.0
        r, g, b = rgb255[..., 0], rgb255[..., 1], rgb255[..., 2]
        y = 0.299 * r + 0.587 * g + 0.114 * b
        cb_o = -0.168736 * r - 0.331264 * g + 0.5 * b
        cr_o = 0.5 * r - 0.418688 * g - 0.081312 * b

        c = self.stock_coef8
        g_cr_o = np.where(cr_o >= 0.0, c[4] / 64.0, c[6] / 64.0)
        g_cb_o = np.where(cb_o < 0.0, c[5] / 64.0, c[7] / 64.0)
        cb_m = cb_o / np.maximum(g_cb_o, 1e-6)
        cr_m = cr_o / np.maximum(g_cr_o, 1e-6)

        cb_i = np.zeros_like(cb_m)
        cr_i = np.zeros_like(cr_m)
        for scb in (1, -1):
            for scr in (1, -1):
                k_cb2cr = self.c8_cb2cr_sign * (c[self.c8_cb_pos_idx] if scb > 0 else c[self.c8_cb_neg_idx]) / self.s_cb2cr
                k_cr2cb = self.c8_cr2cb_sign * (c[self.c8_cr_pos_idx] if scr > 0 else c[self.c8_cr_neg_idx]) / self.s_cr2cb
                mat2 = np.array([[1.0, k_cr2cb], [k_cb2cr, 1.0]], dtype=np.float64)
                sol = np.column_stack([cb_m.ravel(), cr_m.ravel()]) @ np.linalg.inv(mat2).T
                sol0 = sol[:, 0].reshape(cb_m.shape)
                sol1 = sol[:, 1].reshape(cr_m.shape)
                ok = ((sol0 >= -1e-6) if scb > 0 else (sol0 < 1e-6)) & (
                    (sol1 >= -1e-6) if scr > 0 else (sol1 < 1e-6)
                )
                cb_i[ok] = sol0[ok]
                cr_i[ok] = sol1[ok]

        rgb_ec = np.stack(
            [y + 1.402 * cr_i, y - 0.344136 * cb_i - 0.714136 * cr_i, y + 1.772 * cb_i],
            axis=-1,
        )
        rgb_ec = np.clip(rgb_ec, 0.0, 255.0)
        return np.interp(rgb_ec / 255.0 * 65500.0, self.ec_y1_stock, self.ec_x1)

    @staticmethod
    def _interp_sym_1d(val: np.ndarray, tbl: np.ndarray, half: int) -> np.ndarray:
        idx_f = np.clip(val + float(half), 0.0, float(2 * half))
        i0 = np.clip(np.floor(idx_f).astype(np.int64), 0, 2 * half - 1)
        frac = idx_f - i0
        return tbl[i0] + frac * (tbl[i0 + 1] - tbl[i0])

    def _recipe_lut_grid(self, recipe: dict[str, Any]) -> np.ndarray:
        lut = recipe["lut3d"]
        if "grid_deltas" in lut and len(lut["grid_deltas"]) == 405:
            return np.asarray(lut["grid_deltas"], dtype=np.float64).reshape(5, 9, 9, 3)
        words = lut["hw_words_permuted"]
        arr = np.zeros((405, 3), dtype=np.float64)
        for idx in range(405):
            arr[idx] = decode_lut_word(int(words[self.lut3d_perm[idx]]))
        return arr.reshape(5, 9, 9, 3)

    def render_srgb(self, pre_ec_lin: np.ndarray, recipe: dict[str, Any]) -> np.ndarray:
        flat_x = pre_ec_lin.reshape(-1, 3)
        mat_q = np.asarray(recipe["photo"]["mat3x3"], dtype=np.float64).reshape(3, 3)
        m_cmd = mat_q / 1024.0
        matrix_mul = bool(recipe.get("flags", {}).get("matrix_mul", True))
        m_rel = m_cmd if matrix_mul else (m_cmd @ self.stock_mat_inv)
        m_eff = self.t_mat @ m_rel @ self.t_mat_inv
        x_mat = np.clip(flat_x @ m_eff.T, 0.0, float(self.ec_x1[-1]))

        y1_nodes = np.array([0.0] + [float(v) for v in recipe["ec_gamma"]["sub1_y96"]], dtype=np.float64)
        y_ec = np.interp(x_mat, self.ec_x1, y1_nodes)
        rgb255 = y_ec / 65500.0 * 255.0

        r, g, b = rgb255[:, 0], rgb255[:, 1], rgb255[:, 2]
        y = 0.299 * r + 0.587 * g + 0.114 * b
        cb = -0.168736 * r - 0.331264 * g + 0.5 * b
        cr = 0.5 * r - 0.418688 * g - 0.081312 * b

        ch = recipe.get("channels", {})
        if ch.get("coef8", True):
            c = [float(v) for v in recipe["photo"]["coef8"]]
            c_cb2cr = self.c8_cb2cr_sign * np.where(cb >= 0.0, c[self.c8_cb_pos_idx], c[self.c8_cb_neg_idx]) / self.s_cb2cr
            c_cr2cb = self.c8_cr2cb_sign * np.where(cr >= 0.0, c[self.c8_cr_pos_idx], c[self.c8_cr_neg_idx]) / self.s_cr2cb
            cr_m = cr + c_cb2cr * cb
            cb_m = cb + c_cr2cb * cr
            g_cr = np.where(cr_m >= 0.0, c[4] / 64.0, c[6] / 64.0)
            g_cb = np.where(cb_m < 0.0, c[5] / 64.0, c[7] / 64.0)
            cb = g_cb * cb_m
            cr = g_cr * cr_m

        if ch.get("lut3d", True):
            lut_grid = self._recipe_lut_grid(recipe)
            ys = y + self.lut_y_shift
            if self.lut_nl_active:
                cb_c = self._interp_sym_1d(cb * self.lut_grid_scale, self.lut_nl_inv_sym, 512)
                cr_c = self._interp_sym_1d(cr * self.lut_grid_scale, self.lut_nl_inv_sym, 512)
            else:
                cb_c, cr_c = cb, cr

            fy = np.clip(ys / 256.0, 0.0, 1.0) * 4.0
            fcb = np.clip((cb_c + 128.0) / 256.0, 0.0, 1.0) * 8.0
            fcr = np.clip((cr_c + 128.0) / 256.0, 0.0, 1.0) * 8.0

            iy0 = np.clip(np.floor(fy).astype(np.int64), 0, 3)
            icb0 = np.clip(np.floor(fcb).astype(np.int64), 0, 7)
            icr0 = np.clip(np.floor(fcr).astype(np.int64), 0, 7)

            wy = (fy - iy0)[:, None]
            wcb = (fcb - icb0)[:, None]
            wcr = (fcr - icr0)[:, None]

            c000 = lut_grid[iy0, icb0, icr0]
            c001 = lut_grid[iy0, icb0, icr0 + 1]
            c010 = lut_grid[iy0, icb0 + 1, icr0]
            c011 = lut_grid[iy0, icb0 + 1, icr0 + 1]
            c100 = lut_grid[iy0 + 1, icb0, icr0]
            c101 = lut_grid[iy0 + 1, icb0, icr0 + 1]
            c110 = lut_grid[iy0 + 1, icb0 + 1, icr0]
            c111 = lut_grid[iy0 + 1, icb0 + 1, icr0 + 1]

            c00 = c000 * (1.0 - wcr) + c001 * wcr
            c01 = c010 * (1.0 - wcr) + c011 * wcr
            c10 = c100 * (1.0 - wcr) + c101 * wcr
            c11 = c110 * (1.0 - wcr) + c111 * wcr
            c0 = c00 * (1.0 - wcb) + c01 * wcb
            c1 = c10 * (1.0 - wcb) + c11 * wcb
            delta = c0 * (1.0 - wy) + c1 * wy

            if self.lut_nl_active:
                y = np.clip(ys + delta[:, 0], 0.0, 255.0)
                cb = self._interp_sym_1d(cb_c + delta[:, 1] * self.lut_c_scale, self.lut_nl_fwd_sym, 128) / self.lut_grid_scale
                cr = self._interp_sym_1d(cr_c + delta[:, 2] * self.lut_c_scale, self.lut_nl_fwd_sym, 128) / self.lut_grid_scale
            else:
                y = y + delta[:, 0] * self.lut_scale_y
                cb = cb + delta[:, 1] * self.lut_scale_cb
                cr = cr + delta[:, 2] * self.lut_scale_cr

        r_out = y + 1.402 * cr
        g_out = y - 0.344136 * cb - 0.714136 * cr
        b_out = y + 1.772 * cb
        rgb_out = np.clip(np.stack([r_out, g_out, b_out], axis=-1), 0.0, 255.0)
        return np.round(rgb_out).astype(np.uint8).reshape(pre_ec_lin.shape)


def _draw_landscape_sample() -> Image.Image:
    """场景 1：黄金时段蓝橙天空、远山、森林绿植、肤色球与标准色卡灰阶。"""
    w, h = SAMPLE_W, SAMPLE_H
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    u = xx / (w - 1)
    v = yy / (h - 1)

    sky_top = np.array([56.0, 114.0, 198.0])
    sky_hor = np.array([242.0, 174.0, 118.0])
    t_sky = np.clip(v / 0.56, 0.0, 1.0) ** 1.35
    img = sky_top[None, None, :] * (1.0 - t_sky[:, :, None]) + sky_hor[None, None, :] * t_sky[:, :, None]

    sun_d = np.hypot((u - 0.72) * (w / h), v - 0.34)
    halo = np.exp(-((sun_d / 0.16) ** 2))
    img += halo[:, :, None] * np.array([75.0, 56.0, 32.0])

    ridge1 = 0.45 + 0.06 * np.sin(u * 5.8 + 0.5) + 0.025 * np.cos(u * 13.0)
    m_far = v >= ridge1
    far_col = np.array([66.0, 82.0, 112.0]) + u[:, :, None] * 18.0
    img[m_far] = far_col[m_far]

    ridge2 = 0.54 + 0.04 * np.sin(u * 4.3 + 2.1) + 0.02 * np.sin(u * 11.0)
    m_mid = v >= ridge2
    foliage = np.stack([42.0 + 36.0 * np.sin(u * 18.0) ** 2, 102.0 + 38.0 * (1.0 - v), 50.0 + 22.0 * u], axis=-1)
    img[m_mid] = foliage[m_mid]

    m_ground = v >= 0.72
    stone = np.stack([118.0 - 42.0 * (v - 0.72) / 0.28 + 12.0 * np.cos(u * 25.0),
                      112.0 - 40.0 * (v - 0.72) / 0.28 + 10.0 * np.cos(u * 25.0),
                      104.0 - 34.0 * (v - 0.72) / 0.28 + 8.0 * np.cos(u * 25.0)], axis=-1)
    img[m_ground] = stone[m_ground]

    pil_im = Image.fromarray(np.clip(np.round(img), 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(pil_im)

    swatches = [
        (175, 58, 52), (220, 122, 54), (228, 192, 62),
        (68, 150, 82), (54, 136, 196), (132, 86, 168),
    ]
    sx0, sy0, sw, sh = 358, 294, 42, 42
    for i, col in enumerate(swatches):
        x = sx0 + i * (sw + 4)
        draw.rectangle((x, sy0, x + sw, sy0 + sh), fill=col, outline=(24, 24, 28), width=2)

    gy0, gh = 346, 26
    gw = (6 * sw + 5 * 4) // 12
    for i in range(12):
        g = int(round(16 + i * (232 / 11)))
        x = sx0 + i * gw
        draw.rectangle((x, gy0, x + gw, gy0 + gh), fill=(g, g, g))
    return pil_im


def _draw_portrait_sample() -> Image.Image:
    """场景 2：柔和自然光人像肤色测试图（多肤色高光/中间调/阴影、唇颊暖红、浅景深暖壁与绿叶虚化）。"""
    w, h = SAMPLE_W, SAMPLE_H
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    u = xx / (w - 1)
    v = yy / (h - 1)

    # 左侧暖调室内窗光背景 -> 右侧户外柔焦树影虚化
    bg_warm = np.array([216.0, 192.0, 168.0]) * (1.0 - 0.22 * v[:, :, None])
    bg_leaf = np.array([78.0, 118.0, 74.0]) + 28.0 * np.sin(u * 12.0)[:, :, None]
    mix_bg = np.clip((u - 0.35) / 0.35, 0.0, 1.0)
    img = bg_warm * (1.0 - mix_bg[:, :, None]) + bg_leaf * mix_bg[:, :, None]

    # 柔焦光斑 bokeh
    for cx, cy, rad, col in [
        (0.76, 0.22, 0.11, (245, 224, 172)),
        (0.86, 0.42, 0.09, (186, 214, 146)),
        (0.66, 0.18, 0.07, (250, 236, 206)),
        (0.18, 0.25, 0.13, (248, 228, 202)),
    ]:
        d = np.hypot((u - cx) * (w / h), v - cy)
        b_mask = np.clip(1.0 - (d / rad) ** 2, 0.0, 1.0)
        img = img * (1.0 - 0.35 * b_mask[:, :, None]) + np.array(col)[None, None, :] * (0.35 * b_mask[:, :, None])

    # 主体平滑半身立面（柔和阴影 + 自然皮肤明暗渐变 + 衣领质感）
    skin_d = np.hypot((u - 0.48) * (w / h) * 1.15, (v - 0.44) * 0.9)
    face_mask = skin_d <= 0.28
    # 模拟左亮右暗窗光三维球面光照
    nx = np.clip((u - 0.44) / 0.24, -1.0, 1.0)
    ny = np.clip((v - 0.40) / 0.28, -1.0, 1.0)
    light = np.clip(0.68 - 0.32 * nx - 0.16 * ny, 0.15, 1.0)
    base_skin = np.stack([
        136.0 + 106.0 * light,
        92.0 + 96.0 * (light ** 1.08),
        74.0 + 84.0 * (light ** 1.15),
    ], axis=-1)
    # 脸颊淡淡红润
    cheek = np.exp(-((((u - 0.41) * (w / h)) ** 2 + (v - 0.48) ** 2) / 0.008))
    base_skin[..., 0] = np.clip(base_skin[..., 0] + 18.0 * cheek, 0, 255)
    base_skin[..., 1] = np.clip(base_skin[..., 1] - 4.0 * cheek, 0, 255)
    img[face_mask] = base_skin[face_mask]

    pil_im = Image.fromarray(np.clip(np.round(img), 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(pil_im)
    # 人物衣领/头发深色基调 + 下方多肤色参考色块（白皙/自然/小麦）
    draw.pieslice((180, 275, 435, 520), 180, 360, fill=(44, 48, 56))
    draw.pieslice((235, 315, 380, 470), 180, 360, fill=(238, 234, 226))
    draw.ellipse((276, 206, 336, 224), fill=(192, 92, 88))
    for i, col in enumerate([(244, 212, 190), (222, 174, 146), (186, 134, 106), (132, 88, 66)]):
        x = 28 + i * 38
        draw.rectangle((x, 336, x + 32, 376), fill=col, outline=(36, 32, 30), width=1)
    return pil_im


def _draw_night_sample() -> Image.Image:
    """场景 3：城市深蓝夜空、青蓝玻璃大厦、暖橙钨丝灯与洋红霓虹光晕（检验夜景青橙/高光滚降）。"""
    w, h = SAMPLE_W, SAMPLE_H
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    u = xx / (w - 1)
    v = yy / (h - 1)

    # 深靛蓝夜空向地平线青紫雾霾过渡
    sky_top = np.array([12.0, 20.0, 44.0])
    sky_bot = np.array([34.0, 62.0, 92.0])
    img = sky_top[None, None, :] * (1.0 - v[:, :, None]) + sky_bot[None, None, :] * v[:, :, None]

    # 湿地路面倒影
    m_road = v >= 0.68
    road = np.array([18.0, 24.0, 34.0]) + 14.0 * np.sin(u * 40.0)[:, :, None] * 0.2
    img[m_road] = road[m_road]

    pil_im = Image.fromarray(np.clip(np.round(img), 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(pil_im)

    # 城市建筑轮廓与冷暖窗户
    buildings = [
        (36, 110, 128, 272, (22, 34, 52), (56, 168, 210)),
        (134, 68, 244, 272, (26, 32, 46), (242, 178, 86)),
        (254, 130, 368, 272, (20, 28, 42), (76, 214, 206)),
        (378, 52, 492, 272, (28, 30, 44), (246, 124, 152)),
        (502, 102, 608, 272, (22, 36, 54), (248, 198, 108)),
    ]
    for bx0, by0, bx1, by1, body_c, win_c in buildings:
        draw.rectangle((bx0, by0, bx1, by1), fill=body_c)
        for wy in range(by0 + 14, by1 - 12, 18):
            for wx in range(bx0 + 10, bx1 - 12, 18):
                if ((wx * 7 + wy * 13) % 5) != 0:
                    draw.rectangle((wx, wy, wx + 8, wy + 10), fill=win_c)

    # 重叠高光霓虹灯与路面长倒影（模拟高动态范围高光滚降）
    arr = np.asarray(pil_im, dtype=np.float64)
    lights = [
        (0.28, 0.56, 0.08, (255, 166, 64)),
        (0.64, 0.52, 0.09, (48, 224, 232)),
        (0.76, 0.44, 0.07, (244, 78, 162)),
        (0.14, 0.62, 0.06, (255, 214, 128)),
    ]
    for lx, ly, lrad, lcol in lights:
        d = np.hypot((u - lx) * (w / h), v - ly)
        g = np.exp(-((d / lrad) ** 2))
        arr += g[:, :, None] * np.array(lcol)[None, None, :] * 0.72
        # 地面倒影条
        d_ref = np.hypot((u - lx) * 4.5, (v - 0.84) * 0.9)
        g_ref = np.exp(-((d_ref / (lrad * 2.2)) ** 2)) * (v >= 0.68)
        arr += g_ref[:, :, None] * np.array(lcol)[None, None, :] * 0.42

    return Image.fromarray(np.clip(np.round(arr), 0, 255).astype(np.uint8), mode="RGB")


def _draw_street_sample() -> Image.Image:
    """场景 4：阴天街拍与建筑几何（低饱和水泥灰墙、青灰地面、砖红与明黄撞色细节）。"""
    w, h = SAMPLE_W, SAMPLE_H
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    u = xx / (w - 1)
    v = yy / (h - 1)

    # 阴天柔和散射灰白天空
    img = np.stack([
        196.0 + 28.0 * (1.0 - v),
        202.0 + 26.0 * (1.0 - v),
        212.0 + 24.0 * (1.0 - v),
    ], axis=-1)

    pil_im = Image.fromarray(np.clip(np.round(img), 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(pil_im)

    # 左侧红砖墙 + 右侧冷灰混凝土建筑 + 斜向阳光阴影线
    draw.rectangle((0, 74, 252, 286), fill=(156, 86, 68))
    for ry in range(86, 280, 16):
        draw.line((0, ry, 252, ry), fill=(124, 68, 54), width=2)
    draw.rectangle((252, 42, 640, 286), fill=(142, 148, 156))
    for cx in range(288, 620, 56):
        draw.rectangle((cx, 84, cx + 32, 224), fill=(72, 92, 110), outline=(176, 182, 188), width=2)

    # 青灰柏油马路 + 亮黄斑马线 + 红色路牌点缀
    draw.rectangle((0, 286, 640, 400), fill=(68, 74, 82))
    for sx in range(44, 600, 96):
        draw.polygon([(sx, 316), (sx + 52, 316), (sx + 34, 374), (sx - 18, 374)], fill=(224, 186, 64))
    draw.ellipse((468, 188, 514, 234), fill=(208, 54, 48), outline=(238, 238, 238), width=4)
    draw.rectangle((484, 206, 498, 216), fill=(242, 242, 242))
    draw.line((491, 234, 491, 294), fill=(96, 102, 110), width=5)

    # 添加斜向硬光影分界（模拟街拍高光/阴影对比）
    arr = np.asarray(pil_im, dtype=np.float64)
    sun_zone = (u * 0.9 + v * 0.45) < 0.72
    arr[sun_zone] = np.clip(arr[sun_zone] * 1.12 + np.array([8.0, 5.0, -2.0]), 0, 255)
    arr[~sun_zone] = np.clip(arr[~sun_zone] * 0.78 + np.array([-4.0, 0.0, 6.0]), 0, 255)
    return Image.fromarray(np.clip(np.round(arr), 0, 255).astype(np.uint8), mode="RGB")


def generate_reference_samples(assets_dir: Path) -> dict[str, Image.Image]:
    """生成 4 套不同拍摄场景的标准参考底图并返回 {scene_id: Image}。"""
    assets_dir.mkdir(parents=True, exist_ok=True)
    builders = {
        "landscape": _draw_landscape_sample,
        "portrait": _draw_portrait_sample,
        "night": _draw_night_sample,
        "street": _draw_street_sample,
    }
    images: dict[str, Image.Image] = {}
    for sc in SAMPLE_SCENES:
        sid = sc["id"]
        im = builders[sid]()
        im.save(assets_dir / f"sample_{sid}.jpg", format="JPEG", quality=92, optimize=True)
        images[sid] = im
    return images


def build_site(repo_root: Path) -> None:
    looks_dir = repo_root / "looks"
    calib_path = repo_root / "calibration" / "zve10_calibrated_response.json"
    site_dir = repo_root / "site"
    previews_dir = site_dir / "previews"
    bundles_dir = site_dir / "bundles"
    data_dir = site_dir / "data"

    items = validate_looks_tree(looks_dir)
    calib = json.loads(calib_path.read_text(encoding="utf-8"))
    renderer = Zve10ForwardRenderer(calib)

    sample_images = generate_reference_samples(site_dir / "assets")
    pre_ec_by_scene = {
        sid: renderer.srgb_to_pre_ec_linear(np.asarray(im, dtype=np.float64) / 255.0)
        for sid, im in sample_images.items()
    }

    previews_dir.mkdir(parents=True, exist_ok=True)
    bundles_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)

    catalog_looks: list[dict[str, Any]] = []
    by_category: dict[str, list[bytes]] = {}

    for it in items:
        meta = it["meta"]
        recipe = it["recipe"]
        lid = str(meta["id"])
        eb = bytes(it["entry_bytes"])

        scene_previews: dict[str, str] = {}
        for sid, pre_ec_lin in pre_ec_by_scene.items():
            rendered_u8 = renderer.render_srgb(pre_ec_lin, recipe)
            prev_rel = f"previews/{lid}_{sid}.jpg"
            Image.fromarray(rendered_u8, mode="RGB").save(
                site_dir / prev_rel, format="JPEG", quality=88, optimize=True
            )
            scene_previews[sid] = prev_rel

        cat = str(meta["category"])
        by_category.setdefault(cat, []).append(eb)

        lut_grid_flat = np.round(renderer._recipe_lut_grid(recipe)).astype(int).reshape(-1).tolist()
        catalog_looks.append(
            {
                "id": lid,
                "name": meta["name"],
                "short": meta["short"],
                "category": cat,
                "input_space": meta.get("input_space", "srgb"),
                "author": meta["author"],
                "license": meta["license"],
                "description": meta.get("description", ""),
                "tags": meta.get("tags", []),
                "adjust": meta.get("adjust", [0, 0, 0, 0, 0, 10]),
                "preview": scene_previews["landscape"],
                "previews": scene_previews,
                "entry_b64": base64.b64encode(eb).decode("ascii"),
                "preview_params": {
                    "matrix_mul": bool(recipe.get("flags", {}).get("matrix_mul", True)),
                    "ch_coef8": bool(recipe.get("channels", {}).get("coef8", True)),
                    "ch_lut3d": bool(recipe.get("channels", {}).get("lut3d", True)),
                    "photo_mat": recipe["photo"]["mat3x3"],
                    "photo_coef": recipe["photo"]["coef8"],
                    "sub1_y96": recipe["ec_gamma"]["sub1_y96"],
                    "lut_grid": lut_grid_flat,
                },
            }
        )

    bundle_manifest: list[dict[str, Any]] = []
    # 生成各分类合集包（如超过 64 款自动截断前 64 款），同时提供全部合集（<=64 款时）
    all_entries = [bytes(it["entry_bytes"]) for it in items]
    if 1 <= len(all_entries) <= ZPLOOK_MAX_LOOKS:
        all_blob = pack_zplook_bundle(all_entries)
        (bundles_dir / "zve10_community_all.zplook").write_bytes(all_blob)
        bundle_manifest.append(
            {
                "name": "全部精选合集",
                "name_en": "All Community Looks",
                "file": "bundles/zve10_community_all.zplook",
                "count": len(all_entries),
                "bytes": len(all_blob),
            }
        )

    for cat, ebs in sorted(by_category.items()):
        slice_ebs = ebs[:ZPLOOK_MAX_LOOKS]
        slug = cat.lower().replace("&", "and").replace(" ", "_")
        fn = f"category_{slug}.zplook"
        blob = pack_zplook_bundle(slice_ebs)
        (bundles_dir / fn).write_bytes(blob)
        bundle_manifest.append(
            {
                "name": f"{cat} 分类包",
                "name_en": f"{cat} Pack",
                "file": f"bundles/{fn}",
                "count": len(slice_ebs),
                "bytes": len(blob),
            }
        )

    samples_meta = [
        {
            "id": sc["id"],
            "name": sc["name"],
            "name_en": sc["name_en"],
            "image": f"assets/sample_{sc['id']}.jpg",
        }
        for sc in SAMPLE_SCENES
    ]

    catalog = {
        "schema_version": 1,
        "count": len(catalog_looks),
        "sample_image": samples_meta[0]["image"],
        "samples": samples_meta,
        "bundles": bundle_manifest,
        "looks": catalog_looks,
    }
    (data_dir / "catalog.json").write_text(
        json.dumps(catalog, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    (data_dir / "calibration.json").write_text(
        json.dumps(
            {
                "stock_reference": calib["stock_reference"],
                "channel_models": calib["channel_models"],
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )
    print(f"OK built site catalog: {len(catalog_looks)} looks, {len(bundle_manifest)} bundles")


def main() -> int:
    parser = argparse.ArgumentParser(description="构建 ZVE10-Looks 静态站点数据与预览")
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT)
    args = parser.parse_args()
    build_site(args.repo_root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
