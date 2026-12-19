"""_gh_survey3.py — 按「可融合的宿主项目」这个新标准重跑 GitHub 调研

上一轮（_gh_survey）问的是「谁在做教学设计质检」，结论是空白。
这一轮换个问题：有没有**成熟、协议宽松、且我可以在其原型上做融合**的项目。
教师的要求是「找好的开源项目，在允许的情况下基于它的原型做优化或融合」，
所以要看的不只是星数，还要看：协议是否允许派生、最近是否还活着、
技术栈我能不能在 4 天内接进去。

走代理 127.0.0.1:7890。
"""
import io
import sys
import time

import requests

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

PROXY = "http://127.0.0.1:7890"
API = "https://api.github.com"

QUERIES = [
    ("instructional design", "instructional design agent OR designer in:name,description,readme"),
    ("course design agent", "course design agent in:name,description"),
    ("lesson plan teacher", "lesson plan teacher copilot in:name,description"),
    ("curriculum alignment", "curriculum alignment OR learning outcome alignment in:name,description"),
    ("rubric checker", "rubric check OR rubric grading agent in:name,description"),
    ("edu agent framework", "educational agent framework OR education agent LLM in:name,description"),
    ("teaching design check", "teaching design consistency OR design quality check in:name,description"),
]

PERMISSIVE = {"mit", "apache-2.0", "bsd-3-clause", "bsd-2-clause", "mpl-2.0", "isc", "cc0-1.0"}


def search(q: str, sort: str = "stars") -> list[dict]:
    r = requests.get(f"{API}/search/repositories",
                     params={"q": q, "sort": sort, "order": "desc", "per_page": 12},
                     headers={"Accept": "application/vnd.github+json"},
                     proxies={"http": PROXY, "https": PROXY}, timeout=40)
    if r.status_code != 200:
        print(f"  !! 查询失败 {r.status_code}: {r.text[:120]}")
        return []
    return r.json().get("items", [])


def show(label: str, items: list[dict]) -> None:
    print(f"\n{'='*96}\n【{label}】  命中 {len(items)} 个\n{'='*96}")
    print(f"{'仓库':<44}{'★':>8}  {'协议':<14}{'语言':<10}{'最后提交':<12}描述")
    for it in items:
        lic = (it.get("license") or {}).get("spdx_id") or "无协议"
        mark = "  " if lic in PERMISSIVE else " !"
        desc = (it.get("description") or "").replace("\n", " ")
        print(f"{mark}{it['full_name']:<42}{it['stargazers_count']:>8}  "
              f"{lic:<14}{(it.get('language') or '-'):<10}"
              f"{(it.get('pushed_at') or '')[:10]:<12}{desc[:58]}")
    print("   （! = 协议非宽松，派生/融合需谨慎）")


def main() -> None:
    allitems: dict[str, dict] = {}
    for label, q in QUERIES:
        items = search(q)
        show(label, items)
        for it in items:
            allitems.setdefault(it["full_name"], it)
        time.sleep(2.5)          # 尊重 GitHub 速率限制

    # 补充：已知的重点候选，直接拉详情
    print(f"\n{'='*96}\n【重点候选详情】\n{'='*96}")
    for full in ["nizamkadirteach/aied2026-es-llms",
                 "DaRL-GenAI/instructional_agents",
                 "THUDM/EduChat",
                 "HKUDS/DeepTutor",
                 "THU-MAIC/OpenMAIC"]:
        r = requests.get(f"{API}/repos/{full}",
                         headers={"Accept": "application/vnd.github+json"},
                         proxies={"http": PROXY, "https": PROXY}, timeout=40)
        if r.status_code != 200:
            print(f"  {full}: 拉取失败 {r.status_code}")
            continue
        d = r.json()
        lic = (d.get("license") or {}).get("spdx_id") or "无协议"
        print(f"\n● {d['full_name']}  ★{d['stargazers_count']}  协议={lic}  "
              f"语言={d.get('language')}  最后提交={(d.get('pushed_at') or '')[:10]}")
        print(f"  {(d.get('description') or '')[:150]}")
        print(f"  主页={(d.get('homepage') or '-')}  fork数={d.get('forks_count')}  "
              f"issue数={d.get('open_issues_count')}  大小={d.get('size')}KB")
        allitems.setdefault(full, d)
        time.sleep(1.2)

    print(f"\n\n共收集 {len(allitems)} 个仓库。")


if __name__ == "__main__":
    main()
