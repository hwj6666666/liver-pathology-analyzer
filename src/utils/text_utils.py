#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
文本处理工具模块
"""
import re
import unicodedata
from typing import List, Optional, Iterable
from src.config import CN_CANON_MAP


def normalize_to_cn(text: str) -> str:
    """统一编码 + 把中英混合表达规范成标准中文特征词"""
    t = unicodedata.normalize("NFKC", text).replace("\ufeff", "")
    # 统一括号等符号（按需扩展）
    t = re.sub(r"[()]", "（", t)
    t = re.sub(r"[)】]", "）", t)
    out = t
    for pat, repl in CN_CANON_MAP:
        out = re.sub(pat, repl, out, flags=re.I)
    out = re.sub(r"[ \t]+", " ", out)
    return out


def extract_field(text: str, labels: Iterable[str]) -> Optional[str]:
    """按 label: value 的模式抽取一整行字段"""
    for label in labels:
        m = re.search(label + r"\s*[:：]\s*(.+)", text, re.I)
        if m:
            val = m.group(1).strip()
            # 如果后面跟着 1)、2) 之类的病灶编号，提前截断
            val = re.split(r"\n\s*(\d+\)|[-•·])", val)[0].strip()
            return val
    return None


def split_cases_from_file(text: str) -> List[str]:
    """
    自动分割多个病例片段。
    支持以下几类格式：
    1. '### Case 1' 标题格式
    2. 空行分割格式
    3. 单文件单病例
    """
    txt = unicodedata.normalize("NFKC", text).replace("\ufeff", "")

    # ① 如果文件是用 ### Case 分段
    blocks = re.split(r"\n\s*#{3,}.*\n", txt)
    if len(blocks) > 1:
        return [b.strip() for b in blocks if b.strip()]

    # ② 尝试用"空行+两大关键字段"分块
    chunks = re.split(r"\n\s*\n+", txt)
    cases, buf = [], []
    for ch in chunks:
        buf.append(ch)
        merged = "\n".join(buf)
        # 检查一个完整病例应当至少包含染色质量与病灶列举
        if re.search(r"(切片染色质量|Staining quality)", merged) and \
           re.search(r"(病灶列举|Lesions)", merged):
            cases.append(merged.strip())
            buf = []
    if buf and re.search(r"(切片染色质量|Staining quality)", "\n".join(buf)):
        cases.append("\n".join(buf).strip())

    return cases if cases else [txt]

