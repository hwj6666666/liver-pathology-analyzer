# debug_case111.py
from pathlib import Path
import json
from src.core import parse_case_text, grade_case

def main():
    # 1. 读原始文本
    text = Path("data/case111.txt").read_text(encoding="utf-8")

    # 2. 跑解析 + 分级
    struct = parse_case_text(text)
    grading = grade_case(struct)

    print("===== 规范化后的 cn_norm =====")
    print(struct["cn_norm"])
    print("\n===== 结构化后的 lesions =====")
    for les in struct["lesions"]:
        print(f"- lesion_id = {les['lesion_id']}")
        print(f"  description = {les['description']}")
        print(f"  features = {les['features']}")
        print()

    print("===== grading =====")
    print(json.dumps(grading, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
