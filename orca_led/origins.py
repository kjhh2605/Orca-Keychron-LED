"""Positive evidence for user-launched sessions. Read metadata only."""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sqlite3

from .orca import OrcaError


@dataclass(frozen=True)
class Candidate:
    session_id: str
    kind: str
    agent: str
    provider_id: str | None
    pane: str | None
    terminal: str | None


def _open(path: Path):
    # Use a new, short-lived reader for each sample. Never create a database,
    # keep a transaction across polls, or ignore another process's WAL.
    return closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=0.1))


def _delegated(db, candidates):
    blocked = set()
    for item in candidates:
        if db.execute("""
            SELECT 1 FROM dispatch_contexts
             WHERE assignee_orca_session_id = ?
                OR (assignee_pane_key = ? AND assignee_handle = ?)
            UNION ALL
            SELECT 1 FROM worker_terminal_resources
             WHERE (pane_key = ? AND terminal_handle = ?)
                OR json_extract(resume_session, '$.providerSession.id') = ?
            LIMIT 1
        """, (item.session_id, item.pane, item.terminal, item.pane, item.terminal,
              item.provider_id)).fetchone():
            blocked.add(item.session_id)
    return blocked


def _user_thread(db, thread_id):
    # A provider-level child can have a separate visible Orca tab. The
    # provider's origin and the spawn graph must both identify a root.
    return bool(db.execute("""
        SELECT 1 FROM threads t
         WHERE t.id = ? AND t.thread_source = 'user' AND t.source IN ('cli', 'vscode')
           AND t.agent_path IS NULL AND t.agent_role IS NULL
           AND t.attached_thread_parent_id IS NULL
           AND NOT EXISTS (SELECT 1 FROM thread_spawn_edges e WHERE e.child_thread_id = t.id)
    """, (thread_id,)).fetchone())


class UserSessions:
    """Only root sessions positively identified as user launches get keys."""

    def __init__(self, data_root: Path, codex_home: Path | None = None, cache: Path | None = None):
        self.root = data_root
        self.codex = codex_home or Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
        self.cache = cache
        self.created = {}
        if cache is not None:
            try:
                value = json.loads(cache.read_text())
                if isinstance(value, dict):
                    self.created = {key: stamp for key, stamp in value.items() if type(stamp) is int}
            except (OSError, ValueError):
                pass

    def _chat_origins(self, db, candidates):
        # Orca expires operation receipts after about a day. Remember only
        # exact desktop creation evidence. A later click, resume or user
        # message must never promote an agent-created conversation.
        result = {}
        receipts = {}
        for sid, caller in db.execute("""
            SELECT r.session_id, json_extract(o.row_json, '$.callerKey')
              FROM agent_session_operations o JOIN agent_session_records r
                ON r.session_id = json_extract(o.row_json, '$.outcome.sessionId')
             WHERE json_extract(o.row_json, '$.outcome.status') = 'succeeded'
               AND json_extract(o.row_json, '$.recordedAt') = json_extract(r.record_json, '$.createdAt')
        """):
            receipts.setdefault(sid, set()).add(caller)
        for item in candidates:
            sid = item.session_id
            row = db.execute("""
                SELECT json_extract(record_json, '$.createdAt'),
                       json_extract(record_json, '$.provider'),
                       json_extract(record_json, '$.providerHandleChain[#-1].handle.threadId')
                  FROM agent_session_records
                 WHERE session_id = ? AND json_extract(record_json, '$.botContextKeys') IS NULL
                   AND json_extract(record_json, '$.location.executionHostId') = 'local'
            """, (sid,)).fetchone()
            if not row or type(row[0]) is not int or row[1] != item.agent:
                continue
            created, _, thread = row
            if sid in receipts:
                if receipts[sid] != {"desktop-renderer"}:
                    self.created.pop(sid, None)
                    continue
                self.created[sid] = created
            if self.created.get(sid) == created:
                result[sid] = thread
        return result

    def allowed(self, candidates: list[Candidate], children: set[str]) -> set[str]:
        if not candidates:
            return set()
        try:
            with _open(self.root / "orchestration.db") as db:
                blocked = _delegated(db, candidates)
        except sqlite3.Error:
            raise OrcaError("session_origin_unavailable", "Cannot check Orca worker assignments.") from None

        blocked.update(children)
        blocked.update(item.session_id for item in candidates if item.provider_id in children)
        roots = [item for item in candidates if item.session_id not in blocked]
        chats = [item for item in roots if item.kind == "chat"]
        original = self.created.copy()
        chat_threads = {}
        if chats:
            try:
                with _open(self.root / "agent-session-domain.db") as db:
                    chat_threads = self._chat_origins(db, chats)
            except sqlite3.Error:
                raise OrcaError("session_origin_unavailable", "Cannot check Orca chat origins.") from None
        if self.created != original and self.cache:
            from .controller import atomic_json
            try:
                atomic_json(self.cache, self.created)
            except OSError:
                pass  # Current evidence remains usable in memory.

        allowed = set()
        codex_threads = {}
        for item in roots:
            sid = item.session_id
            if item.kind == "chat":
                if sid not in chat_threads:
                    continue
                if item.agent != "codex":
                    allowed.add(sid)
                    continue
                thread = chat_threads[sid]
            else:
                # Terminal hooks from other providers have no verified
                # equivalent of Codex's thread_source on this runtime.
                if item.agent != "codex":
                    continue
                thread = item.provider_id
            if thread and thread not in children:
                codex_threads[sid] = thread
        if codex_threads:
            try:
                with _open(self.codex / "state_5.sqlite") as db:
                    allowed.update(sid for sid, tid in codex_threads.items() if _user_thread(db, tid))
            except sqlite3.Error:
                raise OrcaError("session_origin_unavailable", "Cannot check Codex thread origins.") from None
        return allowed
