import argparse
import errno
import http.client
import json
import mimetypes
import os
import re
import shutil
import secrets
import tempfile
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

import briefing
import demo_seed
import dossier
import core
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


@contextmanager
def care_transaction(c, write, *, notify=True):
    """业务变更和版本标记一起提交。两端共用工作库，回滚不会唤醒其他页面。"""
    with c:
        c.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        before = c.total_changes
        yield
        if write and notify and c.total_changes != before:
            c.execute("INSERT OR REPLACE INTO meta VALUES('care_revision',hex(randomblob(12)))")


def care_revision(s, _):
    s.medical()
    row = s.db.execute("SELECT value FROM meta WHERE key='care_revision'").fetchone()
    return row[0] if row else ''


def home(s, _):
    data = {'role': 'doctor' if s.doctor else 'patient', 'today': day(), 'programs': programs.programs(s)}
    mode = getattr(s, 'deployment_mode', 'private')
    data.update(deployment_mode=mode, demo_cloud=mode=='demo_cloud')
    if s.doctor:
        data['specialty'] = dossier.specialty_for(s.db)
        data['specialties'] = list(getattr(s,'specialties',()))
        data['metric_group'] = dossier.SPECIALTIES.get(data['specialty'],{}).get('group','')
        data['care_revision'] = care_revision(s, {})
        data['doctor'] = care.profile(s.db)
        data['reminder_hours'] = workload.reminder_hours(s)
        data['threads'] = chat.list_threads(s, {})
    else:
        data.update(people=care.people(s, {}), enrollments=care.memberships(s), notices=care.notifications(s))
    return data


WORK_READ = {'today': briefing.today, 'case-workspace': briefing.case_workspace,
             'artifact': briefing.artifact, 'delegations': briefing.delegations}
WORK_WRITE = {'workspace-run': briefing.workspace_run, 'extract-run': briefing.extract_attachment,
              'extract-confirm': briefing.confirm, 'demo-reset': demo_seed.reset}

def cohort(s, d):
    s.medical()
    specialty = dossier.specialty_for(s.db)
    filters = dossier.SPECIALTIES.get(specialty,{}).get('cohort_filters',[])
    people = care.people(s,d)
    by_member = {m['id']: m for m in people}
    for patient in people:
        patient['cohort_tags'] = []
    if filters:
        for eid, member in s.db.execute("SELECT id,member FROM enrollment WHERE state='在管' ORDER BY id DESC"):
            if member in by_member:
                by_member[member]['cohort_tags'].extend(dossier.cohort_tags(s.db,eid,specialty))
    return dict(cohort_filters=[dict(key=r['key'],label=r['label']) for r in filters],people=people)


def guidance_send(s, d):
    s.medical()
    request = dict(eid=d.get('eid'),kind='instruction',title=d.get('title'),due=d.get('due'),
                   body=d.get('content'),allow_upload=d.get('allow_upload',False),
                   upload_hint=dossier.OUTPUTS['patient_guidance']['upload_hint'],
                   confirmed=d.get('confirmed',True))
    if 'reviewed_report' in d:
        request['reviewed_report'] = d['reviewed_report']
    result = followup.create(s,request,guidance=True)
    task = s.task(result['task'])
    return dict(result,url=result.get('link'),preview={k:task[k] for k in
                ('title','due','payload','allow_upload','upload_hint')})


READ = {
    **WORK_READ,
    'cohort': cohort,
    'home': home,
    'care-revision': care_revision,
    'invites': care.invites,
    'workbench': care.workbench,
    'program': programs.get_program,
    'statistics': programs.statistics,
    'people': care.people,
    'person': care.person,
    'case-timeline': inbox.case_timeline,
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
    **WORK_WRITE,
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
    'mdt-sheet': briefing.mdt_sheet,
    'guidance-draft': briefing.guidance_draft,
    'guidance-send': guidance_send,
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
        if kind.startswith('text/event-stream'):
            self.send_header('X-Accel-Buffering', 'no')
        if getattr(self,'visitor_cookie',None):
            self.send_header('Set-Cookie', self.visitor_cookie)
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
        if hasattr(self, 'parsed_body'):
            require(int(self.headers.get('Content-Length',0)) <= limit, '请求过大',413)
            return self.parsed_body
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
        if name == 'demo-upload':
            data = self.request_data(url, LIMIT)
            require(post and self.server.deployment_mode == 'demo_cloud', '地址无效', 404)
            with closing(connect(self.server.db_path)) as c, care_transaction(c, True):
                scope = Scope(c, 'doctor')
                scope.deployment_mode = self.server.deployment_mode
                pending = demo_seed.upload(scope, data)
            if self.server.provider['provider'] == 'openai':
                self.server.after_upload([pending])
            return self.send_json({'ok': True})
        if name == 'submit':
            name = 'task-submit'
        if (name, post) in (('task', False), ('task-upload', True), ('task-submit', True), ('task-receipt', True)):
            data = self.request_data(url, LIMIT if name == 'task-upload' else 65536)
            with closing(connect(self.server.db_path)) as c:
                with care_transaction(c, post, notify=name == 'task-submit'):
                    marker = self.server.upload_marker(c, name)
                    result = followup.public_task(c, name, data, self.cookie(f'device_binding_{self.server.server_port}'))
                    pending = self.server.uploaded(c, marker)
                self.server.after_upload(pending)
            return self.send_json(result)
        require((name, post) in (('invite', False), ('invite-submit', True), ('invite-claim', True)),
                '地址无效', 404)
        data = self.request_data(url, 8192)
        token = care.invite_token(data)
        key = f'invite_{self.server.server_port}_{care.digest(token)[:16]}'
        attrs = '; HttpOnly; SameSite=Lax; Path=/api/public/'
        cookie = None
        with closing(connect(self.server.db_path)) as c, care_transaction(c, post):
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
            # 前台回查只读本机绑定可见的进度，不续期、不写入、不暴露工作库版本。
            watching = name == 'session' and not post and data.get('watch') == '1'
            with care_transaction(c, not watching, notify=name in ('handoff', 'unbind')):
                marker = self.server.upload_marker(c, name)
                device = care.binding(c, token)
                require((name, post) in (('session', False), ('unbind', True), ('chat', True), ('exit', True),
                                        ('upload', True), ('handoff', True), ('handoff-receipt', True)),
                        '地址无效', 404)
                bid = device['id']
                if not watching:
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
                pending = self.server.uploaded(c, marker)
            self.server.after_upload(pending)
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
        data = {} if self.command == 'DELETE' else self.request_data(url)
        post = self.command == 'POST'
        cookie_name = f'demo_{self.server.server_port}_{role}'
        token = self.cookie(cookie_name)
        path = ('Path=/api/' if role=='doctor' else f'Path=/api/{role}/') + '; HttpOnly; SameSite=Strict'
        choices = getattr(self.server,'specialties',{})
        # 另一个标签切换 Cookie 后，旧页不得向新库提交同号患者的操作。
        if choices and role=='doctor':
            expected = parse_qs(url.query).get('_workspace')
            if expected:
                data.pop('_workspace',None)
                selected = self.cookie(f'demo_{self.server.server_port}_specialty')
                require(expected==[selected if selected in choices else 'base'],'已切换科室，请重新打开工作台',401)
        if role=='doctor' and name=='switch-specialty':
            require(post and choices,'仅专科演示可切换',403)
            with closing(connect(self.server.db_path)) as current:
                owner_for(current,role,token)
        if choices and role=='doctor' and name in ('login','switch-specialty'):
            require(post,'请提交登录表单',405)
            target = data.get('specialty',data.get('user') if name=='login' else None)
            if name=='login' and 'specialty' not in data and target=='doctor':
                target = ''
            else:
                require(isinstance(target,str) and target in choices,'请选择科室')
            host = getattr(self.server,'host_server',self.server)
            with closing(connect(choices.get(target,host).db_path)) as db, db:
                result = core.create_session(db,core.DOCTOR) if target else auth(db,role,name,data)
            selector = f'demo_{host.server_port}_specialty={target}; Path=/; HttpOnly; SameSite=Lax'
            return self.send_json(dict(ok=True,specialty=target),cookie=[
                cookie_name+'='+result['token']+'; '+path,selector if target else selector+'; Max-Age=0'])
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
            s.deployment_mode = self.server.deployment_mode
            s.specialties = choices
            if name == 'metrics' or name.startswith('metrics/'):
                with care_transaction(c, self.command != 'GET'):
                    if self.command == 'DELETE':
                        result = dossier.delete_metric(s, name.split('/')[1])
                    else:
                        result = dossier.save_metric(s, data) if post else dossier.list_metrics(s)
                return self.send_json(result)
            if name in ('workspace-run','workspace-run-stream','extract-run'):
                stream = name == 'workspace-run-stream'
                s.medical()
                require(post, '请提交任务', 405)
                if stream:
                    self.emit('progress',dict(step='正在查阅患者病程…'))
                if s.deployment_mode == 'demo_cloud':
                    if name != 'extract-run' and data.get('mode') == 'visit_brief':
                        self.server.wait_for_reports(integer(data.get('eid')))
                        s.revalidate()
                    s.demo_provider = self.server.provider
                if stream:
                    result = briefing.workspace_run(s,data,care_transaction,
                                emit=lambda step: self.emit('progress',dict(step=step)))
                    return self.emit('done',result)
                return self.send_json(WRITE[name](s,data,care_transaction))
            if name.startswith('attachment/'):
                require(not post, '下载请求无效',405)
                with care_transaction(c, False):
                    s.medical()
                    aid = integer(name.split('/')[1])
                    row = c.execute('SELECT eid FROM attachment WHERE id=?',(aid,)).fetchone()
                    require(row and row[0], '未找到原件',404)
                    a = briefing.original(s,row[0],aid)
                kind = mimetypes.guess_type(a['name'])[0]
                if kind not in ('image/jpeg','image/png','image/webp','application/pdf'):
                    return self.send_file(a['body'],a['name'])
                self.headers_out(200,len(a['body']),kind)
                return self.wfile.write(a['body'])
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
            if name in ('demo-upload-link', 'model-test'):
                s.medical()
                require(post and s.deployment_mode == 'demo_cloud', '仅线上体验可用', 403)
                if name == 'demo-upload-link':
                    with care_transaction(c, True, notify=False):
                        result = demo_seed.upload_link(s, data)
                    return self.send_json(result)
                require(self.server.fixed_provider is None, '模型配置已锁定', 409)
                with model_store.lock:
                    cfg = model.demo_candidate(data, self.server.config_path)
                return self.send_json(model.test_connection(cfg))
            if name == 'model-settings':
                s.medical()
                if self.server.fixed_provider is not None:
                    require(not post, '模型配置已锁定', 409)
                    if self.server.visitor:
                        return self.send_json(model.demo_readonly(self.server.provider))
                    return self.send_json({'fixed': True, 'deployment_mode': self.server.deployment_mode, **public_model(self.server.provider)})
                if post:
                    return self.send_json(public_model(model.save_settings(data, self.server.config_path, self.server.deployment_mode)))
                config = model.settings(self.server.config_path, self.server.deployment_mode)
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
            if name == 'case-export':
                require(self.command=='GET','下载请求无效',405)
                with care_transaction(c,False):
                    filename, archive = dossier.case_export(s,briefing.Sources(s,data.get('eid')))
                self.headers_out(200,len(archive),'application/zip',filename=filename)
                return self.wfile.write(archive)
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
            with care_transaction(c, post):
                result = methods[name](s, data)
            if name in ('asset-upload', 'asset-state') and result.get('state') == '排队中':
                self.server.parser.wake()
            if name in ('end', 'demo-reset', 'binding-revoke', 'invite-review', 'invite-revoke'):
                self.server.purge_inactive(c)
            if name == 'home':
                result['ai'] = public_model(self.server.provider)
                if s.doctor:
                    result.update(public_url=self.server.public_url, host=self.server.bind_host)
                    result['patient_port'] = self.server.patient_port
                    result['legacy_qa'] = self.server.legacy_qa
            self.send_json(result)

    def process(self):
        self.gone = self.streaming = False
        try:
            host = self.headers.get('Host', '')
            origin = 'http://' + host
            if self.server.public_url and host == urlsplit(self.server.public_url).netloc:
                origin = self.server.public_url
            else:
                allowed = {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}
                if self.server.bind_host != '127.0.0.1' and not self.server.public_url:
                    allowed.add(f'{self.connection.getsockname()[0]}:{self.server.server_port}')
                require(host in allowed,
                        '访问地址未配置', 403)
            if self.command in ('POST','DELETE'):
                require(self.headers.get('Origin', origin) == origin and
                        self.headers.get('Sec-Fetch-Site') != 'cross-site', '仅支持同源提交', 403)
            url = urlsplit(self.path)
            entry = re.fullmatch(r'/api/(public|consult)/([a-z-]+)', url.path)
            patient_page = url.path == '/consult' or url.path.startswith(('/invite/', '/t/'))
            demo_page = self.server.deployment_mode == 'demo_cloud' and re.fullmatch(
                r'/demo-upload/[A-Za-z0-9_-]{24}', url.path)
            patient_page = patient_page or demo_page
            if self.server.patient_only:
                allowed = (demo_page or url.path == '/consult' or url.path in PATIENT_STATIC
                           or re.fullmatch(r'/(?:invite|t)/[A-Za-z0-9_-]{43}', url.path))
                require(entry or (allowed and self.command == 'GET'), '地址无效', 404)
            elif self.server.patient_port:
                require(not entry and not patient_page, '请使用医生提供的患者入口', 404)
            if entry:
                self.server.limit_requests(self.client_address[0])
            if url.path=='/api/doctor/specialties' and self.command=='GET':
                return self.send_json(list(getattr(self.server,'specialties',{})))
            if getattr(self.server,'specialties',None):
                self.server = self.server.select_workspace(self,url,entry,patient_page)
            if self.server.sandbox and (url.path.startswith('/api/') or patient_page or
                                        url.path in ('/','/doctor','/doctor/')):
                self.server = self.server.sandbox.select(self,url,entry,patient_page)
            if self.command == 'DELETE':
                require(re.fullmatch(r'/api/doctor/metrics/[0-9]+', url.path), '地址无效', 404)
                return self.api('doctor', url.path[len('/api/doctor/'):], url)
            if entry:
                if entry[1] == 'public':
                    return self.public_api(entry[2], url)
                return self.consult_api(entry[2], url)
            short = url.path[5:] if url.path.startswith('/api/') else ''
            if short in WORK_READ or short in WORK_WRITE or short == 'home' or re.fullmatch(r'attachment/[0-9]+',short):
                return self.api('doctor',short,url)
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
                                               self.server.deployment_mode, self.server.patient_port,
                                               self.server.bind_host, self.server.public_url,
                                               bool(self.server.sandbox)))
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

        finally:
            if getattr(self.server,'visitor',False):
                self.server.sandbox.release(self.server)

    def error_out(self, reason, status):
        if self.streaming:
            self.emit('error', {'error': reason})
        else:
            self.send_json({'error': reason}, status)

    do_GET = process
    do_POST = process
    do_DELETE = process


class Runtime:
    visitor = False

    def setup_workspace(self,path):
        self.db_path = Path(path).resolve()
        self.config_path = self.db_path
        self.parser = parse_jobs.Queue(self.db_path)
        self.guard = threading.Lock()
        self.report_jobs = {}
        self.inference_locks = [threading.Lock() for _ in range(64)]
        self.rounds = OrderedDict()
        self.attempts = {}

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

    def upload_marker(self, c, name):
        if (self.deployment_mode=='demo_cloud' and name in ('task-submit','handoff')
                and os.getenv('CARESPAN_DEMO_AUTO_EXTRACT')=='1'):
            return c.execute('SELECT coalesce(max(id),0) FROM attachment').fetchone()[0]

    def uploaded(self, c, marker):
        if marker is not None:
            return c.execute('SELECT eid,id FROM attachment WHERE id>? ORDER BY id',(marker,)).fetchall()

    def wait_for_reports(self, eid):
        # 只等待点击更新时同一入组已在识别的图片，不持有数据库事务。
        with self.guard:
            events = list(self.report_jobs.get(eid, ()))
        deadline = time.monotonic() + 20
        for done in events:
            done.wait(max(0, deadline - time.monotonic()))

    def after_upload(self, pending):

        def worker():
            with closing(connect(self.db_path)) as db:
                scope = Scope(db, 'doctor')
                scope.deployment_mode = self.deployment_mode
                scope.demo_provider = self.provider
                for eid, aid in pending:
                    try:
                        briefing.extract_attachment(scope,dict(eid=eid,attachment_id=aid),care_transaction)
                    except (Fault, sqlite3.Error):
                        continue
        if not pending:
            return
        eids = {eid for eid, _ in pending}
        done = threading.Event()
        with self.guard:
            for eid in eids:
                self.report_jobs.setdefault(eid, set()).add(done)

        def run():
            try:
                worker()
            finally:
                with self.guard:
                    for eid in eids:
                        self.report_jobs[eid].discard(done)
                        if not self.report_jobs[eid]:
                            del self.report_jobs[eid]
                done.set()

        threading.Thread(target=run, daemon=True).start()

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


def mobile_query(kind,token):
    sql = {'demo':'SELECT 1 FROM meta WHERE key=?',
           'invite':'SELECT 1 FROM invite WHERE token_hash=?',
           'task':'SELECT 1 FROM task_link WHERE token_hash=?',
           'device':'SELECT 1 FROM device_binding WHERE token_hash=?'}[kind]
    key = ('demo-upload:' if kind=='demo' else '')+care.digest(token)
    return sql,key


def mobile_key(handler,url,entry,patient_page,port):
    mobile = None
    if entry or patient_page:
        if url.path=='/consult' or (entry and entry[1]=='consult'):
            mobile = ('device', handler.cookie(f'device_binding_{port}'))
        else:
            if entry:
                handler.parsed_body = handler.request_data(url)
                link = handler.parsed_body.get('token')
            else:
                link = url.path.split('/')[-1]
            kind = 'demo' if 'demo-upload' in url.path else 'invite' if 'invite' in url.path else 'task'
            mobile = (kind,link)
    return mobile


class SpecialtyWorkspace(Runtime):
    def __init__(self,host,path):
        self.host_server = host
        self.setup_workspace(path)
        self.config_path = host.db_path

    def __getattr__(self,key):
        return getattr(self.host_server,key)

    @property
    def provider(self):
        return self.host_server.provider


class Server(Runtime, ThreadingHTTPServer):
    def select_workspace(self,handler,url,entry,patient_page):
        mobile = mobile_key(handler,url,entry,patient_page,self.server_port)
        if mobile:
            kind,token = mobile
            if isinstance(token,str) and re.fullmatch(r'[A-Za-z0-9_-]{24,43}',token):
                sql,key = mobile_query(kind,token)
                for site in [self,*self.specialties.values()]:
                    with closing(sqlite3.connect(site.db_path.as_uri()+'?mode=ro',uri=True)) as db:
                        if db.execute(sql,(key,)).fetchone():
                            return site
            return self
        if url.path.startswith('/api/'):
            return self.specialties.get(handler.cookie(f'demo_{self.server_port}_specialty'),self)
        return self


    sandbox = None
    patient_only = False
    patient_port = None
    parser = None

    def serve_forever(self, poll_interval=0.5):
        if not self.patient_only:
            for site in [self,*self.specialties.values()]:
                with closing(connect(site.db_path)) as c:
                    if c.execute('SELECT 1 FROM kb_job WHERE finished IS NULL LIMIT 1').fetchone():
                        site.parser.wake()
        return super().serve_forever(poll_interval)

    def service_actions(self):
        super().service_actions()
        if self.sandbox:
            self.sandbox.cleanup()

    def server_close(self):
        if self.sandbox:
            self.sandbox.close()
        for site in getattr(self,'specialties',{}).values():
            site.parser.stop()
        if self.parser:
            self.parser.stop()
        super().server_close()

    def handle_error(self, request, client_address):
        print('连接处理失败，未记录请求内容。', file=sys.stderr)

class Visitor(Runtime):
    visitor = True
    legacy_qa = False
    patient_port = None
    deployment_mode = 'demo_cloud'
    fixed_provider = True  # 复用只读模型设置入口

    def __init__(self, pool, path):
        self.sandbox = pool
        host = pool.host
        self.server_port = host.server_port
        self.public_url, self.bind_host = host.public_url, host.bind_host
        self.active = 0
        self.setup_workspace(path)

    @property
    def provider(self):
        return self.sandbox.host.provider


class DemoSandbox:
    def __init__(self, host):
        self.host = host
        self.guard = threading.Lock()
        self.visitors = {}
        self.folder = host.db_path.parent / ('.'+host.db_path.stem+'-visitors')
        self.folder.mkdir(mode=0o700,exist_ok=True)
        self.next_cleanup = 0
        # 始终从全新虚构种子生成，绝不复制宿主的会话、上传或个人设置。
        with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
            seed = initialize(Path(tmp)/'demo-template.sqlite3','demo')
            check_deployment(seed,'demo_cloud',mount=True)
            with closing(connect(seed)) as db:
                db.execute('PRAGMA journal_mode=DELETE')
            seed.chmod(0o400)
            self.template = self.folder / seed.name
            seed.replace(self.template)
        self.cleanup()

    def paths(self):
        return [p for p in self.folder.glob('demo-s-*.sqlite3') if
                re.fullmatch(r'demo-s-[a-f0-9]{48}',p.stem) and not p.is_symlink() and p.is_file()]

    def cleanup(self):
        now = time.time()
        if now < self.next_cleanup:
            return
        with self.guard:
            self.next_cleanup = now+60
            for path in self.paths():
                visitor = self.visitors.get(path)
                if path.stat().st_mtime > now-86400 or (visitor and (visitor.active or visitor.report_jobs)):
                    continue
                if visitor:
                    visitor.parser.stop()
                    del self.visitors[path]
                for suffix in ('','-wal','-shm','-journal'):
                    Path(str(path)+suffix).unlink(missing_ok=True)

    def close(self):
        for visitor in list(self.visitors.values()):
            visitor.parser.stop()

    def release(self, visitor):
        with self.guard:
            visitor.active -= 1

    def mobile_path(self, kind, token):
        # 手机仅携带一次性链接或设备凭据。定位后仍由各业务接口校验权限、过期与消费状态。
        require(isinstance(token,str) and re.fullmatch(r'[A-Za-z0-9_-]{24,43}',token),'链接无效',410)
        sql,key = mobile_query(kind,token)
        for path in self.paths():
            if path.stat().st_mtime <= time.time()-86400:
                continue
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
                if db.execute(sql,(key,)).fetchone():
                    return path
        raise Fault('链接已失效或设备未绑定',410)

    def select(self, handler, url, entry, patient_page):
        cookie = f'visitor_{self.host.server_port}'
        token = handler.cookie(cookie)
        mobile = mobile_key(handler,url,entry,patient_page,self.host.server_port)
        with self.guard:
            if mobile:
                path = self.mobile_path(*mobile)
            else:
                path = self.folder/f'demo-s-{token}.sqlite3' if re.fullmatch('[a-f0-9]{48}',token) else None
                if not path or path.is_symlink() or not path.is_file() or path.stat().st_mtime<=time.time()-86400:
                    require(handler.command=='GET' and url.path in ('/','/doctor','/doctor/'),'请重新打开医生入口',401)
                    self.host.limit_requests(handler.client_address[0])
                    token = secrets.token_hex(24)
                    path = self.folder/f'demo-s-{token}.sqlite3'
                    with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
                        copy = Path(tmp)/'visitor.sqlite3'
                        shutil.copyfile(self.template,copy)
                        copy.chmod(0o600)
                        copy.replace(path)
                secure = '; Secure' if self.host.public_url.startswith('https://') else ''
                handler.visitor_cookie = f'{cookie}={token}; Path=/; Max-Age=86400; HttpOnly; SameSite=Lax{secure}'
            os.utime(path,None)
            if path not in self.visitors:
                self.visitors[path] = Visitor(self,path)
            visitor = self.visitors[path]
            visitor.active += 1
            return visitor


def check_mode(path, legacy_qa):
    if legacy_qa:
        path = Path(path)
        require(path.stem.startswith('qa-') and not path.is_symlink()
                and (not path.exists() or path.stat().st_nlink == 1),
                '旧版回归须使用独立的 qa- 工作库')


def check_deployment(path, mode, *, mount=False):
    path = Path(path)
    require(mode in ('private','cloud','demo_cloud'), '部署模式无效')
    if mode == 'demo_cloud':
        require(path.stem.startswith(('demo-', 'qa-')) and not path.is_symlink()
                and (not path.exists() or path.is_file() and path.stat().st_nlink==1),
                '演示模式须使用独立的 demo- 或 qa- 工作库')
    if mount and (mode=='demo_cloud' or path.is_file()):
        require(path.is_file(),'请先初始化演示工作库')
        with closing(connect(path)) as c, c:
            if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone():
                require(mode!='demo_cloud','请先初始化演示工作库')
                return
            marked = c.execute("SELECT 1 FROM meta WHERE key='demo_cloud' AND value='1'").fetchone()
            if mode == 'demo_cloud':
                if not marked:
                    c.execute("INSERT OR REPLACE INTO meta VALUES('demo_cloud','1')")
            else:
                require(not marked, '演示服务工作库不能挂入其他部署模式')


def make_server(path, port, provider=None, *, legacy_qa=False, deployment_mode='private',
                host='127.0.0.1', public_url='', demo_sandbox=False):
    require(not demo_sandbox or deployment_mode=='demo_cloud' and not legacy_qa,'独立访客库仅支持线上演示')
    require(deployment_mode == 'demo_cloud' or (host == '127.0.0.1' and not public_url),
            '仅线上体验支持指定外部访问地址')
    public_url = public_url.rstrip('/')
    if public_url:
        require(re.fullmatch(r'https?://[A-Za-z0-9.-]+(?::[0-9]{1,5})?', public_url)
                and 0 < int(urlsplit(public_url).netloc.partition(':')[2] or 80) <= 65535,
                '请填写完整的 HTTP 或 HTTPS 访问地址，不含路径')
    check_mode(path, legacy_qa)
    check_deployment(path, deployment_mode, mount=True)
    server = Server((host, port), Handler)
    server.public_url = public_url
    server.bind_host = host
    server.legacy_qa = legacy_qa
    server.setup_workspace(path)
    server.deployment_mode = deployment_mode
    server.fixed_provider = provider
    server.specialties = {}
    if demo_sandbox:
        server.sandbox = DemoSandbox(server)
    elif deployment_mode=='demo_cloud':
        with closing(connect(path)) as db:
            demo = db.execute("SELECT 1 FROM meta WHERE key='initial' AND value='demo'").fetchone()
        if demo:
            try:
                for key in dossier.SPECIALTIES:
                    target = server.db_path.with_suffix('.'+key+'.sqlite3')
                    check_deployment(target,deployment_mode)
                    initialize(target,'demo',key)
                    with closing(connect(target)) as db:
                        require(dossier.specialty_for(db)==key,'演示库科室不匹配')
                    check_deployment(target,deployment_mode,mount=True)
                    server.specialties[key] = SpecialtyWorkspace(server,target)
            except BaseException:
                server.server_close()
                raise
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
        site.report_jobs = service.report_jobs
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


def identity(path, provider, legacy_qa=False, deployment_mode='private', patient_port=None,
             host='127.0.0.1', public_url='', demo_sandbox=False):
    data = {'app': 'carespan', 'workspace': Path(path).stem, 'ai': public_model(provider),
            'legacy_qa': legacy_qa, 'deployment_mode': deployment_mode}
    if deployment_mode == 'demo_cloud':
        data.update(host=host, public_url=public_url.rstrip('/'))
    if demo_sandbox:
        data['demo_sandbox'] = True
    if patient_port:
        data['patient_port'] = patient_port
    return data


def same_server(path, port, provider=None, legacy_qa=False, deployment_mode='private', patient_port=None,
                host='127.0.0.1', public_url=''):
    try:
        with closing(http.client.HTTPConnection('127.0.0.1', port, timeout=2)) as client:
            client.request('GET', '/local-status')
            res = client.getresponse()
            return res.status == 200 and json.loads(res.read(512)) == identity(
                path, provider or model.demo_configuration(db_path=path, deployment_mode=deployment_mode),
                legacy_qa, deployment_mode, patient_port, host, public_url)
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
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--public-url', default='')
    parser.add_argument('--port', type=int, default=8976)
    parser.add_argument('--patient-port', type=int, help='另开仅供建档、任务和咨询的本机端口')
    parser.add_argument('--db', help='工作库名称。已存在则继续使用')
    parser.add_argument('--initial', choices=['demo', 'blank', 'empty', 'joined', 'pending', 'answered'], default='pending',
                        help='blank 不导入示例方案或扩展资料，适合从零查阅知识')
    parser.add_argument('--open', action='store_true')
    parser.add_argument('--legacy-qa', action='store_true', help='仅在独立 qa- 工作库中启用旧患者端回归')
    parser.add_argument('--deployment-mode', choices=['private', 'cloud', 'demo_cloud'], default='private')
    parser.add_argument('--local-model', action='store_true', help='仅使用已有局域网模型')
    parser.add_argument('--demo-sandbox',action='store_true',help='线上体验按浏览器分配独立演示库')
    args = parser.parse_args()
    if args.demo_sandbox and (args.deployment_mode!='demo_cloud' or args.patient_port is not None or args.legacy_qa):
        parser.error('--demo-sandbox 仅支持 demo_cloud 单端口演示')
    if not 0 <= args.port <= 65535:
        parser.error('请输入有效的本机端口')
    if args.patient_port is not None and (args.public_url or args.host != '127.0.0.1'):
        parser.error('公网或局域网演示请使用同一端口')
    if args.patient_port is not None and (args.legacy_qa or not 0 <= args.patient_port <= 65535
                                         or args.port and args.patient_port == args.port):
        parser.error('普通模式可使用不同的本机患者端口')
    try:
        default_db = 'demo-clinical' if args.initial=='demo' and args.deployment_mode=='demo_cloud' else 'main'
        path = working_path(default_db if args.db is None else args.db)
        check_mode(path, args.legacy_qa)
        check_deployment(path, args.deployment_mode)
        require(args.deployment_mode != 'demo_cloud' or not args.local_model,'演示模式不使用内网配置')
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
                             deployment_mode=args.deployment_mode, host=args.host, public_url=args.public_url, demo_sandbox=args.demo_sandbox)
    except Fault as error:
        parser.error(error.reason)
    except OSError as error:
        if error.errno == errno.EADDRINUSE:
            if not args.demo_sandbox and same_server(path, args.port, provider, args.legacy_qa, args.deployment_mode, args.patient_port,
                           args.host, args.public_url):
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
