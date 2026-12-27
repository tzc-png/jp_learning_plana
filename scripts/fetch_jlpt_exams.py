"""下载 JLPT 各级真题/练习题 JSON（thuandaohong/jlpt-practice 的 data/exams）到 ai_data/raw/jlpt_exam/。

仅作个人本地学习使用；试题版权归 JEES / 日本国际交流基金会所有，仅供本人学习，不提交到 git、不对外发布。
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "ai_data", "raw", "jlpt_exam")
REPO = "thuandaohong/jlpt-practice"
API = f"https://api.github.com/repos/{REPO}/contents/data/exams"
RAW = f"https://raw.githubusercontent.com/{REPO}/main/data/exams"
CDN = f"https://cdn.jsdelivr.net/gh/{REPO}@main/data/exams"
UA = {"User-Agent": "Mozilla/5.0"}


def list_names() -> list[str]:
    req = urllib.request.Request(API, headers=UA)
    items = json.load(urllib.request.urlopen(req, timeout=30))
    return [x["name"] for x in items if x["name"].endswith(".json") and x["name"] != "index.json"]


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    return urllib.request.urlopen(req, timeout=40).read()


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    names = list_names()
    print("files:", len(names), flush=True)

    def one(name: str) -> str:
        dst = os.path.join(OUT, name)
        if os.path.exists(dst) and os.path.getsize(dst) > 100:
            try:
                json.loads(open(dst, "rb").read())
                return "skip"
            except Exception:
                pass
        last = None
        for attempt in range(5):
            for base in (CDN, RAW):
                try:
                    data = fetch(f"{base}/{name}")
                    json.loads(data)
                    tmp = dst + ".tmp"
                    with open(tmp, "wb") as f:
                        f.write(data)
                    os.replace(tmp, dst)
                    return "ok"
                except Exception as e:
                    last = e
            time.sleep(1.5 * (attempt + 1))
        return f"FAIL {name}: {last}"

    with concurrent.futures.ThreadPoolExecutor(6) as ex:
        res = list(ex.map(one, names))
    print("ok:", res.count("ok"), "skip:", res.count("skip"), "fail:", sum(1 for r in res if r.startswith("FAIL")))
    for r in res:
        if r.startswith("FAIL"):
            print(r)


if __name__ == "__main__":
    main()
