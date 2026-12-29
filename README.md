# 时光印记（Python 版）

照片 / 视频**拍摄时间修复**工具，Python + Tkinter 实现，PyInstaller 打包成单文件 EXE。

针对从微信、QQ、旧手机、网盘批量导出的素材：原生拍摄时间丢失或被改成导出时间，但画面水印或文件名还留着真实日期——本工具把这些日期重新写回 EXIF / 视频容器。

- 程序标题：`时光印记 v1.1.02`
- 目标平台：Windows 10 / 11 64 位
- 纯离线运行，不联网

> 另有 Rust 原生重写版（Win11 原生界面、单文件、启动更快）：[shiguang-yinji](https://github.com/HozBear/shiguang-yinji)

---

## 功能

| 功能 | 说明 |
| --- | --- |
| 扫描 | 按文件夹（可含子文件夹）扫描照片与视频，读取当前拍摄时间、文件名日期，列出状态 |
| 识别水印时间 | 照片直接 OCR；视频抽帧后 OCR。引擎为 RapidOCR（PP-OCRv4，onnxruntime） |
| 文件名 → 拍摄时间 | 解析文件名里的日期并写入文件 |
| 水印时间 → 拍摄时间 | 把 OCR 结果写入文件；支持只写选中条目 |
| 拍摄时间 → 文件名 | 按命名规则改名，**两段式**：先预览（红色新名），确认后执行 |
| 筛选 / 排序 | 按类型、状态、有无水印筛选；点表头排序 |
| 右键菜单 | 打开文件、打开所在文件夹、写入本文件、重新读取、单文件改名、识别水印、忽略、刷新 |
| 拖拽 | 把文件夹拖进窗口即扫描（tkinterdnd2） |
| 环境自检 | 检查 OCR 引擎、EXIF 读写、HEIC 支持、ExifTool 等依赖 |
| 命名规则 | 规则可自定义并持久化到 `%APPDATA%\时光印记\settings.json`，可恢复默认 |

### 默认安全行为

- **默认不覆盖已有拍摄时间**：仅当勾选「覆盖已有拍摄日期」，或对单文件使用右键「写入本文件拍摄时间」时才覆盖。
- 目标时间与现有时间**一致时直接跳过**。
- 改名遇到同名文件时**中止并提示**，不覆盖。
- 写文件采用**原子替换**（先写临时文件再 rename），异常中断不会留下半截文件。

## 支持格式

| 类型 | 读取 | 写入 |
| --- | --- | --- |
| JPEG / JPG | EXIF（piexif） | 重建 APP1 段写入 EXIF |
| PNG | eXIf 块 | 插入 / 替换 eXIf 块 |
| WebP | EXIF 块 | 写入 EXIF 并置 VP8X 标志位 |
| HEIC / HEIF / AVIF | 自研 ISO-BMFF 解析（原生，不调外部程序） | 内嵌 ExifTool 写入，写完回读校验 |
| MP4 / MOV / M4V | 递归遍历 box 找 `mvhd`/`tkhd`/`mdhd` 时间字段 | 改写创建时间与修改时间，保留文件原 mtime |
| 3GP / 3G2 | 同上 | 同上 |

## 使用流程

1. 选择文件夹（「浏览…」、拖拽，或把文件夹拖到 EXE 图标上）
2. 点「开始扫描」，查看「当前拍摄时间」「文件名日期」
3. 点「识别水印时间」补齐画面时间
4. 需要时勾选「覆盖已有拍摄日期」
5. 点「文件名→拍摄时间」或「水印时间→拍摄时间」写入（写后回读校验）
6. 「拍摄时间→文件名」预览 → 再点「确认改名」执行
7. 完成后可点「环境自检」

## 命名规则变量

默认：`{YYYY}{MM}{DD}_{hh}{mm}{ss}`

`{YYYY}` 年、`{MM}` 月、`{DD}` 日、`{hh}` 时、`{mm}` 分、`{ss}` 秒、`{Date}` 完整时间、`{Current}` 原名。
扩展名保持不变；重名自动追加 `_1`、`_2`…；非法字符自动替换。

## 状态说明

`可写入`、`已是目标日期`、`已有拍摄时间`、`文件名无日期`、`水印未识别`、`已写入`、`已覆盖`、`已忽略`、`不支持`、`读取失败`

---

## 下载

到 [Releases](https://github.com/HozBear/shiguang-yinji-python/releases) 页面：

- `ShiguangPy.exe` — 成品程序（PyInstaller 单文件，约 118MB，已内嵌 OCR 模型与 ExifTool；仓库里打包产物名为 `dist\时光印记.exe`，上传 Release 时改成 ASCII 名）
- `ShiguangPy-source.zip` — 源码包（不含离线 wheels）
- `ShiguangPy-wheels.zip` — 离线依赖 wheels（可选，无网络环境装依赖时用）

EXE 免安装，双击即用。**首次启动稍慢**（单文件需解压到临时目录）。

## 从源码运行

需要 Python 3.11 或 3.12（64 位）。

```bash
pip install -r requirements.txt
python media_date_fixer.py
```

无网络环境时，先把 `third_party/wheels` 里的 wheel 装好再装其余依赖：

```bash
pip install --no-index --find-links third_party/wheels -r requirements.txt
```

> `third_party/wheels` 未放进仓库（体积 133MB），从 Release 的 `ShiguangPy-wheels.zip` 解压到 `third_party/wheels/` 即可。

## 打包 EXE

```bat
build_exe.bat
```

等价于 `pyinstaller 时光印记.spec --noconfirm`，产物在 `dist\时光印记.exe`。spec 里已把 `icon.ico`、`third_party/exiftool`、`tkinterdnd2`、`rapidocr_onnxruntime`、`onnxruntime` 的数据文件一并收集。

## 目录结构

```
MediaDateFixer/
├─ media_date_fixer.py      # 入口（python media_date_fixer.py）
├─ mdf/
│  ├─ gui.py                # Tkinter 界面：控件、列表、菜单、拖拽、任务栏短标题
│  ├─ core.py               # 扫描 / 任务调度 / 状态汇总
│  ├─ photos.py             # JPEG/PNG/WebP EXIF 读写（原子替换）
│  ├─ heif.py               # HEIC/AVIF：原生解析读取 + ExifTool 写入
│  ├─ videos.py             # MP4/MOV mvhd 时间读写
│  ├─ watermark.py          # RapidOCR 水印识别（含视频抽帧）
│  ├─ dates.py              # 文件名 / 文本日期解析
│  ├─ renamer.py            # 命名规则、预览、链式改名
│  └─ selfcheck.py          # 环境自检
├─ third_party/
│  ├─ exiftool/             # ExifTool（HEIC/AVIF 写入用）
│  ├─ rapidocr_models/      # PP-OCRv4 det/rec + cls 模型与字典
│  └─ wheels/               # 离线依赖（不在仓库内，见 Release）
├─ 时光印记.spec            # PyInstaller 配置
├─ build_exe.bat            # 一键打包
├─ requirements.txt
├─ icon.ico
└─ 开发者文档.md             # 模块划分、关键实现与调试记录
```

## 实现要点

- **EXIF 写入**：piexif 生成 TIFF 结构后自己重组 JPEG APP1 段；PNG 操作 `eXIf` 块并重算 CRC；WebP 改 `EXIF` 块并置 VP8X 标志位。全程不调用外部程序。
- **HEIC/AVIF**：读取用自研 box 解析（`iinf` 找 Exif item → `iloc` 定位偏移 → 解析 TIFF）；写入交给 ExifTool，写完原生回读校验。
- **视频**：递归遍历 `moov` 下的 box 定位 `mvhd`/`tkhd`/`mdhd` 的创建时间与修改时间字段，直接改写，不重封装，写完回读校验并恢复文件 mtime。
- **OCR**：RapidOCR 加载 `third_party/rapidocr_models` 里的 PP-OCRv4 模型；视频按比例抽帧后逐帧识别，取众数。
- **界面细节**：Treeview tag 实现预览行红字；子类化窗口过程拦截 `WM_GETTEXT`，让任务栏显示短标题而标题栏保留版本号；拖拽由 tkinterdnd2 提供，缺失时自动退化为普通窗口。

## 第三方组件与许可

| 组件 | 用途 | 许可 |
| --- | --- | --- |
| [ExifTool](https://exiftool.org/) | HEIC/AVIF 写入 | Perl Artistic License / GPL |
| [PaddleOCR PP-OCRv4](https://github.com/PaddlePaddle/PaddleOCR) 模型 | 水印文字识别 | Apache-2.0 |
| [RapidOCR](https://github.com/RapidAI/RapidOCR) | OCR 推理封装 | Apache-2.0 |
| [piexif](https://github.com/hMatoba/Piexif) | JPEG EXIF 编解码 | MIT |
| [tkinterdnd2](https://github.com/pmgagne/tkinterdnd2) | 拖拽支持 | MIT |
| [Pillow](https://python-pillow.org/) | 图像解码 | HPND |
| [OpenCV](https://opencv.org/) / [onnxruntime](https://onnxruntime.ai/) | 图像处理 / 推理 | Apache-2.0 / MIT |

分发本程序时请保留 `third_party` 内随附的许可文件。

## 更新日志

### v1.1.02
- 修复：13 位 / 10 位时间戳文件名解析取错分组
- 优化：HEIC 批量读取走原生解析，写入改 ExifTool 并回读校验
- 界面：预览改名红色字体、任务栏短标题、拖拽文件夹

### v1.1
- 新增 HEIC / AVIF 支持、环境自检、命名规则持久化
- 视频时间改为直接改写 mvhd，避免重封装

### v1.0
- 首个版本：扫描、水印 OCR、文件名日期、EXIF 写入、批量改名
