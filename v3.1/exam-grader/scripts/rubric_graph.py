# -*- coding: utf-8 -*-
"""
评分标准结构化：answer_key.json 的 rubric 列表 -> 给分点图。

给分点图包含：可匹配的数学关系、分值、依赖关系、延续分开关、
替代解法登记、形式要求、最小给分单元。现有 answer_key.json 的
rubric 只有 step/score 两字段，新增字段可选，旧文件不报错。

用法：
  python rubric_graph.py --key answer_key.json --out judge/rubric_graph.json
"""
import argparse
import json
import os


def build_graph(item):
    pts = []
    for i, gp in enumerate(item.get("rubric", []), 1):
        pts.append({
            "id": f"g{i}",
            "desc": gp.get("step", ""),
            "score": gp.get("score", 0),
            "match": gp.get("match", ""),
            "depends_on": gp.get("depends_on"),
        })
    return {
        "id": str(item["no"]),
        "max_score": item.get("score", 0),
        "step": item.get("step", 0.5),
        "give_points": pts,
        "carry_forward": item.get("carry_forward", False),
        "no_double_penalty": item.get("no_double_penalty", True),
        "alt_solutions": item.get("alt_solutions", []),
        "form_rules": item.get("form_rules", []),
        "notes": item.get("notes", ""),
    }


def build_all(key):
    graphs = {}
    for sec in key.get("sections", []):
        for item in sec.get("items", []):
            if item.get("rubric"):
                graphs[str(item["no"])] = build_graph(item)
    return {
        "paper": key.get("paper", ""),
        "created_by": "rubric_graph.py",
        "graphs": graphs,
        "warnings": [
            "未登记 alt_solutions 的题，遇到非标准解法应转人工，不得自行判 0 分",
            "评分尺度为公开整理资料的非官方表述，以当地评分细则为准",
        ],
    }


def main():
    ap = argparse.ArgumentParser(description="评分标准 -> 给分点图")
    ap.add_argument("--key", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    with open(args.key, encoding="utf-8") as f:
        key = json.load(f)
    obj = build_all(key)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    print(f"OK {args.out} graphs={len(obj['graphs'])}")


if __name__ == "__main__":
    main()
