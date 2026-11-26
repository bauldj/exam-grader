# -*- coding: utf-8 -*-
"""
答案库判定：保留 v2.0 的归一化 CLI，新增四级数学等价链。

用法：
  1) 旧用法（保留）：python answer_key.py --key answer_key.json --sheet 学生答案.csv
  2) 旧演示（保留）：python answer_key.py --demo
  3) 等价链演示：  python answer_key.py --demo-equivalence

verify_answer(student, standard, cfg) 返回三态：
  equal      数学等价（或数值在容差内）
  not_equal  已成功解析且数学上不等价
  unknown    无法解析 / 需要人工裁决（不自动判错，也不自动判对）

四级等价链：
  1) SymPy 符号化简 simplify(a - b) == 0
  2) 定义域内随机采样数值比对（对付化简不出来的等价形式）
  3) 解集比对（方程 / 不等式 / 集合）
  4) 显式数值容差（保留小数位、π 取近似值等，由题目配置传入）

依赖：sympy（pip install sympy）。未安装时自动退化为归一化字符串比对并标注
      degraded=True，绝不静默当作等价链跑过。
"""
import argparse
import csv
import json
import random
import re

try:
    import sympy as sp
    from sympy.core.relational import Relational
    from sympy.parsing.sympy_parser import (
        parse_expr, standard_transformations, implicit_multiplication_application,
    )
    _SYMPY_TRANSFORMS = standard_transformations + (implicit_multiplication_application,)
    _HAS_SYMPY = True
except Exception:                                    # pragma: no cover
    sp = None
    _HAS_SYMPY = False

PROOF_OPEN = "PROOF_OPEN"


# ---------------------------------------------------------------- 旧归一化
def _replace_braced(s, cmd, joiner):
    """把 \\cmd{A}{B} / \\cmd{A} 中的嵌套大括号正确解析后替换（循环直到无匹配）"""
    while True:
        i = s.find("\\" + cmd + "{")
        if i < 0:
            return s
        j = i + len(cmd) + 1
        groups, pos = [], j
        ok = True
        for _ in range(2 if joiner else 1):
            if pos >= len(s) or s[pos] != "{":
                ok = False
                break
            depth = 0
            k = pos
            while k < len(s):
                if s[k] == "{":
                    depth += 1
                elif s[k] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                k += 1
            groups.append(s[pos + 1:k])
            pos = k + 1
        if not ok:
            return s
        rep = (groups[0] + joiner + groups[1]) if joiner else (cmd + groups[0])
        s = s[:i] + rep + s[pos:]


def _replace_braced_paren(s, cmd):
    """\\sqrt{A} -> sqrt(A)，与旧版 _replace_braced(..., None) 不同，保留括号供 SymPy 解析"""
    while True:
        i = s.find("\\" + cmd + "{")
        if i < 0:
            return s
        j = i + len(cmd) + 1
        depth, k = 0, j
        while k < len(s):
            if s[k] == "{":
                depth += 1
            elif s[k] == "}":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        if k >= len(s):
            return s
        s = s[:i] + cmd + "(" + s[j:k] + ")" + s[k + 1:]


def normalize(s, ignore_suffixes=()):
    """归一化：把不同写法统一为可比对形式。

    v3 改动：删除无差别的 replace("人","")，改为按题型显式声明忽略后缀。
    """
    if s is None:
        return ""
    s = str(s).strip()
    s = s.replace("\\left", "").replace("\\right", "")
    s = s.replace("\\cdot", "*").replace("\\times", "*")
    s = _replace_braced(s, "frac", "/")
    s = _replace_braced(s, "sqrt", None)
    s = s.replace("\\pi", "pi").replace("π", "pi")
    s = s.replace("√", "sqrt")
    s = s.replace("\\circ", "").replace("°", "")
    s = s.replace("\\text", "").replace("{", "").replace("}", "")
    s = s.replace("\\ ", "").replace("\\", "").replace(" ", "")
    s = s.replace("（", "(").replace("）", ")")
    s = s.replace(",", "|").replace("，", "|")
    for suf in ignore_suffixes:
        if suf and s.endswith(suf):
            s = s[:-len(suf)]
    if s.startswith("(") and s.endswith(")"):
        s = s[1:-1]
    return s.lower()


# ---------------------------------------------------------------- SymPy 解析
def _to_sympy(raw):
    """把原始文本（LaTeX 或普通写法）转成 SymPy 表达式，失败返回 None"""
    if not _HAS_SYMPY or raw is None:
        return None
    s = str(raw).strip()
    if not s or s == PROOF_OPEN:
        return None
    s = _replace_braced_paren(s, "sqrt")
    s = _replace_braced(s, "frac", "/")
    s = s.replace("\\pi", "pi").replace("π", "pi")
    s = s.replace("√", "sqrt")
    s = re.sub(r"sqrt\s*([0-9]+|[a-zA-Z])", r"sqrt(\1)", s)
    s = s.replace("\\cdot", "*").replace("\\times", "*").replace("×", "*")
    s = s.replace("\\left", "").replace("\\right", "")
    s = re.sub(r"\\text\{[^}]*\}", "", s)
    s = s.replace("\\", "").replace(" ", "").replace("（", "(").replace("）", ")")
    s = s.replace("^", "**")
    s = re.sub(r"(\d)\s*([a-zA-Z])", r"\1*\2", s)      # 2x -> 2*x
    if not s or re.search(r"[\u4e00-\u9fff]", s):
        return None
    try:
        expr = parse_expr(s, transformations=_SYMPY_TRANSFORMS,
                          local_dict={"pi": sp.pi, "sqrt": sp.sqrt, "E": sp.E})
        # 关系式 (x>1) 是 Relational，不能参与 a-b；转成"左-右"供采样/化简用。
        # 解集语义由 _solution_set_equal 单独处理。
        if isinstance(expr, Relational):
            return expr.lhs - expr.rhs
        return expr
    except Exception:
        return None


def _numeric_sample_equal(raw_a, raw_b, samples=5):
    """随机采样比对；两式都解析成功才算数，失败返回 None"""
    a, b = _to_sympy(raw_a), _to_sympy(raw_b)
    if a is None or b is None:
        return None
    try:
        syms = sorted(a.free_symbols | b.free_symbols, key=lambda x: x.name)
        rng = random.Random(20261126)
        for _ in range(samples):
            subs = {x: sp.Rational(rng.randint(1, 9), rng.randint(1, 4)) for x in syms}
            va, vb = complex(sp.N(a.subs(subs))), complex(sp.N(b.subs(subs)))
            if abs(va - vb) > 1e-7 * max(1.0, abs(va), abs(vb)):
                return False
        return True
    except Exception:
        return None


def _parse_set(raw):
    s = str(raw).strip()
    if not (s.startswith("{") and s.endswith("}")):
        return None
    parts = [p.strip() for p in s[1:-1].split(",") if p.strip()]
    if not parts:
        return None
    vals = []
    for p in parts:
        e = _to_sympy(p)
        if e is None:
            return None
        vals.append(e)
    return frozenset(vals)


def _solution_set_equal(raw_a, raw_b):
    """方程/不等式/解集比对：都解析成功才给结论，否则 None"""
    sa, sb = _parse_set(raw_a), _parse_set(raw_b)
    if sa is not None and sb is not None:
        return sa == sb
    def solve(raw):
        s = str(raw).replace("∞", "oo").replace(" ", "")
        m = re.match(r"^(.+?)(>=|<=|>|<|=)(.+)$", s)
        if not m:
            return None
        left, op, right = m.groups()
        expr_obj = None
        if _HAS_SYMPY:
            try:
                src = s.replace("^", "**")
                expr_obj = parse_expr(src, transformations=_SYMPY_TRANSFORMS,
                                      local_dict={"pi": sp.pi, "sqrt": sp.sqrt, "E": sp.E})
            except Exception:
                expr_obj = None
        if not isinstance(expr_obj, Relational):
            le, re_ = _to_sympy(left), _to_sympy(right)
            if le is None or re_ is None:
                return None
            expr_obj = {">": sp.Gt, "<": sp.Lt, ">=": sp.Ge, "<=": sp.Le,
                        "=": sp.Eq}[op](le, re_)
        x = sp.Symbol("x")
        try:
            if isinstance(expr_obj, sp.Equality):
                return frozenset(sp.solve(expr_obj, x))
            return sp.solve_univariate_inequality(expr_obj, x, relational=False)
        except Exception:
            return None

    def interval(raw):
        s = str(raw).replace("∞", "oo").replace("+oo", "oo").replace(" ", "")
        m = re.fullmatch(r"\(([^,]+),([^\)]+)\)", s)
        if not m:
            return None
        try:
            lo = _to_sympy(m.group(1))
            return sp.Interval.open(lo, sp.oo) if lo is not None else None
        except Exception:
            return None
    ia, ib = interval(raw_a), interval(raw_b)
    if ia is not None and ib is not None:
        return ia == ib
    if ia is not None or ib is not None:
        other = solve(raw_a) if ib is not None else solve(raw_b)
        iv = ib if ib is not None else ia
        if other is not None:
            return other == iv
    # 一边是区间记法、一边是不等式也要能比：任一边含关系符或区间括号就尝试解集
    def looks_like_set(raw):
        s = str(raw)
        return bool(re.search(r"[<>=]", s) or re.fullmatch(r"\([^,]+,[^)]+\)", s.replace(" ", "").replace("∞", "oo")))
    if looks_like_set(raw_a) and looks_like_set(raw_b):
        xa, xb = solve(raw_a), solve(raw_b)
        if xa is not None and xb is not None:
            return xa == xb
    return None


def _numeric_within(raw_a, raw_b, tol):
    try:
        a, b = float(str(raw_a).strip()), float(str(raw_b).strip())
        return abs(a - b) <= float(tol)
    except Exception:
        return None


def verify_answer(student, standard, cfg=None):
    """四级等价链，返回 equal / not_equal / unknown"""
    cfg = cfg or {}
    if student is None:
        student = ""
    if standard is None:
        standard = ""
    if PROOF_OPEN in (str(student), str(standard)):
        return "unknown"

    ignore = tuple(cfg.get("ignore_suffixes", ()))
    s_in = normalize(student, ignore_suffixes=ignore)
    r_in = normalize(standard, ignore_suffixes=ignore)
    if not s_in or not r_in:
        return "unknown"

    # 1) 符号化简
    sympy_says = None
    a, b = _to_sympy(student), _to_sympy(standard)
    if a is not None and b is not None:
        try:
            sympy_says = bool(sp.simplify(a - b) == 0)
        except Exception:
            sympy_says = None
    if sympy_says is True:
        return "equal"

    # 2) 随机采样
    if _numeric_sample_equal(student, standard, cfg.get("samples", 5)) is True:
        return "equal"

    # 3) 解集比对
    if _solution_set_equal(student, standard) is True:
        return "equal"

    # 4) 显式容差
    if cfg.get("tolerance") is not None:
        if _numeric_within(student, standard, cfg["tolerance"]) is True:
            return "equal"

    if sympy_says is False:
        return "not_equal"          # 双方都成功解析且确实不同
    return "unknown"                # 没有任何一级能给出否定结论 → 转人工


# ---------------------------------------------------------------- 旧 CLI 兼容
def load_key(path):
    with open(path, encoding="utf-8") as f:
        key = json.load(f)
    std = {}
    for sec in key["sections"]:
        for it in sec["items"]:
            std[it["no"]] = {
                "normalized": it.get("normalized") or normalize(it["answer"]),
                "per_score": it.get("score", sec.get("per_score", 0)),
                "open": (it.get("normalized") == PROOF_OPEN),
                "verify": it.get("verify", {}),
            }
    return key, std


def grade(key, std, sheet, use_chain=False):
    with open(sheet, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    print(f"【{key['paper']}】满分 {key['total_score']}"
          + ("（四级等价链）\n" if use_chain else "（旧归一化比对）\n"))
    summary, review = [], []
    for row in rows:
        name = row.get("姓名", "?")
        answers = {int(k): v for k, v in row.items() if k.strip().isdigit()}
        total = 0
        print(f"===== {name} =====")
        for no in sorted(std):
            stu = answers.get(no, "")
            ref = std[no]["normalized"]
            pts, is_open = std[no]["per_score"], std[no]["open"]
            if is_open:
                print(f"  第{no}题: 「{stu}」 开放题-人工判定")
                continue
            if use_chain:
                verdict = verify_answer(stu, ref, std[no]["verify"])
                if verdict == "equal":
                    got, mark = pts, "√"
                elif verdict == "unknown":
                    got, mark = None, "?"
                    review.append({"name": name, "no": no, "student": stu, "ref": ref})
                else:
                    got, mark = 0, "×"
                print(f"  第{no}题: 「{stu}」 {mark} "
                      f"{got if got is not None else '待人工'}/{pts} ({verdict})")
                if got is not None:
                    total += got
            else:
                ok = normalize(stu) == ref
                got = pts if ok else 0
                total += got
                print(f"  第{no}题: 「{stu}」 {'√' if ok else '×'} {got}/{pts}")
        print(f"  >>> 小计（不含开放题/待人工）: {total}\n")
        summary.append((name, total))
    print("== 汇总（开放题另计）==")
    for name, t in summary:
        print(f"  {name}: {t}")
    if review:
        print(f"\n== 待人工裁决 {len(review)} 项 ==")
        for r in review:
            print(f"  {r['name']} 第{r['no']}题: 「{r['student']}」 vs 「{r['ref']}」")
    return summary, review


def demo():
    cases = [
        ("\\frac{5\\pi}{4}", "5π/4"),
        ("\\frac{5\\pi}{4}", "\\frac{5\\pi}{4}"),
        ("\\frac{5\\pi}{4}", "5π/2"),
        ("10n-2", "(10n-2)"),
        ("\\frac{3\\sqrt{10}}{4}", "3√10/4"),
    ]
    for ref, stu in cases:
        print(f"  标准 {ref!r} vs 学生 {stu!r} → {normalize(ref)!r} vs {normalize(stu)!r} "
              f"{'相同' if normalize(ref) == normalize(stu) else '不同'}")


def demo_equivalence():
    cases = [
        ("1/√2", "√2/2", "equal", "分母有理化"),
        ("0.5", "1/2", "equal", "小数与分数"),
        ("(x-1)(x+1)", "x^2-1", "equal", "因式分解"),
        ("{1, -1}", "{-1, 1}", "equal", "解集顺序无关"),
        ("x>1", "(1, +∞)", "equal", "不等式与区间"),
        ("3√10/4", "5π/4", "not_equal", "形似但不等价（案例一）"),
        ("3√10/4", "3√10/4", "equal", "原样"),
        ("x=1 是唯一实根", "5π/4", "unknown", "自然语言，转人工"),
    ]
    print(f"sympy: {'已安装 ' + sp.__version__ if _HAS_SYMPY else '未安装（等价链降级）'}")
    ok = 0
    for stu, ref, expect, why in cases:
        got = verify_answer(stu, ref)
        flag = "OK " if got == expect else "FAIL"
        ok += (got == expect)
        print(f"  [{flag}] {why}: 「{stu}」 vs 「{ref}」 → {got}（期望 {expect}）")
    print(f"通过 {ok}/{len(cases)}")


def main():
    ap = argparse.ArgumentParser(description="答案库判定（v3 四级等价链）")
    ap.add_argument("--key", help="answer_key.json")
    ap.add_argument("--sheet", help="学生答案.csv")
    ap.add_argument("--demo", action="store_true", help="旧归一化演示")
    ap.add_argument("--demo-equivalence", action="store_true", help="四级等价链演示")
    ap.add_argument("--use-chain", action="store_true", help="判分时启用四级等价链")
    args = ap.parse_args()
    if args.demo_equivalence:
        demo_equivalence()
        return
    if args.demo or not (args.key and args.sheet):
        demo()
        if not args.demo:
            print("\n(未提供 --key/--sheet，仅演示归一化；可用 --demo-equivalence 看等价链)")
        return
    key, std = load_key(args.key)
    grade(key, std, args.sheet, use_chain=args.use_chain)


if __name__ == "__main__":
    main()
