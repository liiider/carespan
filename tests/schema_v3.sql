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
    content TEXT,created TEXT,task INTEGER REFERENCES task,file INTEGER REFERENCES attachment,UNIQUE(task,kind));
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
