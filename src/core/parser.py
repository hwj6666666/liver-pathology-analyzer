#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
L1 抽取层：文本解析模块
"""
import re
import json
from typing import List, Dict, Any, Tuple
from src.utils.text_utils import normalize_to_cn, extract_field
from src.utils.llm import call_llm, LLMNotAvailable
from src.config import CANON_FEATURES, DEEPSEEK_API_KEY


def extract_slice_id(text: str) -> str:
    """尽量从文本里识别切片编号"""
    pats = [
        re.compile(r"编号[:：]\s*([A-Za-z0-9\-]+)"),
        re.compile(r"\(([A-Za-z0-9\-]{3,})\)"),
        re.compile(r"（([A-Za-z0-9\-]{3,})）"),
        re.compile(r"\b(L\d{2}-[A-Za-z0-9]+)\b"),
    ]
    for p in pats:
        m = p.search(text)
        if m:
            return m.group(1)
    return f"SLICE_{abs(hash(text)) % (10**8)}"


def extract_patient_meta(text: str) -> Dict[str, Any]:
    meta = {"raw": None, "sex": None, "age": None, "surgery": None, "comorbid": None}
    m = re.search(r"(患者信息|Patient)\s*[:：]\s*(.+)", text, re.I)
    if m:
        raw = m.group(2).strip()
        meta["raw"] = raw
        if re.search(r"女|female", raw, re.I): meta["sex"] = "female"
        if re.search(r"男|male", raw, re.I): meta["sex"] = "male"
        mag = re.search(r"(\d{1,3})\s*(岁|years?)", raw, re.I)
        if mag: meta["age"] = int(mag.group(1))
        if re.search(r"手术|surgery|appendectomy|cholecystectomy|hepatectomy", raw, re.I):
            meta["surgery"] = True
        meta["comorbid"] = raw
    return meta


def extract_staining(text: str) -> Dict[str, Any]:
    v = extract_field(text, ["切片染色质量", "Staining quality"])
    if not v: return {}
    out = {"raw": v}
    m = re.match(r"(优|良|差|Excellent|Good|Poor|Indeterminate)(.*)", v, re.I)
    if m:
        out["quality"] = m.group(1).strip()
        reason = m.group(2).strip(" ；;。.()（）")
        if reason: out["reason"] = reason
    return out


def extract_fibrosis_overall(text: str) -> Dict[str, Any]:
    v = extract_field(text, ["切片整体纤维化程度", "Overall fibrosis", "Fibrosis extent"])
    if not v: return {}
    out = {"raw": v}
    m = re.match(r"(低|中|中-高|高|Low|Moderate(?:–|-)?High|Moderate|High|Indeterminate)(.*)", v, re.I)
    if m:
        out["level"] = m.group(1).strip()
        out["note"] = m.group(2).strip(" ；;。.()（）")
    return out


def extract_lesion_block(text: str) -> str:
    m = re.search(r"(病灶列举|Lesions)\s*[:：]\s*(.*)", text, re.I | re.S)
    return m.group(2).strip() if m else ""


def split_lesions(lesion_block: str) -> List[str]:
    """把"病灶列举"下面的一大段拆成多条单独病灶描述"""
    lines = [ln.strip() for ln in lesion_block.splitlines() if ln.strip()]
    lesions, cur = [], []
    for ln in lines:
        if re.match(r"^(\d+\)|[-•·]|L\d+[:：]|病灶\d+[:：])", ln):
            if cur:
                lesions.append(" ".join(cur))
                cur = []
            cur.append(ln)
        else:
            cur.append(ln)
    if cur:
        lesions.append(" ".join(cur))
    return lesions


def lesion_id_and_desc(lesion_text: str) -> Tuple[str, str]:
    """从"病灶1: xxx"里拆出 ID 和 描述"""
    m = re.match(r"^((?:病灶)?\s*[L]?\s*\d+)\s*[:：]\s*(.+)", lesion_text, re.I)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return f"LES_{abs(hash(lesion_text)) % (10**8)}", lesion_text


def find_features_cn(normalized_desc: str) -> List[str]:
    """在已经规范化后的病灶描述里查找所有标准特征词"""
    feats = []
    for tok in CANON_FEATURES:
        if tok in normalized_desc:
            feats.append(tok)
    return sorted(set(feats))


def find_features_llm(desc_cn: str) -> List[str]:
    """
    LLM 版特征抽取：
    - 尝试让大模型在 CANON_FEATURES 列表中选出该病灶出现的特征；
    - 如调用失败或格式不对，则回退到 find_features_cn。
    """
    # 先跑一轮规则版，作为fallback和先验
    rule_feats = find_features_cn(desc_cn)
    # 如果没配 LLM，直接用规则结果
    if not DEEPSEEK_API_KEY:
        return rule_feats

    candidate_str = "、".join(CANON_FEATURES)
    prompt = f"""
你是一名肝病理科专科医生。下面是一段单个病灶的描述，请你从中判断出现了哪些"纤维化相关特征"。

标准特征候选列表（只能从这里面选，不能自己发明新名词）：
{candidate_str}

请你：
1. 根据病灶描述，找出所有确实出现或可以明确推断存在的特征；
2. 输出 JSON 数组，例如：["桥接","假小叶"]；
3. 如果没有看到任何上述特征，就输出 []；
4. 不要输出解释，不要多余文字，只要合法 JSON。

病灶描述：
{desc_cn}

你的输出：
""".strip()

    try:
        raw = call_llm(prompt)
        # 去掉可能的 markdown 包装
        raw = raw.strip().strip("`")
        feats = json.loads(raw)
        # 保守：只保留在 CANON_FEATURES 里的词
        feats = [f for f in feats if f in CANON_FEATURES]
        # 和规则版结果合并去重
        final = sorted(set(rule_feats + feats))
        return final
    except Exception as e:
        # LLM 挂了 / 格式错误，都直接用规则版
        print("[WARN] LLM feature extract failed, fallback to rules:", e)
        return rule_feats


def normalize_case_with_llm(raw_case: str) -> str:
    """
    用大模型把医生的自由口述，整理成统一模板：

    患者信息:...
    切片染色质量:...
    切片整体纤维化程度:...
    病灶列举:
    病灶 1:...
    病灶 2:...
    """
    template_prompt = f"""
你是一名肝病理科专科医生兼数据标注员，请把下面这段病例描述整理成标准结构化文本，字段格式固定如下：

患者信息: 女,50 岁; 乙肝携带者; ...
切片染色质量: 优(...如果原文没说清楚, 就写"未说明")。
切片整体纤维化程度: 低/中/中-高/高(如果原文没说清楚, 就写"未说明")。
病灶列举:
病灶 1: ...（一句话概括该病灶的部位和主要纤维化特征）
病灶 2: ...
(如果只有一个病灶, 只写病灶 1)

要求:
1. 必须严格使用上面的字段名和格式（包括冒号、换行和"病灶 X"的写法）。
2. 病灶的描述用简短的中文句子概括, 并尽可能包含以下标准特征词中的相关项: 汇管区纤维化、纤维间隙、桥接、假小叶。
3. 不要输出任何解释或多余文字, 只输出规范化后的病例文本。

原始病例:
{raw_case}
"""
    print("\n[DEBUG] Calling LLM to normalize case...")
    normalized = call_llm(template_prompt)
    print("[DEBUG] LLM normalized result:\n", normalized, "\n")
    return normalized


def parse_case_text(raw_case: str) -> Dict[str, Any]:
    """
    L1 抽取层入口：
    输入：一整段病例文本
    输出：结构化 dict（不依赖 Neo4j）
    """
    try:
        normalized_raw = normalize_case_with_llm(raw_case)
    except LLMNotAvailable as e:
        print("[WARN] LLM not available, fallback to raw_case:", e)
        normalized_raw = raw_case
    except Exception as e:
        print("[WARN] LLM normalize failed, fallback to raw_case:", e)
        normalized_raw = raw_case

    cn = normalize_to_cn(normalized_raw)

    slice_id = extract_slice_id(cn)
    patient = extract_patient_meta(cn)
    staining = extract_staining(cn)
    fibrosis = extract_fibrosis_overall(cn)

    lesion_block = extract_lesion_block(cn)
    lesion_chunks = split_lesions(lesion_block)

    lesions = []
    for chunk in lesion_chunks:
        lid, desc = lesion_id_and_desc(chunk)
        desc_cn = normalize_to_cn(desc)
        feats = find_features_llm(desc_cn)
        lesions.append({
            "lesion_id": lid,
            "description": desc_cn,
            "features": feats,
        })

    return {
        "slice_id": slice_id,
        "raw": raw_case,
        "cn_norm": cn,
        "patient": patient,
        "staining": staining,
        "fibrosis_overall": fibrosis,
        "lesions": lesions,
    }

