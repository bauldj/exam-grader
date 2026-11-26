# -*- coding: utf-8 -*-
"""
自检：用虚构数据跑通全链路，不涉及真实试卷、不上传任何数据。

用法：
  python selftest.py                 # 人类可读
  python selftest.py --json-out t.json

检查项：
  1. 必需依赖与 Python 版本（复用 env_check）
  2. 技能目录结构完整
  3. 九个脚本可编译
  4. 四级等价链 8 个用例
  5. 给分点图生成
  6. 裁决层：干净卷自动放行 / 硬信号转人工
  7. 评测指标：完美预测全满分 / 注入漏看被拦截
  8. 身份匹配纪律：考号优先 / 不猜测 / 姓名回退
  9. 脱敏校验：白区通过 / 深色残留被检出
  10. 字体可用性（缺字体退默认字体也算通过）

任何一项失败 → 退出码 1。自检不等于真实试卷验收：
题位坐标可用率 ≥95%、跨栏漏看率 0 仍需在真实卷上验证。
"""
import argparse
import io
import json
import os
import py_compile
import sys
import tempfile
from contextlib import redirect_stdout
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

results = []


def record(name, ok, detail=""):
    results.append({"check": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(f"  [{'OK ' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


def t_env():
    import env_check
    r = env_check.check()
    missing = r["missing_required"]
    record("环境必需项", not missing,
           f"Python {r['python']['value']}, 缺失: {missing or '无'}")
    return r


def t_structure():
    need = ["SKILL.md", "references/accuracy-rules.md", "references/workflow-details.md",
            "references/batch-mode.md", "references/tool-policy.md",
            "scripts/answer_key.py", "scripts/parse_layout.py", "scripts/blind_transcribe.py",
            "scripts/rubric_graph.py", "scripts/adjudicate.py", "scripts/run_eval.py",
            "scripts/env_check.py", "scripts/identify_student.py",
            "scripts/verify_marks.py", "scripts/annotate_grading.py",
            "scripts/calibrate_grid.py", "eval/标注指南.md", "eval/annotations.json",
            "CHANGELOG.md"]
    missing = [p for p in need if not os.path.exists(os.path.join(ROOT, p))]
    record("目录结构完整", not missing, f"缺失: {missing or '无'}")


def t_compile():
    files = [os.path.join(HERE, f) for f in os.listdir(HERE) if f.endswith(".py")]
    failed = []
    for f in files:
        try:
            py_compile.compile(f, cfile=os.path.join(tempfile.gettempdir(),
                               os.path.basename(f) + "c"), doraise=True)
        except Exception as e:
            failed.append(f"{os.path.basename(f)}: {e}")
    record("脚本可编译", not failed, f"共 {len(files)} 个, 失败: {failed or '无'}")


def t_equivalence():
    import answer_key as ak
    cases = [
        ("1/√2", "√2/2", "equal"), ("0.5", "1/2", "equal"),
        ("(x-1)(x+1)", "x^2-1", "equal"), ("{1, -1}", "{-1, 1}", "equal"),
        ("x>1", "(1, +∞)", "equal"), ("3√10/4", "5π/4", "not_equal"),
        ("3√10/4", "3√10/4", "equal"), ("x=1 是唯一实根", "5π/4", "unknown"),
    ]
    bad = []
    for a, b, expect in cases:
        got = ak.verify_answer(a, b)
        if got != expect:
            bad.append(f"{a} vs {b}: {got}!={expect}")
    record("四级等价链", not bad, f"{len(cases) - len(bad)}/{len(cases)}" + (f" 失败:{bad}" if bad else ""))


def t_rubric(tmp):
    import rubric_graph as rg
    key = {"paper": "selftest", "sections": [{"items": [
        {"no": 1, "score": 6, "rubric": [{"step": "a", "score": 2}, {"step": "b", "score": 4, "depends_on": "g1"}],
         "carry_forward": True, "alt_solutions": ["配方法"]}]}]}
    kp = os.path.join(tmp, "key.json")
    with open(kp, "w", encoding="utf-8") as f:
        json.dump(key, f)
    out = rg.build_all(key)
    g = out["graphs"].get("1", {})
    ok = len(g.get("give_points", [])) == 2 and g.get("carry_forward") and g.get("alt_solutions")
    record("给分点图", ok, f"points={len(g.get('give_points', []))}")


def t_adjudicate():
    import adjudicate as ad
    a = {"1": {"score": 3, "verdict": "ok"}, "2": {"score": 0, "verdict": "no"}}
    b = {"1": {"score": 3, "verdict": "ok"}, "2": {"score": 3, "verdict": "ok"}}
    t = {"2": {"cross_check": {"agree": False}}}
    clean = ad.adjudicate(a, {"1": b["1"], "2": a["2"]}, {}, {})
    dirty = ad.adjudicate(a, b, t, {"needs_review": True})
    ok = clean["summary"]["auto_decided"] == 2 and dirty["summary"]["need_review"] == 2
    record("裁决层", ok, f"干净自动={clean['summary']['auto_decided']}, 风险转人工={dirty['summary']['need_review']}")


def t_eval(tmp):
    import run_eval as re_
    gold = {"cases": [{"case_id": "S1", "questions": [
        {"no": 1, "transcript": "A", "score": 3, "blank": False, "writing_quality": "neat"},
        {"no": 2, "transcript": "3√10/4", "score": 0, "blank": False, "writing_quality": "messy"}]}]}
    good = {"cases": [{"case_id": "S1", "questions": [
        {"no": 1, "transcript": "A", "score": 3, "blank": False},
        {"no": 2, "transcript": "3√10/4", "score": 0, "blank": False}]}]}
    m = re_.compute_metrics(gold["cases"], good["cases"])
    ok = m["score_accuracy"] == 1.0 and m["miss_rate"] == 0.0
    record("评测指标", ok, f"score_accuracy={m['score_accuracy']}, miss_rate={m['miss_rate']}")
    bad = json.loads(json.dumps(good))
    bad["cases"][0]["questions"][1]["blank"] = True
    m2 = re_.compute_metrics(gold["cases"], bad["cases"])
    record("漏看硬门槛", m2["miss_rate"] > 0, f"注入漏看后 miss_rate={m2['miss_rate']}")


def t_mask():
    from PIL import Image, ImageDraw
    import annotate_grading as ag
    im = Image.new("RGB", (200, 120), "white")
    clean = ag.verify_mask(im, [[10, 10, 80, 50]])
    d = ImageDraw.Draw(im)
    d.rectangle([20, 20, 70, 40], fill="black")
    dirty = ag.verify_mask(im, [[10, 10, 80, 50]])
    record("脱敏校验", not clean and len(dirty) == 1,
           f"净区={clean}, 脏区检出={len(dirty)}")


def t_identity():
    import identify_student as ident
    roster = [{"no": "20260115", "name": "张三", "class": "1班", "folder": ""},
              {"no": "20260116", "name": "李四", "class": "1班", "folder": ""}]
    row, score, why = ident.match("20260115", None, roster)
    ok1 = row and row["name"] == "张三" and score >= 0.9
    row2, _, why2 = ident.match("20260999", "王五", roster)
    ok2 = row2 is None and "无匹配" in why2
    row3, _, why3 = ident.match(None, "张三", roster)
    ok3 = row3 and "姓名匹配" in why3
    record("身份匹配纪律", ok1 and ok2 and ok3,
           f"考号命中={ok1}, 不猜测={ok2}, 姓名回退={ok3}")


def t_font():
    import annotate_grading as ag
    f = ag.load_font(None, 20)
    record("字体回退", f is not None, type(f).__name__)


def main():
    ap = argparse.ArgumentParser(description="v3 自检（虚构数据，不涉真实试卷）")
    ap.add_argument("--json-out", help="结构化结果输出")
    args = ap.parse_args()
    print(f"exam-grader v3 自检 {datetime.now().isoformat(timespec='seconds')}")
    print("说明：自检不涉及真实试卷；题位可用率与跨栏漏看仍需真实卷验收。\n")
    tmp = tempfile.mkdtemp(prefix="exam-grader-selftest-")
    t_env()
    t_structure()
    t_compile()
    t_equivalence()
    t_rubric(tmp)
    t_adjudicate()
    t_eval(tmp)
    t_identity()
    t_mask()
    t_font()
    failed = [r for r in results if not r["pass"]]
    print(f"\n总计 {len(results)} 项，通过 {len(results) - len(failed)}，失败 {len(failed)}")
    if args.json_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump({"created": datetime.now().isoformat(timespec="seconds"),
                       "results": results, "pass": not failed}, f, ensure_ascii=False, indent=2)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
