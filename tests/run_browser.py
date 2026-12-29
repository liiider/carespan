"""用临时工作库与模拟模型运行真实 Chromium 回归。需要 Node.js、Playwright 和 Chromium。"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import app
import model
import workspace
from catalog import ROOT as CATALOG_ROOT, j

DIGITAL = ('course', 'knowledge', 'drafts', 'reuse', 'consult', 'continuity', 'reports', 'year', 'v23',
           'site', 'assistant', 'demo', 'stage', 'workload')
OFFLINE = ('continuity', 'year', 'site', 'assistant', 'demo', 'stage', 'workload')
SUITES = {**dict.fromkeys(DIGITAL, 'empty'), 'loop': 'empty', 'm1': 'empty', 'm05': 'pending',
          'm0': 'empty', 'views': 'answered', 'management': 'joined', 'browser': 'empty'}


def mock_answer(messages, write, cfg):
    # 让浏览器核对真实的服务端取材和 SSE。个人预约只回显对应字段，避免混入任务日期。
    prompt = json.loads(messages[-1]['content'])
    data = prompt.get('当前资料', {})
    question = prompt.get('用户提问', '')
    facts = data.get('系统记录', {})
    if '采集项目' in prompt:
        import re
        found = []
        for metric in prompt['采集项目']:
            hit = re.search(re.escape(metric['label']) + r'\s*([0-9.]+)\s*' + re.escape(metric['unit']), prompt['患者原话'])
            if hit:
                found.append({'key': metric['key'], 'value': hit[1], 'quote': hit[0]})
        reply = j(found)
    elif '业务事实' in prompt:
        record = prompt['业务事实']
        focus = record.get('本次待办', {})
        assert 'INTERNAL-ONLY-SECRET' not in j(prompt) and 'HIDDEN-REPLY' not in j(prompt)
        question = focus.get('患者转交原话', '')
        received = '已收到您的报告，内容还需核对。' if record['本次报告份数'] else '已收到您的问题。'
        if record['本次关联的历史报告']:
            received += '之前提交的报告也已收到。'
        reply = j({'summary': '本次' + focus.get('事项', '回顾') + '。' + question,
                   'reply': received + ''.join(x['正文'] for x in prompt['患者可读说明']),
                   'plan': '再次核对' + ('报告原件' if record['本次报告份数'] else '待补充的资料') + '。'})
    elif '本次随访情况如何' in question:
        assert 'INTERNAL-ONLY-SECRET' not in j(messages) and 'HIDDEN-REPLY' not in j(messages)
        reply = '、'.join(x['status'] for x in facts['提交状态']) + '。' + '。'.join(
            x['content'] for x in facts['医生公开回复'] + facts['个人随访安排'])
    elif '复诊' in question:
        reply = facts['个人复诊预约']
    elif '只报' in question and '任务统计' in facts:
        stats = facts['任务统计']
        reply = f"今日待办 {stats['今日待办数']} 项，已完成 {stats['今日完成数']} 项。"
    elif facts.get('最近填答记录'):
        reply = j(facts['最近填答记录'])
    else:
        reply = '模拟助手\n' + j(data)
        if facts.get('当前阶段') == '未记录' and '个人日期要请医生确认' in messages[0]['content']:
            reply += '\n当前阶段未记录，个人随访日期请向医生确认。'
    write(reply)
    return reply, {'model': cfg['model'], 'end': 'stop'}


def run(name, output):
    with tempfile.TemporaryDirectory(prefix='qa-' + name + '-') as folder:
        path = Path(folder) / (Path(folder).name + '.sqlite3')
        if name == 'demo':
            import qa_demo
            patients = qa_demo.create(path)
        else:
            workspace.initialize(path, SUITES[name])
        if name == 'year':
            from year_sample import populate_year
            populate_year(path)
        provider = None if name == 'm1' or name in OFFLINE else {'model': 'qa-m0-mock'}
        with app.make_server(path, 0, provider, legacy_qa=name not in ('m05', 'm1', 'loop', *DIGITAL)) as server:
            print(name, path.stem, flush=True)
            worker = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05})
            worker.start()
            try:
                artifacts = ROOT / 'output/playwright/ux-polish' if name == 'loop' else output / name
                if name in DIGITAL:
                    artifacts = ROOT / 'output/playwright/digital' / name
                script = 'e2e_loop' if name == 'loop' else name
                env = dict(os.environ, TEST_PORT=str(server.server_port), ARTIFACTS=str(artifacts),
                           CARESPAN_CATALOG=str(CATALOG_ROOT))
                if name == 'demo':
                    env['TEST_INVITES'] = j([p['path'] for p in patients])
                with app.patient_site(server, 0 if name in ('site', 'demo') else None) as site:
                    env['TEST_PATIENT_PORT'] = str(site.server_port) if site else ''
                    subprocess.run(['node', str(ROOT / 'tests' / (script + '.cjs'))], env=env, check=True)
            finally:
                server.shutdown()
                worker.join()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('suites', nargs='*', help=' '.join(SUITES) + '，默认依次运行全部组')
    args = parser.parse_args()
    if not set(args.suites).issubset(SUITES):
        parser.error('不支持的浏览器脚本')
    os.umask(0o077)
    output = Path(tempfile.mkdtemp(prefix='qa-carespan-screens-'))
    print('本机检查结果', output, flush=True)
    for suite in args.suites or SUITES:
        if suite in OFFLINE:
            run(suite, output)
            continue
        with patch.object(model, 'complete', mock_answer), patch.object(model, 'select_tools', return_value={'names': []}):
            run(suite, output)
