"""Write today's AI trend digest to digests/YYYY/MM/YYYY-MM-DD.md and refresh README.md.

Sources (no API keys needed):
- Hacker News stories about AI/LLMs from the last 24 hours (Algolia API)
- New GitHub repositories tagged llm / ai-agents from the last 7 days, by stars
- Trending models on Hugging Face
- Latest arXiv papers in cs.CL / cs.AI / cs.LG

Set GITHUB_TOKEN for a higher GitHub search rate limit (GitHub Actions provides one).
"""
import datetime as dt
import json
import os
import pathlib
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
UA = {"User-Agent": "ai-trends-digest"}
BLOCK = ("jailbreak", "crack", "nsfw", "porn", "keygen", "bypass")
# Algolia matches substrings ("ai" in "said"), so HN titles must name an AI term as a word.
AI_TERM = re.compile(r"\b(ai|agi|llms?|gpts?|chatgpt|claude|gemini|openai|anthropic|agents?|agentic|mcp|"
                     r"deepseek|qwen|llama|mistral|grok|copilot|cursor|inference|transformers?|neural|"
                     r"machine learning|diffusion|rag|embeddings?|fine-?tun\w*|models?)\b", re.I)


def get(url, headers=None):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def clean(s):
    return " ".join(str(s or "").split()).replace("|", "\\|")


def blocked(*texts):
    t = " ".join(texts).lower()
    return any(b in t for b in BLOCK)


def hacker_news(now):
    since = int((now - dt.timedelta(days=1)).timestamp())
    seen, out = set(), []
    for q in ("AI", "LLM", "GPT", "Claude", "agent"):
        url = "https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode({
            "tags": "story", "query": q, "hitsPerPage": 20,
            "numericFilters": f"points>60,created_at_i>{since}",
        })
        for h in json.loads(get(url))["hits"]:
            title = h.get("title", "")
            if h["objectID"] in seen or blocked(title) or not AI_TERM.search(title):
                continue
            seen.add(h["objectID"])
            out.append(h)
    out.sort(key=lambda h: h.get("points", 0), reverse=True)
    return [{
        "title": clean(h["title"]),
        "url": h.get("url") or f"https://news.ycombinator.com/item?id={h['objectID']}",
        "hn": f"https://news.ycombinator.com/item?id={h['objectID']}",
        "points": h.get("points", 0),
        "comments": h.get("num_comments", 0),
    } for h in out[:10]]


def github_repos(now):
    since = (now - dt.timedelta(days=7)).strftime("%Y-%m-%d")
    headers = {"Accept": "application/vnd.github+json"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    seen, out = set(), []
    for topic in ("llm", "ai-agents", "mcp"):
        url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode({
            "q": f"topic:{topic} created:>{since}", "sort": "stars", "order": "desc", "per_page": 15,
        })
        for r in json.loads(get(url, headers))["items"]:
            if r["full_name"] in seen or blocked(r["full_name"], r.get("description") or ""):
                continue
            seen.add(r["full_name"])
            out.append(r)
    out.sort(key=lambda r: r["stargazers_count"], reverse=True)
    return [{
        "name": r["full_name"], "url": r["html_url"], "stars": r["stargazers_count"],
        "lang": r.get("language") or "", "desc": clean(r.get("description"))[:160],
    } for r in out[:10]]


def hf_models():
    rows = json.loads(get("https://huggingface.co/api/models?sort=trendingScore&limit=10"))
    return [{
        "id": m["id"], "url": f"https://huggingface.co/{m['id']}",
        "task": m.get("pipeline_tag") or "", "likes": m.get("likes", 0),
    } for m in rows]


def arxiv():
    ns = {"a": "http://www.w3.org/2005/Atom"}
    url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({
        "search_query": "cat:cs.CL OR cat:cs.AI OR cat:cs.LG",
        "sortBy": "submittedDate", "sortOrder": "descending", "max_results": 8,
    })
    feed = ET.fromstring(get(url))
    return [{
        "title": clean(e.findtext("a:title", "", ns)),
        "url": e.findtext("a:id", "", ns).replace("http://", "https://"),
        "summary": clean(e.findtext("a:summary", "", ns))[:220],
    } for e in feed.findall("a:entry", ns)]


def section(title, fn, render):
    try:
        rows = fn()
    except Exception as e:  # one source being down should not drop the whole digest
        return f"## {title}\n\n_Could not fetch this source today ({type(e).__name__})._\n"
    if not rows:
        return f"## {title}\n\n_Nothing new today._\n"
    return f"## {title}\n\n" + "\n".join(render(r) for r in rows) + "\n"


def main():
    now = dt.datetime.now(dt.timezone.utc)
    day = now.strftime("%Y-%m-%d")
    parts = [
        f"# AI trends — {day}\n",
        "Daily snapshot of what the AI community is shipping and discussing. Collected automatically from public APIs.\n",
        section("Hacker News", lambda: hacker_news(now),
                lambda r: f"- [{r['title']}]({r['url']}) — {r['points']} points, [{r['comments']} comments]({r['hn']})"),
        section("New GitHub repos (last 7 days)", lambda: github_repos(now),
                lambda r: f"- [{r['name']}]({r['url']}) ★{r['stars']}" + (f" · {r['lang']}" if r['lang'] else "") + (f" — {r['desc']}" if r['desc'] else "")),
        section("Trending on Hugging Face", hf_models,
                lambda r: f"- [{r['id']}]({r['url']})" + (f" · {r['task']}" if r['task'] else "") + f" · ♥{r['likes']}"),
        section("New on arXiv (cs.CL / cs.AI / cs.LG)", arxiv,
                lambda r: f"- [{r['title']}]({r['url']})\n  {r['summary']}…"),
    ]
    body = "\n".join(parts)

    path = ROOT / "digests" / now.strftime("%Y") / now.strftime("%m") / f"{day}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")

    recent = sorted((ROOT / "digests").glob("*/*/*.md"), reverse=True)[:30]
    index = "\n".join(f"- [{p.stem}]({p.relative_to(ROOT).as_posix()})" for p in recent)
    (ROOT / "README.md").write_text(
        "# AI trends\n\n"
        "A daily digest of AI news, new open-source projects, trending models and papers, "
        "collected by a scheduled GitHub Action ([scripts/digest.py](scripts/digest.py)).\n\n"
        f"## Latest: {day}\n\n" + body.split("\n", 2)[2] + "\n## Archive\n\n" + index + "\n",
        encoding="utf-8",
    )
    print(path.relative_to(ROOT))


if __name__ == "__main__":
    main()
