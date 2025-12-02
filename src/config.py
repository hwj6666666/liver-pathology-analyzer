#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
配置模块
"""
import os

# -------------------------
# LLM 开关 & DeepSeek 配置
# -------------------------
USE_LLM = True  # 你想用 LLM 就设 True

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_API_URL = "https://api.deepseek.com/chat/completions"
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")  # 或你想用的具体模型名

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

    # 5. ★补丁：之前规则可能导致"桥接 fibrosis"，这里再吃掉一次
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

