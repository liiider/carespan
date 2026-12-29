"""只在 127.0.0.1 开放独立评阅页。无业务账号、无模型接口，不与患者入口共用端口。"""
import argparse
from contextlib import contextmanager
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import threading
import time

import qa_review as review
from core import Fault, require
from catalog import j

FILES={'/':('index.html','text/html'),'/study.css':('study.css','text/css'),
       '/study.js':('study.js','text/javascript')}
API='/review/'
LIFE=24*3600


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        return

    def send(self,body,status=200,mime='application/json',cookie=None):
        if not isinstance(body,bytes):
            body=j(body).encode()
        self.send_response(status)
        self.send_header('Content-Type',mime+'; charset=utf-8')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self'; connect-src 'self'; "
                         "style-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        if cookie:
            self.send_header('Set-Cookie',cookie)
        self.end_headers()
        self.wfile.write(body)

    def serve(self,post):
        svc=self.server
        require(self.headers.get('Host')==svc.host,'仅限本机评阅入口',403)
        if not post:
            require(self.path in FILES,'页面不存在',404)
            filename,mime=FILES[self.path]
            return self.send((review.HERE/'review'/filename).read_bytes(),mime=mime)
        require(self.headers.get('Origin')=='http://'+svc.host,'请在原窗口操作',403)
        require(self.headers.get_content_type()=='application/json','提交格式无效',415)
        size=int(self.headers.get('Content-Length','0'))
        require(0<size<=65536,'提交过长',413)
        body=json.loads(self.rfile.read(size))
        require(isinstance(body,dict),'提交格式无效')
        require(self.path.startswith(API),'页面不存在',404)
        route=self.path[len(API):]
        require(time.monotonic()-svc.started<LIFE,'本次入口已到期，请在本机重启评阅服务。',401)
        if route=='access':
            key=body.get('key')
            require(isinstance(key,str) and key.isascii() and secrets.compare_digest(key,svc.entry),
                    '请使用本次评阅链接',401)
            return self.send({'ok':True},cookie=svc.name+'='+svc.token+'; HttpOnly; SameSite=Strict; Path='+API)
        cookies=SimpleCookie(self.headers.get('Cookie',''))
        given=cookies[svc.name].value if svc.name in cookies else ''
        require(given.isascii() and secrets.compare_digest(given,svc.token),'请使用本次评阅链接',401)
        self.send(review.action(svc.path,route,body))

    def handle_call(self,post):
        try:
            self.serve(post)
        except Fault as problem:
            self.send({'error':problem.reason},problem.status)
        except (ValueError,TypeError,UnicodeDecodeError,RecursionError):
            self.send({'error':'没有保存，请核对填写内容。'},400)
        except (ConnectionError,TimeoutError):
            pass
        except Exception:
            self.send({'error':'当前步骤未完成，请核对本机评阅库。'},500)

    def do_POST(self):
        self.handle_call(True)

    def do_GET(self):
        self.handle_call(False)


@contextmanager
def serving(path,port=0):
    require(path.is_file() and not path.is_symlink() and path.name.startswith('qa-'),'请指定独立评阅库')
    with ThreadingHTTPServer(('127.0.0.1',int(port)),Handler) as svc:
        svc.path=path
        svc.host=f'127.0.0.1:{svc.server_port}'
        svc.name='qa_review_'+secrets.token_hex(5)
        svc.entry=secrets.token_urlsafe(24)
        svc.token=secrets.token_urlsafe(32)
        svc.started=time.monotonic()
        svc.link='http://'+svc.host+'/#'+svc.entry
        worker=threading.Thread(target=svc.serve_forever,kwargs={'poll_interval':0.1},daemon=True)
        worker.start()
        try:
            yield svc
        finally:
            svc.shutdown()
            worker.join()


def start(path,port):
    with serving(path,port) as svc:
        print('仅转交给本机评阅人。24 小时内有效，重启更换链接并保留已提交的步骤。',flush=True)
        print(svc.link,flush=True)
        try:
            while time.monotonic()-svc.started<LIFE:
                time.sleep(1)
        except KeyboardInterrupt:
            pass


if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name')
    parser.add_argument('--port',type=int,default=0)
    parser.add_argument('--exam')
    parser.add_argument('--size',choices=review.qa_exam.SIZES,default='14')
    args=parser.parse_args()
    root=review.directory(args.name)
    if args.exam:
        study=review.read_study(args.exam,args.size)
        tasks=review.qa_exam.folder(args.exam)/('timing-'+args.size+'.json')
        work=json.loads(tasks.read_text())
        require(work['model']==study['model'] and work['code']==study['code'],'请核对计时材料对应的模型和代码')
        root.mkdir(0o700,parents=True,exist_ok=True)
        review.initialize(root/'qa-review.sqlite3',study,work['pairs'])
    start(root/'qa-review.sqlite3',args.port)
