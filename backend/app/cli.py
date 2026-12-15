"""Command-line entry point: `updateguard-backend {serve,migrate,assess-profile,refresh-resolutions}`."""

from __future__ import annotations

import argparse
import json
import os
import sys

from sqlalchemy import select


def _serve(args) -> int:
    import uvicorn

    from app.core.config import get_settings

    settings = get_settings()
    port = int(args.port or os.environ.get("PORT", "8000"))
    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=port,
        proxy_headers=True,
        forwarded_allow_ips=settings.forwarded_allow_ips,
    )
    return 0


def _migrate(_args) -> int:
    from app.core.config import get_settings
    from app.db.migrate import upgrade

    upgrade(get_settings().database_url)
    print("database is at the latest revision")
    return 0


def _assess_profile(args) -> int:
    """Runs the full pipeline synchronously for a sysprobe `--matching` profile."""
    from app.core.config import get_settings
    from app.core.logging import configure_logging
    from app.db.migrate import upgrade
    from app.db.models import Device, DeviceUpdate, RiskAssessment
    from app.db.session import init_engine, session_scope
    from app.schemas.profile import MatchingProfile
    from app.services.devices import register_device, store_profile
    from app.services.pipeline import Pipeline

    settings = get_settings()
    configure_logging(settings.log_level)
    init_engine(settings.database_url)
    upgrade(settings.database_url)
    raw = sys.stdin.read() if args.profile == "-" else open(args.profile, encoding="utf-8").read()
    profile = MatchingProfile.model_validate_json(raw)
    pipeline = Pipeline(settings)
    with session_scope() as db:
        device = db.get(Device, args.device_id) if args.device_id else None
        if device is None:
            device, _ = register_device(db, profile.os.family, "cli")
        store_profile(db, device, profile)
        summary = pipeline.assess_device(db, device, force_refresh=args.force)
        rows = []
        for du in db.scalars(select(DeviceUpdate).where(DeviceUpdate.device_id == device.id, DeviceUpdate.status == "pending")):
            a = db.scalar(select(RiskAssessment).where(RiskAssessment.device_update_id == du.id, RiskAssessment.is_current.is_(True)))
            rows.append(
                {
                    "update": f"{du.component_label}: {du.current_version or '?'} -> {du.target_version}",
                    "recommendation": a.recommendation if a else None,
                    "risk": a.risk_score if a else None,
                    "confidence": a.confidence_score if a else None,
                    "summary": (a.explanation or {}).get("summary") if a else None,
                    "coverage": (a.coverage or {}) if a else None,
                    "problems": [(p["title"][:90], p["match_level"], p["independent_reporters"]) for p in (a.explanation or {}).get("reported_problems", [])[:5]] if a else [],
                }
            )
        out = {"device_id": device.id, "discovery": summary.discovery, "manual_checks": summary.manual_checks, "updates": rows}
    if args.json:
        print(json.dumps(out, indent=2, default=str))
        return 0
    print(f"device {out['device_id']}")
    for s in out["discovery"]:
        print(f"  source {s['source_key']:<24} {s['status']:<12} {s.get('message') or ''}")
    for r in rows:
        print(f"\n{r['update']}\n  {r['recommendation']}  risk {r['risk']}  confidence {r['confidence']}\n  {r['summary']}")
        cov = r["coverage"] or {}
        print(f"  sources searched: {cov.get('succeeded')}/{cov.get('applicable')}")
        for key, s in (cov.get("sources") or {}).items():
            print(f"    {key:<28} {s['status']:<12} items={s['items']}{' (cached)' if s.get('cached') else ''} {s.get('message') or ''}")
        for p in r["problems"]:
            print(f"    - {p[0]} [{p[1]}, {p[2]} independent]")
    for m in out["manual_checks"]:
        print(f"\nmanual check: {m['component_label']} ({m['vendor']}): {m['official_url']}")
    return 0


def _refresh_resolutions(_args) -> int:
    from app.core.config import get_settings
    from app.db.session import init_engine, session_scope
    from app.services.http import HttpClient
    from app.services.resolution import refresh_tracker_statuses

    settings = get_settings()
    init_engine(settings.database_url)
    with session_scope() as db:
        print(f"{refresh_tracker_statuses(db, HttpClient(settings))} tracker report(s) changed")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="updateguard-backend")
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the API server")
    s.add_argument("--host", default="0.0.0.0")
    s.add_argument("--port", type=int, default=None, help="defaults to $PORT or 8000")
    s.set_defaults(fn=_serve)
    sub.add_parser("migrate", help="apply database migrations").set_defaults(fn=_migrate)
    a = sub.add_parser("assess-profile", help="assess a sysprobe --matching profile synchronously")
    a.add_argument("profile", help="path to profile JSON, or - for stdin")
    a.add_argument("--device-id", help="reuse an existing device (keeps history)")
    a.add_argument("--force", action="store_true", help="ignore the per-query cache")
    a.add_argument("--json", action="store_true")
    a.set_defaults(fn=_assess_profile)
    sub.add_parser("refresh-resolutions", help="re-read official tracker statuses").set_defaults(fn=_refresh_resolutions)
    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
