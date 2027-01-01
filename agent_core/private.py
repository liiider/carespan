"""复用随桥私有模型网关。只有调用方明确提供配置才会连接，子进程无权选端点。"""
import asyncio

import model

from .runtime import RunError


def private_chat(path, timeout=80):
    cfg = dict(model.configuration(path), deployment_mode='private')

    def request(messages, tools):
        spec = model.payload(cfg, messages)
        if tools:
            spec['tools'] = [dict(type='function', function=item) for item in tools]
        with model.connection(cfg, spec, timeout) as response:
            raw = response.read((1 << 20) + 1)
            if len(raw) > (1 << 20):
                raise RunError('模型响应超出限制')
            return raw.decode('utf-8')

    async def chat(messages, tools):
        return await asyncio.to_thread(request, messages, tools)

    return chat


def openai_demo_chat(cfg, timeout=18):
    """演示端点由宿主选定。保存独立 socket 引用，以便中断正在读取的响应。"""
    import http.client
    import json
    import socket
    import threading
    from urllib.parse import urlsplit

    key = model.demo_key(cfg)
    url = urlsplit(cfg['endpoint'])

    async def chat(messages, tools=(), *, response_format=None):
        stream = response_format is None
        spec = dict(model=cfg['model'], messages=messages, stream=stream)
        if stream:
            spec['stream_options'] = {'include_usage': True}
        else:
            spec['response_format'] = response_format
        if tools:
            spec['tools'] = [dict(type='function', function=t) for t in tools]
        cls = http.client.HTTPSConnection if url.scheme == 'https' else http.client.HTTPConnection
        client = cls(url.hostname, url.port, timeout=timeout)
        cancelled = threading.Event()
        sock = None

        def request():
            nonlocal sock
            try:
                client.connect()
                sock = client.sock
                client.auto_open = False
                if cancelled.is_set():
                    raise RunError('已取消')
                client.request('POST', url.path, json.dumps(spec).encode(),
                               {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key})
                with client.getresponse() as response:
                    if response.status != 200:
                        raise RunError('演示模型请求失败')
                    raw = response.read(1048577)
                    if len(raw) > 1048576:
                        raise RunError('演示模型响应过长')
                    return raw.decode()
            finally:
                client.close()

        try:
            return await asyncio.to_thread(request)
        except asyncio.CancelledError:
            cancelled.set()
            active = sock or client.sock
            if active:
                try:
                    active.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                active.close()
            client.close()
            raise

    return chat
