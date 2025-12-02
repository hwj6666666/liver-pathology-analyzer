"""
核心功能模块
"""
from .parser import parse_case_text
from .grader import grade_case
from .ingester import ingest_struct, ensure_schema, expand_inputs, split_cases_from_file

__all__ = [
    'parse_case_text',
    'grade_case',
    'ingest_struct',
    'ensure_schema',
    'expand_inputs',
    'split_cases_from_file',
]

