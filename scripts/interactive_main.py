#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
交互式主程序
支持命令行参数和交互式输入
"""
import sys
import argparse
import unicodedata
from pathlib import Path
from py2neo import Graph
from src.core import (
    parse_case_text, grade_case, ingest_struct,
    ensure_schema, expand_inputs, split_cases_from_file
)
from src.config import NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD

def interactive_mode(graph):
    """交互式模式：允许用户输入病例文本"""
    print("\n" + "="*60)
    print("进入交互式模式")
    print("="*60)
    print("提示：")
    print("  - 输入病例文本（支持多行，输入 'END' 或空行结束）")
    print("  - 输入 'quit' 或 'exit' 退出程序")
    print("  - 输入 'help' 查看示例格式")
    print("="*60 + "\n")
    
    while True:
        try:
            print("\n请输入病例文本（输入 'END' 结束，'quit' 退出）：")
            lines = []
            while True:
                try:
                    line = input()
                    if line.strip().lower() in ('quit', 'exit', 'q'):
                        print("退出程序")
                        return
                    if line.strip().upper() == 'END' or (not line.strip() and lines):
                        break
                    if line.strip().lower() == 'help':
                        show_example()
                        continue
                    lines.append(line)
                except EOFError:
                    if lines:
                        break
                    return
            
            if not lines:
                continue
            
            raw_case = '\n'.join(lines)
            
            print("\n[INFO] 开始处理病例...")
            try:
                struct = parse_case_text(raw_case)
                grading = grade_case(struct)
                
                print("\n[INFO] 解析结果：")
                print(f"  切片ID: {struct['slice_id']}")
                print(f"  患者信息: {struct.get('patient', {}).get('raw', '未提供')}")
                print(f"  病灶数量: {len(struct.get('lesions', []))}")
                print(f"  分级结果: {grading.get('grade', 'N/A')}")
                print(f"  分级理由: {grading.get('reason', 'N/A')}")
                
                # 询问是否入库
                save = input("\n是否保存到 Neo4j？(y/n，默认y): ").strip().lower()
                if save != 'n':
                    ingest_struct(graph, struct, grading, slice_hint="interactive")
                    print("[SUCCESS] 已保存到 Neo4j")
                else:
                    print("[INFO] 未保存")
                    
            except Exception as e:
                print(f"[ERROR] 处理失败: {e}")
                import traceback
                traceback.print_exc()
                
        except KeyboardInterrupt:
            print("\n\n程序被中断")
            return
        except Exception as e:
            print(f"[ERROR] 发生错误: {e}")

def show_example():
    """显示示例病例格式"""
    example = """
示例病例格式：

患者信息：女，42 岁；无手术史；近一周感冒伴轻咳。
切片染色质量：优（背景洁净、色泽均匀）。
切片整体纤维化程度：低。
病灶列举：
病灶 1：汇管区轻度纤维化，细条状。
病灶 2：门管区轻度扩张，未见桥接。
病灶 3：散在性轻度炎细胞浸润。
"""
    print(example)

def main():
    ap = argparse.ArgumentParser(
        description="Liver Pathology Analyzer - 交互式/批处理模式",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用示例：
  交互式模式：
    python3 interactive_main.py
    python3 interactive_main.py --interactive
  
  批处理模式：
    python3 interactive_main.py -i data
    python3 interactive_main.py -i data/case1.txt
    python3 interactive_main.py -i 'data/case*.txt'
        """
    )
    ap.add_argument("--input", "-i", dest='input',
                    help="批处理模式：文件/目录/通配符（例如 data、data/case*.txt）")
    ap.add_argument("--interactive", action="store_true",
                    help="强制进入交互式模式")
    ap.add_argument("--uri", default=NEO4J_URI,
                    help=f"Neo4j URI (默认: {NEO4J_URI})")
    ap.add_argument("--user", default=NEO4J_USER,
                    help=f"Neo4j 用户名 (默认: {NEO4J_USER})")
    ap.add_argument("--password", default=NEO4J_PASSWORD,
                    help=f"Neo4j 密码 (默认: {NEO4J_PASSWORD})")
    
    args = ap.parse_args()
    
    # 连接 Neo4j
    print(f"[INFO] 连接 Neo4j: {args.uri}")
    try:
        graph = Graph(args.uri, auth=(args.user, args.password))
        ensure_schema(graph)
        print("[SUCCESS] Neo4j 连接成功")
    except Exception as e:
        print(f"[ERROR] Neo4j 连接失败: {e}")
        sys.exit(1)
    
    # 判断模式
    if args.input:
        # 批处理模式
        files = expand_inputs(args.input)
        if not files:
            print(f"[ERROR] 未找到可导入的文件：{args.input}")
            sys.exit(1)
        
        print(f"[INFO] 待导入文件数：{len(files)}")
        
        total_cases = 0
        ok_files = 0
        
        for path in files:
            try:
                text = path.read_text(encoding="utf-8")
            except Exception as e:
                print(f"[WARN] 读取失败：{path} -> {e}")
                continue
            
            cases = split_cases_from_file(unicodedata.normalize("NFKC", text).replace("\ufeff", ""))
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
    else:
        # 交互式模式
        interactive_mode(graph)

if __name__ == "__main__":
    main()

