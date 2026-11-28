import re
from collections import Counter


def normalize_text(text: str):
    # 将所有空格换行转换为一个空格
    return re.sub(r"\s+", " ", text).strip()


def split_sentence(text: str):
    # 技术标识符、小数和文件名内部的英文句点不作为句界。
    # 保留分隔处空白，避免合并句子时再次丢失换行和缩进。
    sentences = re.split(
        r"(?<=[。！；？])|(?<=[.!?])(?=\s|$)",
        text
    )
    return [
        s
        for s in sentences
        if s.strip()
    ]


def get_block_text(block):
    # 同一行的字体片段顺序连接，不同行保留换行和代码缩进。
    lines = []

    for line in block:
        text = "".join(span["text"] for span in line)
        lines.append(text.rstrip("\r\n"))

    text = "\n".join(lines)
    return text.strip("\r\n") if text.strip() else ""


def get_block_font_size(block):
    # 按字符数取主要字号，避免单个大字改变整段判断。
    sizes = Counter()
    for line in block:
        for span in line:
            sizes[round(span["font_size"], 2)] += len(span["text"].strip())
    return max(sizes, key=lambda size: (sizes[size], -size)) if sizes else 0


def get_body_font_size(pages):
    # 优先从非粗体、非等宽文本中统计正文主字号。
    sizes = Counter()
    fallback = Counter()
    for page in pages:
        for block in page["blocks"]:
            for line in block:
                for span in line:
                    size = round(span["font_size"], 2)
                    length = len(span["text"].strip())
                    flags = span.get("flags", 0)
                    fallback[size] += length
                    if not flags & (8 | 16):
                        sizes[size] += length
    sizes = sizes if sum(sizes.values()) else fallback
    return max(sizes, key=sizes.get) if sum(sizes.values()) else 12


def get_block_flag_ratio(block, flag):
    total = matched = 0
    for line in block:
        for span in line:
            length = len(span["text"].strip())
            total += length
            if span.get("flags", 0) & flag:
                matched += length
    return matched / total if total else 0


def is_toc_page(page):
    # 判断是否为目录页
    texts = []

    for block in page["blocks"]:
        if block and block[0] and block[0][0].get("block_type") in ("table", "code"):
            continue
        text = get_block_text(block)
        if text:
            texts.append(text)

    page_text = "".join(texts)

    # 仅将独立目录标题作为判断依据，正文中的“配置目录”不应过滤整页。
    if any(
        re.fullmatch(r"目\s*录|contents|table of contents", text, flags=re.IGNORECASE)
        for text in texts
    ):
        return True

    # 大量“章节标题 + 页码”的目录结构
    toc_like = 0

    for text in texts:
        if re.search(r"\.{3,}\s*\d+$", text):
            toc_like += 1

        elif re.search(r"\s+\d{1,4}$", text):
            toc_like += 1

    return toc_like >= 5


def is_page_number(text: str):
    # 判断是否为独立页码
    return bool(
        re.fullmatch(
            r"[—\-–]\s*\d+\s*[—\-–]",
            text
        )
    )


def is_heading_text(text, line_count=1):
    text = normalize_text(text)
    if not text or len(text) > 80 or line_count > 2:
        return False
    # 数值、数量解释、列表项和代码不是章节编号。
    if re.fullmatch(r"[-+]?\d+(?:\.\d+)?(?:%|％)?", text):
        return False
    if re.search(r"[。！？；!?;]|\.\s*$", text):
        return False
    if re.match(r"^[•●▪*\-]\s", text):
        return False
    if re.match(r"^[-+]?\d+(?:\.\d+)?\s*(?:%|％|表示|相当于|意味着|means\b|represents\b)", text, re.I):
        return False
    if re.match(r"^(?:\[[A-Za-z0-9_]+\]|[A-Z_][A-Z0-9_.]*\s*=|(?:net|setp|loadrt|loadusr)\s|[GM]\d+(?:\.\d+)?(?:\s|$))", text):
        return False
    return True


def is_main_heading(
        text: str,
        font_size: float,
        body_font_size: float = 12,
        bold: bool = False,
        line_count: int = 1
):
    # 相对正文放大的短行才是主标题候选，编号不单独决定标题。
    if not is_heading_text(text, line_count):
        return False
    return font_size >= body_font_size * 1.2 or (
        bold and font_size >= body_font_size * 1.15
    )


def is_subheading(
        text: str,
        font_size: float,
        body_font_size: float = 12,
        bold: bool = False,
        line_count: int = 1
):
    if not is_heading_text(text, line_count) or len(normalize_text(text)) > 40:
        return False
    # 小标题同时要求加粗和相对放大，普通短句不会因字号接近11而被吞掉。
    return bold and body_font_size * 1.05 <= font_size < body_font_size * 1.2


def sentences_merge(
    sentences: list[str],
    chunk_size: int = 200,
    overlap_sentence: int = 1
):
    chunks = []
    current = []
    current_len = 0

    for sentence in sentences:

        if current_len + len(sentence) <= chunk_size:
            current.append(sentence)
            current_len += len(sentence)

        else:
            if current:
                chunks.append("".join(current))

            overlap = current[-overlap_sentence:]

            current = overlap + [sentence]
            current_len = sum(len(x) for x in current)

    if current:
        chunks.append("".join(current))

    return chunks


def flush_text(
    chunks,
    current_text,
    page_num,
    section
):
    """
    把当前积累的正文转换成 chunks。
    """

    if not current_text:
        return

    text = "\n".join(current_text)

    sentences = split_sentence(text)

    for chunk in sentences_merge(
        sentences,
        chunk_size=200
    ):
        chunks.append({
            "text": chunk,
            "page": page_num,
            "section": section.copy()
        })


def chunk_document(pages, chunk_size: int = 200):
    chunks, current_heading, pending = [], [], []
    body_font_size = get_body_font_size(pages)

    def emit():
        if not pending:
            return
        # 每个分句携带其实际页面和坐标，重叠块也保留可追溯范围。
        units = []
        for text, page_num, bbox in pending:
            for sentence in split_sentence(text):
                units.append((sentence, page_num, bbox))
        active = []
        for unit in units:
            if active and sum(len(x[0]) for x in active) + len(unit[0]) > chunk_size:
                save(active, "text")
                active = active[-1:]
            active.append(unit)
        if active:
            save(active, "text")
        pending.clear()

    def save(units, kind):
        text = "".join(x[0] for x in units).rstrip("\r\n")
        if text.strip():
            chunks.append({"text": text, "page": min(x[1] for x in units),
                           "page_start": min(x[1] for x in units), "page_end": max(x[1] for x in units),
                           "section": current_heading.copy(), "content_type": kind,
                           "locations": [{"page": p, "bbox": b} for _, p, b in units]})

    for page in pages:
        if is_toc_page(page):
            continue
        for block in page["blocks"]:
            text = get_block_text(block)
            if not text.strip() or is_page_number(text.strip()):
                continue
            first = block[0][0]
            kind = first.get("block_type", "text")
            coords = [v["bbox"] for line in block for v in line if v.get("bbox")]
            bbox = [min(b[0] for b in coords), min(b[1] for b in coords),
                    max(b[2] for b in coords), max(b[3] for b in coords)] if coords else None
            if kind in ("code", "table"):
                emit()
                # 按完整行/表格记录拆分，绝不按句点切代码。
                lines = text.splitlines(keepends=True)
                header = lines[0] if kind == "table" and lines else ""
                active = []
                for line in lines:
                    if active and sum(len(x[0]) for x in active) + len(line) > chunk_size:
                        save(active, kind)
                        active = [(header, page["page"], bbox)] if header else []
                    active.append((line, page["page"], bbox))
                if active:
                    save(active, kind)
                continue
            font_size = get_block_font_size(block)
            bold = get_block_flag_ratio(block, 16) >= .6
            code = get_block_flag_ratio(block, 8) >= .6
            line_count = sum(bool(get_block_text([line]).strip()) for line in block)
            if not code and is_main_heading(text, font_size, body_font_size, bold, line_count):
                emit()
                current_heading = [text] if font_size >= body_font_size * 1.5 else current_heading[:1] + [text]
            elif not code and is_subheading(text, font_size, body_font_size, bold, line_count):
                emit()
                current_heading = current_heading[:2] + [text]
            pending.append((text + "\n", page["page"], bbox))
    emit()
    return chunks
