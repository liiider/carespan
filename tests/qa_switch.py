"""V40 在同一库依次更换真实本机模型、停服务和关模型，核对同一份原文。"""
from contextlib import closing
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bookcase
import files
import model
from catalog import connect, j, scalar
from core import DOCTOR, Scope
import qa_migration
from qa_inference import inference


def run(choices=('14','7')):
    with tempfile.TemporaryDirectory(prefix='qa-switch-') as work:
        path = Path(work)/'qa-switch.sqlite3'
        qa_migration.exercise(path)
        requests=[]
        actual = model.connection
        def trace(cfg,*args,**kw):
            assert cfg['deployment_mode']=='private' and cfg['provider']=='local'
            assert urlsplit(cfg['endpoint']).hostname=='127.0.0.1'
            requests.append(cfg['model'])
            return actual(cfg,*args,**kw)
        with closing(connect(path)) as c,patch.object(model,'connection',trace),\
                patch.dict(os.environ,CARESPAN_DISABLE_PARSER='1'):
            s=Scope(c,DOCTOR)
            ref=scalar(c,'SELECT ref FROM uploaded_library')
            history=qa_migration.snapshot(path)
            question=dict(question='签发单位和附页分别如何核对？',ref=ref,version=1)
            def check(expected, name):
                cfg=model.demo_configuration(db_path=path)
                result=bookcase.ask(s,question,cfg)
                print(name,cfg['model'],result['mode'],result['metrics'].get('total_ms','—'),flush=True)
                assert result['mode']==expected
                assert len(result['sources'])==1
                origin = result['sources'][0]
                assert origin['ref']==ref and origin['version']==1
                assert files.get_original(s,question)[1].decode() in j(result['sources'])
                assert history==qa_migration.snapshot(path)
                return result['sources']
            initial=check('原文检索','初始')
            assert not requests
            for size in choices:
                with inference(size) as (cfg,_,_):
                    model.save_settings(cfg,path,'private')
                    count=len(requests)
                    assert check('助手整理','在线')==initial
                    assert len(requests)==count+1 and requests[-1]==cfg['model']
                    assert cfg['key'] not in j(model.settings(path,'private'))
                count=len(requests)
                assert check('原文检索','停止服务')==initial
                assert requests[count:]==[cfg['model']]
                model.save_settings({'enabled':False},path,'private')
                assert check('原文检索','关闭生成')==initial and len(requests)==count+1
            print('已核对',len(requests),'次私有端点请求，身份、病程、原件与引用未改变',flush=True)


if __name__=='__main__':
    os.umask(0o077)
    run(sys.argv[1:] or ('14', '7'))
