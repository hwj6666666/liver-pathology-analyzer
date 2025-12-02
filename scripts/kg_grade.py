# kg_grade.py
from py2neo import Graph, Node, Relationship
import math, datetime
from src.config import NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD

g = Graph(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))

def fetch_evidence():
    q = """
    MATCH (s:Slice)
    OPTIONAL MATCH (s)-[:HAS_FIBROSIS]->(fb:Fibrosis)
    OPTIONAL MATCH (s)-[:HAS_STAINING]->(st:Staining)
    OPTIONAL MATCH (s)-[:HAS_LESION]->(l:Lesion)-[:HAS_FEATURE]->(f:Feature)
    WITH s, fb, st, collect(f.name) AS feats, collect(DISTINCT l.description) AS ldesc
    RETURN s.id AS sid,
           coalesce(fb.level,'不明') AS fib_level,
           coalesce(st.quality,'不明') AS stain_quality,
           feats AS features,
           ldesc  AS lesions
    """
    return g.run(q).data()

def decide_grade(ev):
    feats = ev["features"] or []
    n_bridge        = feats.count("桥接")
    n_pseudo        = feats.count("假小叶")
    n_gap           = feats.count("纤维间隙")
    n_portal_exp    = feats.count("门管区扩大")
    n_lob_break     = feats.count("小叶结构破坏")
    fib_level       = ev["fib_level"]
    stain_quality   = ev["stain_quality"]

    # 主规则
    if n_pseudo >= 1 and n_lob_break >= 1:
        stage = "F6"
    elif n_pseudo >= 1:
        stage = "F5"
    elif n_bridge >= 1 and fib_level == "高":
        stage = "F4"
    elif n_bridge >= 1:
        stage = "F3"
    elif n_gap >= 1:
        stage = "F2"
    elif n_portal_exp >= 1:
        stage = "F1"
    else:
        stage = "F0"

    # 置信度
    base = {"高":0.8, "中":0.65}.get(fib_level, 0.5)
    conf = base + 0.05*n_bridge + 0.05*n_pseudo + 0.03*n_gap + 0.02*n_portal_exp
    conf *= {"优":1.0, "良":0.9, "差":0.75}.get(stain_quality, 0.85)
    conf = round(min(conf, 0.95), 2)

    # 理由（口述）
    parts = [
        f"切片染色质量：{stain_quality}",
        f"切片整体纤维化程度：{fib_level}",
        "证据：" + "；".join([
            *(["假小叶×{}".format(n_pseudo)] if n_pseudo else []),
            *(["小叶结构破坏×{}".format(n_lob_break)] if n_lob_break else []),
            *(["桥接×{}".format(n_bridge)] if n_bridge else []),
            *(["纤维间隙×{}".format(n_gap)] if n_gap else []),
            *(["门管区扩大×{}".format(n_portal_exp)] if n_portal_exp else []),
        ]) or "无明确纤维化特征"
    ]
    reason = "；".join(parts)
    return stage, conf, reason

def upsert_grade(sid, stage, conf, reason):
    q = """
    MERGE (s:Slice {id:$sid})
    MERGE (g:Grade {key:'grade::'+$sid})
    SET g.stage=$stage, g.confidence=$conf, g.reason=$reason, g.generated_at=datetime()
    MERGE (s)-[:HAS_GRADE]->(g)
    """
    g.run(q, sid=sid, stage=stage, conf=conf, reason=reason)

def main():
    rows = fetch_evidence()
    for ev in rows:
        stage, conf, reason = decide_grade(ev)
        upsert_grade(ev["sid"], stage, conf, reason)
        print(f"[OK] {ev['sid']}: {stage} ({conf})")

if __name__ == "__main__":
    main()
