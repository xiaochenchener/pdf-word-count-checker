import tkinter as tk
from tkinter import ttk, messagebox
import re
import os
import sys

# 尝试导入 tkinterdnd2，用于拖拽功能
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except ImportError:
    TkinterDnD = None
    DND_FILES = None

# 导入 PyMuPDF（fitz）用于 PDF 解析
try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None

# ========== 新增：RapidOCR 导入 ==========
try:
    from rapidocr import RapidOCR
    RAPIDOCR_AVAILABLE = True
    RAPIDOCR_IMPORT_ERROR = ""
except Exception as e:
    RAPIDOCR_AVAILABLE = False
    RapidOCR = None
    RAPIDOCR_IMPORT_ERROR = str(e)

from io import BytesIO
from PIL import Image
# ========== 新增结束 ==========


# ============================================================
# 第一部分：PDF 核心处理函数
# ============================================================

def get_model_paths():
    """
    按优先级查找本地 ONNX 模型路径：
    1. PyInstaller 打包后的临时目录
    2. 脚本同级目录下的 models/ 文件夹
    """
    if hasattr(sys, '_MEIPASS'):
        base_dir = sys._MEIPASS
    else:
        base_dir = os.path.dirname(os.path.abspath(__file__))

    models_dir = os.path.join(base_dir, "models")

    det_path = os.path.join(models_dir, "ch_PP-OCRv4_det_infer.onnx")
    rec_path = os.path.join(models_dir, "ch_PP-OCRv4_rec_infer.onnx")
    cls_path = os.path.join(models_dir, "ch_ppocr_mobile_v2.0_cls_infer.onnx")

    missing = []
    for p in [det_path, rec_path, cls_path]:
        if not os.path.exists(p):
            missing.append(os.path.basename(p))

    if missing:
        return None, f"缺少模型文件：{', '.join(missing)}，请将 models/ 文件夹放在程序同级目录"

    return {"det": det_path, "rec": rec_path, "cls": cls_path}, None


def extract_ocr_text(doc, engine):
    """
    智能 OCR：只对扫描页和嵌入图片进行识别，正常文字页跳过。
    doc: fitz 打开的文档对象
    engine: RapidOCR 实例
    返回：(识别到的全部文本字符串, OCR处理的页数, OCR错误列表)
    """
    if engine is None:
        return "", 0, []

    ocr_text = ""
    ocr_page_count = 0
    ocr_errors = []

    for page_num in range(len(doc)):
        page = doc.load_page(page_num)
        page_text = page.get_text()
        has_embedded_images = len(page.get_images(full=True)) > 0

        # 策略1：扫描页整页 OCR（文本极少）
        if len(page_text.strip()) < 30:
            try:
                pix = page.get_pixmap(dpi=300)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                output = engine(img)
                if output and output.txts:
                    page_ocr = "\n".join(output.txts)
                    if page_ocr.strip():
                        ocr_text += page_ocr + "\n"
                        ocr_page_count += 1
            except Exception:
                ocr_errors.append(f"第 {page_num + 1} 页整页 OCR 失败")

        # 策略2：页面有嵌入图片，对图片单独 OCR
        elif has_embedded_images:
            image_list = page.get_images(full=True)
            img_ocr_texts = []
            for img_info in image_list:
                xref = img_info[0]
                try:
                    pix = fitz.Pixmap(doc, xref)
                    if pix.n > 4:
                        pix = fitz.Pixmap(fitz.csRGB, pix)
                    img_data = pix.tobytes("png")
                    pil_img = Image.open(BytesIO(img_data))
                    output = engine(pil_img)
                    if output and output.txts:
                        img_text = "\n".join(output.txts)
                        if img_text.strip():
                            img_ocr_texts.append(img_text)
                    pix = None
                except Exception:
                    ocr_errors.append(f"第 {page_num + 1} 页图片 OCR 失败")
                    continue
            
            if img_ocr_texts:
                ocr_text += "\n".join(img_ocr_texts) + "\n"
                ocr_page_count += 1

    return ocr_text, ocr_page_count, ocr_errors


# ========== Word/WPS 风格字数统计 ==========
def count_total_chars(text):
    """
    尽量贴近中文 Word/WPS 里“字数统计”弹窗的“字数”：
    
    字数 = 中文字符和中文/全角标点 + 非中文单词
    
    具体规则：
    1. 中文字符：CJK统一表意文字 + 扩展区 + 特殊汉字如"〇"。
    2. 中文/全角标点：计入“中文字符和朝鲜语单词”。
    3. 非中文单词：英文单词、数字串、编号如"1."、半角符号如[]。
    
    不计入：空格、换行符、制表符
    """
    # Word 里页码域/控制域不会按字面上的 PAGE 计入正文统计；PDF 或 doc 文本抽取时
    # 有时会把它们抽成普通文本，先做轻量清理，避免明显偏高。
    text = re.sub(r'\bPAGE\b\s*\d*', '', text)

    # 1. 中文字符
    chinese_chars = re.findall(
        r'[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff\u3007]',
        text
    )
    
    # 2. 中文/全角标点。Word 的中文统计会把这类符号归入
    # “中文字符和朝鲜语单词”，例如：，。、：（）《》。
    chinese_punct = re.findall(
        r'[，。、；：？！""''（）《》【】…—·～「」『』〖〗〝〞‹›«»'
        r'‐‑‒–―‘’‚‛“”„‟•‣․‥‧‰‱′″‴‵‶‷‸※‼‽'
        r'⁂⁃⁄⁅⁆⁇⁈⁉⁊⁋⁌⁍⁎⁏⁐⁑⁒⁓⁕⁖⁗⁘⁙⁚⁛⁜⁝⁞]',
        text
    )

    # 3. 非中文词。先把"1."、"2."这类编号作为一个非中文词，
    # 避免把数字和英文句点拆成两个。
    numbered_items = re.findall(r'(?<!\d)\d+\.', text)
    text_without_numbered_items = re.sub(r'(?<!\d)\d+\.', ' ', text)
    
    # 英文单词（含拉丁扩展字母、连字符、撇号）—— 不去重。
    english_words = re.findall(
        r"[a-zA-Z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u00ff]+"
        r"(?:[-'][a-zA-Z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u00ff]+)*",
        text_without_numbered_items
    )
    
    # 数字串（连续数字）—— 不去重。
    number_words = re.findall(r'\d+', text_without_numbered_items)

    # 半角符号在 Word 的“非中文单词”里会被单独统计，但英文句点已经在
    # numbered_items 中消费掉了，避免重复计数。
    ascii_punct = re.findall(
        r'[,;:!?\'"(){}\[\]<>/&@#%$*+=_\-|\\`~^]',
        text_without_numbered_items
    )
    
    # 统计明细
    breakdown = {
        "chinese": len(chinese_chars),
        "punctuation": len(chinese_punct) + len(ascii_punct),
        "chinese_punct": len(chinese_punct),
        "english_punct": len(ascii_punct),
        "english_words": len(english_words),
        "number_words": len(number_words),
        "numbered_items": len(numbered_items),
    }
    
    total = (
        len(chinese_chars)
        + len(chinese_punct)
        + len(english_words)
        + len(number_words)
        + len(numbered_items)
        + len(ascii_punct)
    )
    
    return total, breakdown
# ========== 修正结束 ==========


def detect_pdf_real_links(doc):
    """
    使用 page.get_links() 检测 PDF 中的真实超链接。
    doc: fitz 打开的文档对象。
    返回：真实链接列表，每个元素为 {"page": 页码, "uri": 链接地址}
    """
    real_links = []
    for page_num in range(len(doc)):
        page = doc.load_page(page_num)
        links = page.get_links()
        for link in links:
            if "uri" in link:
                real_links.append({
                    "page": page_num + 1,
                    "uri": link["uri"]
                })
    return real_links


def detect_text_urls(text):
    """
    使用正则表达式检测文本中的 URL。
    包括 http://、https://、www.、doi.org/ 等。
    返回：匹配到的 URL 字符串列表。
    """
    url_pattern = r'(https?://[^\s，。；、）)\]]+|www\.[^\s，。；、）)\]]+|doi\.org/[^\s，。；、）)\]]+)'
    urls = re.findall(url_pattern, text)
    return urls


def analyze_pdf(pdf_path, initial_word_count, word_limit, engine=None, ocr_error=""):
    """
    综合分析单个 PDF 文件。
    参数：
        pdf_path: PDF 文件路径
        initial_word_count: 原表初始字数（用户手动输入，程序从总字数中减去）
        word_limit: 正文字数上限
        engine: RapidOCR 引擎实例（可选）
        ocr_error: OCR 不可用时的错误说明
    返回：包含分析结果的字典。
    """
    result = {
        "file_name": os.path.basename(pdf_path),
        "file_path": pdf_path,
        "total_pages": 0,
        "full_char_count": 0,      # PDF 实际统计到的全文字数
        "initial_word_count": initial_word_count,  # 用户输入的原表初始字数
        "body_char_count": 0,      # 扣除初始字数后的正文字数
        "word_limit": word_limit,
        "over_limit": False,
        "has_any_links": False,
        "real_pdf_link_count": 0,
        "text_url_count": 0,
        "real_pdf_links": [],
        "text_urls": [],
        "ocr_used": False,
        "ocr_char_count": 0,
        "ocr_page_count": 0,
        "status": "检测完成"
    }

    # 检查文件是否存在
    if not os.path.exists(pdf_path):
        result["status"] = "错误：文件不存在"
        return result

    # 检查是否是 PDF 文件
    if not pdf_path.lower().endswith(".pdf"):
        result["status"] = "错误：不是 PDF 文件"
        return result

    try:
        doc = fitz.open(pdf_path)
        result["total_pages"] = len(doc)

        # 提取全文文本
        full_text = ""
        for page in doc:
            full_text += page.get_text()

        # ========== 智能 OCR：只处理扫描页和图片 ==========
        ocr_text = ""
        ocr_page_count = 0
        ocr_errors = []
        if RAPIDOCR_AVAILABLE and engine is not None:
            ocr_text, ocr_page_count, ocr_errors = extract_ocr_text(doc, engine)
            if ocr_text.strip():
                full_text += "\n" + ocr_text
            result["ocr_used"] = True
            ocr_count, _ = count_total_chars(ocr_text)
            result["ocr_char_count"] = ocr_count
            result["ocr_page_count"] = ocr_page_count
        else:
            result["ocr_used"] = False
            result["ocr_char_count"] = 0
            result["ocr_page_count"] = 0

        # 检查是否是扫描版 PDF（无文本且OCR也未识别到）
        if not full_text.strip():
            if engine is None:
                reason = f"：{ocr_error}" if ocr_error else ""
                result["status"] = f"警告：PDF 无可提取文本，且 OCR 不可用{reason}"
            elif ocr_errors:
                result["status"] = "警告：PDF 无可提取文本，OCR 失败：" + "；".join(ocr_errors[:3])
            else:
                result["status"] = "警告：PDF 无可提取文本，OCR 未识别到文字"
            doc.close()
            return result

        # ========== 调试输出：详细的字数构成分析 ==========
        pdf_word_count, breakdown = count_total_chars(full_text)
        result["full_char_count"] = pdf_word_count
        
        print(f"\n{'='*60}")
        print(f"📄 文件: {os.path.basename(pdf_path)}")
        print(f"   总页数: {result['total_pages']}")
        print(f"   提取文本字符长度: {len(full_text)}")
        print(f"\n📊 字数构成（Word/WPS 标准）:")
        print(f"   中文字符:     {breakdown['chinese']}")
        print(f"   标点符号:     {breakdown['punctuation']}")
        print(f"     ├─ 中文标点: {breakdown['chinese_punct']}")
        print(f"     └─ 英文标点: {breakdown['english_punct']}")
        print(f"   英文单词:     {breakdown['english_words']}")
        print(f"   数字串:       {breakdown['number_words']}")
        print(f"   编号项:       {breakdown['numbered_items']}")
        print(f"\n📊 PDF全文字数: {pdf_word_count}")
        print(f"📊 原表初始字数: {initial_word_count}")
        
        # 核心计算：正文字数 = PDF统计字数 - 原表初始字数
        body_count = pdf_word_count - initial_word_count
        if body_count < 0:
            body_count = 0
        result["body_char_count"] = body_count
        
        print(f"📊 正文字数:     {body_count}")
        print(f"📊 字数上限:     {word_limit}")
        print(f"{'='*60}\n")
        # ========== 调试结束 ==========

        # 判断是否超过字数上限
        result["over_limit"] = result["body_char_count"] > word_limit

        # 检测真实 PDF 超链接
        real_links = detect_pdf_real_links(doc)
        result["real_pdf_links"] = real_links
        result["real_pdf_link_count"] = len(real_links)

        doc.close()

        # 检测文本中的 URL
        text_urls = detect_text_urls(full_text)
        result["text_urls"] = text_urls
        result["text_url_count"] = len(text_urls)

        # 判断是否存在任何链接
        result["has_any_links"] = (len(real_links) > 0) or (len(text_urls) > 0)

        if ocr_errors:
            result["status"] = "检测完成（部分 OCR 失败：" + "；".join(ocr_errors[:3]) + "）"
        else:
            result["status"] = "检测完成"

    except fitz.FileDataError:
        result["status"] = "错误：PDF 文件损坏或无法解析"
    except fitz.PasswordError:
        result["status"] = "错误：PDF 已加密，无法读取"
    except ValueError as ve:
        result["status"] = f"错误：{str(ve)}"
    except Exception as e:
        result["status"] = f"错误：{str(e)}"

    return result


# ============================================================
# 第二部分：GUI 界面
# ============================================================

class PDFCheckerApp:
    """PDF 检查器桌面程序主界面"""

    def __init__(self, root):
        self.root = root
        self.root.title("PDF 正文字数与超链接检查器")
        self.root.geometry("1100x700")

        # 存储文件路径的列表
        self.pdf_files = []

        self._create_widgets()

    def _create_widgets(self):
        """创建界面组件"""

        # ---------- 顶部输入区域 ----------
        input_frame = ttk.Frame(self.root, padding=10)
        input_frame.pack(fill=tk.X)

        # 原表初始字数
        ttk.Label(input_frame, text="原表初始字数：").grid(row=0, column=0, sticky=tk.W)
        self.initial_entry = ttk.Entry(input_frame, width=10)
        self.initial_entry.insert(0, "0")
        self.initial_entry.grid(row=0, column=1, padx=5)

        # 正文字数上限
        ttk.Label(input_frame, text="正文字数上限：").grid(row=0, column=2, sticky=tk.W, padx=(20, 0))
        self.limit_entry = ttk.Entry(input_frame, width=10)
        self.limit_entry.insert(0, "7000")
        self.limit_entry.grid(row=0, column=3, padx=5)

        # ---------- 按钮区域 ----------
        btn_frame = ttk.Frame(self.root, padding=10)
        btn_frame.pack(fill=tk.X)

        self.start_btn = ttk.Button(btn_frame, text="开始检测", command=self.on_start_check)
        self.start_btn.pack(side=tk.LEFT, padx=5)

        self.clear_btn = ttk.Button(btn_frame, text="清空列表", command=self.on_clear_list)
        self.clear_btn.pack(side=tk.LEFT, padx=5)

        # ---------- 拖拽区域 ----------
        drop_frame = ttk.LabelFrame(self.root, text="PDF 拖拽区域（将 PDF 文件拖入此处）", padding=10)
        drop_frame.pack(fill=tk.X, padx=10, pady=5)

        self.drop_label = ttk.Label(
            drop_frame,
            text="拖入一个或多个 PDF 文件到此处",
            foreground="gray"
        )
        self.drop_label.pack()

        # 绑定拖拽事件（如果 tkinterdnd2 可用）
        if TkinterDnD is not None and DND_FILES is not None:
            drop_frame.drop_target_register(DND_FILES)
            drop_frame.dnd_bind('<<Drop>>', self.on_drop)
        else:
            self.drop_label.config(text="【提示】未安装 tkinterdnd2，拖拽功能不可用，请手动添加文件。")

        # ---------- 文件列表 ----------
        list_frame = ttk.LabelFrame(self.root, text="已导入的文件列表", padding=10)
        list_frame.pack(fill=tk.X, padx=10, pady=5)

        self.file_listbox = tk.Listbox(list_frame, height=5)
        self.file_listbox.pack(fill=tk.X)

        # 滚动条
        file_scroll = ttk.Scrollbar(list_frame, orient=tk.HORIZONTAL, command=self.file_listbox.xview)
        file_scroll.pack(fill=tk.X)
        self.file_listbox.config(xscrollcommand=file_scroll.set)

        # ---------- 结果表格 ----------
        result_frame = ttk.LabelFrame(self.root, text="检测结果", padding=10)
        result_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        # 表格列定义
        columns = (
            "file_name", "total_pages", "full_char_count", "initial_word_count",
            "body_char_count", "word_limit", "over_limit", "has_any_links",
            "real_pdf_link_count", "text_url_count",
            "ocr_used", "ocr_char_count", "ocr_page_count", "status"
        )
        column_names = {
            "file_name": "文件名",
            "total_pages": "总页数",
            "full_char_count": "PDF全文字数",
            "initial_word_count": "原表初始字数",
            "body_char_count": "正文字数",
            "word_limit": "字数上限",
            "over_limit": "是否超限",
            "has_any_links": "是否存在链接",
            "real_pdf_link_count": "PDF真实链接数",
            "text_url_count": "文本URL数",
            "ocr_used": "是否启用OCR",
            "ocr_char_count": "OCR字数",
            "ocr_page_count": "OCR页数",
            "status": "状态说明"
        }

        self.result_tree = ttk.Treeview(
            result_frame,
            columns=columns,
            show="headings",
            height=10
        )
        for col in columns:
            self.result_tree.heading(col, text=column_names[col])
            self.result_tree.column(col, width=100, anchor=tk.CENTER)
        self.result_tree.column("file_name", width=180, anchor=tk.W)
        self.result_tree.column("status", width=250, anchor=tk.W)

        # 滚动条
        v_scroll = ttk.Scrollbar(result_frame, orient=tk.VERTICAL, command=self.result_tree.yview)
        h_scroll = ttk.Scrollbar(result_frame, orient=tk.HORIZONTAL, command=self.result_tree.xview)
        self.result_tree.config(yscrollcommand=v_scroll.set, xscrollcommand=h_scroll.set)

        self.result_tree.grid(row=0, column=0, sticky="nsew")
        v_scroll.grid(row=0, column=1, sticky="ns")
        h_scroll.grid(row=1, column=0, sticky="ew")

        result_frame.grid_rowconfigure(0, weight=1)
        result_frame.grid_columnconfigure(0, weight=1)

    def on_drop(self, event):
        """
        处理拖拽事件。
        tkinterdnd2 返回的文件路径可能以花括号包裹，也可能多个文件用空格分隔，需要解析。
        """
        data = event.data
        # 解析拖入的文件路径
        files = self._parse_drop_files(data)
        for f in files:
            if f.lower().endswith(".pdf"):
                if f not in self.pdf_files:
                    self.pdf_files.append(f)
                    self.file_listbox.insert(tk.END, f)
            else:
                messagebox.showwarning("文件类型错误", f"不是 PDF 文件，已跳过：\n{f}")

    def _parse_drop_files(self, data):
        """
        解析 tkinterdnd2 返回的文件路径字符串。
        可能的情况：
        - 单文件：/path/to/file.pdf
        - 花括号包裹：{/path/to/file.pdf}
        - 多文件：{/path/to/a.pdf} {/path/to/b.pdf}
        """
        files = []
        # 先按花括号分隔
        parts = []
        current = ""
        in_brace = False
        for ch in data:
            if ch == '{':
                in_brace = True
                if current.strip():
                    parts.append(current.strip())
                current = ""
            elif ch == '}':
                in_brace = False
                if current.strip():
                    parts.append(current.strip())
                current = ""
            else:
                current += ch
        if current.strip():
            parts.append(current.strip())

        # 如果没有花括号，按空格分隔（路径中可能有空格，但在 tkinterdnd2 中通常会用花括号包裹含空格的路径）
        if not parts:
            parts = data.split()

        for p in parts:
            p = p.strip()
            if p:
                files.append(p)
        return files

    def on_start_check(self):
        """点击开始检测按钮时的处理"""
        if not self.pdf_files:
            messagebox.showwarning("提示", "请先拖入 PDF 文件")
            return

        # 获取用户输入的参数
        try:
            initial_word_count = int(self.initial_entry.get().strip())
            word_limit = int(self.limit_entry.get().strip())
        except ValueError:
            messagebox.showerror("输入错误", "原表初始字数、字数上限都必须是整数")
            return

        if initial_word_count < 0 or word_limit < 0:
            messagebox.showerror("输入错误", "输入的数字不能为负数")
            return

        # 清空结果表格
        for item in self.result_tree.get_children():
            self.result_tree.delete(item)

        # 逐个分析 PDF
        for pdf_path in self.pdf_files:
            result = analyze_pdf(
                pdf_path,
                initial_word_count,
                word_limit,
                getattr(self, 'ocr_engine', None),
                getattr(self, 'ocr_error', "")
            )
            self._insert_result(result)

        messagebox.showinfo("完成", "检测完成！")

    def _insert_result(self, result):
        """将分析结果插入表格"""
        values = (
            result["file_name"],
            result["total_pages"],
            result["full_char_count"],
            result["initial_word_count"],
            result["body_char_count"],
            result["word_limit"],
            "是" if result["over_limit"] else "否",
            "是" if result["has_any_links"] else "否",
            result["real_pdf_link_count"],
            result["text_url_count"],
            "是" if result["ocr_used"] else "否",
            result["ocr_char_count"],
            result["ocr_page_count"],
            result["status"]
        )
        self.result_tree.insert("", tk.END, values=values)

    def on_clear_list(self):
        """清空文件列表和结果表格"""
        self.pdf_files.clear()
        self.file_listbox.delete(0, tk.END)
        for item in self.result_tree.get_children():
            self.result_tree.delete(item)


# ============================================================
# 第三部分：程序入口
# ============================================================

def main():
    """程序主入口"""
    # 检查关键依赖
    if fitz is None:
        print("错误：未安装 PyMuPDF，请先运行：pip install PyMuPDF")
        return

    # ========== 新增：初始化 RapidOCR ==========
    engine = None
    ocr_error = ""
    if RAPIDOCR_AVAILABLE:
        model_paths, err_msg = get_model_paths()
        if model_paths:
            try:
                # rapidocr 使用 params 字典传入模型路径
                params = {
                    "Det.model_path": model_paths["det"],
                    "Rec.model_path": model_paths["rec"],
                    "Cls.model_path": model_paths["cls"],
                }
                engine = RapidOCR(params=params)
                print("✅ RapidOCR 引擎初始化成功")
            except Exception as e:
                ocr_error = f"RapidOCR 初始化失败：{e}"
                print(f"⚠️ {ocr_error}")
                engine = None
        else:
            ocr_error = err_msg
            print(f"⚠️ {err_msg}")
    else:
        if RAPIDOCR_IMPORT_ERROR:
            ocr_error = f"rapidocr 导入失败：{RAPIDOCR_IMPORT_ERROR}"
            print(f"⚠️ {ocr_error}")
        else:
            ocr_error = "未安装 rapidocr"
            print("⚠️ 未安装 rapidocr，OCR 功能不可用。运行：pip install rapidocr")
    # ========== 新增结束 ==========

    # 使用 TkinterDnD 初始化窗口（如果可用）
    if TkinterDnD is not None:
        root = TkinterDnD.Tk()
    else:
        root = tk.Tk()

    app = PDFCheckerApp(root)

    # ========== 新增：将 engine 传给 app ==========
    app.ocr_engine = engine
    app.ocr_error = ocr_error
    # ========== 新增结束 ==========

    if engine is None:
        messagebox.showwarning(
            "OCR 不可用",
            "OCR 引擎未成功初始化。普通文字 PDF 仍可统计；扫描版/图片型 PDF 会显示 0。\n\n"
            f"原因：{ocr_error or '未知错误'}"
        )

    root.mainloop()


if __name__ == "__main__":
    main()
