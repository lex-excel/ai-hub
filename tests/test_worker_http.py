"""worker_http.py: OpenAI-совместимый исполнитель на моках HTTP (T-0151).

Сеть и настоящий `.env` не трогаются: `urlopen` подменяется фейком, ключ —
константа теста. Поэтому прогон не тратит деньги, не обращается к реальным провайдерам
и не может утечь секретом. Проверяются: успешный ответ, пустой ответ, отказ по
ключу и то, что ключ не попадает в stdout/stderr и в текст ошибки.
"""

import io
import json
import sys
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import worker_http  # noqa: E402

SECRET = "sk-test-должен-остаться-внутри-12345"
PROMPT = "Скажи «да» одним словом."


class FakeResponse:
    """Минимальный ответ urlopen: контекстный менеджер и read()."""

    def __init__(self, payload):
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        self.raw = raw

    def read(self):
        return self.raw

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


class FakeTransport:
    """Подмена urllib.request.urlopen: запоминает запрос, отдаёт заготовку."""

    def __init__(self, payload=None, error: Exception | None = None):
        self.payload = {} if payload is None else payload
        self.error = error
        self.requests = []

    def __call__(self, request, timeout=None):
        self.requests.append({"url": request.full_url, "headers": dict(request.header_items()),
                              "body": json.loads(request.data.decode("utf-8")),
                              "timeout": timeout})
        if self.error is not None:
            raise self.error
        return FakeResponse(self.payload)

    @property
    def last(self) -> dict:
        return self.requests[-1]


def http_error(code: int = 401, detail: str = '{"error":"invalid key"}') -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://example.invalid", code, "fail", {},
                                  io.BytesIO(detail.encode("utf-8")))


class EnvTests(unittest.TestCase):
    """Разбор .env: ключ нужен воркеру, но наружу не печатается."""

    def write_env(self, text: str) -> Path:
        import tempfile
        directory = tempfile.mkdtemp(prefix="worker-http-")
        path = Path(directory) / ".env"
        path.write_text(text, encoding="utf-8")
        self.addCleanup(lambda: (path.unlink(missing_ok=True), Path(directory).rmdir()))
        return path

    def test_parses_values_quotes_and_comments(self):
        path = self.write_env(
            "# комментарий\nPOLZA_API_KEY=\"" + SECRET + "\"\n\n"
            "export EXAMPLE_HOST=example.invalid\n"
            "ПУСТО\n"
        )
        env = worker_http.read_env(path)
        self.assertEqual(env["POLZA_API_KEY"], SECRET)
        self.assertEqual(env["EXAMPLE_HOST"], "example.invalid")
        self.assertNotIn("ПУСТО", env)

    def test_missing_file_is_worker_error(self):
        with self.assertRaises(worker_http.WorkerError):
            worker_http.read_env(Path("нет-такого-файла.env"))


class PolzaTests(unittest.TestCase):
    def call(self, payload=None, *, env=None, error=None, **kwargs):
        transport = FakeTransport(payload, error)
        with patch("urllib.request.urlopen", transport):
            result = worker_http.call_polza("openai/gpt-5.6-sol", PROMPT,
                                            {"POLZA_API_KEY": SECRET} if env is None else env,
                                            timeout=kwargs.pop("timeout", 60),
                                            max_tokens=kwargs.pop("max_tokens", 256))
        return result, transport

    def test_success_returns_text_and_usage(self):
        result, transport = self.call({
            "model": "openai/gpt-5.6-sol",
            "choices": [{"message": {"role": "assistant", "content": "да"}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 1},
        })
        self.assertEqual(result["provider"], "polza")
        self.assertEqual(result["text"], "да")
        self.assertEqual(result["model"], "openai/gpt-5.6-sol")
        self.assertEqual(result["confirmed_model"], "openai/gpt-5.6-sol")
        self.assertEqual(result["usage"]["prompt_tokens"], 5)

        request = transport.last
        self.assertEqual(request["url"], worker_http.POLZA_URL)
        self.assertEqual(request["body"]["model"], "openai/gpt-5.6-sol")
        self.assertEqual(request["body"]["messages"], [{"role": "user", "content": PROMPT}])
        self.assertEqual(request["body"]["max_tokens"], 256)
        self.assertEqual(request["timeout"], 60)
        self.assertEqual(request["headers"]["Authorization"], f"Bearer {SECRET}")

    def test_credential_shaped_reported_model_not_confirmed(self):
        token="sk-"+"E"*30
        result, _ = self.call({"model":token,"choices":[{"message":{"content":"synthetic"}}]})
        self.assertIsNone(result["confirmed_model"])
        self.assertNotIn(token,json.dumps(result))
    def test_content_parts_are_joined(self):
        result, _ = self.call({
            "choices": [{"message": {"content": [{"text": "первая"}, {"text": "вторая"}]}}],
        })
        self.assertEqual(result["text"], "первая\nвторая")
        self.assertIsNone(result["confirmed_model"])

    def test_empty_answer_is_error(self):
        with self.assertRaises(worker_http.WorkerError) as caught:
            self.call({"choices": [{"message": {"content": "   "}}]})
        self.assertIn("пустой ответ", str(caught.exception))

    def test_reasoning_only_answer_says_raise_tokens(self):
        with self.assertRaises(worker_http.WorkerError) as caught:
            self.call({"choices": [{"message": {"content": "", "reasoning": "думал"}}]})
        self.assertIn("reasoning", str(caught.exception))

    def test_no_key_is_error_without_network_call(self):
        transport = FakeTransport()
        with patch("urllib.request.urlopen", transport):
            with self.assertRaises(worker_http.WorkerError) as caught:
                worker_http.call_polza("openai/gpt-5.6-sol", PROMPT, {}, timeout=5,
                                       max_tokens=16)
        self.assertIn("POLZA_API_KEY", str(caught.exception))
        self.assertEqual(transport.requests, [])

    def test_provider_error_field_is_error(self):
        with self.assertRaises(worker_http.WorkerError) as caught:
            self.call({"error": {"message": "model not found"}})
        self.assertIn("провайдер", str(caught.exception))

    def test_http_error_keeps_status_and_hides_key(self):
        with self.assertRaises(worker_http.WorkerError) as caught:
            self.call(error=http_error(401))
        message = str(caught.exception)
        self.assertIn("HTTP 401", message)
        self.assertNotIn(SECRET, message)

    def test_network_error_is_wrapped(self):
        with self.assertRaises(worker_http.WorkerError) as caught:
            self.call(error=urllib.error.URLError("нет маршрута"))
        self.assertIn("сеть недоступна", str(caught.exception))

    def test_non_json_answer_is_error(self):
        with self.assertRaises(worker_http.WorkerError) as caught:
            self.call(b"<html>502</html>")
        self.assertIn("не JSON", str(caught.exception))

    def test_non_object_json_is_error(self):
        with self.assertRaises(worker_http.WorkerError) as caught:
            self.call([1, 2, 3])
        self.assertIn("не объект", str(caught.exception))


class MainTests(unittest.TestCase):
    """CLI: одна JSON-строка в stdout, код 0 — успех, 2 — ошибка."""

    def run_main(self, argv, prompt=PROMPT, transport=None, env=None):
        transport = transport or FakeTransport({"choices": [{"message": {"content": "да"}}],
                                                "model": "openai/gpt-5.6-sol"})
        out, err = io.StringIO(), io.StringIO()
        with patch("urllib.request.urlopen", transport), \
                patch("route.load_config", return_value={"approved_providers":["polza"]}), \
                patch("catalog._parse", return_value={"providers":{"polza":{"status":"active"}}}), \
                patch.object(worker_http, "read_env", return_value=env if env is not None
                             else {"POLZA_API_KEY": SECRET}), \
                patch.object(sys, "stdin", io.StringIO(prompt)), \
                redirect_stdout(out), redirect_stderr(err):
            code = worker_http.main(argv)
        return code, out.getvalue(), err.getvalue()


    def test_l1_provider_policy_checked_before_env_or_transport(self):
        import gate
        import route
        argv=["--level","L1","--provider","polza","--model","m"]
        for approved, status, allow in [
            ([], "active", False),
            (["polza"], "pending-verification", False),
            ("polza", "active", False),
            (["polza"], "active", False),  # explicit cloud deny
        ]:
            with patch("route.load_config",return_value={"approved_providers":approved}), \
                patch("catalog._parse",return_value={"providers":{"polza":{"status":status}}}), \
                patch.object(gate,"decide",return_value=(allow,"fixture")), \
                patch.object(worker_http,"read_env") as env, \
                patch("urllib.request.urlopen") as transport, \
                patch.object(sys,"stdin",io.StringIO("synthetic")), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(worker_http.main(argv),2)
                env.assert_not_called()
                transport.assert_not_called()
        with patch("route.load_config",side_effect=route.RoutesError("fixture")), \
            patch.object(worker_http,"read_env") as env, \
            patch("urllib.request.urlopen") as transport, \
            patch.object(sys,"stdin",io.StringIO("synthetic")), \
            redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(worker_http.main(argv),2)
            env.assert_not_called()
            transport.assert_not_called()

    def test_l0_does_not_expand_or_require_l1_approval(self):
        with patch("route.load_config") as route_config:
            worker_http.provider_preflight("L0", "polza")
            route_config.assert_not_called()

    def test_success_prints_one_json_line(self):
        code, out, err = self.run_main(["--level", "L1", "--provider", "polza", "--model", "openai/gpt-5.6-sol"])
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        payload = json.loads(out.strip())
        self.assertEqual(payload["text"], "да")
        self.assertEqual(payload["provider"], "polza")
        self.assertNotIn(SECRET, out)

    def test_failure_returns_2_and_explains_reason(self):
        code, out, err = self.run_main(["--level", "L1", "--provider", "polza", "--model", "m"],
                                       env={})
        self.assertEqual(code, 2)
        payload = json.loads(out.strip())
        self.assertIn("error", payload)
        self.assertIn("POLZA_API_KEY", payload["error"])
        self.assertIn("worker_http", err)
        self.assertNotIn(SECRET, out + err)

    def test_http_failure_does_not_leak_key_into_logs(self):
        transport = FakeTransport(error=http_error(403, '{"error":"forbidden"}'))
        code, out, err = self.run_main(["--level", "L1", "--provider", "polza", "--model", "m"], transport=transport)
        self.assertEqual(code, 2)
        self.assertIn("HTTP 403", json.loads(out.strip())["error"])
        self.assertNotIn(SECRET, out + err)

    def test_empty_prompt_is_rejected_before_network(self):
        transport = FakeTransport()
        code, out, _ = self.run_main(["--level", "L1", "--provider", "polza", "--model", "m"],
                                     prompt="   \n", transport=transport)
        self.assertEqual(code, 2)
        self.assertIn("пустой промпт", json.loads(out.strip())["error"])
        self.assertEqual(transport.requests, [])

if __name__ == "__main__":
    unittest.main()
