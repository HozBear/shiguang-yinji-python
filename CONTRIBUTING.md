# 参与贡献

感谢你愿意改进「时光印记」。这是一个 Windows 本地小工具，改动请尽量保持“离线、不覆盖用户数据”的前提。

## 开发环境

- Windows 10/11 64 位，Python 3.11 或 3.12
- 安装依赖：`pip install -r requirements.txt`
- 运行：`python media_date_fixer.py`
- 打包：`build_exe.bat`（或 `python -m PyInstaller 时光印记.spec --noconfirm`）

`third_party/exiftool` 与 `third_party/rapidocr_models` 是运行所需资源，请勿删除；
它们的许可说明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 提交前自检

1. `python -m compileall mdf media_date_fixer.py` 通过
2. 程序内点「环境自检」，五项全绿
3. 至少手动验证：扫描一个含 JPEG 与 MP4 的目录 → 写入 → **回读时间正确**
4. 若改动写入逻辑，务必用一个**副本目录**测试，不要直接跑真实相册

## 代码约定

- 修改文件前先备份，写入走“临时文件 + 校验 + 替换”，不要就地覆盖
- 默认不覆盖已有拍摄时间，该行为由 `覆盖已有拍摄日期` 勾选显式开启
- 新增第三方组件必须同时更新 `THIRD_PARTY_NOTICES.md` 并附上许可文本
- 界面文案用中文，注释说明“为什么”而不是“做了什么”

## 提交与 PR

- 提交信息用 `类型: 说明`，类型取 `fix` / `feat` / `docs` / `refactor` / `chore`
- 一个 PR 只做一件事；涉及界面改动的请附截图
- 不要在仓库中提交 `build/`、`dist/`、`__pycache__/`、`third_party/wheels/`（已在 `.gitignore` 中）

## 安全问题

请勿在公开 Issue 中披露，按 [SECURITY.md](.github/SECURITY.md) 的私密通道报告。
