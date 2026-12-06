# ZVE10-Looks

**Sony ZV-E10 (`ILCE-ZV-E10`) 社区色彩滤镜（`.zplook`）分享平台与静态打包中心**  
**Community Color Look (`.zplook`) Sharing Hub & Static Packager for Sony ZV-E10 (`ILCE-ZV-E10`)**

[中文说明](#中文说明) · [English](#english)

- **在线滤镜市场 / Live Catalog (GitHub Pages)**: https://nolan2628.github.io/ZVE10-Looks/
- **主插件项目 / Main Plugin Repo**: https://github.com/nolan2628/ZVE10-Plugin
- **提交新滤镜 / Submit a Look**: https://github.com/nolan2628/ZVE10-Looks/issues/new/choose

---

<a id="中文说明"></a>
## 中文说明

### 核心特性

- **实机四通道色彩仿真预览**：基于 ZV-E10 实机标定响应模型（`calibration/zve10_calibrated_response.json`），在浏览器中还原机内 3×3 矩阵、8 轴交叉色度系数、Tone Curve 与 3D LUT 四通道串联渲染效果。
- **4 场景对比 + 个人照片本地试色**：内置**风光色卡**、**人像肤色**、**城市夜景**、**街拍建筑** 4 组参考场景预览图，也可点击 **「上传我的照片试色」** 载入个人照片，在浏览器本地进行前后滑杆对比与 `10%~200%` 实时强度调节（照片仅在本地 Canvas 处理，不会上传至任何服务器）。
- **零后端 `.zplook` 自定义打包**：自由勾选多达 **64 款**滤镜或直接在工具栏一键下载分类合集包，在浏览器端直接封装为严格对齐 `ZVE10-Plugin` 的 `ZPLOOK01` 二进制文件（含条目级与整包 IEEE CRC32 校验）。
- **自动化社区投稿流**：支持通过 GitHub Issue 表单免 Git 投稿，或直接发起 Pull Request；维护者给通过自动预检的投稿打上 `approved` 标签后，GitHub Actions 会自动生成 PR，合并后站点即刻更新。

### 快速使用（摄影用户）

1. 打开 [在线滤镜市场](https://nolan2628.github.io/ZVE10-Looks/)，切换不同参考场景或上传自己的 ZV-E10 照片，使用**对比滑杆**与**强度调节**实时试色。
2. 勾选想要装入相机的滤镜（单包上限 **64 款**），点击 **「导出 `.zplook` 集合包」**（也可以直接在工具栏下载分类合集包）。
3. 将下载的 `.zplook` 文件复制到相机 SD 卡 `/ZVP/`（或 `/PRIVATE/SONY/PRO/LUT/`）目录。
4. 开机按 **C1** 打开 `ZVE10-Plugin` 菜单 → 进入 **「滤镜」** → 点击顶栏 **`SD导入`** 即可热加载到相机。

### 分享你训练的滤镜（创作者）

#### 方式一：通过 GitHub Issue 表单投稿（推荐，无需会用 Git）

1. 使用主仓库工具 [train_zve10_look.py](https://github.com/nolan2628/ZVE10-Plugin/blob/main/tools/train_zve10_look.py) 训练并导出 `zvp-color-look-v1` JSON 配方（或准备已有的合法 `.zplook` 包）。
2. 如需辅助生成元数据，可点击网站顶栏 **「本地预览 / 投稿助手」**，拖入 `recipe.json` 或 `.zplook` 文件一键校验并生成 `meta.json`。
3. 前往 [新建滤镜投稿 Issue](https://github.com/nolan2628/ZVE10-Looks/issues/new/choose)，填写 `look_id`、名称、相机短名、分类、输入域与开源许可，并附上 JSON 内容或 `.json` / `.zplook` 附件。
4. Actions 会自动运行格式与参数预检并评论结果；维护者确认无误并加上 `approved` 标签后会自动创建 PR 并入库发布。

#### 方式二：通过 Pull Request 直接提交

在 `looks/<your-look-id>/` 下新增以下两个文件：

```text
looks/
  my-cine-warm/
    meta.json     # 名称、作者、分类、标签、协议、默认微调参数
    recipe.json   # train_zve10_look.py 导出的 zvp-color-look-v1 配方
```

示例 `meta.json`：

```json
{
  "id": "nolan-cine-warm",
  "name": "CineWarm",
  "short": "CWRM",
  "category": "Cinema",
  "input_space": "srgb",
  "author": "nolan2628",
  "license": "CC0-1.0",
  "description": "柔和暖调电影感预设，高光微滚降，肤色自然通透。",
  "tags": ["cinema", "warm", "portrait"],
  "adjust": [0, 0, 0, 0, 0, 10]
}
```

#### 投稿约束与合规要求

- **支持分类**：`Film` / `Cinema` / `Portrait` / `B&W` / `Landscape` / `Creative` / `Other`
- **支持输入域**：`srgb` / `slog3` / `linear` / `prophoto18`
- **许可协议要求**：仅收录作者原创或明确授权再分发的配方，允许协议为 `CC0-1.0`、`MIT`、`CC-BY-4.0` 或 `GPL-3.0-or-later`。
- **命名合规要求**：请使用中性描述名称，禁止在 `id`、`name`、`short`、`description`、`tags` 中直接包含第三方相机/胶片品牌注册商标（PR 与 Issue 校验脚本会自动拦截）。
- **硬件字段边界**：CI 会校验 `id` 唯一性、UTF-8 字节长度（`id < 32B`、`name < 64B`、`short < 8B`）、3×3 矩阵 / 8 轴系数 / 3D LUT / Gamma96 单调性与所有数值范围。

### 目录结构与维护者命令

```text
ZVE10-Looks/
  calibration/        # ZV-E10 实机标定四通道前向响应参数
  looks/              # 社区与内置滤镜源码目录（每款含 meta.json + recipe.json）
  scripts/            # zplook_tool.py（打包校验）、build_site.py（建站）、process_issue_submission.py
  site/               # 静态前端源码（HTML / CSS / JS）与构建产物
  tests/              # pytest 单元测试
```

本地校验与静态站点构建：

```bash
uv run --with pillow --with numpy --with pytest pytest -v
uv run --with pillow --with numpy python scripts/zplook_tool.py validate
uv run --with pillow --with numpy python scripts/build_site.py
```

---

<a id="english"></a>
## English

### Highlights

- **Calibrated 4-Channel Hardware Preview**: Renders accurate in-browser color previews using the measured ZV-E10 forward response model (`calibration/zve10_calibrated_response.json`), simulating the 3×3 matrix, 8-axis chrominance coefficients, 96-node tone curve, and 3D LUT pipeline.
- **4 Reference Scenes + Local Photo Try-On**: Compare looks across 4 built-in test scenes (**Sunset & Chart**, **Portrait & Skin**, **Night & Neon**, **Street & Arch**) or click **Test With My Photo** to preview on your own images with a real-time split comparison slider and `10%–200%` strength control. All image processing runs locally in your browser via Canvas—nothing is uploaded.
- **Client-Side `.zplook` Bundler**: Select up to **64 looks** to pack a custom `ZPLOOK01` binary file directly in the browser (with per-entry and full-file IEEE CRC32 checksums), or download pre-built category bundles.
- **Automated Community Workflow**: Contributors can submit looks without touching Git via GitHub Issue Forms or submit a Pull Request directly. Issue submissions receive automated precheck feedback and are converted into a PR once a maintainer adds the `approved` label.

### Quick Start (Photographers)

1. Open the [Live Catalog](https://nolan2628.github.io/ZVE10-Looks/), switch reference scenes or load your own ZV-E10 photo, and preview looks with the **Before/After slider** and **Strength control**.
2. Check the looks you want (up to **64 looks** per bundle) and click **Export `.zplook` Pack** (or download a pre-built category bundle directly from the toolbar).
3. Copy the `.zplook` file to your camera SD card under `/ZVP/` (or `/PRIVATE/SONY/PRO/LUT/`).
4. Press **C1** on your Sony ZV-E10 to open `ZVE10-Plugin` → **Looks** → tap **`SD Import`** in the top bar to hot-load the bundle.

### Submit Your Looks (Creators)

#### Option 1: GitHub Issue Form (Recommended, No Git Required)

1. Train and export a `zvp-color-look-v1` JSON recipe using [train_zve10_look.py](https://github.com/nolan2628/ZVE10-Plugin/blob/main/tools/train_zve10_look.py) (or use an existing valid `.zplook` bundle).
2. Optionally click **Inspector / Submit Helper** in the top bar and drop in your `recipe.json` or `.zplook` file to verify CRC, test on photos, and generate a ready-to-use `meta.json`.
3. Open a [Submit Look Issue](https://github.com/nolan2628/ZVE10-Looks/issues/new/choose), fill in the metadata fields, and paste your JSON or attach your `.json` / `.zplook` file.
4. GitHub Actions validates your submission automatically and posts a precheck comment. Once approved by a maintainer with the `approved` label, a PR is opened automatically.

#### Option 2: Direct Pull Request

Add two files under `looks/<your-look-id>/`:

```text
looks/
  my-cine-warm/
    meta.json     # Display name, author, category, tags, license, default adjust offsets
    recipe.json   # zvp-color-look-v1 JSON exported by train_zve10_look.py
```

Example `meta.json`:

```json
{
  "id": "nolan-cine-warm",
  "name": "CineWarm",
  "short": "CWRM",
  "category": "Cinema",
  "input_space": "srgb",
  "author": "nolan2628",
  "license": "CC0-1.0",
  "description": "Soft warm cinema preset with smooth highlight roll-off and natural skin tones.",
  "tags": ["cinema", "warm", "portrait"],
  "adjust": [0, 0, 0, 0, 0, 10]
}
```

#### Submission Rules & Compliance

- **Categories**: `Film`, `Cinema`, `Portrait`, `B&W`, `Landscape`, `Creative`, `Other`
- **Input Spaces**: `srgb`, `slog3`, `linear`, `prophoto18`
- **Allowed Licenses**: Only submit original or explicitly redistributable recipes under `CC0-1.0`, `MIT`, `CC-BY-4.0`, or `GPL-3.0-or-later`.
- **Naming Policy**: Use neutral descriptive names. Third-party camera or film brand trademarks in `id`, `name`, `short`, `description`, or `tags` are rejected by automated checks.
- **Format Constraints**: Automated CI checks global `id` uniqueness, UTF-8 byte limits (`id < 32B`, `name < 64B`, `short < 8B`), 3×3 matrix / 8-axis coef / 3D LUT bounds, and monotonic 96-node gamma curves.

### Repository Layout & Maintainer Commands

```text
ZVE10-Looks/
  calibration/        # Measured ZV-E10 4-channel forward camera response model
  looks/              # Look source directories (meta.json + recipe.json per look)
  scripts/            # zplook_tool.py (pack/validate), build_site.py, process_issue_submission.py
  site/               # Static frontend (HTML / CSS / JS) & generated site artifacts
  tests/              # pytest test suite
```

Run validation, tests, and static site build locally:

```bash
uv run --with pillow --with numpy --with pytest pytest -v
uv run --with pillow --with numpy python scripts/zplook_tool.py validate
uv run --with pillow --with numpy python scripts/build_site.py
```

---

## 开源许可 / License

- **脚本、工作流与网页前端 / Scripts, Workflows & Frontend**: [GNU GPLv3 (`GPL-3.0-or-later`)](LICENSE)
- **滤镜配方 / Look Recipes (`looks/*`)**: 各款滤镜分别遵循其各自 `meta.json` 中声明的许可协议（内置首发基础包遵循 `GPL-3.0-or-later`）。/ Each look in `looks/` is licensed under the SPDX identifier declared in its own `meta.json` (starter built-in looks are licensed under `GPL-3.0-or-later`).
