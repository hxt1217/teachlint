"""_mock_llm_server.py — 本地 mock 的 OpenAI 兼容服务端，用来验证 LLM 管道

不是给用户用的，是开发自测工具：不需要真实 API Key 就能把
「抽取 → 审计 → 生成修复建议」这条链路端到端跑通，验证请求组装、
JSON 解析（含模型爱加的 ``` 围栏）、spec 装配、建议拼装这些代码路径。

用法：
    python _mock_llm_server.py 8765
    然后：
    $env:LLM_BASE_URL="http://127.0.0.1:8765/v1"
    $env:LLM_API_KEY="mock-key"
    $env:LLM_PROVIDER="custom"
    $env:LLM_MODEL="mock-model"
    python -m teachlint.cli extract "设计文档.docx" -o out/llm_spec.json
"""
from __future__ import annotations

import json
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).parent
SPEC_FILE = ROOT / "out" / "spec_heuristic.json"


def _spec_payload() -> str:
    """抽取场景的应答：直接用 heuristic 抽出来的真实 spec 当模型输出。"""
    if SPEC_FILE.exists():
        return SPEC_FILE.read_text(encoding="utf-8")
    return json.dumps({"title": "mock", "goals": [], "activities": [],
                       "assessments": [], "tools": [], "notes": ""},
                      ensure_ascii=False)


def _suggest_payload(user: str) -> str:
    """修复建议场景：按问题清单逐条回一句结构合法的建议。"""
    items = re.findall(r"^- \[(\w+)\] (.+?)（涉及 (.+?)）：", user, re.M)
    out = {"suggestions": [
        {"rule_id": rid, "targets": [t.strip() for t in targets.split(",") if t.strip()],
         "title": title, "suggestion": f"（mock 建议）在 {title} 处补齐对应内容并同步更新评价设计。"}
        for rid, title, targets in items
    ]}
    return json.dumps(out, ensure_ascii=False)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):     # 安静一点
        pass

    def do_POST(self):                     # noqa: N802
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        msgs = body.get("messages", [])
        system = next((m.get("content", "") for m in msgs
                       if m.get("role") == "system"), "")
        user = next((m.get("content", "") for m in msgs
                     if m.get("role") == "user"), "")

        if "结构化抽取器" in system:
            # 故意包上 ``` 围栏，模拟真实模型爱这么干，顺便验证 _loads_lenient
            content = "```json\n" + _spec_payload() + "\n```"
        elif "评审专家" in system:
            content = _suggest_payload(user)
        else:
            content = "{}"

        resp = {"id": "mock-1", "object": "chat.completion",
                "created": int(time.time()), "model": body.get("model", "mock-model"),
                "choices": [{"index": 0, "message": {"role": "assistant",
                                                    "content": content},
                             "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}
        data = json.dumps(resp, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"mock LLM 服务已启动：http://127.0.0.1:{port}/v1  (Ctrl+C 停止)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
