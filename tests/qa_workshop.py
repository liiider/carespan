"""在全新 qa- 虚构库启动两个本机入口。模型仅用已下载的本机文件，不读写个人模型设置。"""
import argparse
from contextlib import closing, contextmanager, nullcontext
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app
from catalog import connect
from core import Fault
import model
import model_store
import qa_demo
from qa_inference import inference
import qa_recovery
import workspace


def build(path,blank):
    qa_recovery.unused(path)
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='qa-new-',dir=path.parent) as temp:
        # 禁用可选资料库。空白体验没有患者或方案，双专科体验只含仓库自带的虚构样本。
        with patch.object(workspace,'CATALOG',Path(temp)/'absent.sqlite3'):
            if not blank:
                return qa_demo.create(path)
            stage=workspace.initialize(Path(temp)/'qa-blank.sqlite3','blank')
            with closing(connect(stage)) as c:
                c.execute('PRAGMA journal_mode=DELETE')
                workspace.check_database(c)
            qa_recovery.unused(path)
            os.link(stage,path)
    return []


@contextmanager
def local_key(path,cfg):
    """固定本机端点，密钥只占用本次新建文件。关服时若文件已被替换则保留。"""
    active=model.profile('local',cfg)
    model.check_target('local',active['endpoint'],'private')
    if not active['endpoint'].startswith('http://127.0.0.1:'):
        raise ValueError('演练只使用本机回环服务')
    (file,content),=model_store.key_change('local',active['endpoint'],cfg['key'],False,path).items()
    with file.open('xb') as f:
        os.fchmod(f.fileno(),0o600)
        identity=os.fstat(f.fileno())
        f.write(content)
    try:
        yield active
    finally:
        if file.exists() and os.path.samestat(identity,file.lstat()) and model_store.contents(file)==content:
            file.unlink()


@contextmanager
def serving(path,port=0,patient_port=0,*,size='off',blank=False,local=None):
    if port and patient_port==port or not all(0<=i<=65535 for i in (port,patient_port)):
        raise ValueError('请使用两个不同的有效端口，0 表示自动选择')
    qa_recovery.unused(path)
    service=nullcontext((local,None,None)) if size=='off' else inference(size)
    with app.make_server(path,port,model.disabled('private')) as doctor,service as (cfg,_,_):
        users=build(path,blank)
        with local_key(path,cfg) if cfg else nullcontext(model.disabled('private')) as active:
            doctor.fixed_provider=active
            with app.patient_site(doctor,patient_port) as patient:
                worker=threading.Thread(target=doctor.serve_forever,kwargs={'poll_interval':.1},daemon=True)
                worker.start()
                try:
                    yield doctor,patient,users
                finally:
                    doctor.shutdown()
                    worker.join()


def links(doctor,patient,users):
    base=f'http://127.0.0.1:{doctor.server_port}/doctor'
    consult=f'http://127.0.0.1:{patient.server_port}'
    print('仅限本机虚构资料 · Ctrl+C 停服，保留本次工作库',flush=True)
    print('医生',base if users else base+'#knowledge',flush=True)
    if users:
        for user in users:
            print(user['name'],'换绑',consult+user['path'],'有效至',user['expires'],flush=True)
        print('完成医生核验后在原浏览器咨询',consult+'/consult',flush=True)


def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name',help='以前未使用的 qa- 工作库名')
    parser.add_argument('--size',choices=['off','7','14','35'],default='off',help='本机离线模型，默认关闭')
    parser.add_argument('--blank',action='store_true',help='零患者、零方案，适合首次上传笔记')
    parser.add_argument('--port',type=int,default=0)
    parser.add_argument('--patient-port',type=int,default=0)
    args=parser.parse_args()
    try:
        path=workspace.working_path(args.name)
        with serving(path,args.port,args.patient_port,size=args.size,blank=args.blank) as sites:
            links(*sites)
            threading.Event().wait()
    except KeyboardInterrupt:
        return
    except (OSError,Fault,ValueError,RuntimeError,sqlite3.Error) as error:
        parser.error('体验未启动。请检查本地模型、可用端口和未使用的 qa- 名称。'+str(error))


if __name__=='__main__':
    main()
