#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
L2 分级层：F 分级评估模块
"""
from typing import List, Dict, Any, Optional


def _fibrosis_level_to_score(level: Optional[str]) -> int:
    """把"低/中/中-高/高/Low/Moderate/High"映射成数值，方便规则微调"""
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

