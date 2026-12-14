"""Run a real loopback server on an ephemeral port. No external service needed."""

import asyncio
import json
import socket
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

import uvicorn

from api import app
from predict import predict


def check(url):
    def call(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = Request(url + path, data, {"Content-Type": "application/json"})
        try:
            with build_opener(ProxyHandler({})).open(req, timeout=15) as response:
                return json.load(response)
        except HTTPError as exc:
            with exc:
                return exc.code

    assert call("/health") == {"status": "ok", "model_version": "v2"}
    assert "/predict" in call("/openapi.json")["paths"]
    pid = app.state.classifier.session.process.pid
    cases = [
        ("У меня взломали аккаунт, не могу войти!", "urgent"),
        ("С карты два раза списали деньги за покупку", "high"),
        ("Когда привезут мою посылку?", "normal"),
        ("Какие есть цвета?", "low"),
        ("!!!", "normal"),
    ]
    expected = []
    texts = []
    for text, level in cases:
        label, score = predict(text)
        result = {"label": label, "score": score, "model_version": "v2"}
        assert call("/predict", {"text": text}) == result
        assert call("/triage", {"text": text}) == {**result, "priority": level}
        expected.append(result)
        texts.append(text)

    assert call("/predict/batch", {"texts": texts}) == expected
    for invalid in ["", "  ", "x" * 4001, None, 123]:
        assert call("/predict", {"text": invalid}) == 422
    assert call("/predict", {"text": "test", "unknown": 1}) == 422
    for invalid in [[], ["a", ""], ["a"] * 129]:
        assert call("/predict/batch", {"texts": invalid}) == 422

    with ThreadPoolExecutor(max_workers=6) as pool:
        replies = pool.map(lambda s: call("/predict", {"text": s}), texts * 5)
        assert list(replies) == expected * 5
    assert pid == app.state.classifier.session.process.pid
    print("HTTP checks passed. 25 concurrent calls matched CLI in one MLcore process.")


async def main():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("Server startup failed")
                await asyncio.sleep(0.05)
            await asyncio.to_thread(check, url)
        finally:
            server.should_exit = True
            await task
    assert not app.state.classifier.session.ready
    print("Server and MLcore stopped.")


if __name__ == "__main__":
    asyncio.run(main())
