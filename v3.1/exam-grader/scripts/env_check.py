# -*- coding: utf-8 -*-
"""
环境检测：区分"必需"与"可选"依赖，缺失只提示不自动安装。

用法：
  python env_check.py                    # 人类可读报告
  python env_check.py --json-out e.json  # 结构化报告
  python env_check.py --strict           # 仅必需项缺失时退出码 1（CI / 技能启动闸门）

设计纪律：
  - 必需项缺失 → 阻断，打印明确安装命令
  - 可选项缺失 → 不阻断，打印降级路线（人工标定 + 转人工）
  - 本脚本绝不执行 pip install / npm install，不擅自改环境
"""
import argparse
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime

REQUIRED_PY = (3, 9)
MAX_PY = (3, 13)

REQUIRED_MODULES = ("PIL", "numpy", "sympy")
OPTIONAL_MODULES = (("paddleocr", "每卷本地配准"), ("paddle", "PaddleOCR 的推理框架"))
OPTIONAL_CLI = (("xparse-cli", "建题位模板（每套卷型一次）"),)


def _py_version():
    v = sys.version_info[:3]
    ok = REQUIRED_PY <= v[:2] <= MAX_PY
    return {"value": ".".join(map(str, v)), "ok": ok,
            "hint": "" if ok else f"需要 Python 3.9–3.13，当前 {'.'.join(map(str, v))}"}


def _module(name):
    spec = importlib.util.find_spec(name)
    version = None
    if spec:
        try:
            mod = importlib.import_module(name)
            version = getattr(mod, "__version__", None)
        except Exception:
            pass
    return {"name": name, "installed": bool(spec), "version": version}


def _cli(name):
    path = shutil.which(name)
    result = {"name": name, "installed": bool(path), "path": path}
    if name == "xparse-cli" and path:
        try:
            out = subprocess.run([name, "quota", "--output", "json"],
                                 capture_output=True, text=True, timeout=20)
            result["quota_reachable"] = out.returncode == 0
            result["quota_raw"] = out.stdout.strip()[:500] if out.returncode == 0 else out.stderr.strip()[:200]
        except Exception as e:
            result["quota_reachable"] = False
            result["quota_raw"] = str(e)[:200]
    return result


def check():
    py = _py_version()
    req = [_module(m) for m in REQUIRED_MODULES]
    opt = [{"name": n, "purpose": p, **_module(n)} for n, p in OPTIONAL_MODULES]
    cli = [{"name": n, "purpose": p, **_cli(n)} for n, p in OPTIONAL_CLI]
    missing_req = [x["name"] for x in req if not x["installed"]]
    if not py["ok"]:
        missing_req.insert(0, "Python 版本")
    missing_opt = [x["name"] for x in opt + cli if not x["installed"]]
    return {
        "created": datetime.now().isoformat(timespec="seconds"),
        "platform": platform.platform(),
        "python": py,
        "required": req,
        "optional": opt,
        "cli": cli,
        "missing_required": missing_req,
        "missing_optional": missing_opt,
        "blocked": bool(missing_req),
    }


HINTS = {
    "PIL": "python -m pip install pillow",
    "numpy": "python -m pip install numpy",
    "sympy": "python -m pip install sympy",
    "paddleocr": "python -m pip install paddleocr",
    "paddle": "python -m pip install paddlepaddle==3.3.0 -i https://www.paddlepaddle.org.cn/packages/stable/cpu/",
    "xparse-cli": "npm i -g xparse-cli --registry=https://registry.npmmirror.com",
}


def report(r):
    print(f"环境检测 {r['created']}  {r['platform']}")
    print(f"Python: {r['python']['value']}  "
          + ("OK" if r["python"]["ok"] else f"不符合：{r['python']['hint']}"))
    print("\n[必需]")
    for x in r["required"]:
        print(f"  {x['name']}: {'OK ' + str(x['version'] or '') if x['installed'] else '缺失 -> ' + HINTS.get(x['name'], '')}")
    print("\n[可选]")
    for group in (r["optional"], r["cli"]):
        for x in group:
            state = "OK" if x["installed"] else "缺失"
            extra = ""
            if x["name"] == "xparse-cli" and x.get("quota_reachable") is not None:
                extra = f"，额度查询{'可达' if x['quota_reachable'] else '不可达'}"
            print(f"  {x['name']}（{x['purpose']}）: {state}{extra}")
            if not x["installed"]:
                print(f"    安装命令: {HINTS.get(x['name'], '')}")
    if r["blocked"]:
        print("\n结论：必需项缺失，阻断启动。请按上面的命令安装后重试。")
    elif r["missing_optional"]:
        print("\n结论：必需项齐备，可启动。")
        print("可选项缺失时走降级路线：用空白卷 + calibrate_grid.py 人工建模板，"
              "需要配准的卷标 needs_review 转人工。xParse 不可用时不要上传数据。")
    else:
        print("\n结论：全部齐备，可直接使用路线 C。")


def main():
    ap = argparse.ArgumentParser(description="环境检测（只提示，不自动安装）")
    ap.add_argument("--json-out", help="结构化报告输出路径")
    ap.add_argument("--strict", action="store_true", help="必需项缺失时退出码 1")
    args = ap.parse_args()
    r = check()
    report(r)
    if args.json_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=2)
    return 1 if (args.strict and r["blocked"]) else 0


if __name__ == "__main__":
    sys.exit(main())
