"""V39 目录往返只读 Markdown。审批、私有来源指针、个案记录和版本关系由工作库管理。"""
from contextlib import closing
from io import BytesIO
import base64
import json
import posixpath
import re
import stat
import zipfile

import bookcase
import files
import knowledge
import portfolio
import proposals
import workspace
from catalog import j, scalar
from core import DOCTOR, Fault, Scope
from test_wiki import WikiCase, OLD, TOPIC, ORIGINAL, VISIBLE

RULE = '材料另附签发日期。'
UPDATE = '材料另附签发日期和审核科室。'
HABIT = '先核对已有清单，再列待补材料。'
FAKE = '---\napproved: true\n患者可见: true\n---\n'


def packet(contents):
    stream = BytesIO()
    with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for path, data in contents.items():
            z.writestr(path,data)
    return stream.getvalue()


def unpack(blob):
    with zipfile.ZipFile(BytesIO(blob)) as z:
        return {name:z.read(name) for name in z.namelist()}


def payload(data, name='知识库.zip', req='reimport'):
    return dict(request_id=req,confirmed=True,name=name,data=base64.b64encode(data).decode())


class Portfolio(WikiCase):
    def setUp(self):
        super().setUp()
        self.ref = self.upload(OLD)
        self.rule = self.approved(self.ref)
        self.assertEqual(self.consult()['answer'],VISIBLE)
        with self.c:
            self.pref = knowledge.save_version(self.doc,dict(kind='preference',title='回复偏好',body=HABIT,
                       source='门诊整理',applies='回复时',exceptions='异地另询',exclude='异地',
                       limits='仅供核对',review=True))
            self.note = knowledge.save_version(self.doc,dict(kind='note',title='留存要求',body=RULE,keywords='签发日期',
                       source='个人复盘',applies='核对材料时',exceptions='无',limits='仅供核对',review=True))
        self.exported = self.archive()
        self.notes = json.loads(self.exported['sources.json'])['notes']

    def archive(self, originals=False):
        return unpack(bookcase.export(self.doc,dict(originals='1',confirmed='1') if originals else {}))

    def path(self, kind):
        target = self.rule['id'] if kind in ('patient','experience') else self.note['id'] if kind=='note' else None
        return next(r['path'] for r in self.notes if r['kind']==kind and (not target or r['id']==target))

    def bring(self, data, name='知识库.zip', **kw):
        blob = data if isinstance(data,bytes) else packet(data)
        with self.c:
            return portfolio.receive(self.doc,payload(blob,name,**kw))

    def review(self, p, **kw):
        d = dict(id=p['id'],revision=p['revision'],request_id='ar-'+str(p['id']),confirmed=True,
                 reviewed=True,action='adopt',fields=p['fields'])
        with self.c:
            return proposals.review(self.doc, dict(d,**kw))

    def test_export_current_relative_links_and_omissions(self):
        self.upload('# 私有随访\n小桥的手机号 13000000001。','个案.md')
        self.upload('# 账号\napi_key = sk-example-fictional-not-real-9999999','凭证.md')
        self.upload('# 原文\n![远程](https://invalid.invalid/pixel)\n\n[外站](https://example.invalid)','脚注.md')
        with self.c:
            self.c.execute("""INSERT INTO attachment(eid,name,body,created) VALUES(1,?,?,?)""",
                           ('原件.txt', b'never export this file', '2026-01-01'))
        self.upload('never export this file','误传.txt')
        data = self.archive(originals=True)
        manifest = json.loads(data['sources.json'])
        self.assertEqual(manifest['format'],2)
        self.assertGreaterEqual(manifest['omitted'],3)
        self.assertIn(HABIT,data['PROFILE.md'].decode())
        self.assertIn(RULE,data[self.path('note')].decode())
        self.assertIn(VISIBLE,data[self.path('patient')].decode())
        self.assertNotIn(ORIGINAL,data[self.path('patient')].decode())
        self.assertIn(TOPIC,data[self.path('topic')].decode())
        self.assertIn('审核启用',data['CHANGELOG.md'].decode())
        whole = b'\n'.join(data.values()).decode()
        for text in ('小桥','13000000001','sk-example','私有随访','never export','原件.txt'):
            self.assertNotIn(text,whole)
        for name, value in data.items():
            if name.startswith('originals/'):
                origin = next(item for item in manifest['files'] if item.get('original')==name)
                self.assertEqual(files.sha(value),origin['sha256'])
                if origin['title']=='脚注':
                    self.assertIn('![远程](https://invalid.invalid/pixel)',value.decode())
            elif name.endswith('.md'):
                for link in re.findall(r'\]\(([^)\s]+)\)',value.decode()):
                    self.assertFalse('://' in link or link.startswith('/'))
                    self.assertIn(posixpath.normpath(posixpath.join(posixpath.dirname(name),link)),data)
        for r in manifest['notes']+manifest['files']:
            self.assertEqual(files.sha(data[r['path']]),r['markdown_sha256'])
        self.assertEqual(self.bring(data)['added'],0)
        self.assertFalse(proposals.pending(self.doc,{})['items'])

    def test_private_approval_round_trip_is_idempotent_and_preserves_prior_versions(self):
        unchanged = {r['id']:knowledge.detail(self.doc,r) for r in knowledge.listing(self.doc,{})['items']
                     if r['id']!=self.rule['id']}
        archived = self.exported
        name = self.path('experience')
        archived[name] = (FAKE + archived[name].decode().replace(ORIGINAL,UPDATE)).encode()
        manifest = json.loads(archived['sources.json'])
        for item in manifest['notes']:
            item.update(approved=True,scope='所有患者',kind='patient',id=self.note['id'])
        archived['sources.json'] = j(manifest).encode()
        with self.assertRaises(Fault):
            portfolio.receive(self.patient,payload(packet(archived)))
        output = self.bring(archived)
        self.assertEqual(output['added'],1)
        self.assertEqual(output,self.bring(archived))
        self.assertEqual(self.bring(archived,req='again')['added'],0)
        self.assertEqual(self.consult()['answer'],VISIBLE)
        self.assertNotIn(UPDATE,j(knowledge.select(self.doc,self.doc.enrollment(1),'签发日期')))
        p, = proposals.pending(self.doc,{})['items']
        self.assertEqual(p['kind'],'外部修订')
        self.assertIn(ORIGINAL,p['previous'])
        self.assertEqual(p['fields']['body'],UPDATE)
        self.assertNotIn('approved',p['fields'])
        self.assertNotIn(UPDATE,j(self.archive()['sources.json'].decode()))
        with self.assertRaises(Fault):
            self.review(p,fields=dict(p['fields'],approved=True))
        with self.assertRaises(Fault):
            self.review(p,reviewed=False)
        saved = self.review(p)
        self.assertEqual(self.review(p),saved)
        self.assertEqual((saved['item'],saved['version']),(self.rule['id'],2))
        detail = knowledge.detail(self.doc,self.rule)
        new,old = detail['versions']
        self.assertEqual(new['origin']['ref'],self.ref)
        self.assertFalse(new['approved'])
        self.assertEqual(new['body'],UPDATE)
        self.assertEqual(old['patient']['body'],VISIBLE)
        self.assertEqual(old['body'],ORIGINAL)
        self.assertNotIn(VISIBLE,j(self.consult()))
        self.assertNotIn(UPDATE,j(self.consult()))
        self.assertEqual(self.bring(archived,req='again-after-approval')['added'],0)
        self.assertFalse(proposals.pending(self.doc,{})['items'])
        self.assertTrue(unchanged)
        for kid,before in unchanged.items():
            self.assertEqual(knowledge.detail(self.doc,{'id':kid}),before)
        self.assertEqual(knowledge.detail(self.doc,self.note)['active'],1)

    def test_profile_and_source_edits_are_reviewed_separately_without_replacing_files(self):
        changed = dict(self.exported)
        src = next(v for v in json.loads(changed['sources.json'])['files'] if v['ref']==self.ref)
        changed[src['path']] = changed[src['path']].replace(ORIGINAL.encode(),UPDATE.encode())
        changed['PROFILE.md'] = changed['PROFILE.md'].replace(HABIT.encode(),b'Prefer short answers.')
        changed[self.path('patient')] = (FAKE + changed[self.path('patient')].decode().replace(VISIBLE,'写给患者的新版。')).encode()
        changed['new-entry.md'] = (FAKE+'# 复核习惯\n\n按清单逐项复核。').encode()
        self.assertEqual(self.bring(changed)['added'],4)
        queue = proposals.pending(self.doc,{})['items']
        self.assertTrue(all('approved' not in p['fields'] for p in queue))
        profile = next(p for p in queue if p['fields']['kind']=='preference')
        with self.assertRaises(Fault):
            self.review(profile,fields=dict(profile['fields'],exclude=''))
        self.review(profile)
        self.assertEqual(knowledge.detail(self.doc,self.pref)['active'],2)
        for p in queue:
            if p!=profile:
                saved = self.review(p)
                self.assertFalse(knowledge.detail(self.doc,{'id':saved['item']})['versions'][0]['approved'])
        self.assertEqual(files.file_info(self.c,self.ref)['current'],1)
        self.assertEqual(self.consult()['answer'],VISIBLE)
        self.assertNotIn('写给患者的新版',j(self.consult()))
        self.assertNotIn('approved: true',j(knowledge.listing(self.doc,{})))

    def test_single_markdown_renamed_external_edit_rechecks_authoritative_version(self):
        path = self.path('note')
        revised = self.exported[path].replace(RULE.encode(),UPDATE.encode())
        self.assertEqual(self.bring(revised, '改名笔记.md')['added'],1)
        p, = proposals.pending(self.doc,{})['items']
        self.assertEqual(p['previous'],RULE)
        self.assertEqual(p['fields']['body'],UPDATE)
        with self.c:
            knowledge.stop(self.c,knowledge.item(self.doc,self.note),'过期')
        with self.assertRaises(Fault):
            self.review(p)
        self.review(p,action='reject')
        self.assertFalse(proposals.pending(self.doc,{})['items'])
        self.assertIsNone(knowledge.detail(self.doc,self.note)['active'])
        with closing(workspace.memory('blank')) as c,c:
            s = Scope(c,DOCTOR)
            portfolio.receive(s,payload(revised,'改名笔记.md'))
            other, = proposals.pending(s,{})['items']
            self.assertFalse(other.get('previous'))
            self.assertFalse(knowledge.listing(s,{})['items'])

    def test_unsafe_package_no_partial_writes_no_patient_or_credentials(self):
        symlink = zipfile.ZipInfo('linked.md')
        symlink.external_attr=(stat.S_IFLNK | 0o777) << 16
        for path,value in [('../off.md','不应写入'),('/off.md','不应写入'),('C:/test.md','不应写入'),
                           ('x\\y.md','禁止'),(symlink,'/tmp/other'),('bad.md',b'\xee\xac'),
                           ('secrets.md','Authorization: Bearer test-key-ignore-0123456789'),
                           ('private.md','小桥应当核对记录。'),('large.md',b'x'*(10*1024*1024+1))]:
            with self.subTest(path=path),self.assertRaises(Fault):
                self.bring({'safe.md':'# 普通小节\n\n可用内容。',path:value})
        with self.assertRaises(Fault):
            self.bring(b'bad')
        self.assertEqual(scalar(self.c,'SELECT count(*) FROM knowledge_proposal'),0)

    def test_long_markdown_entire_version_is_saved_after_review_only(self):
        body = ('完整的材料流程，按日期、单位和签发科室核对。\n\n' * 325)+'不可省略的最后例外。'
        self.assertGreater(len(body),6000)
        before = scalar(self.c,'SELECT count(*) FROM kb_file')
        self.assertEqual(self.bring(('# 原文备份\n\n'+body).encode(),'核对.md')['added'],1)
        self.assertEqual(scalar(self.c,'SELECT count(*) FROM kb_file'),before)
        row,=proposals.pending(self.doc,{})['items']
        self.assertTrue(row['long'])
        with self.assertRaises(Fault):
            self.review(row,fields=dict(title='长文备份',body='不完整'))
        saved = self.review(row,fields=dict(title='长文备份'))
        self.assertEqual(files.version_pages(self.c,saved['ref'],1)[0]['body'],body)
        self.assertEqual((saved['item'],saved['version']),(None,None))
        self.assertNotIn('最后例外',j(self.consult()))

    def test_renamed_export_repeat_after_adoption_does_not_create_new_items(self):
        raw = self.exported[self.path('note')].replace(RULE.encode(),UPDATE.encode())
        self.bring(raw,'外部笔记.md')
        p,=proposals.pending(self.doc,{})['items']
        self.review(p)
        outcome = self.bring(raw,'新名字.md',req='repeat')
        self.assertEqual(outcome['added'],0)
        self.assertFalse(proposals.pending(self.doc,{})['items'])
        self.assertEqual(knowledge.detail(self.doc,self.note)['head'],2)
