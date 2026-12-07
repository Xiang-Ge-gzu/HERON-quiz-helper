# -*- coding: utf-8 -*-
"""联网抽查：用几道真实法宣题目验证搜索+解析效果。

用法：python tests/live_probe.py [--engines sogou,360]
"""
import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import server  # noqa: E402

CASES = [
    {
        "q": "中华人民共和国的一切权力属于（ ）。",
        "type": "单选",
        "options": ["A.中国共产党", "B.国家", "C.各级政府", "D.人民"],
        "expect": "D",
    },
    {
        "q": "建立健全惩治和预防腐败体系，教育是基础，制度是保证，（ ）是关键。",
        "type": "单选",
        "options": ["A.监管", "B.打击", "C.惩治", "D.监督"],
        "expect": "D",
    },
    {
        "q": "根据《民法典》，向人民法院请求保护民事权利的诉讼时效期间为（ ）。",
        "type": "单选",
        "options": ["A.一年", "B.二年", "C.三年", "D.四年"],
        "expect": "C",
    },
    {
        "q": "依据《刑法》规定，对于中止犯，没有造成损害的，（ ）处罚。",
        "type": "单选",
        "options": ["A.从轻", "B.减轻", "C.免除", "D.不予"],
        "expect": "C",
    },
    {
        "q": "国家的一切权力属于人民。",
        "type": "判断",
        "options": ["A.正确", "B.错误"],
        "expect": "A",
    },
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--engines", default="sogou,360")
    args = parser.parse_args()

    server.CONFIG = server.load_config()
    server.CONFIG["engines"] = [e.strip() for e in args.engines.split(",") if e.strip()]
    server.DATA_DIR.mkdir(parents=True, exist_ok=True)
    server.CACHE = server.Cache(server.CACHE_FILE)

    passed = 0
    for index, case in enumerate(CASES, 1):
        started = time.time()
        result = server.answer_question(case["q"], case["options"], case["type"], refresh=True)
        answer = result.get("answer") or []
        ok = answer == [case["expect"]]
        passed += ok
        print(
            f"[{index}] {'PASS' if ok else 'FAIL'} 期望 {case['expect']} 实得 {'/'.join(answer) or '—'} "
            f"置信度 {result.get('confidence')} 用时 {time.time() - started:.1f}s"
        )
        print(f"    题目：{case['q'][:40]}")
        print(f"    理由：{result.get('reason', '')[:90]}")
        for item in (result.get("ranking") or [])[:3]:
            print(f"      {item['label']} {item['score']}")
        print()
        time.sleep(1.0)
    print(f"通过 {passed}/{len(CASES)}")
    return 0 if passed == len(CASES) else 1


if __name__ == "__main__":
    raise SystemExit(main())
