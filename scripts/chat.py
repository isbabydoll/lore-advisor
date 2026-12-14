"""真对话：先看设定库，再带上下文问模型。

和单次查询的区别是，这里会把前面的对话一起带给模型，
所以你说「那谁能进去」时，它知道「那」指的是上一句的长老会。

回答只依据设定库里的内容，不靠模型自己编。
每次回答都附它真正用到的出处，你能回去核对。
"""
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

try:
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent
sys_path = str(Path(__file__).resolve().parent)
if sys_path not in sys.path:
    sys.path.insert(0, sys_path)

from query import build_bm25, cite, search

HISTORY_FILE = ROOT / "chat_history.json"
ENV_FILE = ROOT / ".env"

MAX_ROUNDS = 12
TOP_K = 8


def load_config():
    config = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                config[key.strip()] = value.strip().strip('"').strip("'")
    api_key = (
        os.environ.get("DEEPSEEK_API_KEY")
        or config.get("DEEPSEEK_API_KEY")
        or os.environ.get("ZHIPU_API_KEY")
        or config.get("ZHIPU_API_KEY", "")
    )
    base = os.environ.get("LLM_BASE_URL") or config.get("LLM_BASE_URL", "https://api.deepseek.com")
    model = os.environ.get("LLM_MODEL") or config.get("LLM_MODEL", "deepseek-flash")
    return api_key, base.rstrip("/"), model


def load_history():
    if not HISTORY_FILE.exists():
        return []
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (ValueError, OSError):
        return []


def save_history(history):
    HISTORY_FILE.write_text(
        json.dumps(history, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def clear_history():
    save_history([])


def build_context(chunks, model, question, topk):
    hits = search(question, chunks, model, topk)
    if not hits:
        return "", []
    parts = []
    sources = []
    for index, (_, chunk) in enumerate(hits, 1):
        parts.append(f"[{index}] {chunk['text'].strip()}")
        sources.append({
            "index": index,
            "source": cite(chunk),
            "text": chunk["text"].strip()[:220],
        })
    return "\n\n".join(parts), sources


SYSTEM_PROMPT = """你是一个虚构世界设定问答助手，服务的是创作者。

规矩：
1. 只依据下面提供的设定片段回答，不要用片段之外的知识，也不要按现实世界的常识推断。
2. 设定片段里没有答案，就直说没找到，不要编。找得到就先给答案，不要把没有的部分放在开头。
3. 引用出处时，只用方括号写片段编号，比如 [1]、[3]，放在那句话的末尾。一处用到多条就写 [2][4]。不要在正文里写文件名、章节名、行号，这些会由页面统一列在回答最后。
4. 用户会用「那」「她」「它」这种词追问，你要联系上下文理解指的是什么。
5. 回答要清楚完整，先讲结论再讲理由，用书面但不生硬的话。不要用 Markdown 加粗，不要列清单，控制在 200 字以内。别堆砌引用，一段话讲清一件事即可。
6. 你只回答世界是什么样的事实，不回答该怎么写文案。遇到写作指导类问题，说明这不在你的范围内。

下面的设定片段，方括号里的数字是它的编号，供你在回答里引用：
"""


def ask_model(question, history, context, api_key, base, model):
    recent = history[-MAX_ROUNDS * 2:]
    messages = [{"role": "system", "content": SYSTEM_PROMPT + "\n" + context}]
    for item in recent:
        role = item.get("role")
        if role in ("user", "assistant"):
            messages.append({"role": role, "content": item.get("content", "")})
    messages.append({"role": "user", "content": question})

    payload = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": 0.3,
        "max_tokens": 1200,
    }).encode("utf-8")

    request = urllib.request.Request(
        f"{base}/chat/completions",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        result = json.loads(response.read().decode("utf-8"))
    return result["choices"][0]["message"]["content"].strip()


def chat(question):
    api_key, base, model = load_config()
    if not api_key:
        return {"error": "没找到 API key，检查项目根目录的 .env"}

    from query import INDEX_FILE
    if not INDEX_FILE.exists():
        return {"error": "索引还没建，先运行 build_index.py"}

    chunks = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
    index = build_bm25(chunks)
    context, sources = build_context(chunks, index, question, TOP_K)

    history = load_history()
    try:
        answer = ask_model(question, history, context, api_key, base, model)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")[:200]
        return {"error": f"模型调用失败 HTTP {exc.code}，{detail}"}
    except Exception as exc:
        return {"error": f"模型调用失败，{type(exc).__name__} {str(exc)[:120]}"}

    history.append({"role": "user", "content": question})
    history.append({"role": "assistant", "content": answer})
    save_history(history)

    return {
        "answer": answer,
        "sources": sources,
        "rounds": len(history) // 2,
    }


def main():
    question = " ".join(sys.argv[1:]) or "长老会是什么"
    result = chat(question)
    if "error" in result:
        print("错误：" + result["error"])
        return
    print(f"\n问：{question}\n")
    print("答：" + result["answer"])
    print(f"\n参考 {len(result['sources'])} 条设定，对话进行到第 {result['rounds']} 轮")
    for item in result["sources"]:
        print("   " + item["source"])


if __name__ == "__main__":
    main()
