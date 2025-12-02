#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
L3 入库层：Neo4j 数据入库模块
"""
import glob
from typing import List, Dict, Any, Optional
from pathlib import Path
from py2neo import Graph, Node, Relationship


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

