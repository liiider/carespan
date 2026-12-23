import argparse
import datetime as dt
import inspect
import sys
import os
import re
from contextlib import closing
from unittest.mock import patch

import chat
import model
import workspace
from care import submission
from catalog import PRIVATE, ROOT, dump, j, read, scalar
from core import Fault, ZONE, stamp

STUDY = PRIVATE / 'context-20261222'


def actual(s, conv, ref, question):
    record = dict(ref=ref, question=question, actor='doctor' if s.doctor else 'patient', timestamp=stamp())

    def receive(event, data):
        if event == 'done':
            record['result'] = data['context']

    def choose(q, previous, tools):
        result = model.select_tools(q, previous, tools)
        record['plan'] = result
        record['selection_request'] = model.selection_request(model.configuration(), q, previous, tools)
        return result

    def call(messages, emit):
        cfg = model.configuration()
        record['request'] = model.payload(cfg, messages)
        if any(t in j(messages) for t in ('虚构测试小满', 'LOCAL-DEMO-01', '13000000001')):
            raise ValueError('模型输入中出现测试身份')
        answer, metrics = model.complete(messages, emit, cfg)
        record['generated'] = answer
        return answer, metrics

    key = f'local-{conv["id"]}-{ref}'
    try:
        options = {'selector': choose} if 'selector' in inspect.signature(chat.respond).parameters else {}
        chat.respond(s, {**conv, 'content': question, 'request': key}, receive, engine=call, **options)
        record['answer'] = scalar(s.db, "SELECT content FROM message WHERE conversation=? AND req=? AND who='assistant'",
                                  conv['id'], key)
        if not record.get('answer'):
            raise ValueError('助手回复未写入会话')
    except Fault as error:
        record['error'] = error.reason
    return record


class Clock(dt.datetime):
    point = None

    @classmethod
    def now(cls, tz=None):
        return cls.point.astimezone(tz) if tz else cls.point.replace(tzinfo=None)


def as_of(day, hour, minute):
    Clock.point = Clock(2026, 12, day, hour, minute, tzinfo=ZONE)
    return patch.object(dt, 'datetime', Clock)


def session(questions, collect, actors='PD'):
    with as_of(21, 15, 7):
        linked = workspace.memory('joined')
    with closing(linked) as c:
        doc, patient = workspace.demo_scopes(c)
        with c:
            p = chat.new_thread(patient, {'eid': 1})
            d = chat.new_thread(doc, {'eid': 1})
        with as_of(21, 15, 8):
            if 'P' in actors:
                collect(actual(patient, p, 'Q1', read(ROOT / 'case/patient-1.json')['question']))
        with as_of(21, 15, 16):
            with c:
                tid = workspace.example_dispatch(doc, 1)
                submission(patient, {'id': tid, 'answers': {'q1': 0}})
                workspace.replay_stage(c, 1)
        with as_of(21, 17, 46):
            if 'P' in actors:
                for number in range(2, 5):
                    q = read(ROOT / 'case' / f'patient-{number}.json')['question']
                    collect(actual(patient, p, 'Q' + str(number), q))
        with as_of(22, 17, 20):
            for side, scope, conv in [('P', patient, p), ('D', doc, d)]:
                if side in actors:
                    for ref, question in questions.items():
                        if ref.startswith(side):
                            collect(actual(scope, conv, ref, question))
        counts = [scalar(c, 'SELECT COUNT(*) FROM ' + table)
                  for table in ('member', 'enrollment', 'task', 'document', 'decision', 'assessment', 'action_request')]
        if counts != [1, 1, 1, 2, 3, 0, 0]:
            raise ValueError('只读回放意外改写业务记录')


def run(folder, repeat, actors='PD'):
    directory = STUDY / 'checks' / folder
    directory.mkdir(mode=0o700, parents=True)
    records = []
    questions = read(STUDY / 'questions.json')
    dump(directory / 'questions.json', questions)
    for trial in range(1, repeat + 1):
        def record(item):
            item['trial'] = trial
            records.append(item)
            dump(directory / 'run.json', records)
            print(trial, item['ref'], item.get('error', item['result'].get('total_ms') if 'result' in item else '失败'),
                  item.get('answer', '').replace('\n', ' ')[:88], flush=True)
            if 'error' in item:
                raise ValueError(item['error'])
        session(questions, record, actors)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument('--label', default=stamp().replace(':', '').replace(' ', '-'))
    parser.add_argument('--repeats', type=int, default=1)
    parser.add_argument('--baseline', action='store_true')
    parser.add_argument('--actors', choices=['P', 'D', 'PD'], default='PD')
    opt = parser.parse_args()
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', opt.label) or opt.repeats < 1:
        parser.error('请填写有效的核对名称与正整数轮数')
    if opt.baseline:
        from importlib.util import module_from_spec, spec_from_file_location
        for module in ('evidence', 'model', 'chat'):
            spec = spec_from_file_location(module, STUDY / 'baseline' / (module + '.py'))
            instance = module_from_spec(spec)
            sys.modules[module] = instance
            spec.loader.exec_module(instance)
        model, chat = sys.modules['model'], sys.modules['chat']
    run(opt.label, opt.repeats, opt.actors)
