# ZVE10-Looks

**Sony ZV-E10（一代 `ILCE-ZV-E10`）社区色彩滤镜（`.zplook`）分享平台与静态打包中心**

- **在线滤镜市场（GitHub Pages）**：https://nolan2628.github.io/ZVE10-Looks/
- **主插件项目**：https://github.com/nolan2628/ZVE10-Plugin
- **分享自己的滤镜**：https://github.com/nolan2628/ZVE10-Looks/issues/new/choose

---

## 快速使用（摄影用户）

1. 打开在线滤镜市场，浏览各风格滤镜对比效果，或上传自己的 ZV-E10 照片在浏览器端实时试色。
2. 勾选想要装入相机的单款滤镜（单包上限 **64 款**），点击 **「导出 `.zplook` 集合包」**。
3. 将下载的 `.zplook` 文件复制到相机 SD 卡根目录 `/ZVP/`（或 `/PRIVATE/SONY/PRO/LUT/`）下。
4. 开机按 **C1** 打开 `ZVE10-Plugin` 菜单 → 进入 **「滤镜」** → 点击顶栏 **`SD导入`** 即可热加载。

---

## 分享你训练的滤镜（创作者）

### 方式一：通过 GitHub Issue 表单投稿（推荐，无需会用 Git）

1. 使用 [ZVE10-Plugin/tools/train_zve10_look.py](https://github.com/nolan2628/ZVE10-Plugin/blob/main/tools/train_zve10_look.py) 训练导出 `zvp-color-look-v1` JSON 配方（或已有合法 `.zplook` 包）。
2. 前往 [新建滤镜投稿 Issue](https://github.com/nolan2628/ZVE10-Looks/issues/new/choose)，填写滤镜名称、短名、作者、分类（`Film` / `Cinema` / `Portrait` / `B&W` / `Landscape` / `Creative` / `Other`）、输入域（`sRGB` / `S-Log3` / `ProPhoto`）及开源许可（仅收录作者原创或明确允许再分发的 `CC0-1.0` / `MIT` / `CC-BY-4.0` / `GPL-3.0-or-later` 配方，且请使用中性风格名称，勿直接包含第三方品牌注册商标）。
3. 附上配方 JSON（或 `.zplook`）与效果说明即可。

### 方式二：通过 Pull Request 直接提交

在 `looks/<your-look-id>/` 下新增两个文件：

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

> PR 提交后，GitHub Actions 会自动校验参数界限、单调性、`look_id` 唯一性与 UTF-8 字节长度约束；合入 `main` 后自动更新网页与可打包清单。

---

## 本地校验与站点构建（维护者）

```bash
uv run --with pillow --with numpy --with pytest pytest
uv run --with pillow --with numpy python scripts/zplook_tool.py validate
uv run --with pillow --with numpy python scripts/build_site.py
```

## 开源许可

- 本仓库脚本、GitHub Actions 工作流与网页前端代码遵循 [GNU GPLv3](LICENSE)。
- `looks/` 目录下由创作者投稿的每款滤镜配方分别遵循其各自 `meta.json` 中声明的许可协议；`assets/lut/` 转入的内置首发包遵循 `GPL-3.0-or-later`。
