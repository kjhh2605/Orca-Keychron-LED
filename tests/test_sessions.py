"""Synthetic Orca 1.4.324 runtime and minimal read-only provenance schemas."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from orca_led.orca import COMPLETE, ERROR, IDLE, RUNNING, UNKNOWN, WAITING, OrcaError, OrcaClient
from orca_led.origins import UserSessions
from orca_led.sessions import SessionClient
from orca_led.controller import navigation_action, states_from_snapshot

NOW = 1800000000
STAMP = NOW * 1000


def signal(state, outcome=None):
    main = dict(state=state, stateStartedAt=STAMP)
    if outcome:
        main["outcome"] = outcome
    return dict(state=state, mainAgent=main, evidenceObservedAt=STAMP, prompt="private-input")


class Runtime:
    def __init__(self):
        self.calls = []
        self.version = "1.4.324"
        self.tabs = []
        self.agents = []
        self.active = None
        self.windows = [dict(kind="main", live=True, view=dict(
            activeWorkspace=dict(hostId="local", workspaceKey="repo::/project")))]
        self.truncated = False
        self.refuse = False
        self.delayed = False

    def call(self, method, params=None, *, expected_runtime_id=None):
        self.calls.append((method, params, expected_runtime_id))
        if method == "status.get":
            return dict(runtimeId="run", authoritativeWindowId=1, graphStatus="ready",
                        desktopWindowStatus="available", appVersion=self.version)
        if method == "session.tabs.listAll":
            return {"snapshots": [dict(worktree="repo::/project", activeTabId=self.active, tabs=self.tabs)]}
        if method == "agent.list":
            return dict(agents=self.agents, truncated=self.truncated)
        if method == "window.list":
            return dict(windows=self.windows)
        if method == "worktree.activate":
            self.windows[0]["view"]["activeWorkspace"]["workspaceKey"] = "repo::/project"
            return {"activated": True, "worktreeId": "repo::/project"}
        if method == "session.tabs.activate":
            if self.delayed:
                return dict(activeTabId=self.active, tabs=self.tabs, worktree="repo::/project")
            return dict(activeTabId=None if self.refuse else params["tabId"], worktree="repo::/project")
        raise AssertionError(method)


class SessionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.rpc = Runtime()
        self.cache = self.root / "origins.json"
        self.sql("orchestration.db", "CREATE TABLE dispatch_contexts (assignee_orca_session_id,assignee_pane_key,assignee_handle)")
        self.sql("orchestration.db", "CREATE TABLE worker_terminal_resources (pane_key,terminal_handle,resume_session)")
        self.sql("agent-session-domain.db", "CREATE TABLE agent_session_records (session_id PRIMARY KEY,record_json)")
        self.sql("agent-session-domain.db", "CREATE TABLE agent_session_operations (row_json)")
        self.sql("state_5.sqlite", "CREATE TABLE threads (id PRIMARY KEY,thread_source,source,agent_path,agent_role,attached_thread_parent_id)")
        self.sql("state_5.sqlite", "CREATE TABLE thread_spawn_edges (child_thread_id)")
        self.client = self.start()

    def sql(self, name, query, params=()):
        db = sqlite3.connect(self.root / name)
        try:
            with db:
                db.execute(query, params)
        finally:
            db.close()

    def start(self, previous_status=None):
        return SessionClient(rpc=self.rpc, installed_version=self.rpc.version, clock=lambda: NOW,
                             previous_status=previous_status,
                             origins=UserSessions(self.root, self.root, self.cache))

    def add(self, sid, state="working", *, chat=True, caller="desktop-renderer", agent="codex",
            thread_source="user", outcome=None, bot=False, recorded=123, stamp=STAMP):
        kind = "chat" if chat else "terminal"
        row = dict(kind=kind, hostId="local", worktreeId="repo::/project", orcaSessionId=sid,
                   title="same title", state=state, updatedAt=stamp, agent=agent,
                   lastAssistantMessage="private-reply")
        self.rpc.agents.append(row)
        pid = "provider-" + sid
        self.sql("state_5.sqlite", "INSERT INTO threads VALUES(?,?,?,NULL,NULL,NULL)",
                 (pid, thread_source, "vscode" if chat else "cli"))
        status = signal(state, outcome)
        if chat:
            tab = dict(type="agent-session", id="agent-session:" + sid, sessionId=sid,
                       agent=agent, chatStatus=status, isActive=False)
            record = dict(createdAt=123, location=dict(executionHostId="local"), provider=agent,
                          providerHandleChain=[dict(handle=dict(threadId=pid))])
            if bot:
                record["botContextKeys"] = {"id": "bot"}
            self.sql("agent-session-domain.db", "INSERT INTO agent_session_records VALUES(?,?)",
                     (sid, json.dumps(record)))
            self.receipt(sid, caller, recorded)
        else:
            row.update(paneKey="parent:" + sid, terminalHandle="term-" + sid)
            status.update(orcaSessionId=sid, tabId="parent", worktreeId=row["worktreeId"],
                          paneKey=row["paneKey"], terminalHandle=row["terminalHandle"],
                          providerSession={"id": pid}, agentType=agent)
            tab = dict(type="terminal", id="parent::" + sid, parentTabId="parent", leafId=sid,
                       terminal=row["terminalHandle"], ptyId="pty-" + sid, status="ready",
                       isActive=False, agentStatus=status)
        self.rpc.tabs.append(tab)
        return tab

    def receipt(self, sid, caller, recorded):
        op = dict(callerKey=caller, recordedAt=recorded, outcome=dict(sessionId=sid, status="succeeded"))
        self.sql("agent-session-domain.db", "INSERT INTO agent_session_operations VALUES(?)", (json.dumps(op),))

    def assigned(self):
        result = self.client.snapshot()
        self.assertTrue(result["supported"], result)
        self.assertEqual(len(result["slots"]), 12)
        self.assertNotIn("private-", json.dumps(result))
        return {s["id"]: s for s in result["slots"] if s["id"]}

    def test_same_workspace_and_title_separate_keys_and_stable_turn_end(self):
        a = self.add("first")
        b = self.add("second", "waiting")
        b["isActive"] = True
        self.rpc.active = b["id"]
        self.assertEqual(self.client.snapshot()["selected_id"], "second")
        rows = self.assigned()
        self.assertEqual(rows["first"]["index"], 2)
        self.assertEqual(rows["second"]["index"], 1)
        a["chatStatus"] = signal("done", "success")
        self.rpc.agents[0].update(state="done")
        self.rpc.agents[1].update(state="working")
        b["chatStatus"] = signal("working")
        self.rpc.tabs.reverse()
        rows = self.assigned()
        self.assertEqual((rows["first"]["index"], rows["first"]["state"]), (2, COMPLETE))
        self.assertEqual(rows["first"]["completion_key"], str(STAMP))
        self.assertTrue(rows["first"]["outcome_verified"])
        self.assertEqual(rows["second"]["state"], RUNNING)

    def test_close_middle_compacts_leds_and_navigation_in_previous_key_order(self):
        self.add("a")
        middle = self.add("b")
        terminal = self.add("c", chat=False)
        self.add("d", "done", outcome="success")
        self.assertEqual(list(self.assigned()), ["a", "b", "c", "d"])
        self.rpc.tabs.remove(middle)
        self.rpc.tabs.reverse()
        self.rpc.agents[2].update(state="waiting")
        terminal["agentStatus"].update(state="waiting", mainAgent=signal("waiting")["mainAgent"])
        terminal["isActive"] = True
        self.rpc.active = terminal["id"]
        result = self.client.snapshot()
        self.assertEqual([r["id"] for r in result["slots"]], ["a", "c", "d"] + [None] * 9)
        self.assertEqual(states_from_snapshot(result), (RUNNING, WAITING, COMPLETE) + (0,) * 9)
        self.assertEqual(result["selected_id"], "c")
        self.assertEqual(navigation_action(result, 1, "other")["target_id"], "c")
        self.assertEqual(navigation_action(result, 3, "other")["action"], "none")
        self.client.select("c")
        self.assertEqual(self.rpc.calls[-1][1]["leafId"], "c")

    def test_close_multiple_append_new_then_close_all(self):
        tabs = [self.add(i) for i in "abcde"]
        self.assertEqual(list(self.assigned()), list("abcde"))
        self.rpc.tabs = [tabs[4], tabs[1]]
        self.add("new", "waiting")
        self.assertEqual(self.client.snapshot()["total_slots"], 3)
        self.assertEqual(self.client.positions, {"b": 1, "e": 2, "new": 3})
        self.rpc.tabs.clear()
        self.assertEqual(states_from_snapshot(self.client.snapshot()), (0,) * 12)
        self.assertEqual(self.client.positions, {})
        self.add("later")
        self.assertEqual(self.assigned()["later"]["index"], 1)

    def test_bridge_update_packs_old_keys_using_only_live_sessions_in_same_runtime(self):
        tabs = [self.add(i) for i in "abcd"]
        old = self.client.snapshot()
        self.rpc.tabs.remove(tabs[0])
        self.rpc.agents[3].update(updatedAt=STAMP+1)
        # Old versions left a hole even in the status saved on shutdown.
        old["slots"][1]["id"] = None
        self.rpc.tabs.remove(tabs[1])
        path = self.root / "status.json"
        path.write_text(json.dumps({"snapshot": old}))
        self.client = self.start(path)
        self.assertEqual(list(self.assigned()), ["c", "d"])
        self.assertEqual(self.client.positions, {"c": 1, "d": 2})
        self.assertNotIn("a", self.client.routes)
        old["runtime_id"] = "other"
        path.write_text(json.dumps({"snapshot": old}))
        self.client = self.start(path)
        self.assertEqual(list(self.assigned()), ["d", "c"])
        path.write_text("broken")
        self.client = self.start(path)
        self.assertEqual(list(self.assigned()), ["d", "c"])

    def test_user_chat_and_terminal_only(self):
        self.add("manual")
        self.add("manual-cli", chat=False)
        self.add("delegate", thread_source="subagent")
        self.add("helper", chat=False, thread_source="subagent")
        self.add("review", chat=False, thread_source="guardian_review")
        self.add("agent-created", caller="trusted-local:agent-start")
        self.receipt("agent-created", "desktop-renderer", 999)
        self.add("bot", bot=True)
        self.add("no-creation-proof", recorded=999)
        self.add("other-provider", agent="claude")
        self.add("unconfirmed-terminal", chat=False, agent="claude")
        self.assertEqual(set(self.assigned()), {"manual", "manual-cli", "other-provider"})

    def test_native_children_and_orca_delegation_never_claim_a_slot(self):
        parent = self.add("lead", chat=False)
        parent["agentStatus"]["subagents"] = [{"id": "provider-child"}, {"orcaSessionId": "other"}]
        self.add("child")
        self.add("other")
        self.add("task", chat=False)["agentStatus"]["orchestration"] = {"dispatchId": "dispatch"}
        self.add("worker", chat=False)
        self.add("resumed", chat=False)
        self.add("chat-worker")
        self.add("edge")
        self.sql("orchestration.db", "INSERT INTO dispatch_contexts VALUES(NULL,'parent:worker','term-worker')")
        self.sql("orchestration.db", "INSERT INTO dispatch_contexts VALUES('chat-worker',NULL,NULL)")
        self.sql("orchestration.db", "INSERT INTO worker_terminal_resources VALUES(NULL,NULL,?)",
                 (json.dumps({"providerSession": {"id": "provider-resumed"}}),))
        self.sql("state_5.sqlite", "INSERT INTO thread_spawn_edges VALUES('provider-edge')")
        self.assertEqual(set(self.assigned()), {"lead"})
        with self.assertRaises(OrcaError):
            self.client.select("child")
        self.assertFalse(any(op == "session.tabs.activate" for op, _, _ in self.rpc.calls))

    def test_expired_creation_proof_cache_is_bound_to_session_and_creation_time(self):
        self.add("root")
        self.add("bot", bot=True)
        self.assigned()
        self.assertEqual(json.loads(self.cache.read_text()), {"root": 123})
        self.sql("agent-session-domain.db", "DELETE FROM agent_session_operations")
        self.client = self.start()
        self.assertEqual(set(self.assigned()), {"root"})
        self.sql("agent-session-domain.db", """UPDATE agent_session_records
                 SET record_json=json_set(record_json,'$.createdAt',456)""")
        self.assertFalse(self.assigned())

    def test_missing_evidence_database_cannot_create_it_or_expose_all_sessions(self):
        self.add("lead")
        path = self.root / "orchestration.db"
        path.unlink()
        self.assertEqual(self.client.snapshot()["reason"], "session_origin_unavailable")
        self.assertFalse(path.exists())

    def test_stale_missing_mismatched_or_remote_terminal_never_opens(self):
        self.add("ok", chat=False)
        self.add("sleep", chat=False)["status"] = "pending-handle"
        self.add("remote", chat=False)
        self.rpc.agents[-1]["hostId"] = "ssh:host"
        self.add("bad", chat=False)["agentStatus"]["terminalHandle"] = "replaced"
        self.add("retired", chat=False)["agentStatus"]["resumeRetired"] = True
        self.add("shell", chat=False).pop("agentStatus")
        self.assertEqual(set(self.assigned()), {"ok"})
        self.rpc.tabs[0]["agentStatus"]["orcaSessionId"] = "new-conversation"
        with self.assertRaises(OrcaError):
            self.client.select("ok")

    def test_state_evidence_and_cancellation(self):
        self.add("fail", "done", outcome="failure")
        self.add("stop", "done", outcome="cancellation")
        self.add("ask", "blocked")
        self.add("no-evidence", "done").pop("chatStatus")
        self.add("race", "done", outcome="success")
        self.rpc.agents[-1]["state"] = "working"
        term = self.add("long", chat=False)
        term["agentStatus"]["stateObservedAt"] = STAMP - 4000000
        self.assertEqual({sid: row["state"] for sid, row in self.assigned().items()},
                         dict(fail=ERROR, stop=IDLE, ask=WAITING, race=UNKNOWN, long=RUNNING,
                              **{"no-evidence": UNKNOWN}))

    def test_new_waiting_session_replaces_only_one_key_with_12_running(self):
        for n in range(13):
            self.add(str(n), stamp=STAMP-n)
        first = self.assigned()
        self.assertNotIn("12", first)
        self.rpc.agents[-1]["updatedAt"] = STAMP + 1
        self.assertEqual(self.assigned(), first)
        self.add("question", "waiting")
        after = self.assigned()
        self.assertEqual(len(after), 12)
        self.assertIn("question", after)
        for sid in set(first) & set(after):
            self.assertEqual(first[sid]["index"], after[sid]["index"])

    def test_exact_tab_and_pane_navigation_never_sends_input(self):
        self.add("one", chat=False)
        self.add("two", chat=False)
        self.add("three")
        self.client.select("two")
        self.assertEqual(self.rpc.calls[-1], ("session.tabs.activate", {
            "worktree": "id:repo::/project", "tabId": "parent::two", "leafId": "two",
            "intent": "user", "navigation": "host", "notifyClients": False}, "run"))
        self.client.select("three")
        self.assertEqual(self.rpc.calls[-1][1]["tabId"], "agent-session:three")
        self.assertNotIn("leafId", self.rpc.calls[-1][1])
        self.rpc.refuse = True
        with self.assertRaises(OrcaError) as caught:
            self.client.select("one")
        self.assertEqual(caught.exception.code, "activation_unconfirmed")

    def test_chat_cross_workspace_waits_and_revalidates_before_focus(self):
        self.add("new")
        self.rpc.windows[0]["view"]["activeWorkspace"]["workspaceKey"] = "elsewhere"
        checks = []
        self.client.select("new", lambda _: checks.append(self.client.active_workspace))
        self.assertEqual(checks, ["elsewhere", "repo::/project"])
        commands = [(m, params, rt) for m, params, rt in self.rpc.calls if m.endswith(".activate")]
        self.assertEqual([m for m, _, _ in commands], ["worktree.activate", "session.tabs.activate"])
        self.assertTrue(all(p["navigation"] == "host" and p["notifyClients"] is False and rt == "run"
                            for _, p, rt in commands))

    def test_cross_workspace_focus_aborts_if_user_moves_during_activation(self):
        self.add("new")
        self.rpc.windows[0]["view"]["activeWorkspace"]["workspaceKey"] = "elsewhere"
        def check(_):
            if self.client.active_workspace == "repo::/project":
                raise RuntimeError("input expired")
        with self.assertRaisesRegex(RuntimeError, "input expired"):
            self.client.select("new", check)
        self.assertFalse(any(m == "session.tabs.activate" for m, _, _ in self.rpc.calls))

    def test_split_focus_acceptance_can_precede_selection_confirmation(self):
        self.rpc.active = self.add("first", chat=False)["id"]
        self.add("second", chat=False)
        self.rpc.delayed = True
        result = self.client.select("second")
        self.assertTrue(result["accepted"])
        self.assertFalse(result["selection_verified"])
        self.assertEqual([op for op, _, _ in self.rpc.calls if op.endswith(".activate")], ["session.tabs.activate"])

    def test_multiple_windows_version_change_or_partial_list_fail_closed(self):
        self.add("a")
        self.rpc.windows *= 2
        self.assertFalse(self.assigned()["a"]["selectable"])
        with self.assertRaises(OrcaError):
            self.client.select("a")
        self.rpc.windows.pop()
        self.rpc.truncated = True
        self.assertEqual(self.client.snapshot()["reason"], "incomplete_agents")
        self.rpc.truncated = False
        self.rpc.version = "9.0.0"
        self.assertEqual(self.client.snapshot()["reason"], "orca_restart_required")
        self.client = self.start()
        self.assertEqual(self.client.snapshot()["compatibility"], "unverified")
        with self.assertRaises(OrcaError):
            self.client.select("a")
        self.assertFalse(any(op == "session.tabs.activate" for op, _, _ in self.rpc.calls))

    def test_local_verification_is_live_and_version_specific(self):
        from unittest.mock import patch
        from contextlib import redirect_stdout
        from io import StringIO
        from orca_led.__main__ import verify_sessions

        self.rpc.version = "9.0.0"
        self.rpc.active = self.add("first", chat=False)["id"]
        client = self.start()
        policy = self.root / "session-compat.json"
        client.local_policy = policy
        policy.write_text("invalid")
        self.assertEqual(client.snapshot()["compatibility"], "unverified")
        with patch("orca_led.orca_compat.OrcaBundle") as bundle, \
                patch("orca_led.sessions.SessionClient", return_value=client), \
                patch("orca_led.__main__.Path", return_value=policy), redirect_stdout(StringIO()):
            bundle.return_value.version = self.rpc.version
            self.rpc.windows *= 2
            self.assertEqual(verify_sessions(), 2)
            self.assertEqual(policy.read_text(), "invalid")
            self.rpc.windows.pop()
            self.assertEqual(verify_sessions(), 2)
            self.rpc.tabs[0]["isActive"] = True
            self.assertEqual(verify_sessions(), 0)
            self.assertEqual(client.snapshot()["compatibility"], "verified")
            saved = policy.read_bytes()
            self.rpc.version = "9.0.1"
            self.assertEqual(verify_sessions(), 1)
            self.assertEqual(policy.read_bytes(), saved)
            client.installed_version = self.rpc.version
            self.assertEqual(client.snapshot()["compatibility"], "unverified")

    def test_workspace_compatibility_reads_new_chat_status(self):
        self.add("a", "done", outcome="success")
        summary = OrcaClient(rpc=self.rpc).inventory()["workspaces"]["repo::/project"]
        self.assertEqual(summary["state"], COMPLETE)
        self.assertEqual(summary["agents"][0]["status_source"], "chat_status")
