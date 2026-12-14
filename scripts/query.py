"""设定顾问：问一句，带出处答一句。

默认用本地 BM25 检索，零依赖，直接返回命中的设定原文和出处。
加 --api 则把命中内容交给智谱，让它用自然语言回答并标注出处。
"""
import argparse
import json
import math
import os
import re
import sys
import urllib.request
from collections import Counter
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
INDEX_FILE = ROOT / "index" / "chunks.json"

DEMO_QUESTIONS = [
    "寡妇再嫁在这个世界叫什么",
    "姥议局是什么，谁进得去",
    "殇母是什么意思",
]

# 查询改写：创作者用口语提问，设定文档用术语书写，这里把口语对到术语上
ALIASES = {
    "寡妇": ("嫁娶", "废词", "替换表", "走、伴、迎、接、纳"),
    "再嫁": ("嫁娶", "走、伴、迎、接、纳", "接夫"),
    "姥议局": ("姥议局", "月信终止", "谱系仲裁"),
    "殇母": ("殇母", "悍引伤鼎", "难产"),
    "走婚": ("走婚", "夜访晨归", "散伴"),
    "纳郎": ("纳郎", "正郎", "侧郎"),
}

# 这些词不携带设定信息，过滤掉以免稀释检索
STOPWORDS = {
    "什么", "意思", "怎么", "这个", "那个", "世界", "叫什", "是什",
    "个世", "在哪", "可以", "我们", "你们", "他们", "一个", "多少",
    "哪些", "哪里", "怎样", "的时", "候", "谁", "呢", "吗",
}

TOKEN_RE = re.compile(r"[\u4e00-\u9fff]+|[a-zA-Z0-9]+")


def tokenize(text):
    tokens = []
    for segment in TOKEN_RE.findall(text.lower()):
        if re.match(r"[a-zA-Z0-9]", segment):
            tokens.append(segment)
        elif len(segment) == 1:
            tokens.append(segment)
        else:
            tokens.extend(segment[i:i + 2] for i in range(len(segment) - 1))
    return [token for token in tokens if token not in STOPWORDS]


def build_bm25(chunks):
    docs = [tokenize(chunk["text"] + " " + chunk["section"]) for chunk in chunks]
    count = len(docs)
    df = Counter()
    for doc in docs:
        df.update(set(doc))
    avg_length = sum(len(doc) for doc in docs) / max(count, 1)
    return docs, df, count, avg_length


def search(query, chunks, model, topk):
    docs, df, count, avg_length = model
    terms = tokenize(query)
    results = []
    for chunk, doc in zip(chunks, docs):
        tf = Counter(doc)
        score = 0.0
        for term in set(terms):
            if term not in df:
                continue
            idf = math.log(1 + (count - df[term] + 0.5) / (df[term] + 0.5))
            score += idf * (tf[term] * 2.5) / (tf[term] + 1.2 * (1 - 0.75 + 0.75 * len(doc) / avg_length))
        for keyword, targets in ALIASES.items():
            if keyword in query:
                for target in targets:
                    if target in chunk["text"]:
                        score += 5.0
        if score > 0:
            results.append((score, chunk))
    results.sort(key=lambda item: item[0], reverse=True)
    return results[:topk]


def cite(chunk):
    return f"{chunk['file']} · {chunk['section']} · 第{chunk['start']}-{chunk['end']}行"


def show_local(question, hits):
    print(f"\n问：{question}")
    if not hits:
        print("（没找到相关设定，换个说法试试）")
        return
    for index, (score, chunk) in enumerate(hits, 1):
        text = chunk["text"].strip().replace("\n", " ")
        if len(text) > 240:
            text = text[:240] + "…"
        print(f"\n{index}. 出处：{cite(chunk)}")
        print(f"   {text}")


def ask_api(question, hits, api_key):
    context = "\n\n".join(f"[{cite(chunk)}]\n{chunk['text']}" for _, chunk in hits)
    prompt = (
        "你是《玉牒》游戏的设定顾问。只根据下面的设定片段回答问题，"
        "不要用到片段之外的知识。回答末尾标注出处，格式如（出处：文件名 · 章节 · 行号）。"
        "如果片段里没有答案，就直说不知道，不要编。\n\n"
        f"设定片段：\n{context}\n\n问题：{question}"
    )
    payload = json.dumps({
        "model": "glm-4-flash",
        "messages": [{"role": "user", "content": prompt}],
    }).encode("utf-8")
    request = urllib.request.Request(
        "https://open.bigmodel.cn/api/paas/v4/chat/completions",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        result = json.loads(response.read().decode("utf-8"))
    print("\n答：" + result["choices"][0]["message"]["content"])


def main():
    parser = argparse.ArgumentParser(description="玉牒设定顾问：问一句，带出处答一句")
    parser.add_argument("question", nargs="?", help="要问的问题；不填则跑三个演示问题")
    parser.add_argument("--api", action="store_true", help="调用智谱生成自然语言答案，需要 ZHIPU_API_KEY")
    parser.add_argument("-k", type=int, default=3, help="返回几条出处，默认 3")
    args = parser.parse_args()

    if not INDEX_FILE.exists():
        print("还没建索引，先运行：python scripts/build_index.py")
        sys.exit(1)

    chunks = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
    model = build_bm25(chunks)
    questions = [args.question] if args.question else DEMO_QUESTIONS

    api_key = None
    if args.api:
        api_key = os.environ.get("ZHIPU_API_KEY")
        if not api_key:
            print("需要设置环境变量 ZHIPU_API_KEY 才能用 --api")
            sys.exit(1)

    for question in questions:
        hits = search(question, chunks, model, args.k)
        show_local(question, hits)
        if args.api:
            try:
                ask_api(question, hits, api_key)
            except Exception as exc:
                print(f"（智谱调用失败，仅显示本地检索结果：{exc}）")


if __name__ == "__main__":
    main()
