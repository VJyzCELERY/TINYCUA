CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);

CREATE TABLE model_profiles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    base_url TEXT NOT NULL,
    api_key TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL,
    supports_vision INTEGER NOT NULL DEFAULT 0,
    max_context INTEGER NOT NULL DEFAULT 131072,
    created_at REAL NOT NULL
);

CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    workdir TEXT NOT NULL,
    model_profile_id TEXT REFERENCES model_profiles(id) ON DELETE SET NULL,
    approval_mode TEXT NOT NULL CHECK (approval_mode IN ('ask', 'yolo')),
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE agent_runs (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    parent_id TEXT REFERENCES agent_runs(id) ON DELETE CASCADE,
    worker_id TEXT,
    role TEXT NOT NULL,
    status TEXT NOT NULL,
    hold INTEGER NOT NULL DEFAULT 0,
    title TEXT NOT NULL DEFAULT '',
    brief TEXT NOT NULL DEFAULT '',
    sandbox_dir TEXT,
    result TEXT,
    error TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    ended_at REAL
);
CREATE INDEX agent_runs_session ON agent_runs(session_id);

CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    role TEXT NOT NULL,
    content_json TEXT NOT NULL,
    text TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    UNIQUE (agent_run_id, seq)
);

CREATE VIRTUAL TABLE messages_fts USING fts5(
    text, content='messages', content_rowid='id'
);
CREATE TRIGGER messages_ai AFTER INSERT ON messages BEGIN
    INSERT INTO messages_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER messages_ad AFTER DELETE ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, text)
    VALUES ('delete', old.id, old.text);
END;

CREATE TABLE events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    agent_run_id TEXT,
    type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX events_session ON events(session_id, seq);

CREATE TABLE compactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    upto_seq INTEGER NOT NULL,
    summary_json TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE pins (
    scope_id TEXT NOT NULL,
    key TEXT NOT NULL,
    text TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('agent', 'user')),
    created_at REAL NOT NULL,
    PRIMARY KEY (scope_id, key)
);

CREATE TABLE notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    tag TEXT NOT NULL,
    from_seq INTEGER,
    to_seq INTEGER,
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    open INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
