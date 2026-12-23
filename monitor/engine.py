"""巡检编排：逐个检查目标、维护状态、收集本次更新。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from .checkers import CheckOutcome, check_target, truncate


@dataclass
class TargetRun:
    id: str
    name: str
    url: str
    status: str  # ok | new | changed | error
    error: str | None = None
    preview: str = ""
    last_changed: str | None = None
    changed_now: bool = False


@dataclass
class RunResult:
    targets: list[TargetRun] = field(default_factory=list)
    updates: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    state: dict = field(default_factory=dict)
    dirty: bool = False


def run(
    targets: list[dict],
    state: dict,
    fetcher=None,
    now: datetime | None = None,
    log: Callable[[str], None] = print,
) -> RunResult:
    now = now or datetime.now(timezone.utc)
    result = RunResult(state=state)
    state.setdefault("version", 1)
    state.setdefault("targets", {})

    for spec in targets:
        if not spec.get("enabled", True):
            continue
        tid = spec["id"]
        name = spec.get("name") or tid
        url = spec.get("url", "")
        prev = state["targets"].get(tid)
        try:
            outcome: CheckOutcome = check_target(spec, prev, fetcher)
        except Exception as exc:  # 单个目标失败不影响其他目标
            message = str(exc) or type(exc).__name__
            result.errors.append(f"{name}: {message}")
            log(f"[失败] {name}: {message}")
            result.targets.append(
                TargetRun(
                    id=tid,
                    name=name,
                    url=url,
                    status="error",
                    error=message,
                    preview=truncate(str((prev or {}).get("snapshot", "")), 300),
                    last_changed=(prev or {}).get("last_changed"),
                )
            )
            continue

        if outcome.baseline:
            state["targets"][tid] = {
                "fingerprint": outcome.fingerprint,
                "snapshot": outcome.snapshot,
                "last_changed": None,
            }
            result.dirty = True
            status = "new"
            log(f"[基线] {name}: 首次检查完成，已记录基线（本次不通知）")
        elif outcome.changed:
            changed_at = now.isoformat()
            state["targets"][tid] = {
                "fingerprint": outcome.fingerprint,
                "snapshot": outcome.snapshot,
                "last_changed": changed_at,
            }
            result.dirty = True
            status = "changed"
            result.updates.append(
                {
                    "id": tid,
                    "name": name,
                    "url": url,
                    "title": outcome.notify_title or f"【监控更新】{name} 有变化",
                    "body": outcome.notify_body,
                }
            )
            log(f"[更新] {name}")
        else:
            status = "ok"
            log(f"[正常] {name}: 无变化")

        result.targets.append(
            TargetRun(
                id=tid,
                name=name,
                url=url,
                status=status,
                error=None,
                preview=outcome.preview,
                last_changed=(state["targets"].get(tid) or {}).get("last_changed"),
                changed_now=status == "changed",
            )
        )
    return result
