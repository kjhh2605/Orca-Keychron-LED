"""Session-based F keys using the local desktop runtime, without a debug port."""
from __future__ import annotations

import json
import time
from typing import Callable

from .orca import (COMPLETE, RUNNING, UNKNOWN, WAITING, OrcaClient, OrcaError,
                   _number, _slot, tab_fact)
from .orca_compat import is_verified
from .origins import Candidate, UserSessions


def _identifier(value) -> bool:
    return isinstance(value, str) and 0 < len(value) <= 4096


def _local_agents(result: dict) -> dict:
    """Index live identities only. Never put raw agent rows in diagnostics."""
    rows = result.get("agents")
    if not isinstance(rows, list) or result.get("truncated") is not False:
        raise OrcaError("incomplete_agents", "Orca did not return a complete list of sessions.")
    agents = {}
    for row in rows:
        if not isinstance(row, dict):
            raise OrcaError("invalid_response", "Invalid Orca session.")
        if row.get("hostId") != "local" or row.get("kind") not in ("chat", "terminal"):
            continue
        sid = row.get("orcaSessionId")
        if not _identifier(sid):
            continue  # The initial terminal hook has not arrived yet.
        # The same session can be resumed in two terminal panes.
        agents.setdefault(sid, []).append(row)
    return agents


def _match(worktree: str, tab: dict, agents: dict):
    """A sleeping terminal can be listed as done. Require a live pane/handle."""
    tab_id = tab.get("id")
    if not _identifier(tab_id):
        return None
    if tab.get("type") == "agent-session":
        sid, kind = tab.get("sessionId"), "chat"
        status = tab.get("chatStatus")
        if not _identifier(sid) or tab_id != "agent-session:" + sid:
            return None
    elif tab.get("type") == "terminal":
        status, kind = tab.get("agentStatus"), "terminal"
        if not isinstance(status, dict) or tab.get("status") != "ready":
            return None
        sid = status.get("orcaSessionId")
        if not _identifier(sid) or status.get("resumeRetired") or status.get("connectionId"):
            return None
    else:
        return None
    matches = [row for row in agents.get(sid, ())
               if row.get("worktreeId") == worktree and row.get("kind") == kind
               and (kind == "chat" or row.get("terminalHandle") == tab.get("terminal"))]
    if len(matches) != 1:
        return None
    row = matches[0]
    if kind == "terminal":
        parent, leaf, handle = tab.get("parentTabId"), tab.get("leafId"), tab.get("terminal")
        if not all(map(_identifier, (parent, leaf, handle, tab.get("ptyId")))):
            return None
        pane = parent + ":" + leaf
        if (tab_id != parent + "::" + leaf or status.get("worktreeId") != worktree
                or status.get("tabId") != parent or status.get("paneKey") != pane
                or row.get("paneKey") != pane or row.get("terminalHandle") != handle
                or status.get("terminalHandle") != handle):
            return None
    return sid, row, status


def _child_ids(tab: dict):
    # A child can also appear as a standalone tab, before or after its parent.
    for key in ("agentStatus", "chatStatus"):
        signal = tab.get(key)
        if not isinstance(signal, dict):
            continue
        children = signal.get("subagents") or []
        if not isinstance(children, list):
            raise OrcaError("invalid_response", "Invalid subagent list.")
        for child in children:
            if isinstance(child, dict):
                for field in ("id", "sessionId", "orcaSessionId"):
                    if _identifier(child.get(field)):
                        yield child[field]


def _delegated(*sources):
    for obj in sources:
        if not isinstance(obj, dict):
            continue
        if any(obj.get(k) for k in ("parentSessionId", "parentAgentId", "isSubagent",
                                    "dispatchId", "automationRunId", "parentPaneKey")):
            return True
        job = obj.get("orchestration")
        if isinstance(job, dict) and (job.get("dispatchId") or job.get("parentPaneKey")):
            return True
    return False


def can_verify_session(snapshot):
    return snapshot["supported"] and any(
        row["id"] and row["selectable"] and row["id"] == snapshot["selected_id"]
        and row["state_name"] != "unknown" for row in snapshot["slots"])


class SessionClient(OrcaClient):
    """Pack sessions from F1, preserving the relative order of surviving keys."""

    def __init__(self, *, installed_version: str, origins=None, cache=None, previous_status=None, local_policy=None, **kwargs):
        super().__init__(**kwargs)
        self.installed_version = installed_version
        self.local_policy = local_policy
        self.origins = origins or UserSessions(self.rpc.metadata_path.parent, cache=cache)
        self.previous_status = previous_status
        self.positions = {}
        self.routes = {}
        self.active_workspace = None

    def _previous_order(self, runtime_id):
        # On a bridge restart, use only the old key order. Membership, state
        # and navigation targets always come from the live runtime.
        try:
            snapshot = json.loads(self.previous_status.read_text())["snapshot"]
            if (snapshot["source"] == "orca-sessions" and snapshot["runtime_id"] == runtime_id
                    and snapshot["supported"] is True and len(snapshot["slots"]) == 12):
                return {row["id"]: index for index, row in enumerate(snapshot["slots"], 1)
                        if row["index"] == index and _identifier(row["id"])}
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return {}

    def snapshot(self) -> dict:
        try:
            return self._snapshot()
        except OrcaError as error:
            self.routes = {}
            return {"supported": False, "reason": error.code, "message": str(error),
                    "slots": [_slot(i) for i in range(1, 13)], "selected_id": None}

    def _snapshot(self) -> dict:
        status, snapshots = self._read_inventory()
        runtime_id = status.get("runtimeId")
        version = status["appVersion"]
        if version != self.installed_version:
            raise OrcaError("orca_restart_required", "The running Orca version differs from the installed app.")
        if not _identifier(runtime_id) or type(status.get("authoritativeWindowId")) is not int:
            raise OrcaError("invalid_response", "Orca did not identify its desktop window.")
        agents = _local_agents(self.rpc.call("agent.list", expected_runtime_id=runtime_id))
        windows = self.rpc.call("window.list", expected_runtime_id=runtime_id).get("windows")
        if not isinstance(windows, list) or not all(isinstance(w, dict) for w in windows):
            raise OrcaError("invalid_response", "Orca did not return its desktop windows.")
        single = len(windows) == 1 and windows[0].get("live") is True and windows[0].get("kind") == "main"
        view = windows[0].get("view") if single else None
        active = view.get("activeWorkspace") if isinstance(view, dict) else None
        current = active.get("workspaceKey") if isinstance(active, dict) and active.get("hostId") == "local" else None
        now = self.clock()
        rows, routes, selected = {}, {}, None
        children, candidates = set(), []
        for workspace in snapshots:
            if (not isinstance(workspace, dict) or not _identifier(workspace.get("worktree"))
                    or not isinstance(workspace.get("tabs"), list)):
                raise OrcaError("invalid_response", "Invalid Orca workspace snapshot.")
            wid = workspace["worktree"]
            for tab in workspace["tabs"]:
                if not isinstance(tab, dict):
                    raise OrcaError("invalid_response", "Invalid Orca tab.")
                children.update(_child_ids(tab))
                match = _match(wid, tab, agents)
                if not match:
                    continue
                sid, agent, signal = match
                if _delegated(tab, agent, signal):
                    children.add(sid)
                    continue
                provider = signal.get("providerSession") if isinstance(signal, dict) else None
                pid = provider.get("id") if isinstance(provider, dict) else None
                candidates.append(Candidate(sid, agent["kind"], agent.get("agent"),
                                            pid if _identifier(pid) else None,
                                            agent.get("paneKey"), agent.get("terminalHandle")))
                if wid == current and workspace.get("activeTabId") == tab["id"] and tab.get("isActive") is True:
                    selected = sid
                elif sid in rows:
                    continue  # One key per session, preferring its selected pane.
                fact = tab_fact(wid, tab, now * 1000)
                state = fact["state"]
                # A transition may land between the two RPCs. Avoid publishing
                # the old turn as complete until the two views agree.
                if not isinstance(signal, dict) or signal.get("state") != agent.get("state"):
                    state = UNKNOWN
                stamp = agent.get("updatedAt")
                recency = stamp if _number(stamp) and 0 < stamp <= now * 1000 + 5000 else 0
                title = agent.get("title") or tab.get("title") or agent.get("agent") or agent["kind"]
                label = str(title)[:160]
                if agent.get("workspace") and agent["workspace"] != title:
                    label = str(agent["workspace"])[:48] + " · " + label
                end = fact["completed_at"] if state == COMPLETE else None
                rows[sid] = _slot(0, sid, label, state, kind=agent["kind"], updated_at=recency,
                                  selectable=single, completion_key=str(end) if _number(end) else None,
                                  completion_source=fact["completion_source"] if state == COMPLETE else None,
                                  outcome_verified=state == fact["state"] and fact["outcome_verified"])
                routes[sid] = {"worktree": "id:" + wid, "tabId": tab["id"]}
                if tab.get("type") == "terminal":
                    routes[sid]["leafId"] = tab["leafId"]

        def rank(sid):
            row = rows[sid]
            priority = {WAITING: 0, RUNNING: 1}.get(row["state"], 2)
            # More than 12 busy agents must not reshuffle the key row on
            # every tool call, which could prevent a full Bluetooth frame.
            resident = priority < 2 and sid in self.positions
            return priority, not resident, -row["updated_at"], sid

        allowed = self.origins.allowed(candidates, children) & rows.keys()
        chosen = sorted(allowed, key=rank)[:12]
        if self.previous_status is not None:
            self.positions = self._previous_order(runtime_id)
            self.previous_status = None
        # Rank decides membership. Stable sorting keeps the previous left-to-right
        # order, with newcomers in priority order after all surviving sessions.
        chosen.sort(key=lambda sid: self.positions.get(sid, 13))
        positions = {sid: index for index, sid in enumerate(chosen, start=1)}
        slots = [_slot(i) for i in range(1, 13)]
        for sid, index in positions.items():
            slots[index - 1] = {**rows[sid], "index": index}
        self.active_workspace = current
        self.positions = positions
        self.routes = {sid: routes[sid] for sid in chosen}
        verified = is_verified(version, sessions=True) or (
            self.local_policy is not None and is_verified(version, self.local_policy, sessions=True))
        return {"supported": True, "app_running": True, "source": "orca-sessions",
                "runtime_id": runtime_id, "window_id": status["authoritativeWindowId"],
                "active_view": "terminal", "selected_id": selected if selected in positions else None, "captured_at": now,
                "total_slots": len(allowed), "excluded_sessions": len(rows) - len(allowed),
                "slots": slots, "app_version": version,
                "compatibility": "verified" if verified else "unverified"}

    def _target(self, target_id):
        current = self.snapshot()
        if not current["supported"]:
            raise OrcaError(current["reason"], current["message"])
        if current["compatibility"] != "verified":
            raise OrcaError("unverified_orca_version", "Session navigation needs a verified Orca version.")
        if not any(row["id"] == target_id and row.get("selectable") for row in current["slots"]):
            raise OrcaError("target_unavailable", "The session is no longer available.")
        return current, self.routes[target_id]

    def select(self, target_id: str, before_dispatch: Callable[[dict], None] | None = None) -> dict:
        current, route = self._target(target_id)
        runtime_id = current["runtime_id"]
        workspace = route["worktree"][3:]
        if before_dispatch:
            before_dispatch(current)
        # In 1.4.324 an editor focus event for a chat in a background
        # workspace is ignored. Move the host there first, then re-check the
        # exact tab, event budget and foreground before dispatching tab focus.
        if "leafId" not in route and self.active_workspace != workspace:
            result = self.rpc.call("worktree.activate",
                                   {"worktree": route["worktree"], "navigation": "host", "notifyClients": False},
                                   expected_runtime_id=runtime_id)
            if result.get("activated") is not True or result.get("worktreeId") != workspace:
                raise OrcaError("activation_unconfirmed", "Orca did not accept the chat workspace.")
            deadline = time.monotonic() + 0.65
            while True:
                updated, actual = self._target(target_id)
                if (actual != route or updated["runtime_id"] != runtime_id
                        or updated["window_id"] != current["window_id"]):
                    raise OrcaError("target_unavailable", "The session moved during activation.")
                if self.active_workspace == workspace:
                    break
                if time.monotonic() >= deadline:
                    raise OrcaError("activation_unconfirmed", "The chat workspace did not become active.")
                time.sleep(0.04)
            if before_dispatch:
                before_dispatch(updated)
        result = self.rpc.call("session.tabs.activate",
                               {**route, "notifyClients": False, "navigation": "host", "intent": "user"},
                               expected_runtime_id=runtime_id)
        # A split-pane change can return the old activeTabId while the
        # renderer is processing focus. Only accept a reply naming this live
        # tab. Controller._verify_selection still has to see the chosen pane.
        tabs = result.get("tabs")
        pending = isinstance(tabs, list) and any(isinstance(tab, dict) and tab.get("id") == route["tabId"]
                                                for tab in tabs)
        if result.get("worktree") != workspace or (result.get("activeTabId") != route["tabId"] and not pending):
            raise OrcaError("activation_unconfirmed", "Orca did not accept the requested tab.")
        return {"accepted": True, "target_id": target_id, "window_id": current["window_id"],
                "selection_verified": False}
