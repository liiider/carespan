CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT);
CREATE TABLE challenge(family TEXT PRIMARY KEY,code TEXT,expires REAL);
CREATE TABLE article_draft(ref TEXT PRIMARY KEY REFERENCES asset ON DELETE CASCADE,body TEXT);
CREATE TABLE action_request(id INTEGER PRIMARY KEY,conversation INTEGER REFERENCES conversation,request_key TEXT,
    payload TEXT,task INTEGER REFERENCES task,UNIQUE(conversation,request_key));
CREATE TABLE enrollment(id INTEGER PRIMARY KEY AUTOINCREMENT,member INTEGER REFERENCES member ON DELETE RESTRICT,
    program TEXT,ver INTEGER,state TEXT CHECK(state IN ('在管','已完成','已退出')),stage INTEGER,started TEXT,ended TEXT,
    snapshot INTEGER DEFAULT 0,FOREIGN KEY(program,ver) REFERENCES version(ref,ver));
CREATE UNIQUE INDEX active_program ON enrollment(member,program) WHERE state='在管';
CREATE TABLE journey_state(eid INTEGER PRIMARY KEY REFERENCES enrollment ON DELETE CASCADE,
    version TEXT,source TEXT,key_info INTEGER DEFAULT 0,traced INTEGER DEFAULT 0,plan TEXT,note TEXT,updated TEXT);
CREATE TABLE job(id INTEGER PRIMARY KEY,eid INTEGER REFERENCES enrollment,kind TEXT,state TEXT,created TEXT,details TEXT);
CREATE TABLE decision(id INTEGER PRIMARY KEY,eid INTEGER REFERENCES enrollment,title TEXT,reason TEXT,basis TEXT);
CREATE TABLE observation(id INTEGER PRIMARY KEY,eid INTEGER REFERENCES enrollment,key TEXT,value TEXT,observed TEXT,source TEXT);
CREATE TABLE task(id INTEGER PRIMARY KEY AUTOINCREMENT,eid INTEGER REFERENCES enrollment,kind TEXT,title TEXT,
    due TEXT,created TEXT,submitted TEXT,payload TEXT,response TEXT,asset TEXT,revision INTEGER,dedupe TEXT UNIQUE,
    terminated TEXT,termination_reason TEXT,FOREIGN KEY(asset,revision) REFERENCES edition(ref,ver));
CREATE TABLE attachment(id INTEGER PRIMARY KEY AUTOINCREMENT,owner TEXT,eid INTEGER REFERENCES enrollment,
    name TEXT,mime TEXT,body BLOB,created TEXT);
CREATE TABLE document(id INTEGER PRIMARY KEY AUTOINCREMENT,eid INTEGER REFERENCES enrollment,kind TEXT,headline TEXT,
    content TEXT,created TEXT,task INTEGER REFERENCES task,file INTEGER REFERENCES attachment);
CREATE UNIQUE INDEX task_source ON document(task,kind) WHERE kind!='报告';
CREATE TABLE assessment(id INTEGER PRIMARY KEY,eid INTEGER REFERENCES enrollment,task INTEGER UNIQUE REFERENCES task,
    asset TEXT,revision INTEGER,score REAL,band TEXT,alerts TEXT,created TEXT);
CREATE TABLE conversation(id INTEGER PRIMARY KEY AUTOINCREMENT,owner TEXT NOT NULL,eid INTEGER REFERENCES enrollment,
    title TEXT,updated TEXT);
CREATE TABLE message(id INTEGER PRIMARY KEY AUTOINCREMENT,conversation INTEGER REFERENCES conversation,who TEXT,
    content TEXT,created TEXT,context TEXT,files TEXT,req TEXT,UNIQUE(conversation,who,req));
CREATE INDEX task_eid ON task(eid,due);
CREATE INDEX doc_eid ON document(eid,created);
CREATE INDEX own_dialog ON conversation(owner,eid,updated);
CREATE INDEX dialog_history ON message(conversation,id);
CREATE TABLE notice(id INTEGER PRIMARY KEY,member INTEGER REFERENCES member,eid INTEGER REFERENCES enrollment,
    content TEXT,created TEXT,opened TEXT,task INTEGER REFERENCES task);
CREATE TABLE sessions(token TEXT PRIMARY KEY,owner TEXT,expires REAL);
CREATE TABLE uploaded_library(ref TEXT PRIMARY KEY REFERENCES asset ON DELETE CASCADE, content BLOB);

-- v3 identity
CREATE TABLE member(id INTEGER PRIMARY KEY AUTOINCREMENT,family TEXT NOT NULL,name TEXT NOT NULL,
    mrn TEXT DEFAULT '',sex TEXT,birth TEXT,phone TEXT,created TEXT,code TEXT NOT NULL);
CREATE UNIQUE INDEX member_code ON member(code);
CREATE UNIQUE INDEX member_mrn ON member(family,mrn) WHERE mrn <> '';
CREATE TABLE invite(
    id INTEGER PRIMARY KEY AUTOINCREMENT, token_hash TEXT UNIQUE NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('register','rebind')), member INTEGER REFERENCES member,
    state TEXT NOT NULL CHECK(state IN ('pending','submitted','approved','rejected','revoked')),
    pair_code TEXT NOT NULL, payload TEXT, expires TEXT NOT NULL, created TEXT NOT NULL,
    resolved TEXT, eid INTEGER REFERENCES enrollment);
CREATE INDEX invite_queue ON invite(state,expires);
CREATE TABLE device_binding(
    id INTEGER PRIMARY KEY AUTOINCREMENT, member INTEGER NOT NULL REFERENCES member,
    token_hash TEXT UNIQUE NOT NULL, remember INTEGER NOT NULL DEFAULT 1,
    expires TEXT NOT NULL, created TEXT NOT NULL, last_seen TEXT, revoked TEXT, label TEXT);
CREATE INDEX member_bindings ON device_binding(member,revoked);
CREATE TABLE invite_receipt(
    invite INTEGER PRIMARY KEY REFERENCES invite, session_hash TEXT UNIQUE NOT NULL,
    expires TEXT NOT NULL, binding INTEGER UNIQUE REFERENCES device_binding);

-- v4 followup
ALTER TABLE task ADD COLUMN allow_upload INTEGER NOT NULL DEFAULT 0;
ALTER TABLE task ADD COLUMN upload_hint TEXT DEFAULT '';
ALTER TABLE task ADD COLUMN parent_task INTEGER REFERENCES task;
CREATE TABLE task_link(
    id INTEGER PRIMARY KEY AUTOINCREMENT, task INTEGER NOT NULL REFERENCES task,
    eid INTEGER NOT NULL REFERENCES enrollment, member INTEGER NOT NULL REFERENCES member,
    token_hash TEXT UNIQUE NOT NULL, expires TEXT NOT NULL, created TEXT NOT NULL,
    copied_at TEXT, forwarded_at TEXT, consumed_at TEXT, revoked_at TEXT);
CREATE UNIQUE INDEX current_link ON task_link(task) WHERE consumed_at IS NULL AND revoked_at IS NULL;
CREATE INDEX link_history ON task_link(task,id);
CREATE TABLE staged_file(
    id INTEGER PRIMARY KEY AUTOINCREMENT, owner_kind TEXT NOT NULL CHECK(owner_kind IN ('task_link','consult')),
    owner_ref TEXT NOT NULL, member INTEGER NOT NULL REFERENCES member, eid INTEGER NOT NULL REFERENCES enrollment,
    name TEXT NOT NULL, mime TEXT NOT NULL, body BLOB NOT NULL, created TEXT NOT NULL, expires TEXT NOT NULL,
    consumed INTEGER NOT NULL DEFAULT 0);
CREATE INDEX staged_owner ON staged_file(owner_kind,owner_ref,member,eid);
CREATE INDEX staged_expiry ON staged_file(expires);
CREATE TABLE handoff(
    id INTEGER PRIMARY KEY AUTOINCREMENT, eid INTEGER NOT NULL REFERENCES enrollment,
    member INTEGER NOT NULL REFERENCES member, question TEXT NOT NULL, summary TEXT DEFAULT '',
    files TEXT NOT NULL DEFAULT '[]', created TEXT NOT NULL);
CREATE TABLE followup_plan(
    id INTEGER PRIMARY KEY AUTOINCREMENT, eid INTEGER NOT NULL REFERENCES enrollment,
    member INTEGER NOT NULL REFERENCES member, due TEXT NOT NULL, content TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('待发起','已发起','已取消')),
    task INTEGER REFERENCES task, created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE INDEX plan_queue ON followup_plan(state,due,eid);
CREATE TABLE todo(
    id INTEGER PRIMARY KEY AUTOINCREMENT, eid INTEGER NOT NULL REFERENCES enrollment,
    member INTEGER NOT NULL REFERENCES member,
    kind TEXT NOT NULL CHECK(kind IN ('submission','handoff','followup_due','feedback')),
    priority INTEGER NOT NULL DEFAULT 0, reasons TEXT NOT NULL DEFAULT '[]', source_key TEXT UNIQUE NOT NULL,
    task INTEGER REFERENCES task, handoff INTEGER REFERENCES handoff, plan INTEGER REFERENCES followup_plan,
    title TEXT NOT NULL, summary TEXT DEFAULT '', state TEXT NOT NULL CHECK(state IN ('待处理','待反馈','待补充','已办结')),
    read_at TEXT, created TEXT NOT NULL, updated TEXT NOT NULL, resolved_at TEXT, next_due TEXT);
CREATE INDEX todo_queue ON todo(priority DESC,created,id);
CREATE INDEX todo_project ON todo(eid,created);
CREATE TABLE todo_action(
    id INTEGER PRIMARY KEY AUTOINCREMENT, todo INTEGER NOT NULL REFERENCES todo, eid INTEGER NOT NULL REFERENCES enrollment,
    kind TEXT NOT NULL CHECK(kind IN ('read','internal_note','public_reply','contact_log','schedule_next','complete')),
    content TEXT DEFAULT '', visible_to_patient INTEGER NOT NULL DEFAULT 0, meta TEXT DEFAULT '{}', created TEXT NOT NULL,
    CHECK(visible_to_patient=0 OR (kind='public_reply' AND visible_to_patient=1)));
CREATE INDEX todo_history ON todo_action(todo,eid,id);

-- 家庭回归只可见原流程的数据，不能按成员关系打开新入口的提交
CREATE VIEW legacy_task AS SELECT t.* FROM task t
    WHERE NOT EXISTS(SELECT 1 FROM task_link l WHERE l.task=t.id);
CREATE VIEW legacy_document AS SELECT d.* FROM document d
    WHERE NOT EXISTS(SELECT 1 FROM task_link l WHERE l.task=d.task)
      AND NOT EXISTS(SELECT 1 FROM attachment a WHERE a.id=d.file AND a.owner LIKE 'handoff:%');

-- v5 course
CREATE TABLE document_detail(
    document INTEGER PRIMARY KEY REFERENCES document, eid INTEGER NOT NULL REFERENCES enrollment,
    occurred TEXT, category TEXT NOT NULL, author TEXT NOT NULL, basis TEXT NOT NULL DEFAULT '',
    source_document INTEGER REFERENCES document, todo INTEGER REFERENCES todo,
    previous INTEGER UNIQUE REFERENCES document, version INTEGER NOT NULL DEFAULT 1,
    legacy_visible INTEGER NOT NULL DEFAULT 0);
CREATE INDEX detail_eid ON document_detail(eid,occurred);
ALTER TABLE handoff ADD COLUMN occurred TEXT;
ALTER TABLE task_link ADD COLUMN submitted_by INTEGER REFERENCES device_binding;
ALTER TABLE task_link ADD COLUMN request_hash TEXT;
CREATE TABLE reading(
    id INTEGER PRIMARY KEY AUTOINCREMENT, eid INTEGER NOT NULL REFERENCES enrollment,
    document INTEGER NOT NULL REFERENCES document, metric TEXT NOT NULL, value TEXT, missing TEXT,
    observed TEXT, created TEXT NOT NULL, author TEXT NOT NULL, basis TEXT NOT NULL,
    category TEXT NOT NULL CHECK(category IN ('患者自述','医生确认','AI 提取待核对')),
    previous INTEGER UNIQUE REFERENCES reading, version INTEGER NOT NULL DEFAULT 1,
    CHECK(value IS NOT NULL OR length(missing)>0));
CREATE INDEX reading_eid ON reading(eid,observed);
CREATE INDEX reading_document ON reading(document,eid);
CREATE TABLE write_receipt(
    owner TEXT NOT NULL, operation TEXT NOT NULL, request TEXT NOT NULL,
    fingerprint TEXT NOT NULL, result TEXT NOT NULL, created TEXT NOT NULL,
    PRIMARY KEY(owner,operation,request));
DROP VIEW legacy_document;
CREATE VIEW legacy_document AS SELECT d.* FROM document d
    WHERE d.kind!='监测记录'
      AND NOT EXISTS(SELECT 1 FROM document_detail x WHERE x.document=d.id AND x.legacy_visible=0)
      AND NOT EXISTS(SELECT 1 FROM task_link l WHERE l.task=d.task)
      AND NOT EXISTS(SELECT 1 FROM attachment a WHERE a.id=d.file AND a.owner LIKE 'handoff:%');

-- v6 knowledge
CREATE TABLE knowledge_item(
    id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL, head INTEGER NOT NULL DEFAULT 0,
    active INTEGER, revision INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL, updated TEXT NOT NULL,
    FOREIGN KEY(id,active) REFERENCES knowledge_version(item,version) DEFERRABLE INITIALLY DEFERRED);
CREATE TABLE knowledge_version(
    item INTEGER NOT NULL REFERENCES knowledge_item, version INTEGER NOT NULL, kind TEXT NOT NULL,
    title TEXT NOT NULL, body TEXT NOT NULL, scope TEXT NOT NULL, source TEXT NOT NULL,
    origin_ref TEXT REFERENCES asset, origin TEXT, patient TEXT, author TEXT NOT NULL,
    created TEXT NOT NULL, reviewer TEXT, reviewed TEXT, PRIMARY KEY(item,version));
CREATE INDEX knowledge_origin ON knowledge_version(origin_ref);
CREATE TABLE knowledge_action(
    id INTEGER PRIMARY KEY, item INTEGER NOT NULL, version INTEGER NOT NULL, action TEXT NOT NULL,
    actor TEXT NOT NULL, created TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '',
    FOREIGN KEY(item,version) REFERENCES knowledge_version(item,version));
CREATE INDEX knowledge_history ON knowledge_action(item,id);

-- v7 assistance
CREATE TABLE assist_draft(
    id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL, eid INTEGER NOT NULL REFERENCES enrollment,
    todo INTEGER REFERENCES todo, request TEXT NOT NULL, request_hash TEXT NOT NULL, created TEXT NOT NULL,
    question TEXT NOT NULL, mode TEXT NOT NULL, model TEXT NOT NULL, metrics TEXT NOT NULL, summary TEXT NOT NULL,
    facts TEXT NOT NULL, sources TEXT NOT NULL, basis TEXT NOT NULL, initial_hash TEXT NOT NULL,
    current_hash TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1, discarded TEXT,
    UNIQUE(owner,request));
CREATE INDEX draft_eid ON assist_draft(eid,todo,id);
CREATE TABLE assist_edit(
    draft INTEGER NOT NULL REFERENCES assist_draft, version INTEGER NOT NULL, author TEXT NOT NULL,
    reply TEXT NOT NULL, plan TEXT NOT NULL, due TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(draft,version));
CREATE TABLE assist_use(
    draft INTEGER NOT NULL, version INTEGER NOT NULL, part TEXT NOT NULL CHECK(part IN ('reply','plan')),
    action INTEGER UNIQUE REFERENCES todo_action, plan INTEGER UNIQUE REFERENCES followup_plan,
    visible INTEGER NOT NULL, created TEXT NOT NULL, actor TEXT NOT NULL, PRIMARY KEY(draft,part),
    FOREIGN KEY(draft,version) REFERENCES assist_edit(draft,version));
CREATE TABLE reading_candidate(
    id INTEGER PRIMARY KEY, eid INTEGER NOT NULL REFERENCES enrollment, todo INTEGER NOT NULL REFERENCES todo,
    metric TEXT NOT NULL, field TEXT NOT NULL, quote TEXT NOT NULL, value TEXT NOT NULL, method TEXT NOT NULL,
    created TEXT NOT NULL, decision TEXT CHECK(decision IN ('已核实','未采用')),
    actor TEXT, reviewed TEXT, reason TEXT, reading INTEGER UNIQUE REFERENCES reading,
    UNIQUE(todo,field,quote));

-- v8 reuse
CREATE TABLE reuse_event(
    id INTEGER PRIMARY KEY, draft INTEGER NOT NULL, edit INTEGER NOT NULL, action TEXT NOT NULL,
    item INTEGER NOT NULL, version INTEGER NOT NULL, created TEXT NOT NULL, actor TEXT NOT NULL,
    FOREIGN KEY(draft,edit) REFERENCES assist_edit(draft,version),
    FOREIGN KEY(item,version) REFERENCES knowledge_version(item,version), UNIQUE(item,version),
    UNIQUE(draft,edit,action,item));
CREATE INDEX reuse_by_draft ON reuse_event(draft,edit);
CREATE TABLE comparison(
    id INTEGER PRIMARY KEY, eid INTEGER NOT NULL REFERENCES enrollment, todo INTEGER REFERENCES todo,
    owner TEXT NOT NULL, request TEXT NOT NULL, fingerprint TEXT NOT NULL, question TEXT NOT NULL,
    model TEXT NOT NULL, created TEXT NOT NULL, facts TEXT NOT NULL, sources TEXT NOT NULL, variants TEXT NOT NULL,
    comparable INTEGER NOT NULL, reverse_order INTEGER NOT NULL CHECK(reverse_order IN (0,1)),
    UNIQUE(owner,request));
CREATE TABLE comparison_review(
    id INTEGER PRIMARY KEY, comparison INTEGER NOT NULL REFERENCES comparison,
    actor TEXT NOT NULL, created TEXT NOT NULL, ratings TEXT NOT NULL,
    revealed INTEGER NOT NULL CHECK(revealed IN (0,1)));
CREATE INDEX comparison_scope ON comparison(eid,todo);
CREATE TABLE draft_reference(
    draft INTEGER NOT NULL REFERENCES assist_draft, item INTEGER NOT NULL, version INTEGER NOT NULL,
    FOREIGN KEY(item,version) REFERENCES knowledge_version(item,version),
    PRIMARY KEY(draft,item,version));
CREATE INDEX version_usage ON draft_reference(item,version);

-- v9 consult
ALTER TABLE handoff ADD COLUMN request_hash TEXT;

-- v10 knowledge files
CREATE TABLE kb_file(
    ref TEXT PRIMARY KEY REFERENCES asset ON DELETE CASCADE, owner TEXT NOT NULL,
    head INTEGER NOT NULL, disabled INTEGER NOT NULL DEFAULT 0 CHECK(disabled IN (0,1)),
    revision INTEGER NOT NULL DEFAULT 1);
CREATE TABLE kb_version(
    ref TEXT NOT NULL REFERENCES kb_file ON DELETE CASCADE, version INTEGER NOT NULL,
    title TEXT NOT NULL, filename TEXT NOT NULL, sha256 TEXT NOT NULL, original BLOB,
    author TEXT NOT NULL, created TEXT NOT NULL, engine TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL CHECK(state IN ('排队中','解析中','可查阅','部分可读','失败')),
    error TEXT NOT NULL DEFAULT '', missing TEXT NOT NULL DEFAULT '[]', structure BLOB,
    supplements INTEGER, size INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(ref,version),
    FOREIGN KEY(ref,supplements) REFERENCES kb_version(ref,version));
CREATE INDEX kb_digest ON kb_version(sha256);
CREATE TABLE kb_page(
    ref TEXT NOT NULL, version INTEGER NOT NULL, page INTEGER NOT NULL, body TEXT NOT NULL,
    PRIMARY KEY(ref,version,page),
    FOREIGN KEY(ref,version) REFERENCES kb_version(ref,version) ON DELETE CASCADE);
CREATE TABLE kb_job(
    ref TEXT NOT NULL, version INTEGER NOT NULL, token TEXT NOT NULL UNIQUE,
    queued TEXT NOT NULL, started TEXT, error TEXT NOT NULL DEFAULT '', finished TEXT,
    PRIMARY KEY(ref,version),
    FOREIGN KEY(ref,version) REFERENCES kb_version(ref,version) ON DELETE CASCADE);
CREATE INDEX kb_queue ON kb_job(finished,started,queued);
CREATE TABLE kb_change(
    id INTEGER PRIMARY KEY, ref TEXT NOT NULL, version INTEGER NOT NULL, actor TEXT NOT NULL,
    action TEXT NOT NULL, created TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '');
CREATE INDEX kb_history ON kb_change(ref,version,id);


-- v11 personal wiki
CREATE TABLE wiki_topic(
    id INTEGER PRIMARY KEY, owner TEXT NOT NULL, key TEXT NOT NULL, title TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL, updated TEXT NOT NULL, UNIQUE(owner,key));
CREATE TABLE wiki_scan(
    ref TEXT NOT NULL, version INTEGER NOT NULL, source TEXT NOT NULL, created TEXT NOT NULL,
    warning TEXT NOT NULL DEFAULT '', PRIMARY KEY(ref,version),
    FOREIGN KEY(ref,version) REFERENCES kb_version(ref,version) ON DELETE CASCADE);
CREATE TABLE wiki_entry(
    id INTEGER PRIMARY KEY, topic INTEGER NOT NULL REFERENCES wiki_topic,
    ref TEXT NOT NULL, version INTEGER NOT NULL, ord INTEGER NOT NULL, page INTEGER NOT NULL,
    section INTEGER NOT NULL, paragraph INTEGER NOT NULL, path TEXT NOT NULL,
    body TEXT NOT NULL, digest TEXT NOT NULL, kind TEXT NOT NULL,
    previous INTEGER REFERENCES wiki_entry ON DELETE SET NULL, revision INTEGER NOT NULL DEFAULT 1,
    state TEXT NOT NULL CHECK(state IN ('待审核','重复','已拒绝','已采纳','已停用','仅索引')),
    item INTEGER, edition INTEGER, created TEXT NOT NULL, updated TEXT NOT NULL, UNIQUE(ref,version,ord),
    FOREIGN KEY(ref,version) REFERENCES wiki_scan(ref,version) ON DELETE CASCADE,
    FOREIGN KEY(item,edition) REFERENCES knowledge_version(item,version));
CREATE INDEX wiki_by_topic ON wiki_entry(topic,id);
CREATE INDEX wiki_by_digest ON wiki_entry(digest,topic);
CREATE INDEX wiki_by_state ON wiki_entry(state,topic);
CREATE TABLE wiki_impact(
    entry INTEGER NOT NULL REFERENCES wiki_entry ON DELETE CASCADE, item INTEGER NOT NULL, version INTEGER NOT NULL,
    PRIMARY KEY(entry,item,version), FOREIGN KEY(item,version) REFERENCES knowledge_version(item,version));
CREATE INDEX wiki_affected ON wiki_impact(item,version);
CREATE TABLE wiki_action(
    id INTEGER PRIMARY KEY, entry INTEGER REFERENCES wiki_entry, topic INTEGER NOT NULL REFERENCES wiki_topic,
    action TEXT NOT NULL, actor TEXT NOT NULL, created TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '');
CREATE TABLE knowledge_proposal(
    id INTEGER PRIMARY KEY, owner TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('改稿','外部修订')),
    signature TEXT NOT NULL, source TEXT NOT NULL, fields TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
    state TEXT NOT NULL CHECK(state IN ('待审核','已采纳','已拒绝')), actor TEXT NOT NULL,
    created TEXT NOT NULL, updated TEXT NOT NULL, item INTEGER, edition INTEGER,
    UNIQUE(owner,kind,signature), FOREIGN KEY(item,edition) REFERENCES knowledge_version(item,version));
CREATE INDEX proposal_queue ON knowledge_proposal(owner,state,kind);

-- v12 workspace
CREATE TABLE attachment_extract(
    id INTEGER PRIMARY KEY, eid INTEGER NOT NULL REFERENCES enrollment ON DELETE CASCADE,
    doc INTEGER REFERENCES document ON DELETE CASCADE, attachment INTEGER NOT NULL REFERENCES attachment ON DELETE CASCADE,
    attachment_sha TEXT NOT NULL, field_key TEXT NOT NULL, field_label TEXT NOT NULL, candidate_value TEXT,
    unit TEXT NOT NULL DEFAULT '', status TEXT NOT NULL CHECK(status IN ('机读待核对','留空待补填','医生已核实','医生已订正')),
    page INTEGER NOT NULL DEFAULT 1, evidence_text TEXT NOT NULL DEFAULT '', blank_reason TEXT NOT NULL DEFAULT '',
    doctor_value TEXT, confirmed_by TEXT NOT NULL DEFAULT '', confirmed_at TEXT, engine TEXT NOT NULL DEFAULT '',
    created TEXT NOT NULL, updated TEXT NOT NULL, UNIQUE(attachment,field_key));
CREATE TABLE work_artifact(
    id INTEGER PRIMARY KEY, eid INTEGER REFERENCES enrollment ON DELETE CASCADE,
    scope_type TEXT NOT NULL CHECK(scope_type IN ('case','batch','kb')),
    kind TEXT NOT NULL CHECK(kind IN ('visit_brief','delegation')), title TEXT NOT NULL, prompt TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL CHECK(state IN ('已准备','有新增资料','正在更新','需要复核','已失效')),
    spec_json TEXT NOT NULL, hydrated_json TEXT NOT NULL, source_fingerprint TEXT NOT NULL,
    covered_until TEXT NOT NULL, unread_note TEXT NOT NULL DEFAULT '', engine_meta TEXT NOT NULL DEFAULT '{}',
    created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE INDEX artifact_eid ON work_artifact(eid,kind,updated DESC);

-- v13 dossier
CREATE TABLE IF NOT EXISTS metric_template(
    id INTEGER PRIMARY KEY, owner TEXT NOT NULL, metric_key TEXT NOT NULL, specialty TEXT NOT NULL DEFAULT '',
    label TEXT NOT NULL, aliases_json TEXT NOT NULL DEFAULT '[]', quantity_kind TEXT NOT NULL DEFAULT 'value',
    specimen TEXT NOT NULL DEFAULT '', canonical_unit TEXT NOT NULL DEFAULT '', unit_rules_json TEXT NOT NULL DEFAULT '{}',
    ref_low REAL, ref_high REAL, ref_text TEXT NOT NULL DEFAULT '', display_mode TEXT NOT NULL DEFAULT 'trend',
    is_custom INTEGER NOT NULL DEFAULT 1, active INTEGER NOT NULL DEFAULT 1,
    created TEXT NOT NULL, updated TEXT NOT NULL, UNIQUE(owner,metric_key));
CREATE TABLE IF NOT EXISTS attachment_envelope(
    attachment INTEGER PRIMARY KEY REFERENCES attachment ON DELETE CASCADE,
    eid INTEGER NOT NULL REFERENCES enrollment ON DELETE CASCADE, document_type TEXT NOT NULL DEFAULT '',
    institution TEXT NOT NULL DEFAULT '', specimen TEXT NOT NULL DEFAULT '', body_site TEXT NOT NULL DEFAULT '',
    exam_date TEXT, report_date TEXT, conclusion_raw TEXT NOT NULL DEFAULT '', notes_json TEXT NOT NULL DEFAULT '[]',
    engine TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, updated TEXT NOT NULL);
ALTER TABLE attachment_extract ADD COLUMN reference_raw TEXT NOT NULL DEFAULT '';
ALTER TABLE attachment_extract ADD COLUMN abnormal_flag TEXT NOT NULL DEFAULT '';
ALTER TABLE attachment_extract ADD COLUMN specimen TEXT NOT NULL DEFAULT '';
ALTER TABLE attachment_extract ADD COLUMN method TEXT NOT NULL DEFAULT '';
ALTER TABLE attachment_extract ADD COLUMN canonical_key TEXT NOT NULL DEFAULT '';
ALTER TABLE attachment_extract ADD COLUMN normalized_value REAL;
ALTER TABLE attachment_extract ADD COLUMN normalized_unit TEXT NOT NULL DEFAULT '';
ALTER TABLE attachment_extract ADD COLUMN source_flag TEXT NOT NULL DEFAULT '';

-- v14 clinical
CREATE TABLE IF NOT EXISTS clinical_entity(
    id INTEGER PRIMARY KEY AUTOINCREMENT, eid INTEGER NOT NULL REFERENCES enrollment ON DELETE CASCADE,
    entity_key TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('surgery','lesion','medication','condition','decision')),
    label TEXT NOT NULL, meta_json TEXT NOT NULL DEFAULT '{}', active INTEGER NOT NULL DEFAULT 1,
    created TEXT NOT NULL, updated TEXT NOT NULL, UNIQUE(eid,entity_key), UNIQUE(eid,id));
CREATE TABLE IF NOT EXISTS clinical_fact(
    id INTEGER PRIMARY KEY AUTOINCREMENT, eid INTEGER NOT NULL REFERENCES enrollment ON DELETE CASCADE,
    entity_id INTEGER REFERENCES clinical_entity ON DELETE CASCADE, category TEXT NOT NULL,
    field_key TEXT NOT NULL, field_label TEXT NOT NULL, value TEXT NOT NULL, unit TEXT NOT NULL DEFAULT '',
    clinical_date TEXT, source_ref TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '医生已核实' CHECK(status IN ('原件记载','机读待核对','留空待补填','医生已核实','医生已订正')),
    previous INTEGER UNIQUE REFERENCES clinical_fact, version INTEGER NOT NULL DEFAULT 1,
    created TEXT NOT NULL, updated TEXT NOT NULL, UNIQUE(eid,id),
    FOREIGN KEY(eid,entity_id) REFERENCES clinical_entity(eid,id) ON DELETE CASCADE,
    FOREIGN KEY(eid,previous) REFERENCES clinical_fact(eid,id));
CREATE INDEX IF NOT EXISTS fact_eid ON clinical_fact(eid,entity_id,clinical_date);
