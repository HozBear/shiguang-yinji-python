# 时光印记 · MediaDateFixer

> 把照片和视频丢进微信、QQ、网盘走一圈，拍摄时间就没了。
> 这个工具把它找回来——从文件名、从画面水印里。

Windows 桌面小工具，Python + Tkinter 编写，打包成单文件 EXE，**全程离线**。适合整理手机备份、旧相机卡、批量导出的相册。

- 当前版本：**v1.1.02**（Windows 10 / 11，64 位）
- 下载：[Releases](https://github.com/HozBear/shiguang-yinji-python/releases)
- 许可：MIT（第三方组件另附许可，见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)）

---

## 它解决什么问题

导出素材常见三种情况：

| 现象 | 本工具的做法 |
| --- | --- |
| EXIF 拍摄时间被抹掉，但文件名还留着 `IMG_20240304_083338.jpg` | 解析文件名日期 → 写回 EXIF |
| 文件名也乱了（`mmexport1796729716848.jpg`），但画面右下角有时间水印 | OCR 识别画面时间 → 写回 EXIF |
| 视频的「创建时间」变成导出时间 | 直接改写 MP4 `mvhd` / `tkhd` / `mdhd` 时间字段 |

先扫描看清单，再按需写回，也可以顺手按拍摄时间改成统一文件名。

## 界面

- 顶栏：文件夹、浏览、三个开关（**包含子文件夹**、**覆盖已有拍摄日期**、**同时修改文件时间**）
- 工具条：开始扫描、识别水印时间、文件名→拍摄时间、水印时间→拍摄时间、拍摄时间→文件名、⚙ 命名规则、停止、环境自检
- 筛选：类型 / 状态 / 水印 / 说明（四级下拉，可与表头排序叠加）
- 表格 7 列：文件、类型、文件名日期、当前拍摄时间、水印时间、状态、说明
- 状态颜色：绿=已完成、红=失败/预览的新文件名、橙=需注意、灰=跳过
- 底部：进度条、状态栏、命名规则输入框与示例、保存规则 / 恢复默认

## 功能一览

- **扫描**：递归或单层扫描文件夹，一次读齐「文件名日期 / 当前拍摄时间」，暂不支持的格式也会列出来并标注原因
- **水印 OCR**：RapidOCR（PP-OCRv4 + onnxruntime）识别画面文字；视频按比例抽帧后逐帧识别，取众数
- **写入拍摄时间**：JPEG / PNG / WebP 自建 EXIF 段写入；HEIC / AVIF 交给内嵌 ExifTool 并回读校验；视频改写容器时间字段
- **批量改名**：命名规则可自定义，**两段式**（先预览、文件名变红，再点一次确认）
- **右键菜单**：打开文件 / 打开所在文件夹 / 文件名→拍摄时间 / 水印时间→拍摄时间 / 重新读取 / 拍摄时间→文件名（或确认改名）/ 识别水印时间 / 复制文件名等，支持多选批量
- **拖拽**：文件夹拖进窗口即扫描（tkinterdnd2，缺库时自动退化为普通窗口）
- **环境自检**：ExifTool、HEIC 解码、EXIF 写入、OCR 引擎、视频解码五项逐条给出结论
- **其他**：双击打开文件、任务栏显示短标题（标题栏仍带版本号）、命名规则持久化到 `%APPDATA%\时光印记\settings.json`

## 安全设计

- **默认不覆盖**：只有勾选「覆盖已有拍摄日期」，或用右键对单条显式写入，才会改动已有拍摄时间
- **一致即跳过**：目标时间与现有时间相同则不动文件，状态记为「已是目标日期」
- **原子写**：先写临时文件再 rename，中途断电不会留下半截照片
- **写完校验**：EXIF / HEIC / 视频写入后都会回读比对，不一致直接报「失败」
- **改名不覆盖**：目标文件名已存在时中止并提示；重名自动让位为 `_1`、`_2`
- 不联网、不写注册表、不上传任何文件

## 下载与安装

从 [Releases](https://github.com/HozBear/shiguang-yinji-python/releases) 下载：

| 文件 | 说明 |
| --- | --- |
| `ShiguangPy.exe` | 成品程序（约 118MB，OCR 模型与 ExifTool 已内嵌），免安装双击即用 |
| `ShiguangPy-source.zip` | 源码包（不含 `build/`、`dist/`、离线 wheels） |
| `ShiguangPy-wheels.zip` | 离线依赖 wheels，解压到 `third_party/wheels/` 后供无网络环境安装 |

> EXE 是 PyInstaller 单文件模式，**首次启动要解压到临时目录，会等几秒到十几秒**（装了杀软更慢），之后正常。运行不需要 Python。

## 快速上手

1. 选文件夹（「浏览…」/ 拖拽 / 把文件夹拖到 EXE 图标上）
2. **开始扫描** —— 看「文件名日期」和「当前拍摄时间」是否可用
3. 需要画面时间就点 **识别水印时间**（只填「水印时间」列，不动文件）
4. 确认无误后点 **文件名→拍摄时间** 或 **水印时间→拍摄时间**
5. 想统一命名：点 **拍摄时间→文件名** 预览（新名变红）→ 再点 **确认改名**

小提示：

- 已有拍摄时间的文件默认跳过；确定要改就勾「覆盖已有拍摄日期」
- 想让资源管理器的「修改日期」也统一，勾「同时修改文件时间」
- 只处理个别文件：右键 → 对应菜单项

## 支持格式

| 类型 | 读取 | 写入 |
| --- | --- | --- |
| `.jpg` `.jpeg` `.jpe` `.jfif` | EXIF | 重建 APP1 段写入 EXIF |
| `.png` | eXIf 块 | 插入 / 替换 eXIf 块（重算 CRC） |
| `.webp` | EXIF 块 | 写入 EXIF 并置 VP8X 标志位 |
| `.heic` `.heif` `.avif` | 自研 ISO-BMFF 解析（不调外部程序） | 内嵌 ExifTool 写入 + 原生回读校验 |
| `.mp4` `.mov` `.m4v` | `mvhd` / `tkhd` / `mdhd` | 改写创建时间与修改时间，保留文件原 mtime |
| `.3gp` `.3g2` | 同上 | 同上 |

扫描时会识别但**暂不支持写入**的格式：`.tif .tiff .bmp .gif .psd .dng .cr2 .nef .arw`（图片）、`.avi .mkv .wmv .flv .webm .ts .mts .m2ts .rmvb .mpg .mpeg`（视频），状态显示「不支持的格式」，避免误以为漏扫。

限制：部分视频的时间字段是 32 位，最晚只能写到 2040 年，超出会提示无法写入。

## 命名规则

默认规则：`{YYYY}{MM}{DD}_{hh}{mm}{ss}` → `20240304_083338.jpg`

| 变量 | 含义 | 示例 |
| --- | --- | --- |
| `{YYYY}` | 四位年 | 2024 |
| `{MM}` | 两位月 | 03 |
| `{DD}` | 两位日 | 04 |
| `{hh}` | 两位时 | 08 |
| `{mm}` | 两位分 | 33 |
| `{ss}` | 两位秒 | 38 |
| `{Date}` | 完整时间 | 2024-03-04 08.33.38 |
| `{Current}` | 原名 | IMG_0042 |

扩展名保持不变，非法字符自动替换，重名自动追加 `_1` / `_2`；规则保存在 `%APPDATA%\时光印记\settings.json`，可「恢复默认」。

## 状态说明

`可写入`、`已是目标日期`、`已有拍摄时间`、`文件名无日期`、`不支持的格式`、`已写入`、`已覆盖`、`跳过`、`失败`

「说明」列会给出具体原因（例如读取失败、HEIC 缺少 ExifTool、时间字段 32 位无法写入），也可用「说明」下拉筛选同类问题。

## 从源码运行

需要 Python 3.11 / 3.12（64 位）。

```bash
pip install -r requirements.txt
python media_date_fixer.py
```

无网络环境：

```bash
# 先解压 Release 里的 ShiguangPy-wheels.zip 到 third_party/wheels/
pip install --no-index --find-links third_party/wheels -r requirements.txt
```

## 打包 EXE

```bat
build_exe.bat
```

等价于 `pyinstaller 时光印记.spec --noconfirm`，产物在 `dist\时光印记.exe`。spec 已收集 `icon.ico`、`third_party/exiftool` 以及 `tkinterdnd2`、`rapidocr_onnxruntime`、`onnxruntime` 的数据文件。

## 项目结构

```
MediaDateFixer/
├─ media_date_fixer.py      # 入口
├─ mdf/
│  ├─ gui.py                # Tkinter 界面：布局、筛选排序、菜单、拖拽、预览红字、任务栏短标题
│  ├─ core.py               # 扫描、批量任务、状态机、文件时间同步
│  ├─ photos.py             # JPEG/PNG/WebP EXIF 读写（原子替换）
│  ├─ heif.py               # HEIC/AVIF：原生解析读取 + ExifTool 写入并校验
│  ├─ videos.py             # MP4/MOV/3GP：mvhd·tkhd·mdhd 时间读写
│  ├─ watermark.py          # RapidOCR 水印识别（含视频抽帧）
│  ├─ dates.py              # 文件名 / 文本日期解析
│  ├─ renamer.py            # 命名规则、预览、批量改名
│  └─ selfcheck.py          # 环境自检五项
├─ third_party/
│  ├─ exiftool/             # ExifTool（HEIC/AVIF 写入）
│  ├─ rapidocr_models/      # PP-OCRv4 模型与字典
│  └─ wheels/               # 离线依赖（不入库，见 Release）
├─ 时光印记.spec            # PyInstaller 配置
├─ build_exe.bat            # 一键打包
├─ requirements.txt
├─ icon.ico
└─ 开发者文档.md             # 模块划分与关键实现细节
```

## 实现要点

- **EXIF**：piexif 生成 TIFF 结构后自行重组 JPEG APP1 段；PNG 操作 `eXIf` 块并重算 CRC；WebP 改 `EXIF` 块并置位 VP8X。全流程不调外部程序。
- **HEIC/AVIF**：读取走自研 box 解析（`iinf` 找 Exif item → `iloc` 定位偏移 → 解析 TIFF 头），批量扫描不启动进程；写入调用 ExifTool，写完立即原生回读校验。
- **视频**：递归遍历 `moov` 定位 `mvhd`/`tkhd`/`mdhd` 时间字段，直接覆写，不重封装；写完回读校验并恢复文件 mtime。
- **OCR**：RapidOCR 加载 `third_party/rapidocr_models` 的 PP-OCRv4 模型，识别结果按文字位置重排后再解析时间，避免把 1080P 之类的数字当日期。
- **界面**：后台线程 + 队列驱动 UI，不卡界面；Treeview tag 实现预览红字；子类化窗口过程拦截 `WM_GETTEXT`，让任务栏显示短标题而标题栏保留版本号。

## 许可

本项目（Python 源码与打包脚本）以 **MIT License** 发布，见 [LICENSE](LICENSE)。

随程序分发的第三方组件各自遵循其原始许可，**不受 MIT 覆盖**：

| 组件 | 用途 | 许可 |
| --- | --- | --- |
| [ExifTool](https://exiftool.org/) 13.69 | HEIC/AVIF 写入 | Artistic License 1.0 或 GPL v1.0+（与 Perl 相同条款） |
| [PaddleOCR PP-OCRv4](https://github.com/PaddlePaddle/PaddleOCR) 模型 | 水印文字识别 | Apache-2.0 |
| [RapidOCR](https://github.com/RapidAI/RapidOCR) / [onnxruntime](https://onnxruntime.ai/) | OCR 推理 | Apache-2.0 / MIT |
| [piexif](https://github.com/hMatoba/Piexif) | JPEG EXIF 编解码 | MIT |
| [Pillow](https://python-pillow.org/) | 图像解码 | HPND |
| [OpenCV](https://opencv.org/) | 视频抽帧 | Apache-2.0 |
| [tkinterdnd2](https://github.com/pmgagne/tkinterdnd2) | 拖拽 | MIT |

完整的组件清单、分发形式与许可文本位置见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
再分发源码或 EXE 时，请一并保留 `LICENSE`、`THIRD_PARTY_NOTICES.md` 与 `third_party/` 内的许可文件。

## 参与与安全

- 想改代码或提 PR：见 [CONTRIBUTING.md](CONTRIBUTING.md)
- 发现安全或数据损坏问题：**不要开公开 Issue**，走 [SECURITY.md](.github/SECURITY.md) 的私密报告通道

## 已知限制


## 已知限制

- 只处理「照片 / 视频」，PDF、RAW 不做转换（RAW 列出来但标「不支持的格式」）
- HEIC/AVIF 依赖内嵌 ExifTool，若被杀软隔离，写入会报失败，此时「环境自检」能定位
- 水印识别取决于画面清晰度，识别不到会标「水印未识别」，不会瞎猜
- 32 位时间字段的视频无法写入 2040 年之后的日期

## 更新日志

### v1.1.02
- 修复：13 位 / 10 位时间戳文件名解析取错分组
- 优化：HEIC 批量读取走原生解析；写入改 ExifTool 并回读校验
- 新增：「同时修改文件时间」、说明列筛选、预览改名红字、任务栏短标题、拖拽文件夹

### v1.1
- 新增 HEIC / AVIF 支持、环境自检、命名规则持久化
- 视频时间改为直接改写容器字段，不再重封装

### v1.0
- 首个版本：扫描、水印 OCR、文件名日期、EXIF 写入、批量改名
