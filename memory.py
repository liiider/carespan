"""从改稿发起建议。模型只读去个案后的新句，不读整份改稿、原病例或历史提问。"""
import json
import re

import advice
import concepts
import knowledge
import proposals
import reuse
import wiki
import wiki_extract as extract
from core import choice, confirmed_write, integer, require, text

KINDS = ('experience','reply','preference')
SENSITIVE = '可能仍含个案姓名、原话或安排，请改为不带个案信息的通用表述'


def pointer(d):
    return {k:integer(d.get(k)) for k in ('draft','eid','version')}


def prepare(s, source):
    context = reuse.resolve(s, dict(source, action='experience'))
    candidate = reuse.candidate(s, *context)
    phrases, identifiers = reuse.private_phrases(context[0]), knowledge.patient_identifiers(s.db)
    allowed = lambda value: reuse.safe_phrase(s.db, value, phrases, identifiers)
    return context, candidate, allowed


def classify(body):
    specific = bool(re.search('资料|回单|收件|材料|报告|监测|随访|复查|清单|自测',body))
    habit = bool(re.search('先.+再|按.+顺序|分行|短句|分点|分项|提问顺序|语气|表达方式',body))
    first = reuse.pieces(body)[0].strip(' 。？！；')
    title = '材料核对顺序' if habit and concepts.MATERIAL.matches(body) else (
            '回复习惯' if habit else first[:24] or '改稿经验')
    fields = extract.suggest(title, body)
    if habit:
        fields['kind'] = 'preference'
        fields['applies'] = '起草材料核对回复时' if concepts.MATERIAL.matches(body) else '起草回复时'
    if habit and not specific:
        fields['keywords'] = ''
    return fields


def suggest(s, d, cfg):
    source = pointer(d)
    with s.db:
        s.db.execute('BEGIN')
        _, candidate, allowed = prepare(s, source)
        earlier = proposals.lookup(s,'改稿',source)
        if earlier:
            return dict(fields=None,reason='本版已处理，请在我的知识库查看。', prior=proposals.receipt(earlier))
        if not candidate['body']:
            return dict(fields=None,reason='未发现可单独保留的通用修改。姓名、原话、时间和个人安排仅留在本次。')
        fields = classify(candidate['body'])
    result = advice.organize(cfg,fields,allowed,memory=True)
    # 生成期间不占用工作库写锁，返回前重查最新授权、改稿、实名标识与排除结果。
    with s.db:
        s.db.execute('BEGIN')
        s.revalidate()
        _, latest, check = prepare(s,source)
        require(candidate==latest and not proposals.lookup(s,'改稿',source),
                '这次修改已变化，请重新打开核对',409)
        require(all(check(value) for k,value in result['fields'].items() if k!='kind'), SENSITIVE,409)
    return dict(result,removed=candidate['removed'],kinds={k:knowledge.KINDS[k] for k in KINDS},
                conditions=knowledge.CONDITIONS)


def validated(s, data, candidate, allowed, *, review, previous=None):
    require(candidate['body'], '这次没有可保留的通用修改')
    require(isinstance(data,dict) and set(data) <= set(wiki.ALLOWED), '请仅提交医生本人复用的内容')
    fields = dict(data)
    kind = choice(fields.get('kind'), KINDS, '类别')
    for key in reuse.ALLOWED:
        if key in fields:
            require(isinstance(fields[key],str) and allowed(fields[key]), SENSITIVE)
    title = text(fields.get('title'),'标题',200)
    body = text(fields.get('body'),'通用做法',6000)
    if not fields.get('keywords') and kind != 'preference':
        fields['keywords'] = extract.terms(title, body)
    # 原句明确的例外与暂存时的排除条件不能在简卡上无意丢失。
    supplied = set(knowledge.parse_terms(fields.get('exclude','')))
    for restrictions in (classify(candidate['body']),previous or {}):
        require(set(knowledge.parse_terms(restrictions.get('exclude',''))) <= supplied,
                '请保留原有例外关键词，或放弃本次建议后单独修订。')
        for attr in ('when','unless','program','expires'):
            if restrictions.get(attr) not in (None,'','all'):
                require(fields.get(attr)==restrictions[attr], '请保留暂存时的限定条件。')
    knowledge.validate(s.db, dict(fields,review=review,approved=False,source='医生改稿后独立复核'))
    return fields


def publish(s, proposal, fields, context):
    source = json.loads(proposal['source'])
    mode = fields['kind']
    req = dict(source, action=mode, fields=fields, reviewed=True)
    saved = reuse.approve(s,req,(*context[:3],mode,None))
    return proposals.finish(s,proposal,saved,fields)


def adopt(s, proposal, edits):
    context, candidate, allowed = prepare(s,json.loads(proposal['source']))
    fields = validated(s,edits,candidate,allowed,review=True,previous=json.loads(proposal['fields']))
    return publish(s,proposal,fields,context)


def save(s, d):
    def apply():
        source = pointer(d)
        now = choice(d.get('action'),('adopt','stage'),'改稿用途') == 'adopt'
        require(not now or d.get('reviewed') is True,'请确认已去除个案信息并核对通用内容')
        context, candidate, allowed = prepare(s,source)
        fields = validated(s,d.get('fields'),candidate,allowed,review=now)
        prior = proposals.lookup(s,'改稿',source)
        if prior:
            require(prior['state']==('已采纳' if now else '待审核') and json.loads(prior['fields'])==fields,
                    '这次修改已经处理，请到知识库核对。',409)
            result = proposals.receipt(prior)
            if not now:
                result.pop('item')
                result.pop('version')
            return result
        created = proposals.stage(s,'改稿',source,fields)
        if not now:
            return created
        return publish(s,proposals.lookup(s,'改稿',source),fields,context)
    return confirmed_write(s, 'memory-save',d,apply)
