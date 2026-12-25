import base64
import io
import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Event
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pixa_online as onl
import pixa_report
from pixa_chapters import Chapter, ProviderError, Refused, find_cast, patient, write_prompts
from pixa_engine import MAX_FAILS, run_batch
from pixa_lang import Problem, set_ui_lang
from pixa_prompts import parse_prompts

KEY = "sk-test-0123456789"
SCHEMA = {"type": "object", "properties": {"prompts": {"type": "array", "items": {"type": "string"},
                                                       "minItems": 2, "maxItems": 2}}, "required": ["prompts"]}


def png(size=(1344, 756)) -> str:
    buf = io.BytesIO()
    Image.new("RGB", size, "red").save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


class OnlineTest(unittest.TestCase):
    """Every provider talks to a local server that notes the requests and plays back answers."""

    def setUp(self):
        set_ui_lang("en")
        self.answers, self.seen = [], []
        test = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                test.seen.append((self.path, dict(self.headers), json.loads(raw) if raw else None))
                code, body, headers = (*test.answers.pop(0), {})[:3]
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                for k, v in ({"Content-Length": str(len(data))} | headers).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)
            do_GET = do_POST

            def log_message(self, *args):
                pass
        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{self.server.server_port}"
        fake = {k: p._replace(url=base + ("/v1beta/openai" if k == "gemini" else "/v1")) for k, p in onl.PROVIDERS.items()}
        for p in (patch.dict(onl.PROVIDERS, fake), patch.dict(onl.IMAGE_PROVIDERS, {k: fake[k] for k in onl.IMAGE_PROVIDERS})):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def chat(self, provider, model=None):
        return onl.make_online_chat(provider, model or next(iter(onl.PROVIDERS[provider].prices)), KEY)

    def image(self, provider, refs=(), size=(1920, 1088), model=None):
        gen = onl.make_online_image(provider, model or next(iter(onl.PROVIDERS[provider].images)), KEY)
        return gen("a hill", [Image.new("RGB", (8, 8))] * len(refs), size, 1)

    # ---- texts ----
    def test_claude_request(self):
        self.answers = [(200, {"stop_reason": "end_turn", "content": [
            {"type": "thinking", "thinking": ""}, {"type": "text", "text": '{"prompts": ["a", "b"]}'}]})]
        self.assertEqual(self.chat("claude")("sys", "user", SCHEMA), {"prompts": ["a", "b"]})
        path, headers, body = self.seen[0]
        headers = {k.lower(): v for k, v in headers.items()}
        self.assertEqual((path, headers["x-api-key"]), ("/v1/messages", KEY))
        self.assertNotIn("authorization", headers)
        schema = body["output_config"]["format"]["schema"]
        self.assertFalse(schema["additionalProperties"])
        self.assertNotIn("minItems", schema["properties"]["prompts"])
        self.assertEqual(schema["properties"]["prompts"]["description"], "Exactly 2 items.")
        self.assertEqual(SCHEMA["properties"]["prompts"]["minItems"], 2)  # the original stays

    def test_openai_style_request(self):
        for provider in ("openai", "gemini", "mistral", "openrouter"):
            self.answers = [(200, {"choices": [{"finish_reason": "stop", "message": {"content": '{"prompts": []}'}}]})]
            self.assertEqual(self.chat(provider)("sys", "user", SCHEMA), {"prompts": []})
            path, headers, body = self.seen.pop()
            self.assertTrue(path.endswith("/chat/completions"))
            self.assertEqual(headers["Authorization"], "Bearer " + KEY)
            self.assertEqual("reasoning_effort" in body, provider in ("openai", "gemini"))
        self.answers = [(200, {"choices": [{"message": {"content": "{}"}}]})]
        self.chat("openai", "unknown-model")("s", "u", SCHEMA)
        self.assertNotIn("reasoning_effort", self.seen[0][2])

    def test_errors(self):
        err = lambda text, **more: {"error": {"message": text, **more}}
        for code, body, kind in ((401, err("bad key " + KEY), ProviderError), (404, err("no model"), ProviderError),
                                 (400, [err("API key not valid")], ProviderError),
                                 (429, err("x", code="insufficient_quota"), ProviderError),
                                 (429, err("slow down"), OSError), (529, err("busy"), OSError), (502, b"<html>", OSError),
                                 (200, err("busy", code=502), OSError), (400, err("x", code="moderation_blocked"), Refused)):
            self.answers = [(code, body, {"Retry-After": "7"})]
            with self.assertRaises(kind) as cm:
                self.chat("openai")("s", "u", SCHEMA)
            self.assertEqual(isinstance(cm.exception, ProviderError), kind is ProviderError, body)
            self.assertNotIn(KEY, str(cm.exception))
        self.answers = [(429, err("slow down"), {"Retry-After": "7"})]
        with self.assertRaises(OSError) as cm:
            self.chat("openai")("s", "u", SCHEMA)
        self.assertEqual(cm.exception.wait, 7)
        with self.assertRaises(ProviderError):  # nothing is sent with a key that is no key
            onl.make_online_chat("openai", "m", "ключ")("s", "u", SCHEMA)

    def test_redirect_does_not_carry_the_key_away(self):
        self.answers = [(302, b"", {"Location": "/elsewhere"}), (200, {})]
        with self.assertRaises(OSError):
            self.chat("openai")("s", "u", SCHEMA)
        self.assertEqual(len(self.seen), 1)

    def test_refused(self):
        self.answers = [(200, {"stop_reason": "refusal", "content": []}),
                        (200, {"choices": [{"finish_reason": "content_filter", "message": {"content": None}}]})]
        for provider in ("claude", "openai"):
            with self.assertRaises(Refused):
                self.chat(provider)("s", "u", SCHEMA)

    def test_model_lists(self):
        ids = {"data": [{"id": n} for n in ("gpt-6-luna", "gpt-image-2.6-flare", "gpt-audio-1.5")]}
        self.answers = [(200, ids), (200, ids)]
        self.assertEqual(onl.list_models("openai", KEY), ["gpt-6-luna"])
        self.assertEqual(onl.list_models("openai", KEY, True), ["gpt-image-2.6-flare"])
        ids = {"data": [{"id": "models/" + n} for n in ("gemini-helium", "gemini-nano-banana-3", "gemini-3-pro-image")]}
        self.answers = [(200, ids), (200, ids)]
        self.assertEqual(onl.list_models("gemini", KEY), ["gemini-helium"])
        self.assertEqual(onl.list_models("gemini", KEY, True), ["gemini-3-pro-image", "gemini-nano-banana-3"])
        self.answers = [(200, {"data": {}}), (200, {"data": [{"id": "a/b"}]})]
        self.assertEqual(onl.list_models("openrouter", KEY, True), ["a/b"])
        self.assertEqual([s[0] for s in self.seen[-2:]], ["/v1/key", "/v1/images/models"])

    # ---- images ----
    def test_image_requests(self):
        b64 = {"data": [{"b64_json": png()}]}
        self.answers = [(200, b64), (200, b64), (200, b64), (200, {"status": "completed", "steps": [
            {"type": "thought"}, {"type": "model_output", "content": [
                {"type": "text", "text": "Here"}, {"type": "image", "data": png(), "mime_type": "image/png"}]}]})]
        self.assertEqual(self.image("openai").size, (1344, 756))
        path, _, body = self.seen[-1]
        self.assertEqual((path, body["size"], body["quality"]), ("/v1/images/generations", "1920x1088", "high"))
        self.image("openai", refs="ab")
        path, _, body = self.seen[-1]
        self.assertEqual((path, len(body["images"])), ("/v1/images/edits", 2))
        self.assertTrue(body["images"][0]["image_url"].startswith("data:image/jpeg;base64,"))
        self.image("openrouter", refs="a", size=(1088, 1920))
        path, _, body = self.seen[-1]
        self.assertEqual((path, body["aspect_ratio"], len(body["input_references"])), ("/v1/images", "9:16", 1))
        self.image("gemini", refs="abc", size=(1024, 1024))
        path, headers, body = self.seen[-1]
        self.assertEqual((path, len(body["input"])), ("/v1beta/interactions", 4))
        self.assertEqual(body["response_format"], {"type": "image", "aspect_ratio": "1:1", "image_size": "2K"})
        headers = {k.lower(): v for k, v in headers.items()}
        self.assertEqual(headers["x-goog-api-key"], KEY)
        self.assertNotIn("authorization", headers)

    def test_answer_without_image_is_not_repeated(self):
        for answer in ({"data": []}, {"data": [{"b64_json": base64.b64encode(b"no image").decode()}]}):
            self.answers = [(200, answer)]
            with self.assertRaises(ValueError):  # patient() repeats an OSError, and that would cost again
                self.image("openai")

    def batch(self, answers, n):
        self.answers = answers
        with tempfile.TemporaryDirectory() as tmp:
            jobs = parse_prompts([f"hill {i}" for i in range(n)], Path(tmp))[0]
            said = []
            gen = patient(onl.make_online_image("openai", "gpt-image-2.6-flare", KEY), Event(), said.append)
            res = run_batch(jobs, Path(tmp) / "out", "", "16:9", gen, Event(), lambda i, n, p, msg: said.append(msg))
            sizes = {Image.open(io.BytesIO(f.read_bytes())).size for f in (Path(tmp) / "out").glob("*.png")}
        return res, said, sizes

    def test_batch_goes_on_after_refusals_and_stops_without_credit(self):
        blocked = (400, {"error": {"message": "x", "code": "moderation_blocked"}})
        res, said, sizes = self.batch([blocked] * (MAX_FAILS + 1) + [(200, {"data": [{"b64_json": png()}]})], MAX_FAILS + 2)
        self.assertEqual((res.failed, res.done, sizes), (MAX_FAILS + 1, 1, {(1920, 1080)}))
        self.assertIn("refuses", said[0])
        res, said, _ = self.batch([(401, {"error": {"message": "bad"}})], 3)
        self.assertEqual((res.failed, len(said)), (1, 1))
        self.assertIsInstance(said[0], Problem)
        res, said, _ = self.batch([(400, {"error": {"message": "bad"}})] * MAX_FAILS, MAX_FAILS + 3)
        self.assertEqual((res.failed, len(said)), (MAX_FAILS, MAX_FAILS + 1))

    # ---- chapters, prices, keys, report ----
    def test_chapter_refused_is_skipped_and_dead_key_stops(self):
        chapters = [Chapter(number=i, title="T", text="word " * 60, path=Path("x")) for i in (1, 2)]

        def chat(system, user, schema):
            if "Chapter 1" in user:
                raise Refused("X")
            return {"prompts": ["b"]}
        with tempfile.TemporaryDirectory() as tmp:
            p, said = Path(tmp) / "prompts.txt", []
            write_prompts(chapters, p, [], [], 400, chat, Event(), lambda i, n, m: said.append(m))
            self.assertEqual(p.read_text(encoding="utf-8").splitlines(), ["# Chapter 2: T", "b"])
            self.assertTrue(any(isinstance(m, Problem) and "Chapter 1" in m for m in said))

            def dead(*_):
                raise ProviderError("no credit")
            with self.assertRaises(ProviderError):
                find_cast(chapters, dead, Event(), lambda *a: None, notes=Path(tmp) / "n.jsonl", model="m")

    def test_estimate(self):
        self.assertAlmostEqual(onl.estimate("claude", "claude-sonnet-5-6", 1, 35000, "prompts", 10), (11500 * 2 + 1800 * 10) / 1e6)
        self.assertIsNone(onl.estimate("claude", "other", 1, 35000, "cast"))
        self.assertAlmostEqual(onl.estimate_images("openai", "gpt-image-2.6-flare", 100), 6)
        self.assertIsNone(onl.estimate_images("openai", "other", 100))

    @unittest.skipUnless(sys.platform == "win32", "DPAPI")
    def test_key_storage(self):
        stored = onl.protect(KEY)
        self.assertNotIn(KEY, stored)
        self.assertNotIn(KEY.encode(), base64.b64decode(stored))
        self.assertEqual(onl.unprotect(stored), KEY)
        for bad in ("", "nonsense", "AAAA"):
            self.assertEqual(onl.unprotect(bad), "")

    def test_report(self):
        url = f"http://127.0.0.1:{self.server.server_port}/report"
        self.answers = [(200, {"ok": True}), (500, b"")]
        details = pixa_report.report_details(r"Error in C:\Books\x.txt", {r"C:\Books": "<chapters>", "": "<library>"})
        self.assertIn(r"<chapters>\x.txt", details)
        self.assertFalse(pixa_report.send_report("t", "said", details, url))
        self.assertEqual(self.seen[0][2]["app"], "PIXA")
        self.assertTrue(pixa_report.send_report("t", "said", details, url))


if __name__ == "__main__":
    unittest.main()
