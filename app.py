import argparse
import errno
import http.client
import json
import mimetypes
import os
import re
import shutil
import sqlite3
import sys
import threading
import time
import webbrowser
from collections import OrderedDict, deque
from contextlib import closing, contextmanager
from functools import partial
from html import escape
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

import budgets
import care
import chat
import course
import comparison
import drafts
import extraction
import reuse
import memory
import proposals
import portfolio
import consulting
import followup
import inbox
import library
import bookcase
import parse_jobs
import knowledge
import gateway
import model
import model_store
import programs
import workload
import wiki
from catalog import HERE, connect, j
from core import Fault, Scope, auth, day, integer, owner_for, require, stamp, text
from workspace import initialize, working_path

WEB = HERE / 'web'
LIMIT = 29 * 1024 * 1024


def home(s, _):
    data = {'role': 'doctor' if s.doctor else 'patient', 'today': day(), 'programs': programs.programs(s)}
    if s.doctor:
        data['doctor'] = care.profile(s.db)
        data['reminder_hours'] = workload.reminder_hours(s)
        data['threads'] = chat.list_threads(s, {})
    else:
        data.update(people=care.people(s, {}), enrollments=care.memberships(s), notices=care.notifications(s))
    return data


READ = {
    'home': home,
    'invites': care.invites,
    'workbench': care.workbench,
    'program': programs.get_program,
    'statistics': programs.statistics,
    'people': care.people,
    'person': care.person,
    'overview': care.overview,
    'task': care.task_detail,
    'recipients': followup.recipients,
    'received-reports': followup.received_reports,
    'monitor-fields': course.monitor_fields,
    'stage-material': care.stage_material,
    'case-brief': drafts.brief,
    'draft-list': drafts.listing,
    'draft-detail': drafts.detail,
    'compare-list': comparison.listing,
    'compare-detail': comparison.detail,
    'todo': inbox.detail,
    'threads': chat.list_threads,
    'thread': chat.thread,
    'library': library.listing,
    'asset': library.detail,
    'file-history': bookcase.history,
    'wiki': wiki.board,
    'proposals': proposals.pending,
    'wiki-history': wiki.history,
    'knowledge': knowledge.listing,
    'knowledge-detail': knowledge.detail,
}


WRITE = {
    'doctor-profile': care.save_profile,
    'reminder-settings': workload.configure,
    'invite-create': care.invite_create,
    'invite-review': care.invite_review,
    'invite-revoke': care.invite_revoke,
    'binding-revoke': care.binding_revoke,
    'member-add': care.add_member,
    'member-remove': care.remove_member,
    'join': care.join,
    'end': care.end_care,
    'read-notices': lambda s, d: care.notifications(s, True),
    'dispatch': care.dispatch,
    'followup-create': followup.create,
    'followup-supplement': partial(followup.create, supplement=True),
    'link-reissue': followup.reissue,
    'link-mark': followup.change_link,
    'link-revoke': partial(followup.change_link, revoke=True),
    'todo-act': inbox.act,
    'course-note': care.confirm_note,
    'course-stage': care.confirm_stage,
    'reading-review': course.review,
    'draft-edit': drafts.edit,
    'draft-discard': drafts.discard,
    'reuse-preview': reuse.preview,
    'reuse-save': reuse.save,
    'memory-save': memory.save,
    'proposal-review': proposals.review,
    'file-import': portfolio.receive,
    'compare-review': comparison.review,
    'draft-apply': drafts.apply,
    'candidate-review': extraction.review,
    'reextract': care.reextract,
    'submit': care.submission,
    'upload': care.attach,
    'program-save': programs.save_program,
    'program-state': programs.program_state,
    'metrics-save': programs.save_metrics,
    'asset-save': library.save_asset,
    'asset-state': library.set_state,
    'asset-upload': library.upload,
    'file-supplement': library.supplement,
    'knowledge-preview': knowledge.preview,
    'knowledge-save': knowledge.save,
    'knowledge-disable': knowledge.disable,
    'wiki-review': wiki.review,
    'wiki-rename': wiki.rename,
    'trial': library.trial,
    'thread-create': chat.new_thread,
}


PATIENT_STATIC = frozenset('/' + name for name in (
    'entry.js', 'entry.css', 'base.css', 'patient-forms.js', 'common.js', 'icons.js', 'consult.js', 'handoff.js'))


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
            for value in cookie if isinstance(cookie, list) else [cookie]:
                self.send_header('Set-Cookie', value)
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

    def request_data(self, url, limit=LIMIT):
        if self.command == 'GET':
            return {k: v[0] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
        require(self.headers.get_content_type() == 'application/json', '请求格式须为 JSON', 415)
        size = integer(self.headers.get('Content-Length'), 1, limit, '请求长度')
        try:
            d = json.loads(self.rfile.read(size))
        except (UnicodeError, ValueError):
            raise Fault('无法读取表单内容')
        require(isinstance(d, dict), '需要对象参数')
        return d

    def patient_page(self, template):
        with closing(connect(self.server.db_path)) as c:
            doctor = care.profile(c)
        html = (WEB / template).read_text(encoding='utf-8')
        content = html.replace('{{doctor_name}}', escape(doctor['doctor_name'])).encode()
        self.headers_out(200, len(content), 'text/html; charset=utf-8')
        self.wfile.write(content)

    def cookie(self, name):
        item = SimpleCookie(self.headers.get('Cookie', '')).get(name)
        return item.value if item else ''

    def binding_cookie(self, token, lifetime):
        age = '' if lifetime is None else f'; Max-Age={lifetime}'
        return f'device_binding_{self.server.server_port}={token}; HttpOnly; SameSite=Lax; Path=/{age}'

    def public_api(self, name, url):
        post = self.command == 'POST'
        if (name, post) in (('task', False), ('task-upload', True), ('task-submit', True), ('task-receipt', True)):
            data = self.request_data(url, LIMIT if name == 'task-upload' else 65536)
            with closing(connect(self.server.db_path)) as c, c:
                c.execute('BEGIN IMMEDIATE' if post else 'BEGIN')
                result = followup.public_task(c, name, data, self.cookie(f'device_binding_{self.server.server_port}'))
            return self.send_json(result)
        require((name, post) in (('invite', False), ('invite-submit', True), ('invite-claim', True)),
                '地址无效', 404)
        data = self.request_data(url, 8192)
        token = care.invite_token(data)
        key = f'invite_{self.server.server_port}_{care.digest(token)[:16]}'
        attrs = '; HttpOnly; SameSite=Lax; Path=/api/public/'
        cookie = None
        with closing(connect(self.server.db_path)) as c, c:
            c.execute('BEGIN IMMEDIATE' if post else 'BEGIN')
            item = care.public_invite(c, token, self.cookie(key))
            if not post:
                result = care.public_status(c, item)
            elif name == 'invite-submit':
                result, receipt = care.invite_submit(c, item, data)
                cookie = key + '=' + receipt + attrs + '; Max-Age=86400'
            else:
                device, lifetime = care.invite_claim(c, item)
                cookie = [self.binding_cookie(device, lifetime), key + '=' + attrs + '; Max-Age=0']
                result = {'state': 'approved', 'consult': '/consult'}
        self.send_json(result, cookie=cookie)

    @budgets.timed(budgets.CONSULT)
    def consult_api(self, name, url):
        post = self.command == 'POST'
        token = self.cookie(f'device_binding_{self.server.server_port}')
        require(token, care.UNBOUND, 401)
        data = self.request_data(url, LIMIT if name == 'upload' else 65536)
        cookie = None
        with closing(connect(self.server.db_path)) as c:
            with c:
                c.execute('BEGIN IMMEDIATE')
                device = care.binding(c, token)
                require((name, post) in (('session', False), ('unbind', True), ('chat', True), ('exit', True),
                                        ('upload', True), ('handoff', True), ('handoff-receipt', True)),
                        '地址无效', 404)
                bid = device['id']
                c.execute('UPDATE device_binding SET last_seen=? WHERE id=?', (stamp(), bid))
                c.execute('DELETE FROM staged_file WHERE expires<=?', (stamp(),))
                if name == 'session':
                    result = care.consult_session(c, device, data.get('eid'))
                elif name == 'unbind':
                    c.execute('UPDATE device_binding SET revoked=? WHERE id=?', (stamp(), bid))
                    c.execute('DELETE FROM staged_file WHERE member=?', (device['member'],))
                    cookie = self.binding_cookie('', 0)
                    result = {'ok': True}
                else:
                    eid = integer(data.get('eid'))
                    scope = Scope(c, None, bound_member=device['member'])
                    scope.enrollment(eid)
                    default = None if name in ('upload', 'handoff', 'handoff-receipt') else 'current'
                    key = (bid, eid, text(data.get('round', default), '会话', 64))
                    if name == 'chat':
                        question = text(data.get('content'), '问题', 4000)
                        history = self.server.round_history(key)
                        result, prepared = consulting.prepare(scope, eid, question, history)
                        if not prepared:
                            self.server.remember_round(key, history, question, result['answer'], carry=False)
                    else:
                        result = followup.consultation(c, key, device['member'], name, data)
                        if name == 'exit':
                            self.server.round_history(key, clear=True)
            if name == 'unbind':
                self.server.purge_inactive(c)
            if name == 'chat' and prepared:
                # 推理不占用数据库写锁。回答返回前再次检查换绑、撤销和结案。
                result = consulting.reply(prepared, self.server.provider)
                with c:
                    c.execute('BEGIN')
                    care.binding(c, token)
                    consulting.recheck(scope, eid, question, history, prepared)
                    self.server.remember_round(key, history, question, result['answer'],
                                               carry=not prepared[1] and not result.get('record') and not result.get('transfer'))
        self.send_json(result, cookie=cookie)

    def api(self, role, name, url):
        data = self.request_data(url)
        post = self.command == 'POST'
        cookie_name = f'demo_{self.server.server_port}_{role}'
        token = self.cookie(cookie_name)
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
            s = Scope(c, owner, legacy_qa=self.server.legacy_qa, session_owner=partial(owner_for, c, role, token))
            if name in ('case-draft', 'extract-readings', 'compare-create'):
                s.medical()
                require(post, '请提交起草请求', 405)
                key = text(data.get('request_id'), '请求编号', 80)
                with self.server.inference_locks[hash(key) % len(self.server.inference_locks)]:
                    s.revalidate()
                    action = {'case-draft': drafts.create, 'extract-readings': extraction.extract,
                              'compare-create': comparison.create}[name]
                    result = action(s, data, self.server.provider)
                return self.send_json(result)
            if name == 'model-settings':
                s.medical()
                if self.server.fixed_provider is not None:
                    require(not post, '模型配置已锁定', 409)
                    return self.send_json({'fixed': True, 'deployment_mode': self.server.deployment_mode, **public_model(self.server.provider)})
                if post:
                    return self.send_json(public_model(model.save_settings(data, self.server.db_path, self.server.deployment_mode)))
                config = model.settings(self.server.db_path, self.server.deployment_mode)
                config['enabled'] = self.server.provider['provider'] != 'disabled'
                return self.send_json(config)
            if name == 'logout':
                require(post, '请使用退出按钮', 405)
                with c:
                    c.execute('DELETE FROM sessions WHERE token=?', (token,))
                return self.send_json({'ok': True}, cookie=cookie_name+'=; Max-Age=0; '+path)
            if name == 'chat':
                require(post, '请提交提问', 405)
                cfg = self.server.provider
                return chat.respond(s, data, self.emit, engine=partial(
                                    gateway.answer, cfg=cfg, allow_records=s.doctor and not self.server.legacy_qa),
                                    selector=partial(gateway.select, cfg=cfg))
            if name == 'file-query':
                require(post, '请提交问题', 405)
                return self.send_json(bookcase.ask(s, data, self.server.provider))
            if name == 'memory-suggest':
                require(post, '请提交改稿', 405)
                return self.send_json(memory.suggest(s, data, self.server.provider))
            if name == 'wiki-suggest':
                s.medical()
                require(post, '请提交待核对的资料', 405)
                return self.send_json(wiki.proposal(s, data, self.server.provider))
            if name == 'file-export':
                require(not post, '下载请求无效', 405)
                with c:
                    c.execute('BEGIN')
                    archive = bookcase.export(s, data)
                return self.send_file(archive, '随桥知识库.zip')
            if name in ('original', 'attachment'):
                require(not post, '下载请求无效', 405)
                filename, source = library.get_original(s, data) if name == 'original' else care.download(s, data.get('id'))
                if name == 'attachment' and data.get('preview') == '1':
                    s.medical()
                    kind = mimetypes.guess_type(filename)[0]
                    require(kind in ('image/jpeg', 'image/png', 'application/pdf'), '此格式不支持预览')
                    self.headers_out(200, len(source), kind)
                    return self.wfile.write(source)
                return self.send_file(source, filename)
            methods = WRITE if post else READ
            require(name in methods, '没有这个操作', 404)
            with c:
                c.execute('BEGIN IMMEDIATE' if post else 'BEGIN')
                result = methods[name](s, data)
            if name in ('asset-upload', 'asset-state') and result.get('state') == '排队中':
                self.server.parser.wake()
            if name in ('end', 'binding-revoke', 'invite-review', 'invite-revoke'):
                self.server.purge_inactive(c)
            if name == 'home':
                result['ai'] = public_model(self.server.provider)
                if s.doctor:
                    result['patient_port'] = self.server.patient_port
                    result['legacy_qa'] = self.server.legacy_qa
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
            entry = re.fullmatch(r'/api/(public|consult)/([a-z-]+)', url.path)
            patient_page = url.path == '/consult' or url.path.startswith(('/invite/', '/t/'))
            if self.server.patient_only:
                allowed = (url.path == '/consult' or url.path in PATIENT_STATIC
                           or re.fullmatch(r'/(?:invite|t)/[A-Za-z0-9_-]{43}', url.path))
                require(entry or (allowed and self.command == 'GET'), '地址无效', 404)
            elif self.server.patient_port:
                require(not entry and not patient_page, '请使用医生提供的患者入口', 404)
            if entry:
                self.server.limit_requests(self.client_address[0])
                if entry[1] == 'public':
                    return self.public_api(entry[2], url)
                return self.consult_api(entry[2], url)
            match = re.fullmatch(r'/api/(doctor|patient)/([a-z-]+)', url.path)
            if match:
                if match[1] == 'patient' and not self.server.legacy_qa:
                    raise Fault('此入口已停用，请联系医生。', 404)
                return self.api(*match.groups(), url)
            require(self.command == 'GET', '地址无效', 404)
            if patient_page:
                return self.patient_page('entry.html')
            if url.path == '/local-status':
                return self.send_json(identity(self.server.db_path, self.server.provider, self.server.legacy_qa,
                                               self.server.deployment_mode, self.server.patient_port))
            if url.path in ('/patient', '/patient/') and not self.server.legacy_qa:
                return self.patient_page('patient-entry.html')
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
            # 异常文本可能带有请求片段、文件路径或访问凭证。
            print('业务请求处理失败，未记录请求内容。', file=sys.stderr)
            self.error_out('操作失败，请重试', 500)

    def error_out(self, reason, status):
        if self.streaming:
            self.emit('error', {'error': reason})
        else:
            self.send_json({'error': reason}, status)

    do_GET = process
    do_POST = process


class Server(ThreadingHTTPServer):
    patient_only = False
    patient_port = None
    parser = None

    def serve_forever(self, poll_interval=0.5):
        if not self.patient_only:
            with closing(connect(self.db_path)) as c:
                if c.execute('SELECT 1 FROM kb_job WHERE finished IS NULL LIMIT 1').fetchone():
                    self.parser.wake()
        return super().serve_forever(poll_interval)

    def server_close(self):
        if self.parser:
            self.parser.stop()
        super().server_close()

    def handle_error(self, request, client_address):
        print('连接处理失败，未记录请求内容。', file=sys.stderr)

    @property
    def provider(self):
        try:
            if self.fixed_provider is not None:
                cfg = dict(self.fixed_provider, deployment_mode=self.deployment_mode, db_path=self.db_path)
                if 'endpoint' in cfg:
                    model.check_target(cfg.get('provider'), cfg['endpoint'], self.deployment_mode, 503)
                return cfg
            return model.demo_configuration(db_path=self.db_path, deployment_mode=self.deployment_mode)
        except Fault:
            return model.disabled(self.deployment_mode, '模型配置不可用')

    def round_history(self, key, clear=False):
        with self.guard:
            now = time.monotonic()
            while self.rounds and next(iter(self.rounds.values()))[0] < now - 1800:
                self.rounds.popitem(last=False)
            if clear:
                self.rounds.pop(key, None)
                return []
            if key not in self.rounds:
                self.rounds[key] = (now, [])
                if len(self.rounds) > 128:
                    self.rounds.popitem(last=False)
            return self.rounds[key][1]

    def remember_round(self, key, history, question, answer, *, carry):
        messages = history[-4:] + [{'who': 'user', 'content': question}]
        if carry:
            messages.append({'who': 'assistant', 'content': answer[:900], 'record_only': True})
        with self.guard:
            # 会话清空、换项目或有更新的一轮时，迟到的推理不能重新写回。
            saved = self.rounds.get(key)
            require(saved and saved[1] is history and saved[0] >= time.monotonic() - 1800,
                    '本轮咨询已更新，请重新提问', 409)
            self.rounds[key] = (time.monotonic(), messages)
            self.rounds.move_to_end(key)

    def purge_inactive(self, c):
        with self.guard:
            keys = tuple(self.rounds)
        for key in keys:
            bid, eid, _ = key
            if not c.execute("""SELECT 1 FROM device_binding b JOIN enrollment e ON b.member=e.member
                                WHERE b.id=? AND e.id=? AND b.revoked IS NULL AND b.expires>?
                                AND e.state='在管'""", (bid, eid, stamp())).fetchone():
                self.round_history(key, clear=True)

    def limit_requests(self, ip):
        with self.guard:
            now = time.monotonic()
            window = self.attempts.setdefault(ip, deque())
            while window and window[0] <= now - 60:
                window.popleft()
            require(len(window) < 120, '请求过于频繁，请稍后重试', 429)
            window.append(now)


def check_mode(path, legacy_qa):
    if legacy_qa:
        path = Path(path)
        require(path.stem.startswith('qa-') and not path.is_symlink()
                and (not path.exists() or path.stat().st_nlink == 1),
                '旧版回归须使用独立的 qa- 工作库')


def make_server(path, port, provider=None, *, legacy_qa=False, deployment_mode='private'):
    check_mode(path, legacy_qa)
    require(deployment_mode in ('private', 'cloud'), '部署模式无效')
    server = Server(('127.0.0.1', port), Handler)
    server.legacy_qa = legacy_qa
    server.db_path = Path(path).resolve()
    server.parser = parse_jobs.Queue(server.db_path)
    server.deployment_mode = deployment_mode
    server.guard = threading.Lock()
    server.inference_locks = [threading.Lock() for _ in range(64)]
    server.rounds = OrderedDict()
    server.attempts = {}
    server.fixed_provider = provider
    return server


@contextmanager
def patient_site(service, port):
    """可选的患者专用回环端口。复用同一服务的入组、短期轮次与撤权处理。"""
    if port is None:
        yield None
        return
    require(not service.legacy_qa and not service.patient_only and service.patient_port is None,
            '独立患者入口只用于普通模式')
    with make_server(service.db_path, port, service.fixed_provider, deployment_mode=service.deployment_mode) as site:
        site.patient_only = True
        site.guard, site.rounds = service.guard, service.rounds
        service.patient_port = site.server_port
        worker = threading.Thread(target=site.serve_forever, kwargs={'poll_interval': 0.05})
        worker.start()
        try:
            yield site
        finally:
            site.shutdown()
            worker.join()
            service.patient_port = None


def public_model(cfg):
    return {'provider': cfg.get('provider', 'local'), 'model': cfg['model']}


def identity(path, provider, legacy_qa=False, deployment_mode='private', patient_port=None):
    data = {'app': 'carespan', 'workspace': Path(path).stem, 'ai': public_model(provider),
            'legacy_qa': legacy_qa, 'deployment_mode': deployment_mode}
    if patient_port:
        data['patient_port'] = patient_port
    return data


def same_server(path, port, provider=None, legacy_qa=False, deployment_mode='private', patient_port=None):
    try:
        with closing(http.client.HTTPConnection('127.0.0.1', port, timeout=2)) as client:
            client.request('GET', '/local-status')
            res = client.getresponse()
            return res.status == 200 and json.loads(res.read(512)) == identity(
                path, provider or model.demo_configuration(db_path=path, deployment_mode=deployment_mode),
                legacy_qa, deployment_mode, patient_port)
    except (OSError, http.client.HTTPException, ValueError):
        return False


def show_links(port, launch, legacy_qa=False):
    base = 'http://127.0.0.1:' + str(port)
    for role in (('doctor', 'patient') if legacy_qa else ('doctor',)):
        print(base + '/' + role, flush=True)
        if launch:
            webbrowser.open_new_tab(base + '/' + role)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description='随桥 CareSpan · 医患随访')
    parser.add_argument('--port', type=int, default=8976)
    parser.add_argument('--patient-port', type=int, help='另开仅供建档、任务和咨询的本机端口')
    parser.add_argument('--db', default='main', help='工作库名称。已存在则继续使用')
    parser.add_argument('--initial', choices=['blank', 'empty', 'joined', 'pending', 'answered'], default='pending',
                        help='blank 不导入示例方案或扩展资料，适合从零查阅知识')
    parser.add_argument('--open', action='store_true')
    parser.add_argument('--legacy-qa', action='store_true', help='仅在独立 qa- 工作库中启用旧患者端回归')
    parser.add_argument('--deployment-mode', choices=['private', 'cloud'], default='private')
    parser.add_argument('--local-model', action='store_true', help='仅使用已有局域网模型')
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error('请输入有效的本机端口')
    if args.patient_port is not None and (args.legacy_qa or not 0 <= args.patient_port <= 65535
                                         or args.port and args.patient_port == args.port):
        parser.error('普通模式可使用不同的本机患者端口')
    try:
        path = working_path(args.db)
        check_mode(path, args.legacy_qa)
        provider = None
        if args.local_model:
            try:
                path_cfg = model_store.config_file(path).with_name('local-model.json')
                require(model_store.contents(path_cfg), '尚未配置内网模型')
                provider = model.configuration(path_cfg)
            except Fault:
                provider = model.disabled(args.deployment_mode, '内网模型配置不可用')
        initialize(path, args.initial)
        server = make_server(path, args.port, provider, legacy_qa=args.legacy_qa,
                             deployment_mode=args.deployment_mode)
    except Fault as error:
        parser.error(error.reason)
    except OSError as error:
        if error.errno == errno.EADDRINUSE:
            if same_server(path, args.port, provider, args.legacy_qa, args.deployment_mode, args.patient_port):
                print('随桥已经运行，继续使用同一工作库。')
                show_links(args.port, args.open, args.legacy_qa)
                return
            parser.error(f'端口 {args.port} 已被占用，请用 --port 指定其他端口')
        raise
    try:
        with server, patient_site(server, args.patient_port) as site:
            print('随桥 CareSpan · 仅限虚构数据 · Ctrl+C 退出', path, flush=True)
            provider = server.provider
            print('问答服务', provider.get('provider', 'local'), provider['model'], flush=True)
            show_links(server.server_port, args.open, args.legacy_qa)
            if site:
                print(f'患者固定入口 http://127.0.0.1:{site.server_port}/consult', flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as error:
        if error.errno == errno.EADDRINUSE:
            parser.error('患者端口已被占用，请用 --patient-port 指定其他本机端口')
        raise


if __name__ == '__main__':
    main()
