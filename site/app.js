(() => {
  "use strict";

  const ZPLOOK_MAGIC = "ZPLOOK01";
  const ZPLOOK_VERSION = 1;
  const ZPLOOK_HEADER_SIZE = 24;
  const ZPLOOK_ENTRY_SIZE = 2604;
  const ZPLOOK_MAX_LOOKS = 64;

  const I18N = {
    zh: {
      subtitle: "Sony ZV-E10 (ILCE-ZV-E10) 社区色彩滤镜分享与打包中心",
      open_inspector: "本地预览 / 投稿助手",
      submit_look: "分享我的滤镜",
      search_label: "搜索滤镜",
      search_ph: "搜索名称、ID、作者或风格标签...",
      upload_photo: "上传我的照片试色",
      reset_photo: "恢复标准测试图",
      scene_label: "对比场景：",
      hint_sd: "导出的 .zplook 文件放入 SD 卡 /ZVP/ 目录，在相机插件「滤镜 -> SD导入」即可使用",
      select_visible: "全选当前筛选",
      clear_pack: "清空",
      export_pack: "导出 .zplook 集合包",
      tag_stock: "原厂直出",
      split_pos: "对比滑杆",
      strength_label: "实时强度",
      download_single: "单独下载 .zplook",
      inspector_title: "本地滤镜检验与投稿辅助",
      inspector_sub: "拖入或选择 .zplook 或 recipe.json 文件，即可校验 CRC、实时试色并生成投稿用 meta.json",
      drop_hint: "点击选择或拖入 .zplook / recipe.json 文件",
      meta_gen: "生成社区投稿 meta.json",
      dl_meta: "下载 meta.json",
      dl_recipe: "下载 recipe.json",
      go_issue: "前往 GitHub 提交",
      all: "全部",
      preview_btn: "对比预览",
      add_pack: "+ 加入打包",
      in_pack: "✓ 已加入",
      pack_prefix: "已选",
      pack_suffix: "款",
      count_fmt: (n, tot) => `显示 ${n} / ${tot} 款滤镜`,
    },
    en: {
      subtitle: "Sony ZV-E10 (ILCE-ZV-E10) Community Look Hub & .zplook Builder",
      open_inspector: "Inspector / Submit Helper",
      submit_look: "Share Your Look",
      search_label: "Search looks",
      search_ph: "Search name, ID, author, or tag...",
      upload_photo: "Test With My Photo",
      reset_photo: "Use Reference Sample",
      scene_label: "Scene:",
      hint_sd: "Copy exported .zplook files to SD card /ZVP/ and load via Plugin -> Looks -> SD Import",
      select_visible: "Select Visible",
      clear_pack: "Clear",
      export_pack: "Export .zplook Pack",
      tag_stock: "Stock",
      split_pos: "Compare Split",
      strength_label: "Live Strength",
      download_single: "Download Single .zplook",
      inspector_title: "Local Look Inspector & Submission Helper",
      inspector_sub: "Drop a .zplook or recipe.json file to verify CRC, preview on photos, and generate meta.json",
      drop_hint: "Click or drop a .zplook / recipe.json file here",
      meta_gen: "Generate Submission meta.json",
      dl_meta: "Download meta.json",
      dl_recipe: "Download recipe.json",
      go_issue: "Submit via GitHub Issue",
      all: "All",
      preview_btn: "Preview",
      add_pack: "+ Add",
      in_pack: "✓ Added",
      pack_prefix: "Selected",
      pack_suffix: "looks",
      count_fmt: (n, tot) => `Showing ${n} of ${tot} looks`,
    },
  };

  // --- IEEE 802.3 CRC32 ---
  const CRC_TABLE = (() => {
    const t = new Uint32Array(256);
    for (let i = 0; i < 256; i++) {
      let c = i;
      for (let k = 0; k < 8; k++) {
        c = (c & 1) ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
      }
      t[i] = c >>> 0;
    }
    return t;
  })();

  function crc32Bytes(u8, start = 0, end = u8.length) {
    let c = 0xffffffff;
    for (let i = start; i < end; i++) {
      c = CRC_TABLE[(c ^ u8[i]) & 0xff] ^ (c >>> 8);
    }
    return (c ^ 0xffffffff) >>> 0;
  }

  function b64ToBytes(b64) {
    const bin = atob(b64);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  function bytesToB64(u8) {
    let s = "";
    for (let i = 0; i < u8.length; i++) s += String.fromCharCode(u8[i]);
    return btoa(s);
  }

  function buildZplookBundleBytes(entriesBytes) {
    const count = entriesBytes.length;
    if (count < 1 || count > ZPLOOK_MAX_LOOKS) {
      throw new Error(`Count must be 1..${ZPLOOK_MAX_LOOKS}`);
    }
    const totalLen = ZPLOOK_HEADER_SIZE + count * ZPLOOK_ENTRY_SIZE + 4;
    const out = new Uint8Array(totalLen);
    const dv = new DataView(out.buffer);
    for (let i = 0; i < 8; i++) out[i] = ZPLOOK_MAGIC.charCodeAt(i);
    dv.setUint32(8, ZPLOOK_VERSION, true);
    dv.setUint32(12, count, true);
    dv.setUint32(16, ZPLOOK_ENTRY_SIZE, true);
    dv.setUint32(20, 0, true);
    let off = ZPLOOK_HEADER_SIZE;
    for (const eb of entriesBytes) {
      out.set(eb, off);
      off += ZPLOOK_ENTRY_SIZE;
    }
    const crc = crc32Bytes(out, 0, totalLen - 4);
    dv.setUint32(totalLen - 4, crc, true);
    return out;
  }

  function triggerDownload(filename, bytesOrText, mime = "application/octet-stream") {
    const blob = new Blob([bytesOrText], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  // --- Calibrated ZV-E10 Forward Renderer in Browser ---
  class BrowserForwardEngine {
    constructor(calib) {
      const sr = calib.stock_reference;
      const cm = calib.channel_models;
      this.ecX1 = this.buildEcX(sr.ec_seg_start, sr.ec_seg_width, sr.ec_sub1_exps);
      this.ecY1Stock = new Float64Array([0, ...sr.ec_sub1_y96]);
      this.sub0Exps = sr.ec_sub0_exps;
      this.sub1Exps = sr.ec_sub1_exps;
      this.perm = sr.lut3d_perm;

      const t = cm.matrix_3x3.space_transform_t || [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
      this.tMat = t;
      this.tMatInv = this.inv3(t);
      const mStk = [
        [sr.matrix_q10_6500k[0] / 1024, sr.matrix_q10_6500k[1] / 1024, sr.matrix_q10_6500k[2] / 1024],
        [sr.matrix_q10_6500k[3] / 1024, sr.matrix_q10_6500k[4] / 1024, sr.matrix_q10_6500k[5] / 1024],
        [sr.matrix_q10_6500k[6] / 1024, sr.matrix_q10_6500k[7] / 1024, sr.matrix_q10_6500k[8] / 1024],
      ];
      this.stockMatInv = this.inv3(mStk);

      this.stockCoef8 = sr.coef8_6500k;
      const c8m = cm.coef_8;
      this.sCb2Cr = c8m.cross_denom_cb2cr;
      this.sCr2Cb = c8m.cross_denom_cr2cb;
      const cam = c8m.cross_axis_map || {};
      this.crPosIdx = cam.cr_pos_to_cb_idx ?? 0;
      this.cbNegIdx = cam.cb_neg_to_cr_idx ?? 1;
      this.crNegIdx = cam.cr_neg_to_cb_idx ?? 2;
      this.cbPosIdx = cam.cb_pos_to_cr_idx ?? 3;
      this.cr2cbSign = cam.cr_pos_to_cb_sign ?? 1;
      this.cb2crSign = cam.cb_pos_to_cr_sign ?? 1;

      const lm = cm.lut3d_5x9x9;
      this.gridScale = lm.grid_scale ?? 4.0;
      this.cScale = lm.c_scale ?? 0.75;
      this.yShift = lm.y_axis_shift ?? 0.0;
      this.scaleY = lm.scale_y_with_shift ?? lm.scale_y ?? 1.0;
      this.scaleCb = lm.scale_cb ?? 0.75;
      this.scaleCr = lm.scale_cr ?? 0.75;
      this.nlActive = lm.nl_mode === "nl_both" && sr.lut3d_nl_fwd_129 && sr.lut3d_nl_inv_513;
      if (this.nlActive) {
        const fwd = sr.lut3d_nl_fwd_129;
        const inv = sr.lut3d_nl_inv_513;
        this.fwdSym = new Float64Array(fwd.length * 2 - 1);
        for (let i = 1; i < fwd.length; i++) this.fwdSym[fwd.length - 1 - i] = -fwd[i];
        for (let i = 0; i < fwd.length; i++) this.fwdSym[fwd.length - 1 + i] = fwd[i];
        this.invSym = new Float64Array(inv.length * 2 - 1);
        for (let i = 1; i < inv.length; i++) this.invSym[inv.length - 1 - i] = -inv[i];
        for (let i = 0; i < inv.length; i++) this.invSym[inv.length - 1 + i] = inv[i];
      }
    }

    buildEcX(segStart, segWidth, exps) {
      const xs = [0];
      for (let s = 0; s < 9; s++) {
        const ns = 1 << exps[s];
        const step = segWidth[s] / ns;
        for (let j = 1; j <= ns; j++) xs.push(segStart[s] + j * step);
      }
      return new Float64Array(xs);
    }

    inv3(m) {
      const [[a, b, c], [d, e, f], [g, h, i]] = m;
      const A = e * i - f * h, B = -(d * i - f * g), C = d * h - e * g;
      const D = -(b * i - c * h), E = a * i - c * g, F = -(a * h - b * g);
      const G = b * f - c * e, H = -(a * f - c * d), I = a * e - b * d;
      const det = a * A + b * B + c * C || 1;
      return [
        [A / det, D / det, G / det],
        [B / det, E / det, H / det],
        [C / det, F / det, I / det],
      ];
    }

    mul3(A, B) {
      const out = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];
      for (let r = 0; r < 3; r++) {
        for (let c = 0; c < 3; c++) {
          out[r][c] = A[r][0] * B[0][c] + A[r][1] * B[1][c] + A[r][2] * B[2][c];
        }
      }
      return out;
    }

    interpMono(v, xs, ys) {
      const n = xs.length;
      if (v <= ys[0]) return xs[0];
      if (v >= ys[n - 1]) return xs[n - 1];
      let lo = 0, hi = n - 2;
      while (lo <= hi) {
        const mid = (lo + hi) >> 1;
        if (ys[mid] <= v && v <= ys[mid + 1]) {
          const den = ys[mid + 1] - ys[mid] || 1e-6;
          return xs[mid] + ((v - ys[mid]) / den) * (xs[mid + 1] - xs[mid]);
        }
        if (v < ys[mid]) hi = mid - 1;
        else lo = mid + 1;
      }
      return xs[n - 1];
    }

    interpSym(val, tbl, half) {
      const idxF = Math.max(0, Math.min(2 * half, val + half));
      const i0 = Math.max(0, Math.min(2 * half - 1, Math.floor(idxF)));
      const frac = idxF - i0;
      return tbl[i0] + frac * (tbl[i0 + 1] - tbl[i0]);
    }

    precomputePreEc(imageData) {
      const src = imageData.data;
      const n = imageData.width * imageData.height;
      const pre = new Float32Array(n * 3);
      const c = this.stockCoef8;
      // Precompute 4 quadrant inverse 2x2 matrices
      const invQuad = [];
      for (const scb of [1, -1]) {
        for (const scr of [1, -1]) {
          const kCb2Cr = this.cb2crSign * c[scb > 0 ? this.cbPosIdx : this.cbNegIdx] / this.sCb2Cr;
          const kCr2Cb = this.cr2cbSign * c[scr > 0 ? this.crPosIdx : this.crNegIdx] / this.sCr2Cb;
          const det = 1 - kCr2Cb * kCb2Cr || 1;
          invQuad.push({
            scb,
            scr,
            m00: 1 / det,
            m01: -kCr2Cb / det,
            m10: -kCb2Cr / det,
            m11: 1 / det,
          });
        }
      }
      for (let p = 0; p < n; p++) {
        const r = src[p * 4], g = src[p * 4 + 1], b = src[p * 4 + 2];
        const y = 0.299 * r + 0.587 * g + 0.114 * b;
        const cbO = -0.168736 * r - 0.331264 * g + 0.5 * b;
        const crO = 0.5 * r - 0.418688 * g - 0.081312 * b;
        const gCrO = crO >= 0 ? c[4] / 64 : c[6] / 64;
        const gCbO = cbO < 0 ? c[5] / 64 : c[7] / 64;
        const cbM = cbO / Math.max(gCbO, 1e-6);
        const crM = crO / Math.max(gCrO, 1e-6);
        let cbI = 0, crI = 0;
        for (const q of invQuad) {
          const s0 = q.m00 * cbM + q.m01 * crM;
          const s1 = q.m10 * cbM + q.m11 * crM;
          if ((q.scb > 0 ? s0 >= -1e-5 : s0 < 1e-5) && (q.scr > 0 ? s1 >= -1e-5 : s1 < 1e-5)) {
            cbI = s0;
            crI = s1;
            break;
          }
        }
        const rr = Math.max(0, Math.min(255, y + 1.402 * crI));
        const gg = Math.max(0, Math.min(255, y - 0.344136 * cbI - 0.714136 * crI));
        const bb = Math.max(0, Math.min(255, y + 1.772 * cbI));
        pre[p * 3] = this.interpMono((rr / 255) * 65500, this.ecX1, this.ecY1Stock);
        pre[p * 3 + 1] = this.interpMono((gg / 255) * 65500, this.ecX1, this.ecY1Stock);
        pre[p * 3 + 2] = this.interpMono((bb / 255) * 65500, this.ecX1, this.ecY1Stock);
      }
      return pre;
    }

    renderImageData(srcImageData, preEcLin, pp, strengthPct = 100) {
      const out = new ImageData(srcImageData.width, srcImageData.height);
      const dst = out.data;
      const src = srcImageData.data;
      const n = srcImageData.width * srcImageData.height;
      const mCmd = [
        [pp.photo_mat[0] / 1024, pp.photo_mat[1] / 1024, pp.photo_mat[2] / 1024],
        [pp.photo_mat[3] / 1024, pp.photo_mat[4] / 1024, pp.photo_mat[5] / 1024],
        [pp.photo_mat[6] / 1024, pp.photo_mat[7] / 1024, pp.photo_mat[8] / 1024],
      ];
      const mRel = pp.matrix_mul ? mCmd : this.mul3(mCmd, this.stockMatInv);
      const mEff = this.mul3(this.mul3(this.tMat, mRel), this.tMatInv);
      const y1Nodes = new Float64Array([0, ...pp.sub1_y96]);
      const maxX = this.ecX1[this.ecX1.length - 1];
      const c = pp.photo_coef;
      const lut = pp.lut_grid;
      const blend = strengthPct / 100.0;

      for (let p = 0; p < n; p++) {
        const x0 = preEcLin[p * 3], x1 = preEcLin[p * 3 + 1], x2 = preEcLin[p * 3 + 2];
        const xm0 = Math.max(0, Math.min(maxX, mEff[0][0] * x0 + mEff[0][1] * x1 + mEff[0][2] * x2));
        const xm1 = Math.max(0, Math.min(maxX, mEff[1][0] * x0 + mEff[1][1] * x1 + mEff[1][2] * x2));
        const xm2 = Math.max(0, Math.min(maxX, mEff[2][0] * x0 + mEff[2][1] * x1 + mEff[2][2] * x2));

        const rE = (this.interpMono(xm0, y1Nodes, this.ecX1) / 65500) * 255;
        const gE = (this.interpMono(xm1, y1Nodes, this.ecX1) / 65500) * 255;
        const bE = (this.interpMono(xm2, y1Nodes, this.ecX1) / 65500) * 255;

        let y = 0.299 * rE + 0.587 * gE + 0.114 * bE;
        let cb = -0.168736 * rE - 0.331264 * gE + 0.5 * bE;
        let cr = 0.5 * rE - 0.418688 * gE - 0.081312 * bE;

        if (pp.ch_coef8) {
          const cCb2Cr = this.cb2crSign * c[cb >= 0 ? this.cbPosIdx : this.cbNegIdx] / this.sCb2Cr;
          const cCr2Cb = this.cr2cbSign * c[cr >= 0 ? this.crPosIdx : this.crNegIdx] / this.sCr2Cb;
          const crM = cr + cCb2Cr * cb;
          const cbM = cb + cCr2Cb * cr;
          const gCr = crM >= 0 ? c[4] / 64 : c[6] / 64;
          const gCb = cbM < 0 ? c[5] / 64 : c[7] / 64;
          cb = gCb * cbM;
          cr = gCr * crM;
        }

        if (pp.ch_lut3d) {
          const ys = y + this.yShift;
          const cbC = this.nlActive ? this.interpSym(cb * this.gridScale, this.invSym, 512) : cb;
          const crC = this.nlActive ? this.interpSym(cr * this.gridScale, this.invSym, 512) : cr;
          const fy = Math.max(0, Math.min(1, ys / 256)) * 4;
          const fcb = Math.max(0, Math.min(1, (cbC + 128) / 256)) * 8;
          const fcr = Math.max(0, Math.min(1, (crC + 128) / 256)) * 8;
          const iy0 = Math.min(3, Math.floor(fy));
          const icb0 = Math.min(7, Math.floor(fcb));
          const icr0 = Math.min(7, Math.floor(fcr));
          const wy = fy - iy0, wcb = fcb - icb0, wcr = fcr - icr0;

          const idx = (yI, cbI, crI) => (yI * 81 + cbI * 9 + crI) * 3;
          const i000 = idx(iy0, icb0, icr0), i001 = idx(iy0, icb0, icr0 + 1);
          const i010 = idx(iy0, icb0 + 1, icr0), i011 = idx(iy0, icb0 + 1, icr0 + 1);
          const i100 = idx(iy0 + 1, icb0, icr0), i101 = idx(iy0 + 1, icb0, icr0 + 1);
          const i110 = idx(iy0 + 1, icb0 + 1, icr0), i111 = idx(iy0 + 1, icb0 + 1, icr0 + 1);
          const dlt = [0, 0, 0];
          for (let k = 0; k < 3; k++) {
            const c00 = lut[i000 + k] * (1 - wcr) + lut[i001 + k] * wcr;
            const c01 = lut[i010 + k] * (1 - wcr) + lut[i011 + k] * wcr;
            const c10 = lut[i100 + k] * (1 - wcr) + lut[i101 + k] * wcr;
            const c11 = lut[i110 + k] * (1 - wcr) + lut[i111 + k] * wcr;
            dlt[k] = (c00 * (1 - wcb) + c01 * wcb) * (1 - wy) + (c10 * (1 - wcb) + c11 * wcb) * wy;
          }
          if (this.nlActive) {
            y = Math.max(0, Math.min(255, ys + dlt[0]));
            cb = this.interpSym(cbC + dlt[1] * this.cScale, this.fwdSym, 128) / this.gridScale;
            cr = this.interpSym(crC + dlt[2] * this.cScale, this.fwdSym, 128) / this.gridScale;
          } else {
            y += dlt[0] * this.scaleY;
            cb += dlt[1] * this.scaleCb;
            cr += dlt[2] * this.scaleCr;
          }
        }

        const rOut = Math.max(0, Math.min(255, y + 1.402 * cr));
        const gOut = Math.max(0, Math.min(255, y - 0.344136 * cb - 0.714136 * cr));
        const bOut = Math.max(0, Math.min(255, y + 1.772 * cb));
        dst[p * 4] = Math.max(0, Math.min(255, Math.round(src[p * 4] + (rOut - src[p * 4]) * blend)));
        dst[p * 4 + 1] = Math.max(0, Math.min(255, Math.round(src[p * 4 + 1] + (gOut - src[p * 4 + 1]) * blend)));
        dst[p * 4 + 2] = Math.max(0, Math.min(255, Math.round(src[p * 4 + 2] + (bOut - src[p * 4 + 2]) * blend)));
        dst[p * 4 + 3] = 255;
      }
      return out;
    }
  }

  // --- App State ---
  const state = {
    lang: "zh",
    catalog: null,
    engine: null,
    activeCategory: "ALL",
    activeScene: "landscape",
    search: "",
    selectedIds: [],
    activeLook: null,
    userPhoto: null, // { width, height, imageData, preEcLin }
    sampleCache: {}, // { [sceneId]: { width, height, imageData, preEcLin } }
    inspectorRecipe: null,
  };

  function setupLightDismissFallback(dialog) {
    if (!("closedBy" in HTMLDialogElement.prototype)) {
      dialog.addEventListener("click", (event) => {
        if (event.target !== dialog) return;
        const rect = dialog.getBoundingClientRect();
        const inside =
          rect.top <= event.clientY &&
          event.clientY <= rect.top + rect.height &&
          rect.left <= event.clientX &&
          event.clientX <= rect.left + rect.width;
        if (!inside) dialog.close();
      });
    }
  }

  function applyI18n() {
    const dict = I18N[state.lang];
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      const k = el.dataset.i18n;
      if (dict[k]) el.textContent = dict[k];
    });
    document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
      const k = el.dataset.i18nPlaceholder;
      if (dict[k]) el.placeholder = dict[k];
    });
    document.getElementById("btnLangToggle").textContent = state.lang === "zh" ? "EN" : "中文";
    renderAll();
  }

  function getFilteredLooks() {
    if (!state.catalog) return [];
    const q = state.search.trim().toLowerCase();
    return state.catalog.looks.filter((lk) => {
      if (state.activeCategory !== "ALL" && lk.category !== state.activeCategory) return false;
      if (!q) return true;
      const hay = `${lk.id} ${lk.name} ${lk.short} ${lk.author} ${lk.category} ${(lk.tags || []).join(" ")}`.toLowerCase();
      return hay.includes(q);
    });
  }

  function renderCategories() {
    const wrap = document.getElementById("categoryPills");
    wrap.replaceChildren();
    if (!state.catalog) return;
    const cats = ["ALL", ...new Set(state.catalog.looks.map((l) => l.category))];
    for (const c of cats) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "pill" + (state.activeCategory === c ? " active" : "");
      btn.textContent = c === "ALL" ? I18N[state.lang].all : c;
      btn.addEventListener("click", () => {
        state.activeCategory = c;
        renderCategories();
        renderGrid();
      });
      wrap.appendChild(btn);
    }

    const bWrap = document.getElementById("starterBundles");
    bWrap.replaceChildren();
    for (const b of state.catalog.bundles || []) {
      const a = document.createElement("a");
      a.className = "pill";
      a.href = b.file;
      a.download = b.file.split("/").pop();
      a.textContent = `⬇ ${state.lang === "zh" ? b.name : b.name_en} (${b.count})`;
      bWrap.appendChild(a);
    }

    renderScenePills(document.getElementById("scenePills"), false);
  }

  async function ensureSampleLoaded(sceneId) {
    if (state.sampleCache[sceneId]) return state.sampleCache[sceneId];
    const sc = (state.catalog?.samples || []).find((s) => s.id === sceneId);
    if (!sc) return null;
    const loaded = await loadImageIntoState(sc.image);
    state.sampleCache[sceneId] = loaded;
    return loaded;
  }

  function renderScenePills(container, inDialog) {
    if (!container || !state.catalog) return;
    container.replaceChildren();
    for (const sc of state.catalog.samples || []) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "pill" + (!state.userPhoto && state.activeScene === sc.id ? " active" : "");
      btn.textContent = state.lang === "zh" ? sc.name : sc.name_en;
      btn.addEventListener("click", async () => {
        state.userPhoto = null;
        document.getElementById("userPhotoInput").value = "";
        document.getElementById("btnResetPhoto").hidden = true;
        state.activeScene = sc.id;
        renderScenePills(document.getElementById("scenePills"), false);
        renderScenePills(document.getElementById("dialogScenePills"), true);
        renderGrid();
        if (inDialog) {
          await ensureSampleLoaded(sc.id);
          drawPreviewCanvases();
        }
      });
      container.appendChild(btn);
    }
  }

  function toggleSelectLook(lookId) {
    const idx = state.selectedIds.indexOf(lookId);
    if (idx >= 0) {
      state.selectedIds.splice(idx, 1);
    } else if (state.selectedIds.length < ZPLOOK_MAX_LOOKS) {
      state.selectedIds.push(lookId);
    } else {
      alert(`单包上限 ${ZPLOOK_MAX_LOOKS} 款`);
    }
    renderPackBar();
    renderGrid();
  }

  function renderPackBar() {
    const dict = I18N[state.lang];
    document.getElementById("packCounter").textContent = `${dict.pack_prefix} ${state.selectedIds.length} / ${ZPLOOK_MAX_LOOKS} ${dict.pack_suffix}`;
    const chips = document.getElementById("packChips");
    chips.replaceChildren();
    for (const id of state.selectedIds) {
      const lk = state.catalog.looks.find((x) => x.id === id);
      if (!lk) continue;
      const sp = document.createElement("span");
      sp.className = "chip";
      sp.textContent = lk.name;
      chips.appendChild(sp);
    }
    document.getElementById("btnExportPack").disabled = state.selectedIds.length === 0;
  }

  function renderGrid() {
    const grid = document.getElementById("looksGrid");
    grid.replaceChildren();
    if (!state.catalog) return;
    const list = getFilteredLooks();
    document.getElementById("catalogCount").textContent = I18N[state.lang].count_fmt(list.length, state.catalog.looks.length);

    for (const lk of list) {
      const card = document.createElement("article");
      card.className = "look-card";

      const thumbWrap = document.createElement("div");
      thumbWrap.className = "look-thumb-wrap";
      thumbWrap.addEventListener("click", () => openPreview(lk));

      if (state.userPhoto && state.engine) {
        const cvs = document.createElement("canvas");
        cvs.width = state.userPhoto.width;
        cvs.height = state.userPhoto.height;
        const ctx = cvs.getContext("2d");
        ctx.putImageData(state.engine.renderImageData(state.userPhoto.imageData, state.userPhoto.preEcLin, lk.preview_params, 100), 0, 0);
        thumbWrap.appendChild(cvs);
      } else {
        const img = document.createElement("img");
        img.src = (lk.previews && lk.previews[state.activeScene]) || lk.preview;
        img.alt = lk.name;
        img.loading = "lazy";
        thumbWrap.appendChild(img);
      }

      const shortBadge = document.createElement("span");
      shortBadge.className = "look-short-badge";
      shortBadge.textContent = lk.short;
      thumbWrap.appendChild(shortBadge);

      const catBadge = document.createElement("span");
      catBadge.className = "look-cat-badge";
      catBadge.textContent = lk.category;
      thumbWrap.appendChild(catBadge);

      const body = document.createElement("div");
      body.className = "look-body";

      const titleRow = document.createElement("div");
      titleRow.className = "look-title-row";
      const h3 = document.createElement("h3");
      h3.textContent = lk.name;
      const author = document.createElement("span");
      author.className = "look-author";
      author.textContent = `@${lk.author}`;
      titleRow.append(h3, author);

      const desc = document.createElement("p");
      desc.className = "look-desc";
      desc.textContent = lk.description || lk.id;

      const actions = document.createElement("div");
      actions.className = "look-actions";

      const btnPrev = document.createElement("button");
      btnPrev.type = "button";
      btnPrev.className = "btn btn-secondary";
      btnPrev.textContent = I18N[state.lang].preview_btn;
      btnPrev.addEventListener("click", () => openPreview(lk));

      const selected = state.selectedIds.includes(lk.id);
      const btnAdd = document.createElement("button");
      btnAdd.type = "button";
      btnAdd.className = "btn " + (selected ? "btn-primary" : "btn-ghost");
      btnAdd.textContent = selected ? I18N[state.lang].in_pack : I18N[state.lang].add_pack;
      btnAdd.addEventListener("click", () => toggleSelectLook(lk.id));

      actions.append(btnPrev, btnAdd);
      body.append(titleRow, desc, actions);
      card.append(thumbWrap, body);
      grid.appendChild(card);
    }
  }

  function updateSplitVisual(pct) {
    document.getElementById("afterLayer").style.clipPath = `inset(0 0 0 ${pct}%)`;
    document.getElementById("splitLine").style.left = `${pct}%`;
  }

  async function drawPreviewCanvases() {
    const lk = state.activeLook;
    if (!lk || !state.engine) return;
    const strength = Number(document.getElementById("strengthRange").value);
    document.getElementById("strengthVal").textContent = `${strength}%`;

    const srcObj = state.userPhoto || (await ensureSampleLoaded(state.activeScene));
    if (!srcObj) return;

    const beforeCvs = document.getElementById("beforeCanvas");
    const afterCvs = document.getElementById("afterCanvas");
    beforeCvs.width = afterCvs.width = srcObj.width;
    beforeCvs.height = afterCvs.height = srcObj.height;
    beforeCvs.getContext("2d").putImageData(srcObj.imageData, 0, 0);
    const rendered = state.engine.renderImageData(srcObj.imageData, srcObj.preEcLin, lk.preview_params, strength);
    afterCvs.getContext("2d").putImageData(rendered, 0, 0);
  }

  async function openPreview(lk) {
    state.activeLook = lk;
    document.getElementById("previewTitle").textContent = `${lk.name} (${lk.short})`;
    document.getElementById("previewSubtitle").textContent = `ID: ${lk.id} · @${lk.author} · ${lk.license}`;
    document.getElementById("tagLookName").textContent = lk.name;
    document.getElementById("previewDesc").textContent = lk.description || "";
    document.getElementById("strengthRange").value = String((lk.adjust?.[5] ?? 10) * 10);

    const badges = document.getElementById("previewBadges");
    badges.replaceChildren();
    for (const txt of [lk.category, lk.input_space, ...(lk.tags || [])]) {
      const sp = document.createElement("span");
      sp.className = "chip";
      sp.textContent = txt;
      badges.appendChild(sp);
    }

    const syncDialogPackBtn = () => {
      const sel = state.selectedIds.includes(lk.id);
      const btn = document.getElementById("btnDialogTogglePack");
      btn.textContent = sel ? I18N[state.lang].in_pack : I18N[state.lang].add_pack;
      btn.onclick = () => {
        toggleSelectLook(lk.id);
        syncDialogPackBtn();
      };
    };
    syncDialogPackBtn();
    renderScenePills(document.getElementById("dialogScenePills"), true);

    await drawPreviewCanvases();
    updateSplitVisual(Number(document.getElementById("splitRange").value));
    document.getElementById("previewDialog").showModal();
  }

  async function loadImageIntoState(fileOrUrl) {
    const img = new Image();
    img.crossOrigin = "anonymous";
    const url = typeof fileOrUrl === "string" ? fileOrUrl : URL.createObjectURL(fileOrUrl);
    await new Promise((resolve, reject) => {
      img.onload = resolve;
      img.onerror = reject;
      img.src = url;
    });
    if (typeof fileOrUrl !== "string") URL.revokeObjectURL(url);

    const maxW = 640;
    const scale = Math.min(1, maxW / img.naturalWidth);
    const w = Math.max(1, Math.round(img.naturalWidth * scale));
    const h = Math.max(1, Math.round(img.naturalHeight * scale));
    const cvs = document.createElement("canvas");
    cvs.width = w;
    cvs.height = h;
    const ctx = cvs.getContext("2d");
    ctx.drawImage(img, 0, 0, w, h);
    const imageData = ctx.getImageData(0, 0, w, h);
    const preEcLin = state.engine.precomputePreEc(imageData);
    return { width: w, height: h, imageData, preEcLin };
  }

  // --- Client-side Inspector for .zplook & recipe.json ---
  function decodeLutGridFromWords(words, perm) {
    const grid = new Array(405 * 3);
    const s7 = (v) => {
      const x = v & 0x7f;
      return x >= 64 ? x - 128 : x;
    };
    for (let idx = 0; idx < 405; idx++) {
      const w = words[perm[idx]];
      grid[idx * 3] = s7((w >>> 16) & 0x7f);
      grid[idx * 3 + 1] = s7((w >>> 8) & 0x7f);
      grid[idx * 3 + 2] = s7(w & 0x7f);
    }
    return grid;
  }

  async function handleInspectorFile(file) {
    const status = document.getElementById("inspectorStatus");
    const entriesWrap = document.getElementById("inspectorEntries");
    const form = document.getElementById("inspectorForm");
    entriesWrap.replaceChildren();
    form.hidden = true;

    try {
      if (file.name.toLowerCase().endsWith(".json")) {
        const recipe = JSON.parse(await file.text());
        if (recipe.format !== "zvp-color-look-v1") throw new Error("Not a zvp-color-look-v1 recipe JSON");
        state.inspectorRecipe = recipe;
        status.textContent = `✓ 已识别配方 JSON：${recipe.name || file.name}`;
        document.getElementById("metaName").value = recipe.name || "";
        document.getElementById("metaId").value = (recipe.name || "custom-look").toLowerCase().replace(/[^a-z0-9._-]+/g, "-");
        document.getElementById("metaShort").value = (recipe.name || "LOOK").slice(0, 6).toUpperCase();
        form.hidden = false;

        const previewBtn = document.createElement("button");
        previewBtn.type = "button";
        previewBtn.className = "btn btn-secondary";
        previewBtn.textContent = `预览 ${recipe.name || "Recipe"}`;
        previewBtn.onclick = () => {
          const grid = recipe.lut3d.grid_deltas ? recipe.lut3d.grid_deltas.flat() : decodeLutGridFromWords(recipe.lut3d.hw_words_permuted, state.engine.perm);
          openPreview({
            id: document.getElementById("metaId").value || "local-preview",
            name: recipe.name || "Local Recipe",
            short: document.getElementById("metaShort").value || "LOCAL",
            category: "Other",
            input_space: "srgb",
            author: "local",
            license: recipe.license || "CC0-1.0",
            description: "Local recipe preview",
            tags: ["local"],
            adjust: [0, 0, 0, 0, 0, 10],
            entry_b64: "",
            preview_params: {
              matrix_mul: recipe.flags?.matrix_mul ?? true,
              ch_coef8: recipe.channels?.coef8 ?? true,
              ch_lut3d: recipe.channels?.lut3d ?? true,
              photo_mat: recipe.photo.mat3x3,
              photo_coef: recipe.photo.coef8,
              sub1_y96: recipe.ec_gamma.sub1_y96,
              lut_grid: grid,
            },
          });
        };
        entriesWrap.appendChild(previewBtn);
        return;
      }

      const buf = new Uint8Array(await file.arrayBuffer());
      if (buf.length < ZPLOOK_HEADER_SIZE + ZPLOOK_ENTRY_SIZE + 4) throw new Error("文件长度过短");
      const dv = new DataView(buf.buffer);
      const magic = String.fromCharCode(...buf.slice(0, 8));
      const count = dv.getUint32(12, true);
      const esz = dv.getUint32(16, true);
      if (magic !== ZPLOOK_MAGIC || esz !== ZPLOOK_ENTRY_SIZE) throw new Error("无效 ZPLOOK01 文件头");
      if (crc32Bytes(buf, 0, buf.length - 4) !== dv.getUint32(buf.length - 4, true)) throw new Error("整包 CRC32 校验失败");

      status.textContent = `✓ CRC32 校验通过 · 共包含 ${count} 款滤镜（点击可预览并导出对应配方）：`;
      const td = new TextDecoder("utf-8");
      for (let i = 0; i < count; i++) {
        const off = ZPLOOK_HEADER_SIZE + i * ZPLOOK_ENTRY_SIZE;
        const eb = buf.slice(off, off + ZPLOOK_ENTRY_SIZE);
        const lid = td.decode(eb.slice(0, eb.indexOf(0) >= 0 ? eb.indexOf(0) : 32));
        const nameSlice = eb.slice(32, 96);
        const name = td.decode(nameSlice.slice(0, nameSlice.indexOf(0) >= 0 ? nameSlice.indexOf(0) : 64));
        const shortSlice = eb.slice(96, 104);
        const short = td.decode(shortSlice.slice(0, shortSlice.indexOf(0) >= 0 ? shortSlice.indexOf(0) : 8));

        const edv = new DataView(eb.buffer);
        const chMask = edv.getUint32(112, true);
        const flags = edv.getUint32(116, true);
        const pMat = Array.from({ length: 9 }, (_, k) => edv.getInt16(120 + k * 2, true));
        const lMat = Array.from({ length: 9 }, (_, k) => edv.getInt16(138 + k * 2, true));
        const pCoef = Array.from({ length: 8 }, (_, k) => edv.getInt16(156 + k * 2, true));
        const lCoef = Array.from({ length: 8 }, (_, k) => edv.getInt16(172 + k * 2, true));
        const words = Array.from({ length: 405 }, (_, k) => edv.getUint32(192 + k * 4, true));
        const sub0 = Array.from({ length: 96 }, (_, k) => edv.getUint32(1812 + k * 4, true));
        const sub1 = Array.from({ length: 96 }, (_, k) => edv.getUint32(2196 + k * 4, true));

        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-secondary";
        btn.textContent = `${name} (${short})`;
        btn.onclick = () => {
          const recipe = {
            schema_version: 1,
            format: "zvp-color-look-v1",
            license: "CC0-1.0",
            name,
            channels: {
              matrix: Boolean(chMask & 1),
              coef8: Boolean(chMask & 2),
              gamma96: Boolean(chMask & 4),
              lut3d: Boolean(chMask & 8),
            },
            flags: { matrix_mul: Boolean(flags & 2), force_lut_write: Boolean(flags & 1) },
            photo: { mat3x3: pMat, coef8: pCoef },
            live: { mat3x3: lMat, coef8: lCoef },
            ec_gamma: {
              active_subtable: "sub1",
              sub0_y96: sub0,
              sub1_y96: sub1,
              sub0_exps: state.engine.sub0Exps,
              sub1_exps: state.engine.sub1Exps,
            },
            lut3d: {
              dims: [5, 9, 9],
              blend_y: eb[188],
              blend_c: eb[189],
              mode_flag: eb[190],
              bypass_hi: eb[191],
              hw_words_permuted: words,
            },
          };
          state.inspectorRecipe = recipe;
          document.getElementById("metaId").value = lid;
          document.getElementById("metaName").value = name;
          document.getElementById("metaShort").value = short;
          form.hidden = false;

          openPreview({
            id: lid,
            name,
            short,
            category: "Other",
            input_space: "srgb",
            author: "local",
            license: "CC0-1.0",
            description: `Unpacked from ${file.name}`,
            tags: ["zplook"],
            adjust: [0, 0, 0, 0, 0, 10],
            entry_b64: bytesToB64(eb),
            preview_params: {
              matrix_mul: recipe.flags.matrix_mul,
              ch_coef8: recipe.channels.coef8,
              ch_lut3d: recipe.channels.lut3d,
              photo_mat: pMat,
              photo_coef: pCoef,
              sub1_y96: sub1,
              lut_grid: decodeLutGridFromWords(words, state.engine.perm),
            },
          });
        };
        entriesWrap.appendChild(btn);
      }
    } catch (err) {
      status.textContent = `✗ 解析失败: ${err.message}`;
    }
  }

  function renderAll() {
    renderCategories();
    renderPackBar();
    renderGrid();
  }

  async function init() {
    const previewDlg = document.getElementById("previewDialog");
    const inspectorDlg = document.getElementById("inspectorDialog");
    setupLightDismissFallback(previewDlg);
    setupLightDismissFallback(inspectorDlg);

    document.getElementById("btnClosePreview").onclick = () => previewDlg.close();
    document.getElementById("btnCloseInspector").onclick = () => inspectorDlg.close();
    document.getElementById("btnInspector").onclick = () => inspectorDlg.showModal();

    document.getElementById("btnLangToggle").onclick = () => {
      state.lang = state.lang === "zh" ? "en" : "zh";
      applyI18n();
    };

    document.getElementById("searchInput").addEventListener("input", (e) => {
      state.search = e.target.value;
      renderGrid();
    });

    document.getElementById("splitRange").addEventListener("input", (e) => {
      updateSplitVisual(Number(e.target.value));
    });
    document.getElementById("strengthRange").addEventListener("input", drawPreviewCanvases);

    document.getElementById("btnDialogDownloadSingle").onclick = () => {
      const lk = state.activeLook;
      if (!lk || !lk.entry_b64) return;
      const blob = buildZplookBundleBytes([b64ToBytes(lk.entry_b64)]);
      triggerDownload(`${lk.id}.zplook`, blob);
    };

    document.getElementById("btnSelectVisible").onclick = () => {
      for (const lk of getFilteredLooks()) {
        if (!state.selectedIds.includes(lk.id) && state.selectedIds.length < ZPLOOK_MAX_LOOKS) {
          state.selectedIds.push(lk.id);
        }
      }
      renderPackBar();
      renderGrid();
    };

    document.getElementById("btnClearPack").onclick = () => {
      state.selectedIds = [];
      renderPackBar();
      renderGrid();
    };

    document.getElementById("btnExportPack").onclick = () => {
      const entries = state.selectedIds
        .map((id) => state.catalog.looks.find((l) => l.id === id))
        .filter(Boolean)
        .map((lk) => b64ToBytes(lk.entry_b64));
      if (!entries.length) return;
      const blob = buildZplookBundleBytes(entries);
      triggerDownload(`zve10_custom_${entries.length}.zplook`, blob);
    };

    document.getElementById("userPhotoInput").addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file || !state.engine) return;
      state.userPhoto = await loadImageIntoState(file);
      document.getElementById("btnResetPhoto").hidden = false;
      renderScenePills(document.getElementById("scenePills"), false);
      renderScenePills(document.getElementById("dialogScenePills"), true);
      renderGrid();
    });

    document.getElementById("btnResetPhoto").onclick = () => {
      state.userPhoto = null;
      document.getElementById("userPhotoInput").value = "";
      document.getElementById("btnResetPhoto").hidden = true;
      renderScenePills(document.getElementById("scenePills"), false);
      renderScenePills(document.getElementById("dialogScenePills"), true);
      renderGrid();
    };

    const dz = document.getElementById("inspectorDropzone");
    const fi = document.getElementById("inspectorFileInput");
    fi.addEventListener("change", (e) => {
      if (e.target.files?.[0]) handleInspectorFile(e.target.files[0]);
    });
    dz.addEventListener("dragover", (e) => { e.preventDefault(); });
    dz.addEventListener("drop", (e) => {
      e.preventDefault();
      if (e.dataTransfer.files?.[0]) handleInspectorFile(e.dataTransfer.files[0]);
    });

    document.getElementById("btnDownloadMeta").onclick = () => {
      const meta = {
        id: document.getElementById("metaId").value.trim(),
        name: document.getElementById("metaName").value.trim(),
        short: document.getElementById("metaShort").value.trim(),
        category: document.getElementById("metaCategory").value,
        input_space: "srgb",
        author: document.getElementById("metaAuthor").value.trim() || "community",
        license: document.getElementById("metaLicense").value,
        description: document.getElementById("metaDesc").value.trim(),
        tags: [document.getElementById("metaCategory").value.toLowerCase()],
        adjust: [0, 0, 0, 0, 0, 10],
      };
      triggerDownload("meta.json", JSON.stringify(meta, null, 2) + "\n", "application/json");
    };

    document.getElementById("btnDownloadRecipe").onclick = () => {
      if (!state.inspectorRecipe) return;
      triggerDownload("recipe.json", JSON.stringify(state.inspectorRecipe, null, 2) + "\n", "application/json");
    };

    const [catRes, calRes] = await Promise.all([
      fetch("data/catalog.json"),
      fetch("data/calibration.json"),
    ]);
    state.catalog = await catRes.json();
    const calib = await calRes.json();
    state.engine = new BrowserForwardEngine(calib);
    if (state.catalog.samples?.length) {
      state.activeScene = state.catalog.samples[0].id;
      await ensureSampleLoaded(state.activeScene);
    }

    applyI18n();
  }

  init().catch((err) => {
    document.getElementById("catalogCount").textContent = `Load error: ${err.message}`;
  });
})();
