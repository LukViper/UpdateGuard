"""Derives user notifications from assessment transitions, honouring per-device preferences."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.db.models import DeviceUpdate, Notification, NotificationPreference
from app.services.compatibility import STRONG_MATCHES

RISKY = ("POSTPONE", "AVOID")


@dataclass
class PendingNotification:
    kind: str
    title: str
    body: str


def transitions(prev: dict | None, new: dict, label: str, version: str, is_new_update: bool) -> list[PendingNotification]:
    out: list[PendingNotification] = []
    rec, level = new["recommendation"], new["risk_level"]
    subject = f"{label} {version}"
    if is_new_update:
        out.append(PendingNotification("new_update", f"New update: {subject}", f"Recommendation: {rec.replace('_', ' ')} (risk {new['risk_score']:.0f}, confidence {new['confidence_score']:.0f})."))
    if level == "critical" and (prev is None or prev["risk_level"] != "critical"):
        out.append(PendingNotification("critical_warning", f"Critical risk: {subject}", new["explanation"].get("summary", "")))
    if prev is not None and prev["recommendation"] == "INSTALL" and rec in RISKY:
        out.append(PendingNotification("became_risky", f"{subject} is no longer considered safe", f"Recommendation changed from INSTALL to {rec}. " + " ".join(new.get("reasons", [])[:2])))
    old_snap = (prev or {}).get("explanation", {}).get("issue_snapshot", {})
    for iid, snap in new["explanation"].get("issue_snapshot", {}).items():
        if iid not in old_snap and snap["match"] in STRONG_MATCHES and snap["severity"] in ("high", "critical") and prev is not None:
            out.append(PendingNotification("new_regression", f"New regression affecting your hardware: {subject}", snap["title"]))
    old_resolved = {str(r["issue_id"]) for r in (prev or {}).get("explanation", {}).get("resolved_by_this_update", [])}
    for r in new["explanation"].get("resolved_by_this_update", []):
        if prev is not None and str(r["issue_id"]) not in old_resolved:
            out.append(PendingNotification("issue_fixed", f"Fix available in {subject}", f"Officially fixed: {r['title']}"))
    for iid, snap in old_snap.items():
        if snap["status"] != "confirmed_fixed" and iid in new["explanation"].get("issue_snapshot", {}):
            now = new["explanation"]["issue_snapshot"][iid]
            if now["status"] == "confirmed_fixed" and snap["severity"] in ("high", "critical"):
                out.append(PendingNotification("issue_fixed", f"Issue marked fixed: {snap['title'][:120]}", f"Official status is now confirmed fixed. Check whether {subject} includes the fix."))
    return out


def preferences(db: Session, device_id: str) -> NotificationPreference:
    pref = db.get(NotificationPreference, device_id)
    if pref is None:
        pref = NotificationPreference(device_id=device_id)
        db.add(pref)
        db.flush()
    return pref


def emit(db: Session, du: DeviceUpdate, pending: list[PendingNotification]) -> list[Notification]:
    pref = preferences(db, du.device_id)
    created = []
    for p in pending:
        if not getattr(pref, p.kind, True):
            continue
        n = Notification(device_id=du.device_id, device_update_id=du.id, kind=p.kind, title=p.title[:300], body=p.body)
        db.add(n)
        created.append(n)
    return created
