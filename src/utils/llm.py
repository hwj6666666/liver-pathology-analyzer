#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
LLM 工具模块
"""
import requests
from src.config import USE_LLM, DEEPSEEK_API_KEY, DEEPSEEK_API_URL, DEEPSEEK_MODEL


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

