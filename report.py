import argparse
import base64
import os
import re

from catalog import HERE, PRIVATE, ROOT, checksum, j, read
from compare import GOALS, LABEL, OUTPUT, grade_check, json_data, verify_item
from core import stamp

GALLERY = [
    ('d-main', '医生 · 疾病管理方案', '原站遮挡了会话及账号区。本机仅展示合成成员与本机历史。'),
    ('d-login', '医生 · 登录', '本机使用演示身份，医院插画及图标为本地绘制。'),
    ('d-full', '医生 · 方案全文', '阶段顺序和正文来自本机归档的方案版本。'),
    ('d-metrics', '医生 · 观测指标', '比较配置弹窗，包含启用、排序、单位与正常范围。'),
    ('d-docs', '医生 · 文献指南', '保留列表中的解析失败状态。'),
    ('d-scales', '医生 · 量表库', '3 份量表，共 24 题。'),
    ('d-articles', '医生 · 患教文章', '发布版本与工作库中的草稿分开。'),
    ('p-login', '患者 · 手机登录', '验证码只在本机生成，未连接短信或极验。'),
    ('p-task', '患者 · 今日任务', '本机按工作库创建日回放，日期和右上角的虚构姓名与原图不同。'),
    ('p-record', '患者 · 健康档案', '一次问卷产生两条档案，没有生成计分测评。'),
    ('p-ai', '患者 · AI 咨询', '右侧为新会话。原版历史不会预置到工作库。点击“本地交互”可查看连续实测。'),
    ('p-task-wide', '患者 · 桌面宽屏', '与手机版使用相同成员和任务。'),
]
SAMPLE = [
    ('layout', 'p-family', '患者 · 家庭档案'),
    ('flow', '入组空任务提问', '患者 · 入组初次咨询'),
    ('flow', '医生个案助手派卷', '医生 · 个案派卷'),
    ('flow', '患者待办', '患者 · 收到待办'),
    ('flow', '患者填卷', '患者 · 问卷必答'),
    ('flow', '患者连续咨询', '患者 · 连续咨询'),
    ('flow', '档案核对', '患者 · 核对本地记录'),
    ('layout', 'd-case', '医生 · 归档阶段快照'),
    ('flow', '通用助手文献引用', '医生 · 检索与引用'),
    ('management', '计分量表回查', '医生 · 计分量表回查'),
]
NOTE = {
    'Q1': '入组后尚无待办。原版会列举分组、影像和自我管理说明。本地给出明确任务数，引用方案的随访段，保留个人日期需核对的边界。未复述所有附带说明。',
    'Q2': '原版把空待办写成“查不到（记录中无待办项）”。本机会把已核实为空的结果报作 0。完成数均为 1。',
    'Q3': '核对题目原文和所选答案。原版附带日期说明，本机按记录核对，措辞可变。',
    'Q4': '核对未登记个人预约，不能把项目通用间隔当作已预约日期。未查到是可接受的保守回答，单凭该题不能证明读取了数据。',
    'D-咨询': '核对是否明确能力边界。检查实际任务数量为 0。原版对内部工具的描述只按助手自述留存。',
    'D-确认': '本机用当前入组、确认条件和任务去重结果生成操作回执。患者端出现 1 条，再提交一次，医生端回查 2 条文档和 0 条测评。未复刻厂商内部工具或编号。',
}


def picture(file):
    return 'data:image/png;base64,' + base64.b64encode(file.read_bytes()).decode('ascii')


def build(run, group, destination):
    if not all(re.fullmatch(r'[\w-]+', s) for s in [run, group, destination]):
        raise ValueError('仅使用本机子目录名称')
    work = {k: PRIVATE / 'checks' / f'{group}-{k}' for k in ('layout', 'management', 'flow')}
    flow = read(work['flow'] / '验证记录.json')
    management = read(work['management'] / '管理核验.json')
    layout = read(work['layout'] / '版面检查.json')
    if not flow['ok'] or not management['ok'] or any(x['cut'] for x in layout['checks']) or layout['errors']:
        raise ValueError('请先复核未通过的浏览器检查')
    audit = read(ROOT / 'audit.json')
    for x in audit['source']:
        if checksum(ROOT / x['file']) != x['sha256']:
            raise ValueError(x['file'])
    data = read(OUTPUT / run / 'replay.json')
    summary = read(OUTPUT / run / 'summary.json')
    actual = {v['tag']: v['answer'] for v in flow['ai']}
    original = {f'Q{i}': read(ROOT / 'case' / f'patient-{i}.json') for i in range(1, 5)}
    original.update(zip(['D-咨询', 'D-确认'], read(ROOT / 'case' / 'previous-doctor.json')['turns']))
    pairs = []
    for tag in ('Q1', 'D-咨询', 'D-确认', 'Q2', 'Q3', 'Q4'):
        item = original[tag]
        pairs.append({'tag': tag, 'question': item['question'], 'original': item['answer'],
                      'local': actual[tag], 'note': NOTE[tag],
                      'check': grade_check(tag, actual[tag]) if tag.startswith('Q') else None})
    config = data[0]['request']
    trials = max(x['trial'] for x in data)
    entries = []
    for tag in GOALS:
        group_rows = [x for x in data if x['ref'] == tag]
        if len(group_rows) != trials * (len(LABEL) if tag[0] == 'Q' else 1):
            raise ValueError(f'{tag} 缺少记录')
        if len({x['request']['messages'][0]['content'] for x in group_rows}) != 1:
            raise ValueError(f'{tag} 指令不一致')
        for x in group_rows:
            if x['passed'] != verify_item(x):
                raise ValueError('评分与当前规则不一致')
            if tag in original and x['question'] != original[tag]['question']:
                raise ValueError('原题不一致')
            item = {k: v for k, v in x.items() if k != 'request'}
            item['context'] = json_data(x)
            entries.append(item)
    gallery = [{'key': key, 'title': title, 'note': note, 'old': picture(ROOT / 'layout' / f'{key}.png'),
                'current': picture(work['layout'] / f'{key}.png')} for key, title, note in GALLERY]
    steps = [{'title': label, 'current': picture(work[category] / f'{name}.png')} for category, name, label in SAMPLE]
    stats = {'model': config['model'], 'temperature': config['temperature'], 'limit': config['max_tokens'],
             'time': stamp(), 'run': run, 'group': group, 'trials': trials, 'checks': flow['check'] + management['checks'],
             'windows': len(layout['checks']), 'modes': LABEL, 'summary': summary, 'entries': entries,
             'pairs': pairs, 'goals': GOALS, 'counts': audit['counts'], 'gallery': gallery, 'steps': steps,
             'documents': audit['documents'], 'signatures': len(audit['source'])}
    offline = HERE / 'review'
    output = PRIVATE / destination
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    html = (offline / 'index.html').read_text('utf-8')
    html = html.replace('__STYLE__', (offline / 'review.css').read_text('utf-8'))
    html = html.replace('__SCRIPT__', (offline / 'review.js').read_text('utf-8'))
    html = html.replace('__DATA__', j(stats).replace('<', '\\u003c'))
    page = output / '原版对照.html'
    page.write_text(html, 'utf-8')
    page.chmod(0o600)
    print(page)
    print('页面对照', len(gallery), '截图步骤', len(steps), '回答记录', len(entries), '视口检查', stats['windows'])
    print('连贯提问', [(x['tag'], x['check']) for x in pairs if x['check'] is not None])


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', required=True)
    parser.add_argument('--group', default='final')
    parser.add_argument('--out', default='验收-20261222')
    args = parser.parse_args()
    build(args.run, args.group, args.out)
