import http.server
import io
import json
import os
import pathlib
import threading
import unittest
import uuid
import urllib.parse
import urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = REPO / "agent_reach" / "scripts" / "transcribe_xiaoyuzhou.sh"


def polish_block():
    source = SCRIPT.read_text(encoding="utf-8")
    for part in source.split("<<'PY'\n")[1:]:
        block = part.split("\nPY\n", 1)[0]
        if "PROMPT_TMPL" in block:
            return block
    raise AssertionError("polish Python block not found")


class Handler(http.server.BaseHTTPRequestHandler):
    requests = []
    responses = []

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        Handler.requests.append({"path": self.path, "raw": raw})
        status, headers, body = Handler.responses.pop(0) if Handler.responses else (500, {}, b"{}")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def ok(content, finish="stop"):
    body = json.dumps({"choices": [{"message": {"content": content}, "finish_reason": finish}]}).encode("utf-8")
    return (200, {}, body)


def api_error(status, message, code, headers=None):
    body = json.dumps({"error": {"message": message, "code": code}}).encode("utf-8")
    return (status, headers or {}, body)


class XioayuzhouPolishTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def run_polish(self, text, responses, extra_env=None):
        block = polish_block()
        Handler.requests = []
        Handler.responses = list(responses)
        original_urlopen = urllib.request.urlopen

        def local_urlopen(request, *args, **kwargs):
            if isinstance(request, urllib.request.Request):
                parsed = urllib.parse.urlsplit(request.full_url)
                if parsed.hostname == "api.groq.com":
                    rewritten = urllib.parse.urlunsplit(("http", parsed.netloc, parsed.path, parsed.query, ""))
                    request = urllib.request.Request(
                        self.base + parsed.path + (f"?{parsed.query}" if parsed.query else ""),
                        data=request.data,
                        headers=dict(request.header_items()),
                    )
            return original_urlopen(request, *args, **kwargs)

        stderr = io.StringIO()
        old_stderr = os.sys.stderr
        old_env = dict(os.environ)
        old_urlopen = urllib.request.urlopen
        try:
            work = REPO.parent / ".tmptests" / ("polish-" + uuid.uuid4().hex[:8])
            work.mkdir(parents=True, exist_ok=True)
            if work:
                inf = work / "in.txt"
                outf = work / "out.txt"
                inf.write_text(text, encoding="utf-8")
                os.environ.update(
                    GROQ_API_KEY="test-key",
                    IN_FILE=str(inf),
                    OUT_FILE=str(outf),
                    GROQ_API_BASE=self.base,
                )
                os.environ.pop("GROQ_POLISH_MODEL", None)
                os.environ.update(extra_env or {})
                urllib.request.urlopen = local_urlopen
                os.sys.stderr = stderr
                exec(compile(block, str(SCRIPT), "exec"), {"__name__": "__main__"})
                output = outf.read_text(encoding="utf-8")
        finally:
            urllib.request.urlopen = old_urlopen
            os.sys.stderr = old_stderr
            os.environ.clear()
            os.environ.update(old_env)
        return output, stderr.getvalue()

    def request_models(self):
        return [json.loads(request["raw"])["model"] for request in Handler.requests]

    def test_retired_model_falls_back_to_available_model(self):
        polished = "大家好，今天聊聊人工智能怎么赚钱。"
        output, _ = self.run_polish(
            "大家好今天聊聊人工智能怎么赚钱",
            [
                api_error(404, "The model does not exist", "model_not_found"),
                ok(polished),
            ],
        )
        self.assertEqual(
            self.request_models(),
            ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
        )
        self.assertEqual(output, polished + "\n")

    def test_rate_limit_retries_and_succeeds(self):
        output, stderr = self.run_polish(
            "大家好今天聊聊人工智能",
            [
                api_error(429, "rate limit reached", "rate_limit_exceeded", {"Retry-After": "0"}),
                ok("重试成功。"),
            ],
        )
        self.assertEqual(len(Handler.requests), 2)
        self.assertEqual(output, "重试成功。\n")
        self.assertIn("429", stderr)

    def test_truncated_output_at_max_depth_keeps_raw_text(self):
        raw = "大家好今天聊聊人工智能怎么赚钱以及普通人能做什么"
        output, stderr = self.run_polish(raw, [ok("截断", "length")] * 20)
        self.assertEqual(output, raw + "\n")
        self.assertEqual(len(Handler.requests), 15)
        self.assertIn("最大递归深度", stderr)


if __name__ == "__main__":
    unittest.main()
