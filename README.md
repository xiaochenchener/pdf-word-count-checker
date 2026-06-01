# PDF 字数检查器

一个用于检查 PDF 正文字数和超链接的桌面小工具。程序会读取 PDF 文本，必要时用 RapidOCR 对扫描页或图片页做 OCR，并按更接近中文 Word/WPS “字数统计”弹窗的口径计算字数。

## 功能

- 拖拽导入一个或多个 PDF 文件
- 统计 PDF 全文字数、扣除“原表初始字数”后的正文字数
- 判断是否超过正文字数上限
- 检测 PDF 真实超链接和文本中的 URL
- 内置 RapidOCR ONNX 模型，支持扫描页和图片页 OCR

## 本地运行

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python 数字数带标点.py
```

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python .\数字数带标点.py
```

## 打包

推送到 GitHub 后，仓库里的 GitHub Actions 会自动构建：

- macOS：`.dmg` 安装镜像
- Windows：`.exe` 安装包和便携 `.zip`

构建结果可在 GitHub Actions 的 artifacts 中下载；创建 tag（例如 `v1.0.0`）时，会自动生成 GitHub Release 并上传安装包。

## 模型文件

OCR 模型位于 `models/`：

- `ch_PP-OCRv4_det_infer.onnx`
- `ch_PP-OCRv4_rec_infer.onnx`
- `ch_ppocr_mobile_v2.0_cls_infer.onnx`

打包时会自动把 `models/` 放进应用。

