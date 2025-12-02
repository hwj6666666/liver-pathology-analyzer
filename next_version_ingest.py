#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
kg_ingest_cn_v2.py
-------------------
新版本：明显分成三层

L1 抽取层：parse_case_text      -> 从原始病例文本抽取结构化信息（病灶、特征等）
L2 分级层：grade_case           -> 根据特征组合 + 纤维化程度给出 F 分级 + 理由
L3 入库层：ingest_struct        -> 把结构化结果 + 分级写入 Neo4j

使用示例：
  python3.11 kg_ingest_cn_v2.py -i data   # 导入 data/ 下所有 *.txt
"""

import re
import argparse
from typing import List, Dict, Any, Tuple, Iterable, Optional
from py2neo import Graph, Node, Relationship
import unicodedata
import os
import sys
import glob
import json
from openai import OpenAI
import requests
from pathlib import Path


# -------------------------
# LLM 开关 & DeepSeek 配置
# -------------------------
USE_LLM = True  # 你想用 LLM 就设 True

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_API_URL = "https://api.deepseek.com/chat/completions"
DEEPSEEK_MODEL   = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")  # 或你想用的具体模型名


class LLMNotAvailable(Exception):
    pass


def call_llm(prompt: str) -> str:
    """
    统一封装一次 DeepSeek 调用。
    如果没配 key / 请求失败，上层会 fallback 到规则逻辑。
    """
    if not USE_LLM:
        raise LLMNotAvailable("USE_LLM=False")

    if not DEEPSEEK_API_KEY:
        raise LLMNotAvailable("DEEPSEEK_API_KEY not set")

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
    }
    payload = {
        "model": DEEPSEEK_MODEL,
        "messages": [
            {"role": "user", "content": prompt}
        ],
        "temperature": 0.0,
    }

    resp = requests.post(DEEPSEEK_API_URL, headers=headers, json=payload, timeout=30)
    if resp.status_code != 200:
        raise RuntimeError(f"DeepSeek API error {resp.status_code}: {resp.text}")

    data = resp.json()
    try:
        content = data["choices"][0]["message"]["content"]
    except Exception:
        raise RuntimeError(f"Unexpected DeepSeek response: {data}")

    return content.strip()



# -------------------------
# Neo4j连接（可用环境变量覆盖）
# -------------------------
NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "password")

# -------------------------
# 中文规范化映射（正则->标准中文特征）
# -------------------------
SEP = r"(?:\s|-|–|—)"


#------------------------------------
#引入大模型完成识别部分
#------------------------------------
CN_CANON_MAP = [
    # --- 桥接 ---
    # 1. 最标准：bridging fibrosis（整段替换）
    (r"(bridging\s+fibrosis)", "桥接"),

    # 2. portal–portal bridging fibrosis
    (rf"(portal{SEP}?portal{SEP}?bridging{SEP}?fibrosis)", "桥接"),

    # 3. portal–central bridging fibrosis
    (rf"(portal{SEP}?(?:to|–|—)?{SEP}?(?:central|cv){SEP}?bridging{SEP}?fibrosis)", "桥接"),

    # 4. 英文桥接描述但没写 fibrosis（某些报告里只写 bridging）
    (r"\bbridging\b", "桥接"),

    # 5. ★补丁：之前规则可能导致“桥接 fibrosis”，这里再吃掉一次
    (r"(桥接\s*fibrosis)", "桥接"),

    # --- 假小叶 ---
    (r"pseudolobule[s]?", "假小叶"),
    (r"regenerative\s+nodule[s]?", "假小叶"),
    (r"onion\s*ring|concentric\s+collagen", "假小叶"),
    (r"假小叶", "假小叶"),

    # --- 汇管区纤维化 ---
    (r"portal\s*tract\s*fibrosis", "汇管区纤维化"),
    (r"portal\s*area\s*fibrosis", "汇管区纤维化"),
    (r"门管区纤维化", "汇管区纤维化"),
    (r"汇管区纤维化", "汇管区纤维化"),

    # --- 纤维间隙 ---
    (r"fibrous\s*gap", "纤维间隙"),
    (r"纤维间隙", "纤维间隙"),


]

CANON_FEATURES = [
    "汇管区纤维化", "纤维间隙", "桥接", "假小叶"
]

# ============================================================
# L1：抽取层 —— 文本 -> 结构化 dict
# ============================================================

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
    """把“病灶列举”下面的一大段拆成多条单独病灶描述"""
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
    """从“病灶1: xxx”里拆出 ID 和 描述"""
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

    #先跑一轮规则版，作为fallback和先验
    rule_feats = find_features_cn(desc_cn)
    # 如果没配 LLM，直接用规则结果
    if not DEEPSEEK_API_KEY:
        return rule_feats

    candidate_str = "、".join(CANON_FEATURES)
    prompt = f"""
你是一名肝病理科专科医生。下面是一段单个病灶的描述，请你从中判断出现了哪些“纤维化相关特征”。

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



# ============================================================
# L2：分级层 —— 结构化 dict -> F 分级 + 理由
# ============================================================

def _fibrosis_level_to_score(level: Optional[str]) -> int:
    """把“低/中/中-高/高/Low/Moderate/High”映射成数值，方便规则微调"""
    if not level:
        return 0
    level = level.lower()
    if level in ("低", "low"):
        return 1
    if level in ("中", "moderate"):
        return 2
    if level in ("中-高", "moderate-high"):
        return 3
    if level in ("高", "high"):
        return 4
    return 0  # Indeterminate等

def grade_case(struct: Dict[str, Any]) -> Dict[str, Any]:
    """
    根据全局纤维化程度 + 所有病灶的特征组合给出一个 F 分级区间，并生成解释文本。
    这里是可调规则引擎，你后面可以慢慢调参。
    """
    lesions = struct.get("lesions", [])
    fibrosis_info = struct.get("fibrosis_overall", {})
    fibrosis_level = fibrosis_info.get("level")

    # 汇总所有特征
    all_feats: List[str] = []
    for lesion in lesions:
        all_feats.extend(lesion.get("features", []))
    feat_set = set(all_feats)

    has_bridge = "桥接" in feat_set
    has_pseudo = "假小叶" in feat_set
    has_lobular_dest = "小叶结构破坏" in feat_set

    score = _fibrosis_level_to_score(fibrosis_level)

    # ======= 规则示例（可自行细化） =======

    # 情况 A：早期，局限在门区，整体纤维化低，中度以下，无桥接/假小叶
    if (not has_bridge) and (not has_pseudo) and (not has_lobular_dest) and score <= 2:
        grade = "F1-2"
        reason = (
            "切片整体纤维化程度偏低（%s），以汇管区纤维化/门管区扩大为主，"
            "可见少量或偶见纤维间隙，未见桥接、假小叶及明显小叶结构破坏，"
            "提示处于早期纤维化阶段，综合判断为F1到F2之间。"
        ) % (fibrosis_level or "未明确")

    # 情况 B：出现桥接，但未明显形成假小叶或小叶结构破坏
    elif has_bridge and not (has_pseudo or has_lobular_dest):
        if score <= 2:
            grade = "F2-3"
        else:
            grade = "F3-4"
        reason = (
            "病灶中可见典型桥接纤维化，提示纤维隔已在不同结构之间形成连接，"
            "但尚未见典型假小叶或明显小叶结构破坏。结合整体纤维化程度（%s），"
            "综合判断为%s阶段。"
        ) % (fibrosis_level or "未明确", grade)

    # 情况 C：出现假小叶或小叶结构破坏 —— 偏向肝硬化晚期
    elif has_pseudo or has_lobular_dest:
        if score <= 2:
            grade = "F4-5"
        else:
            grade = "F5-6"
        reason = (
            "病灶中可见%s，伴随小叶结构重塑/破坏，提示已经进入肝硬化阶段。"
            "结合整体纤维化程度（%s），综合判断为%s阶段。"
        ) % (
            "、".join(
                [x for x in ["假小叶", "小叶结构破坏"] if x in feat_set]
            ),
            fibrosis_level or "未明确",
            grade,
        )

    # 情况 D：信息不足/非典型，给一个宽泛区间
    else:
        grade = "F0-3"
        reason = (
            "病例中未能检出桥接、假小叶等典型晚期特征，"
            "或整体纤维化程度描述不明确，暂无法精确分期，"
            "保守估计在F0-F3范围内，建议结合临床与更多切片综合评估。"
        )

    return {
        "grade": grade,
        "reason": reason,
        "features_summary": sorted(list(feat_set)),
        "fibrosis_level": fibrosis_level,
    }

# ============================================================
# L3：入库层 —— 把 struct + grading 写入 Neo4j
# ============================================================

def ensure_schema(graph: Graph):
    graph.run("CREATE CONSTRAINT slice_id IF NOT EXISTS FOR (n:Slice) REQUIRE n.id IS UNIQUE;")
    graph.run("CREATE CONSTRAINT feature_name IF NOT EXISTS FOR (n:Feature) REQUIRE n.name IS UNIQUE;")
    graph.run("CREATE CONSTRAINT staining_key IF NOT EXISTS FOR (n:Staining) REQUIRE n.key IS UNIQUE;")
    graph.run("CREATE CONSTRAINT fibrosis_key IF NOT EXISTS FOR (n:Fibrosis) REQUIRE n.key IS UNIQUE;")

def upsert_node(graph: Graph, label: str, key: str, props: Dict[str, Any]):
    props = {k: v for k, v in props.items() if v not in (None, "")}
    props["key"] = key
    graph.run(f"MERGE (n:{label} {{key: $key}}) SET n += $props", key=key, props=props)
    return graph.nodes.match(label, key=key).first()

def upsert_slice(graph: Graph, slice_id: str, props: Dict[str, Any]):
    props = {k: v for k, v in props.items() if v not in (None, "")}
    props["id"] = slice_id
    graph.run("MERGE (s:Slice {id: $id}) SET s += $props", id=slice_id, props=props)
    return graph.nodes.match("Slice", id=slice_id).first()

def create_rel(graph: Graph, a: Node, rel: str, b: Node, props: Optional[Dict[str, Any]] = None):
    graph.create(Relationship(a, rel, b, **(props or {})))

def ingest_struct(graph: Graph, struct: Dict[str, Any], grading: Dict[str, Any],
                  slice_hint: Optional[str] = None):
    """把 parse_case_text + grade_case 的结果写入 Neo4j"""

    sid = struct["slice_id"]
    if slice_hint:
        sid = f"{slice_hint}::{sid}"

    # Slice 节点：直接挂上 grade 和 reason
    s_node = upsert_slice(graph, sid, {
        "raw": struct["raw"],
        "cn_norm": struct["cn_norm"],
        "grade": grading.get("grade"),
        "grade_reason": grading.get("reason"),
        "fibrosis_level": grading.get("fibrosis_level"),
    })

    # Metadata
    patient = struct.get("patient") or {}
    if patient.get("raw"):
        m_node = Node("Metadata",
                      key=f"meta::{sid}",
                      sex=patient.get("sex"),
                      age=patient.get("age"),
                      surgery=patient.get("surgery"),
                      comorbid=patient.get("comorbid"))
        graph.merge(m_node, "Metadata", "key")
        create_rel(graph, s_node, "HAS_METADATA", m_node)

    # Staining
    staining = struct.get("staining") or {}
    if staining:
        key = f"{staining.get('quality','未知')}::{staining.get('reason','')}"
        st_node = upsert_node(graph, "Staining", key, {
            "quality": staining.get("quality"),
            "reason": staining.get("reason"),
            "raw": staining.get("raw")
        })
        create_rel(graph, s_node, "HAS_STAINING", st_node)

    # Fibrosis overall
    fibrosis = struct.get("fibrosis_overall") or {}
    if fibrosis:
        key = f"{fibrosis.get('level','未知')}::{fibrosis.get('note','')}"
        fb_node = upsert_node(graph, "Fibrosis", key, {
            "level": fibrosis.get("level"),
            "note": fibrosis.get("note"),
            "raw": fibrosis.get("raw")
        })
        create_rel(graph, s_node, "HAS_FIBROSIS", fb_node)

    # Lesions + Features
    for lesion in struct.get("lesions", []):
        lid = lesion["lesion_id"]
        desc_cn = lesion["description"]
        feats = lesion.get("features", [])

        lkey = f"{sid}::{lid}"
        l_node = upsert_node(graph, "Lesion", lkey, {
            "slice_id": sid,
            "lesion_id": lid,
            "description": desc_cn
        })
        create_rel(graph, s_node, "HAS_LESION", l_node)

        for f in feats:
            f_node = upsert_node(graph, "Feature", f, {"name": f})
            create_rel(graph, l_node, "HAS_FEATURE", f_node)

# ============================================================
# 批处理入口
# ============================================================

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

    # ② 尝试用“空行+两大关键字段”分块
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


def expand_inputs(user_input: str) -> List[Path]:
    p = Path(user_input)
    files: List[Path] = []
    if p.is_dir():
        files = sorted(Path(user_input).glob("*.txt"))
    else:
        matches = glob.glob(user_input)
        if matches:
            files = sorted(Path(m) for m in matches if Path(m).is_file())
        else:
            if p.is_file():
                files = [p]
    return files

def main():
    ap = argparse.ArgumentParser(description="Batch parse -> grade -> ingest to Neo4j")
    ap.add_argument("--input", "-i", required=True,
                    help="文件/目录/通配符（例如 data、data/case*.txt、data/case1.txt）")
    ap.add_argument("--uri", default=NEO4J_URI)
    ap.add_argument("--user", default=NEO4J_USER)
    ap.add_argument("--password", default=NEO4J_PASSWORD)
    args = ap.parse_args()

    files = expand_inputs(args.input)
    if not files:
        print(f"[ERROR] 未找到可导入的文件：{args.input}")
        sys.exit(1)

    print(f"[INFO] 待导入文件数：{len(files)}")
    graph = Graph(args.uri, auth=(args.user, args.password))
    ensure_schema(graph)

    total_cases = 0
    ok_files = 0

    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except Exception as e:
            print(f"[WARN] 读取失败：{path} -> {e}")
            continue

        # 一个文件里可以有多个病例
        cases = split_cases_from_file(text := unicodedata.normalize("NFKC", text).replace("\ufeff", ""))
        print(f"[INFO] 文件 {path.name} => {len(cases)} 个病例")

        file_ok = 0
        for idx, raw_case in enumerate(cases, 1):
            try:
                struct = parse_case_text(raw_case)
                grading = grade_case(struct)
                ingest_struct(graph, struct, grading, slice_hint=path.stem)
                file_ok += 1
                total_cases += 1
            except Exception as e:
                print(f"[WARN] 该文件第 {idx} 个病例导入失败：{path.name} -> {e}")

        if file_ok == len(cases):
            ok_files += 1
        print(f"[DONE] {path.name}: {file_ok}/{len(cases)} 个病例成功")

    print(f"\n[SUMMARY] 成功导入文件：{ok_files}/{len(files)}，成功病例：{total_cases}\n")


if __name__ == "__main__":
    main()