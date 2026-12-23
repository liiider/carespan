import argparse
import errno
import http.client
import json
import mimetypes
import os
import re
import shutil
import sqlite3
import traceback
import webbrowser
from contextlib import closing
from functools import partial
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

import care
import chat
import library
import model
import programs
from catalog import HERE, connect, j
from core import Fault, Scope, auth, day, integer, owner_for, require
from workspace import initialize, working_path

WEB = HERE / 'web'
LIMIT = 29 * 1024 * 1024


def home(s, _):
    data = {'role': 'doctor' if s.doctor else 'patient', 'today': day(), 'programs': programs.programs(s)}
    if s.doctor:
        data['threads'] = chat.list_threads(s, {})
    else:
        data.update(people=care.people(s, {}), enrollments=care.memberships(s), notices=care.notifications(s))
    return data


READ = {
    'home': home,
    'program': programs.get_program,
    'statistics': programs.statistics,
    'people': care.people,
    'person': care.person,
    'overview': care.overview,
    'task': lambda s, d: care.task_view(s.task(d.get('id'), False), s.doctor),
    'threads': chat.list_threads,
    'thread': chat.thread,
    'library': library.listing,
    'asset': library.detail,
}


WRITE = {
    'member-add': care.add_member,
    'member-remove': care.remove_member,
    'join': care.join,
    'end': care.end_care,
    'read-notices': lambda s, d: care.notifications(s, True),
    'dispatch': care.dispatch,
    'reextract': care.reextract,
    'submit': care.submission,
    'upload': care.attach,
    'program-save': programs.save_program,
    'program-state': programs.program_state,
    'metrics-save': programs.save_metrics,
    'asset-save': library.save_asset,
    'asset-state': library.set_state,
    'asset-upload': library.upload,
    'trial': library.trial,
    'thread-create': chat.new_thread,
}


class Handler(BaseHTTPRequestHandler):
    server_version = 'DM-local'
    sys_version = ''
    protocol_version = 'HTTP/1.0'

    def log_message(self, *args):
        return

    def headers_out(self, status, size, kind, cookie=None, filename=None):
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' data: blob:; "
                         "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        if size is not None:
            self.send_header('Content-Length', str(size))
        if cookie:
            self.send_header('Set-Cookie', cookie)
        if filename:
            self.send_header('Content-Disposition', "attachment; filename*=UTF-8''" + quote(filename))
        self.end_headers()

    def send_json(self, result, status=200, cookie=None):
        body = j(result).encode()
        self.headers_out(status, len(body), 'application/json; charset=utf-8', cookie)
        self.wfile.write(body)

    def send_file(self, path_or_bytes, filename=None):
        with_file = isinstance(path_or_bytes, Path)
        size = path_or_bytes.stat().st_size if with_file else len(path_or_bytes)
        kind = 'application/octet-stream' if filename else mimetypes.guess_type(str(path_or_bytes))[0] or 'text/plain'
        self.headers_out(200, size, kind, filename=filename)
        if with_file:
            with path_or_bytes.open('rb') as f:
                shutil.copyfileobj(f, self.wfile)
        else:
            self.wfile.write(path_or_bytes)

    def emit(self, event, data):
        if self.gone:
            return
        try:
            if not self.streaming:
                self.headers_out(200, None, 'text/event-stream; charset=utf-8')
                self.streaming = True
            self.wfile.write(('event: ' + event + '\ndata: ' + j(data) + '\n\n').encode())
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            self.gone = True

    def request_data(self, url):
        if self.command == 'GET':
            return {k: v[0] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
        require(self.headers.get_content_type() == 'application/json', '请求格式须为 JSON', 415)
        size = integer(self.headers.get('Content-Length'), 1, LIMIT, '请求长度')
        try:
            d = json.loads(self.rfile.read(size))
        except (UnicodeError, ValueError):
            raise Fault('无法读取表单内容')
        require(isinstance(d, dict), '需要对象参数')
        return d

    def api(self, role, name, url):
        data = self.request_data(url)
        post = self.command == 'POST'
        cookie_name = f'demo_{self.server.server_port}_{role}'
        cookie = SimpleCookie(self.headers.get('Cookie', '')).get(cookie_name)
        token = cookie.value if cookie else ''
        path = f'Path=/api/{role}/; HttpOnly; SameSite=Strict'
        with closing(connect(self.server.db_path)) as c:
            if name in ('code', 'login'):
                require(post, '请提交登录表单', 405)
                with c:
                    c.execute('BEGIN IMMEDIATE')
                    result = auth(c, role, name, data)
                if name == 'code':
                    self.send_json(result)
                else:
                    self.send_json({'ok': True}, cookie=cookie_name+'='+result['token']+'; '+path)
                return
            owner = owner_for(c, role, token)
            s = Scope(c, owner)
            if name == 'model-settings':
                s.medical()
                if self.server.fixed_provider is not None:
                    require(not post, '此服务启动时已锁定模型，请使用常规演示入口修改设置', 409)
                    return self.send_json({'fixed': True, **public_model(self.server.provider)})
                if post:
                    return self.send_json(public_model(model.save_settings(data)))
                return self.send_json(model.settings())
            if name == 'logout':
                require(post, '请使用退出按钮', 405)
                with c:
                    c.execute('DELETE FROM sessions WHERE token=?', (token,))
                return self.send_json({'ok': True}, cookie=cookie_name+'=; Max-Age=0; '+path)
            if name == 'chat':
                require(post, '请提交提问', 405)
                cfg = self.server.provider
                return chat.respond(s, data, self.emit, engine=partial(model.complete, cfg=cfg),
                                    selector=partial(model.select_tools, cfg=cfg))
            if name in ('original', 'attachment'):
                require(not post, '下载请求无效', 405)
                filename, source = library.get_original(s, data) if name == 'original' else care.download(s, data.get('id'))
                return self.send_file(source, filename)
            methods = WRITE if post else READ
            require(name in methods, '没有这个操作', 404)
            with c:
                c.execute('BEGIN IMMEDIATE' if post else 'BEGIN')
                result = methods[name](s, data)
            if name == 'home':
                result['ai'] = public_model(self.server.provider)
            self.send_json(result)

    def process(self):
        self.gone = self.streaming = False
        try:
            host = self.headers.get('Host', '')
            require(host in (f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'),
                    '仅限本机访问', 403)
            if self.command == 'POST':
                require(self.headers.get('Origin', 'http://' + host) == 'http://' + host and
                        self.headers.get('Sec-Fetch-Site') != 'cross-site', '仅支持同源提交', 403)
            url = urlsplit(self.path)
            match = re.fullmatch(r'/api/(doctor|patient)/([a-z-]+)', url.path)
            if match:
                return self.api(*match.groups(), url)
            require(self.command == 'GET', '地址无效', 404)
            if url.path == '/local-status':
                return self.send_json(identity(self.server.db_path, self.server.provider))
            if url.path in ('/', '/doctor', '/patient', '/doctor/', '/patient/'):
                return self.send_file(WEB / 'index.html')
            path = WEB / url.path[1:]
            require(re.fullmatch(r'/[a-z0-9-]+\.(js|css|svg)', url.path) and path.is_file(), '资源不存在', 404)
            self.send_file(path)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Fault as e:
            self.error_out(e.reason, e.status)
        except sqlite3.IntegrityError:
            self.error_out('该操作与已有记录冲突，请刷新后重试', 409)
        except Exception:
            traceback.print_exc()
            self.error_out('本机服务处理失败，请重试', 500)

    def error_out(self, reason, status):
        if self.streaming:
            self.emit('error', {'error': reason})
        else:
            self.send_json({'error': reason}, status)

    do_GET = process
    do_POST = process


class Server(ThreadingHTTPServer):
    @property
    def provider(self):
        return self.fixed_provider or model.demo_configuration()


def make_server(path, port, provider=None):
    server = Server(('127.0.0.1', port), Handler)
    server.db_path = path
    server.fixed_provider = provider
    return server


def public_model(cfg):
    return {'provider': cfg.get('provider', 'local'), 'model': cfg['model']}


def identity(path, provider):
    return {'app': 'carespan', 'workspace': Path(path).stem, 'ai': public_model(provider)}


def same_server(path, port, provider=None):
    try:
        with closing(http.client.HTTPConnection('127.0.0.1', port, timeout=2)) as client:
            client.request('GET', '/local-status')
            res = client.getresponse()
            return res.status == 200 and json.loads(res.read(512)) == identity(path, provider or model.demo_configuration())
    except (OSError, http.client.HTTPException, ValueError):
        return False


def show_links(port, launch):
    base = 'http://127.0.0.1:' + str(port)
    for role in ('doctor', 'patient'):
        print(base + '/' + role, flush=True)
        if launch:
            webbrowser.open_new_tab(base + '/' + role)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description='随桥 CareSpan · 医患随访')
    parser.add_argument('--port', type=int, default=8876)
    parser.add_argument('--db', default='main', help='工作库名称。已存在则继续使用')
    parser.add_argument('--initial', choices=['empty', 'joined', 'pending', 'answered'], default='pending')
    parser.add_argument('--open', action='store_true')
    parser.add_argument('--local-model', action='store_true', help='仅使用已有局域网模型')
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error('请输入有效的本机端口')
    try:
        provider = model.configuration() if args.local_model else model.demo_configuration()
        path = initialize(working_path(args.db), args.initial)
        server = make_server(path, args.port, provider if args.local_model else None)
    except Fault as error:
        parser.error(error.reason)
    except OSError as error:
        if error.errno == errno.EADDRINUSE:
            if same_server(path, args.port, provider):
                print('随桥已经运行，继续使用同一工作库。')
                show_links(args.port, args.open)
                return
            parser.error(f'端口 {args.port} 已被占用，请用 --port 指定其他端口')
        raise
    with server:
        print('随桥 CareSpan · 仅限虚构数据 · Ctrl+C 退出', path, flush=True)
        print('问答服务', provider.get('provider', 'local'), provider['model'], flush=True)
        show_links(server.server_port, args.open)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
