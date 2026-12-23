import os
from contextlib import closing

from care import add_member, join
from catalog import CATALOG, PRIVATE, ROOT, connect, dump, setup
from model_store import DEMO_FILE
from programs import save_program
from workspace import demo_scopes, example_dispatch, initialize, working_path


def main():
    os.umask(0o077)
    try:
        PRIVATE.mkdir(mode=0o700)
    except FileExistsError:
        raise SystemExit(f'{PRIVATE} 已存在，未作更改。请在独立的空目录中克隆后初始化。')
    ROOT.mkdir()
    with closing(connect(CATALOG)) as db, db:
        setup(db)
        doctor, _ = demo_scopes(db)
        program = save_program(doctor, {
            'title': '随桥 · 随访体验', 'disease': '虚构演示',
            'description': '用一份体验问卷核对医生派发、患者提交和档案同步。',
            'stages': [{'title': '首次体验', 'body': '请在任务中填写体验问卷，反馈文字是否清晰。'}],
        })
    with closing(connect(initialize(working_path(), 'empty'))) as db, db:
        doctor, patient = demo_scopes(db)
        member = add_member(patient, {'name': '虚构测试小满', 'mrn': 'LOCAL-DEMO-01'})
        enrollment = join(patient, dict(program, member=member['id']))
        example_dispatch(doctor, enrollment['eid'])
    dump(DEMO_FILE, {'provider': 'openai', 'model': 'gpt-6-luna'})
    print('虚构样例已就绪。运行 python3 -B app.py --open 打开医患两端。')


if __name__ == '__main__':
    main()
