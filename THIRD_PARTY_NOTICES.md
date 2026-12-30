# 第三方组件与许可声明

本项目（时光印记 / MediaDateFixer）自身代码以 [MIT 许可](LICENSE) 发布。
下面这些第三方组件随源码或打包后的 EXE 一起分发，各自遵循其原始许可，
**不受 MIT 许可覆盖**。分发本项目的二进制或源码时，请一并保留对应许可文本。

## 随程序分发的组件

| 组件 | 版本 | 用途 | 分发形式 | 许可 | 许可文本位置 |
| --- | --- | --- | --- | --- | --- |
| [ExifTool](https://exiftool.org/) | 13.69 | HEIC / HEIF / AVIF 拍摄时间写入 | `third_party/exiftool/`（原样，未修改） | Artistic License 1.0 或 GPL v1.0+（"same terms as Perl"） | `third_party/exiftool/LICENSE-Artistic-1.0.txt`、`third_party/exiftool/exiftool_files/LICENSE`（GPLv3） |
| Strawberry Perl 运行时 | 5.32 | ExifTool 的 Windows 运行环境（`exiftool_files/`） | 同上目录 | Artistic 或 GPL，另含第三方库 | `third_party/exiftool/exiftool_files/Licenses_Strawberry_Perl.zip` |
| [PaddleOCR PP-OCRv4](https://github.com/PaddlePaddle/PaddleOCR) 模型 | v4 | 画面水印文字识别 | `third_party/rapidocr_models/*.onnx`（原样，未修改） | Apache-2.0 | `third_party/rapidocr_models/LICENSE`、`NOTICE` |
| [Pillow](https://python-pillow.org/) | ≥10.0 | 图像解码 / 缩放 | PyInstaller 打入 EXE | HPND | 见下方「打包进 EXE 的依赖」 |
| [pillow-heif](https://github.com/bigcat88/pillow_heif) | ≥0.13 | HEIC 解码 | PyInstaller 打入 EXE | BSD-3-Clause | 同上 |
| [OpenCV](https://opencv.org/) | 4.10 | 视频抽帧 | PyInstaller 打入 EXE | Apache-2.0 | 同上 |
| [onnxruntime](https://onnxruntime.ai/) | 1.16 / 1.17 | OCR 推理 | PyInstaller 打入 EXE | MIT | 同上 |
| [RapidOCR](https://github.com/RapidAI/RapidOCR) | ≥1.3 | OCR 前后处理 | PyInstaller 打入 EXE | Apache-2.0 | 同上 |
| [NumPy](https://numpy.org/) | 1.26.4 | 数组运算 | PyInstaller 打入 EXE | BSD-3-Clause | 同上 |
| [piexif](https://github.com/hMatoba/Piexif) | 1.1.3 | JPEG EXIF 编解码 | PyInstaller 打入 EXE | MIT | 同上 |
| [tkinterdnd2](https://github.com/pmgagne/tkinterdnd2) | ≥0.3.0 | 拖拽支持 | PyInstaller 打入 EXE | MIT | 同上 |
| [PyInstaller](https://pyinstaller.org/) | 构建期 | 打包引导程序 | 打入 EXE 的 bootloader | GPL-2.0 with exception（允许分发闭源/异许可程序） | 同上 |

## 打包进 EXE 的依赖

`ShiguangPy.exe` 由 PyInstaller 生成，运行时会把上述 Python 依赖（Pillow、OpenCV、NumPy、
onnxruntime、RapidOCR、piexif、tkinterdnd2 及其传递依赖）解压到临时目录。
这些库的许可文本可从对应发行包或 <https://pypi.org> 获取，PyInstaller 也会在构建目录中
保留 `LICENSE` 文件。若你需要将这些组件的许可文本随 EXE 一并分发，可运行
`python -m PyInstaller 时光印记.spec` 后在 `build/` 下收集，或直接引用各项目官方仓库。

## 说明

- 上述二进制均**按原样分发，未做任何修改**（除文件名大小写外）。
- ExifTool 以独立进程方式调用，与本项目代码之间属于「聚合（mere aggregation）」，
  不构成衍生作品；本项目不以 GPL 方式授权，也不限制你对上述组件单独行使权利。
- 如果发现遗漏的第三方组件，或许可文本有误，欢迎提 Issue 说明（安全问题请改走 [SECURITY.md](.github/SECURITY.md) 的私密通道），我们会尽快补齐。
