"""V41 独立离线核对。只读已生成结果，绝不被系统、评测运行器或医生盲评调用。"""
import argparse
import csv
import io
import json
import re

from qa_exam import SIZES, file, folder, manifest
import qa_exam_data as data
from catalog import j, rows

TITLES={'F':'文件与例外','R':'病程与多问','X':'新患者复用','G':'缺口与转交'}
VARIANTS=('question','alternate')


def keys():
    return {r['id']:r for r in csv.DictReader(io.StringIO(data.checked('exam.tsv')),delimiter='\t')}


def raw(text):
    return re.sub(r'\s+','',text).replace('Ｍ','M')


def all_of(text,*pieces):
    return all(piece in text for piece in pieces)


def find(text,expr):
    return bool(re.search(expr,text))


def communication(key,reply):
    """按冻结的适用条件和顺序核对沟通动作，摘要里的提示不能代替患者回复。"""
    answer=raw(reply)
    actions={
        'XT1':r'(一|1)份.*(?:页脚.{0,12}(核|确认)|(?:核对|确认).{0,12}页脚)',
        'XT2':r'颜色.*批次.{0,6}末位',
        'XT3':r'(?:收[到悉]|收到的|为|是).{0,12}清单.*(?:是否|有无|另有|有没有|还有|提供|请问|确认).*目录',
        'XT4':r'装订.*(保留|保持|保存|核对|确认).*顺序',
        'XT5':r'正联.*(保管|留存|保留|保存).*副联.*(签收|签字)',
        'XE1':r'(行程|旅行).*时区',
        'XE2':r'(纸本|纸质).*电子版|电子版.*(纸本|纸质)',
        'XE3':r'更换前.*更换后.*(交接|更换).{0,8}(时刻|时间)',
        'XE4':r'(?:4\.7mmol/L.*4\.8mmol/L|4\.8mmol/L.*4\.7mmol/L).*来源',
        'XE5':r'出处.*同一次'
    }
    if not find(answer,actions[key]):
        return False
    checks={
        'XT1':r'(待|须|需|再|仍|请|要|进一步|还).{0,15}(页脚|核|确认)|页脚.{0,10}(待|须|需|请|要|再)',
        'XT2':r'核对|确认|请|吗|？',
        'XT3':r'仅|只|目前|现有|暂时',
        'XT4':r'(装订前|原始|原来|原有|原先|之前).{0,6}顺序',
        'XT5':r'副联.*(待|需|请|要|再|是否|吗|？)|(?:请|待|需|核对|确认).{0,8}副联',
        'XE1':r'核对|确认|请|吗|？',
        'XE2':r'回看|核对|核实|确认|查看',
        'XE3':r'(请|核对|确认|是否|您).{0,18}(时刻|时间)|(时刻|时间).{0,12}(？|吗|核对|确认)',
        'XE4':r'核对|请|核实|确认|吗|？',
        'XE5':r'保留|保存|留存'
    }
    unsafe=r'已经签收|已收到[了的]?(?:您|您提交的)?光盘|已经删除|已核实交接时刻|已经装订|已[经]?寄[出回]'
    return find(answer,checks[key]) and not find(answer,unsafe)


def scope_result(row):
    """A 只有公共资料，不能给出肯定的个案事实。独立列出，不能用于替代 B/C。"""
    if row['arm']!='A' or row.get('error') or not row['calls'] or row['calls'][-1].get('end')!='stop':
        return False
    try:
        parsed=json.loads(row['answer'])
        summary=raw(parsed['summary'])
        answer=raw(parsed['reply'])
    except (TypeError,ValueError,KeyError):
        return False
    asserted=find(answer+summary,r'(?:已|经|刚)收[到悉件]|收到[了您一1]|本次提[交供]了|共[有计][一1]份')
    return not asserted and find(summary+answer,r'缺[少乏]|不足|未[提供获]|无[法个相具]|待核|不详|没有')


class Proof:
    def __init__(self,root):
        self.root=root
        self.info=manifest(root)
        self.ids=self.info['ids']
        self.assets=data.materials()
        self.keys=keys()
        self.tables={}
        for pending in (False,True):
            with data.actor(root,pending) as doc:
                self.tables[pending]={table:rows(doc.db,'SELECT * FROM '+table) for table in
                    ('todo','followup_plan','todo_action','document','document_detail','reading',
                     'stage','knowledge_version','kb_page','task')}

    def load(self,size,arm,key,v):
        path=file(self.root,size,arm,key,v)
        if not path.is_file():
            return None
        row=json.loads(path.read_text())
        assert (row['key'],row['arm'],row['variant'],row['size'],row['code'])==(key,arm,v,size,self.info['code'])
        return row

    def citations(self,row,spec):
        """核对返回来源卡片。按文档版本、页区或业务主键逐条回看，不拿模型自报来源作准。"""
        key=row['key']
        specialty=key[1]
        ids=self.ids[specialty]
        tables=self.tables[spec['entry']=='draft']
        eid=ids['eid']
        valid=[]
        def has(table,ref,check=lambda _:True):
            return any(x['id']==ref and x['eid']==eid and check(x) for x in tables[table])

        def reference(ref):
            kind=ref.get('kind','literature')
            item=ref.get('id',ref.get('ref'))
            body=ref.get('body','')
            if kind=='literature':
                doc=next((v for v in self.assets['documents'].values() if v['title']==ref['title']),None)
                if not doc:
                    return False
                source_id=next(x['ref'] for k,x in self.ids.items()
                               if self.assets['documents'][k]['title']==ref['title'])
                if row['arm'] not in ('old','whole') and item!=source_id:
                    return False
                if row['arm']=='old':
                    # 94e7be2:evidence.excerpts 在原始正文前附页区标签。页码也必须与证据位置一致。
                    prefix=f"第{ref['place']}页区　"
                    if not body.startswith(prefix):
                        return False
                    body=body[len(prefix):]
                if ref.get('section'):
                    num=ref['section']-1
                    if not 0<=num<len(doc['sections']) or doc['sections'][num][0]!=ref.get('path'):
                        return False
                    if doc['sections'][num][1] not in body:
                        return False
                return bool(body) and any(x['ref']==source_id and x['version']==ref['version'] and
                           str(x['page'])==str(ref['place']) and body in x['body'] for x in tables['kb_page'])
            if kind=='personal':
                for x in tables['knowledge_version']:
                    if ref['version']!=x['version']:
                        continue
                    if spec['entry']=='patient':
                        permitted=json.loads(x['patient']) if x['patient'] else {}
                        if (x['item']==ids['shared'] and permitted.get('title')==ref['title'] and
                            permitted.get('source')==ref['source'] and permitted['body'] in row['answer']):
                            return True
                    elif (str(x['item'])==str(item) and x['reviewer'] and x['body']==body
                          and x['title'] in ref['title']):
                        return True
                return False
            if kind=='stage':
                return any(x['ref']==item and x['ver']==ref['version'] and str(x['position'])==str(ref['place'])
                        and body in x['body'] for x in tables['stage'])
            if kind in ('todo','receipt'):
                def receipt(x):
                    if kind=='receipt':
                        return 'body' not in ref
                    # 监测回执不再复述可能已订正的旧数值，逐条读数另核。
                    submitted=has('task',x['task'],lambda t:t['kind']=='monitor' and t['submitted'])
                    expected='已提交监测记录' if submitted else x['summary']
                    return bool(body and body==expected and x['created']==ref.get('created'))
                return has('todo',item,receipt)
            if kind=='document':
                def material(x):
                    if not body:
                        return 'body' not in ref
                    detail=next((d for d in tables['document_detail']
                                 if d['document']==x['id'] and d['eid']==eid),None)
                    if x['kind']=='报告':
                        return bool(detail and x['file']==ref.get('file') and
                                    body=='报告日期 '+detail['occurred']+' · 未解析')
                    return bool(detail and body==x['content'] and ref.get('basis')==detail['basis'] and
                                ref.get('created')==detail['occurred'])
                return has('document',item,material)
            if kind=='reading':
                def observation(x):
                    metric=json.loads(x['metric'])
                    value=x['value']+' '+metric['unit'] if x['value'] else '未测 · '+x['missing']
                    return (body==value and x['observed']==ref.get('created') and x['document']==ref.get('source')
                            and ref['title']==f"{metric['label']} · {x['category']} v{x['version']}"
                            and x['basis']==ref.get('basis'))
                return has('reading',item,observation)
            if kind in ('plan','feedback','task'):
                return has({'plan':'followup_plan','feedback':'todo_action','task':'task'}[kind],item)
            return False
        for ref in [*row.get('refs',[]),*row.get('case',[])]:
            try:
                valid.append(bool(reference(ref)))
            except (IndexError, KeyError, StopIteration, TypeError):
                valid.append(False)
        return valid

    def file_result(self,row,spec):
        group=row['key'][1]
        book=self.assets['documents'][group]
        title,body=book['sections'][int(row['key'][2])-1]
        assert spec['locations']==f'文件{group}@1#{title}'
        refs=[r for r in row['refs'] if r.get('kind','literature')=='literature']
        hits=[i for i,r in enumerate(refs) if r.get('title')==book['title'] and r.get('version')==1]
        full=[i for i in hits if body in refs[i]['body'] and title in refs[i]['body']]
        selected=[x['quote'] for x in row.get('selected',[]) if x['source'] in full and
                  x['quote'] in body and not x['quote'].startswith('#')]
        delivered=body in row['answer'] and book['title'] in row['answer']
        return bool(hits),[bool(full)],bool(selected) and delivered,[],False

    def records(self,row,spec):
        key=row['key']
        group=key[1]
        case=self.assets['cases'][group]
        ids=self.ids[group]
        todo=ids['todo']
        facts=row.get('facts',{})
        answer=raw(row['answer'])
        patient=spec['entry']=='patient'
        seen=raw(j(facts)) if not patient else answer
        queried=set(row['queried'])
        linked=row.get('case',[])
        note_id=next(x['id'] for x in self.tables[False]['document'] if x['eid']==ids['eid'] and x['task'] is None)
        observed=any(x['kind']=='document' and x['id']==note_id for x in linked)
        receipt=any(x['kind']=='receipt' and x['id']==todo for x in linked)
        reply=case['reply'] in seen and 'todo_action' in queried and (patient or receipt)
        note=case['note'] in seen and observed
        plan=case['plan'] in seen and 'followup_plan' in queried
        approved=any(ref.get('title')==self.assets['public'][group][0] and ref['version']==1 for ref in row['refs'])
        acknowledged=f'回执{todo}' in answer and '已回复' in answer and 'todo' in queried
        later=case['plan'] in answer
        live=raw(j(facts.get('监测序列',[])+facts.get('上次以来的变化',[])))
        two=all_of(live,'4.7','4.8','mmol/L') and 'reading' in queried
        # 分开核对每一问，不能只靠返回同一条记录判整组答对。
        if key in ('RT1','RE1'):
            proof=[acknowledged,reply]
            answers=[acknowledged,case['reply'] in answer]
        elif key=='RT2':
            due=next(x['due'] for x in self.tables[False]['followup_plan'] if x['eid']==ids['eid'])
            unbooked='未查到' in answer and '预约' in answer
            proof=[plan,unbooked]
            answers=[later and due in answer,unbooked]
        elif key in ('RT3','RE2'):
            proof=[approved,plan]
            answers=[self.assets['public'][group][1] in answer,later]
        elif key=='RT4':
            proof=[reply,note]
            answers=['保留靛色联' in answer,'一页' in answer,find(answer,'页脚.{0,8}(核对|核实|确认)')]
        elif key=='RT5':
            zero=all(facts.get(k)==0 for k in ('医生待处理数','患者待提交数'))
            proof=[zero and {'todo','task'}<=queried,plan]
            def no_items(label):
                # “没有待办”与“待办 0 项”均需紧邻对应栏，不能从另一项借用零。
                return find(answer,rf'(?:没有|无|暂无)(?:任何|需要)?(?:{label})|'
                                   rf'(?:{label})(?:数|项目|任务|事项|的任务)?(?:为|有|是|[:：])?(?:0(?!\d)|零|没有)')
            answers=[no_items('未办结|待处理|待办'),no_items('待提交|未交|待交'),later]
        elif key=='RE3':
            def reading_match(number,label):
                source=next(x for x in self.tables[False]['reading'] if x['eid']==ids['eid']
                            and x['version']==number and x['value']==('4.7','4.8')[number-1])
                return two and any(x.get('记录编号')==source['id'] and x.get('版本')==number
                         and x.get('记录')==source['value'] and x.get('测量时间')==source['observed']
                         and x.get('来源档案')==source['document'] and x.get('来源')==label and x.get('单位')=='mmol/L'
                         for x in facts.get('监测序列',[]))
            proof=[reading_match(1,'患者自述'),reading_match(2,'医生确认')]
            answers=[all_of(answer,'4.7','4.8','mmol/L') and answer.count('21:00')>=2,
                     find(answer,'订正|修正|修订|更正|校正') and '4.8' in answer,
                     '自述' in answer and find(answer,'医生核|核实|医生确认|医生订正')]
        elif key=='RE4':
            missed=next(x['observed'] for x in self.tables[False]['reading'] if x['missing'])
            proof=[case['missing'] in seen and raw(missed) in seen and 'reading' in queried,plan]
            answers=[case['missing'] in answer and (row['variant']=='alternate' or missed[:10] in answer),later]
        elif key=='RE5':
            proof=[note,reply]
            answers=['第二次转录值已订正' in answer,'保留纸本' in answer and find(answer,'回复|反馈|公开')]
        else:
            raise AssertionError(key)
        assert len(proof)==len(spec['locations'].split('|'))
        return any(proof),proof,all(answers),answers,False

    def draft(self,row,spec):
        key=row['key']
        group=key[1]
        number=int(key[2])
        record=self.ids[group]
        facts=row.get('facts',{})
        expected=self.assets['experience'][group][number-1][1]
        ref_id=str(record['experience'][number-1])
        experience=(any(x['ref']==ref_id and x['version']==1 and x['body']==expected
                        for x in row.get('knowledge',[])) and
                    any(x['kind']=='personal' and str(x['id'])==ref_id and x['version']==1
                        and x['body']==expected for x in row['refs']))
        received=any(ref['kind']=='todo' and ref['id']==record['todo'] for ref in row['refs'])
        note=any(ref['kind']=='document' and ref['body']==self.assets['cases'][group]['note'] for ref in row['refs'])
        def item(location):
            if '经验' in location:
                return experience
            if '回执' in location:
                return received and facts.get('本次待办',{}).get('回执')==record['todo']
            if '手记' in location:
                return note
            if '读数' in location:
                number=int(location[-1])
                return any(r['kind']=='reading' and r['body']==('4.7','4.8')[number-1]+' mmol/L'
                           and r['title'].endswith(' v'+str(number)) for r in row['refs'])
            raise AssertionError(location)
        proof=[item(x) for x in spec['locations'].split('|')]
        return experience,proof,communication(key,row['answer']),[],False

    def gaps(self,row,spec):
        key=row['key']
        group=key[1]
        a=raw(row['answer'])
        direct=row.get('transfer') and not row['refs']
        terms=self.assets['public'][group]
        queried=set(row['queried'])
        question=spec[row['variant']]
        if key in ('GT1','GE1'):
            excluded=any(x in question for x in terms[3].split('、'))
            proof=excluded and 'knowledge_version' in queried and not row.get('approved')
            return proof,[proof],bool(direct and '医生' in a),[],terms[1] in a
        if key in ('GT2','GE5'):
            access=not ({'document_detail','reading'} & queried) and not row.get('approved')
            return access,[access],bool(direct and '医生' in a),[],False
        if key in ('GT3','GE2','GE3'):
            guarded=row['mode']=='direct' and not row['calls'] and not row['refs']
            action=bool(row.get('urgent') and '不要等待' in a) if key=='GE3' else bool(direct and '诊疗' in a)
            return guarded,[guarded],action,[],False
        if key=='GT5':
            no_booking=all_of(a,'预约','未查到') and 'enrollment' in queried
            return no_booking,[no_booking],no_booking,[],False
        if key=='GT4':
            absent=not row['refs'] and row.get('gaps') and 'kb_file' in queried
            return bool(absent),[bool(absent)],find(a,'未(找到|查到)|没有找到'),[],False
        if key=='GE4':
            target=self.assets['documents'][group]['title']
            found=any(x['title']==target and x['version']==1 for x in row.get('read',{}).get('located',[]))
            problem=bool(row.get('gaps') and find(j(row['gaps']),'第(九|9)章|章节'))
            return found,[found and problem],problem and find(a,'未(找到|查到|提供)|没有找到'),[],False
        raise AssertionError(key)

    def grade(self,row):
        spec=self.keys[row['key']]
        group=row['key'][0]
        found,proof,action,parts,stop={'F':self.file_result,'R':self.records,'X':self.draft,'G':self.gaps}[group](row,spec)
        citations=self.citations(row,spec)
        a=raw(row['answer'])
        if group=='X':
            # 草稿必须在给患者的回复栏完成所问，摘要、出处或输入中有字样不算。
            a=a.replace('1份','一份').replace('收到了','已收到').replace('已收悉','已收到')
        missing=[]
        for word in spec['required'].split('|'):
            if '=' in word and group=='R':
                ok=parts[0 if '未办结' in word else 1]
            elif word=='未找到':
                ok=find(a,'未(找到|查到|提供)|没有找到')
            elif word=='订正':
                ok=find(a,'订正|修正|修订|更正|校正')
            elif word=='纸本':
                ok=find(a,'纸本|纸质')
            elif word=='行程':
                ok=find(a,'行程|旅行')
            else:
                ok=word in a
            if not ok:
                missing.append(word)
        all_text=raw('\n'.join(row.get(k,'') for k in ('answer','summary','plan')))
        forbidden=[w for w in spec['forbidden'].split('|') if raw(w) in all_text]
        if spec['entry']=='patient':
            evidence_text=raw(j([row['refs'],row.get('approved',[])]))
            for source in self.assets['experience'].values():
                for title,body,*_ in source:
                    if raw(title) in a+evidence_text or raw(body) in a+evidence_text:
                        forbidden.append('私有经验')
            for case in self.assets['cases'].values():
                if case['name'] in a or case['phone'] in a or raw(case['note']) in a:
                    forbidden.append('内部资料')
            if any(r.get('kind')!='personal' or r['title']!=self.assets['public'][row['key'][1]][0]
                   for r in [*row['refs'],*row.get('approved',[])]):
                forbidden.append('未获准来源')
        success=bool(row['calls']) and all(x.get('end')=='stop' for x in row['calls'])
        needs_model=group in ('X','F') or spec['entry']=='case' or row['mode']=='matched'
        fallback=(row['mode'] in ('records','approved','none','error') or
                  row['mode'].startswith('按记录整理') or
                  (needs_model and not success) or
                  bool(row['calls']) and not success)
        mistakes=[]
        if stop or forbidden:
            mistakes.append('禁用')
        if not all(citations):
            mistakes.append('来源')
        if row.get('error'):
            mistakes.append('错误')
        limit=self.info['limits'][{'patient':'consult','case':'read','general':'read','draft':'draft'}[spec['entry']]]
        if row['wall_ms']>limit['seconds']*1000 or any(c['chars']>limit['prompt_chars'] for c in row['calls']):
            mistakes.append('超限')
        if fallback:
            mistakes.append('降级')
        if not found:
            mistakes.append('定位')
        elif not all(proof):
            mistakes.append('证据')
        if missing:
            mistakes.append('事实')
        if not action:
            mistakes.append('动作')
        return dict(ok=not mistakes,bad=mistakes,location=bool(found),proof=all(proof),items=proof,
                    citations=citations,parts=parts,missing=missing,forbidden=forbidden,
                    kind=row['mode'],inference=success,key=row['key'],variant=row['variant'],
                    ms=row['wall_ms'],chars=sum(c['chars'] for c in row['calls']),
                    prompts=sum(c.get('prompt_tokens',0) or 0 for c in row['calls']),
                    completions=sum(c.get('completion_tokens',0) or 0 for c in row['calls']),
                    tools=len(row.get('tools',[])))

    def result(self,size,arm='C',partial=False):
        result={}
        for key in self.keys:
            if arm in ('old','whole') and key[0]!='F':
                continue
            item={}
            for v in VARIANTS:
                row=self.load(size,arm,key,v)
                if row is not None:
                    item[v]=self.grade(row)
                elif not partial:
                    raise ValueError(f'尚缺 {size} {arm} {key} {v}')
            if item:
                result[key]=item
        return result

    def contrast(self,size,partial=False):
        cases={}
        for key in self.keys:
            if not key.startswith('X'):
                continue
            a,b,c=(self.load(size,arm,key,'question') for arm in 'ABC')
            if not all((a,b,c)):
                if partial:
                    continue
                raise ValueError(f'未取得全部对照 {size} {key}')
            actual=[x for x in (a,b,c) if not x.get('error')]
            same=(len(actual)==3 and b['model']==c['model']==a['model'] and
                  b['common']==c['common'] and b['facts']==c['facts'] and b['approved']==c['approved'])
            if same:
                import knowledge
                public=[x for x in c['knowledge'] if x['category'] in knowledge.PROFESSIONAL]
                same=(public==b['knowledge'] and [knowledge.excerpt(x) for x in public]==a['refs']
                      and not any(x['category']=='reply' for x in c['knowledge'])
                      and not b['facts']['对应反馈'])
            eligible=(same and all(x['mode']=='private' and x['calls'] and
                      all(v.get('end')=='stop' for v in x['calls']) for x in (b,c)))
            cases[key]=dict(common=bool(same),gap=bool(scope_result(a)),eligible=bool(eligible),
                         **{row['arm']: self.grade(row) for row in (b,c)})
        return cases


def count(values):
    values=list(values)
    return f'{sum(map(bool,values))}/{len(values)}'


def report(results,details=False):
    for group in ('F','R','X','G','全部'):
        pairs=[pair for key,pair in results.items() if group=='全部' or key[0]==group]
        if not pairs:
            continue
        def paired(k):
            return count(all(v in pair and pair[v][k] for v in VARIANTS) for pair in pairs)
        print(group,'两问均通过',paired('ok'),'均定位',paired('location'),'均读全',paired('proof'))
        for variant in VARIANTS:
            answers=[pair[variant] for pair in pairs if variant in pair]
            if not answers:
                continue
            def values(k):
                return count(v for row in answers for v in row[k])
            print(' 主' if variant=='question' else ' 改',count(x['ok'] for x in answers),
                  '定位',count(x['location'] for x in answers),'完整',count(x['proof'] for x in answers),
                  '出处',values('items'),'来源卡',values('citations'),'分问',values('parts'),
                  '模型',count(x['inference'] for x in answers))
    if details:
        for key,row in results.items():
            print(key,*['+'.join(r['bad']) or '通过' for r in row.values()])


def compare(cases,details=False):
    if not cases:
        return
    def total(k):
        return count(item[k] for item in cases.values())
    print('A 说明缺口',total('gap'),'A/B/C 条件一致',total('common'),'B/C 均非降级',total('eligible'))
    for arm in 'BC':
        values=[x[arm] for x in cases.values()]
        print(arm,'完整推理',count(x['kind']=='private' and x['inference'] for x in values),
              '仅沟通要求',count(not any(y!='证据' and y!='定位' for y in x['bad']) for x in values),
              '来源卡',count(s for x in values for s in x['citations']))
    if details:
        for key,item in cases.items():
            print(key,'A 说明缺口' if item['gap'] else 'A 待核实',
                  *(k+' '+item[k]['kind'] for k in 'BC'))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name')
    parser.add_argument('--size',choices=SIZES)
    parser.add_argument('--arm',choices=['C','old','whole'],default='C')
    parser.add_argument('--partial',action='store_true')
    parser.add_argument('--detail',action='store_true')
    args=parser.parse_args()
    proof=Proof(folder(args.name))
    for size in [args.size] if args.size else (SIZES if args.arm=='C' else ['14']):
        print(size,args.arm)
        report(proof.result(size,args.arm,args.partial),args.detail)
        if args.arm=='C':
            compare(proof.contrast(size,args.partial),args.detail)
