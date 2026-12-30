"""Conservative local reservations. Cloud balances always come from fresh CLI checks."""
import argparse
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR
from pathlib import Path

from provider_cli import ProviderError


DEFAULT_LEDGER = Path(__file__).parent / ".runs" / "limits" / "reservations.sqlite3"
SCALE = 1_000_000


def micro(value, *, up=False):
    try:
        n = Decimal(str(value))
        if n.is_finite() and 0 <= n <= 1_000_000_000:
            return int((n * SCALE).to_integral_value(rounding=ROUND_CEILING if up else ROUND_FLOOR))
    except InvalidOperation:
        pass
    raise ProviderError("Invalid budget value")


def bounds(provider, balance, requested):
    if provider == "benchmarks":
        reserve = micro(os.getenv("BENCHMARKS_RESERVE_USD", "10"), up=True)
        remaining = Decimal(min(micro(balance["daily_usd"]), micro(balance["monthly_usd"]) - reserve)) / SCALE
        return (requested, max(0, remaining), os.getenv("BENCHMARKS_DAILY_USD", "3"),
                os.getenv("BENCHMARKS_MONTHLY_USD", "90"))
    if provider == "kaggle":
        return (Decimal(requested) / 3600, balance["gpu_hours"],
                os.getenv("KAGGLE_DAILY_GPU_HOURS"), os.getenv("KAGGLE_MONTHLY_GPU_HOURS"))
    if provider == "colab":
        return (requested, balance["units"], os.getenv("COLAB_DAILY_UNITS"), os.getenv("COLAB_MONTHLY_UNITS"))
    raise ProviderError("Unknown budget pool")


class Ledger:
    def __init__(self, path=DEFAULT_LEDGER):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with closing(self.connect()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS reservations (
                ref TEXT PRIMARY KEY, provider TEXT NOT NULL, day TEXT NOT NULL,
                reserved INTEGER NOT NULL, settled INTEGER, active INTEGER NOT NULL)""")

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def reserve(self, ref, provider, requested, balance, *, now=None):
        day = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date().isoformat()
        amount, available, daily, monthly = bounds(provider, balance, requested)
        amount = micro(amount, up=True)
        if amount <= 0:
            raise ProviderError("A positive reservation is required")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM reservations WHERE ref=?", (ref,)).fetchone():
                raise ProviderError("Already reserved. Reconcile this job")
            held, today, month = db.execute("""SELECT
                coalesce(sum(reserved) FILTER (WHERE active=1),0),
                coalesce(sum(coalesce(settled,reserved)) FILTER (WHERE day=?),0),
                coalesce(sum(coalesce(settled,reserved)) FILTER (WHERE substr(day,1,7)=?),0)
                FROM reservations WHERE provider=?""", (day, day[:7], provider)).fetchone()
            if provider == "colab" and held:
                raise ProviderError("An existing Colab reservation must be reconciled first")
            if held + amount > micro(available):
                raise ProviderError("Insufficient unreserved quota")
            for used, cap in [(today, daily), (month, monthly)]:
                if cap is not None and used + amount > micro(cap):
                    raise ProviderError("Insufficient unreserved quota or local budget")
            db.execute("INSERT INTO reservations VALUES(?,?,?,?,NULL,1)", (ref, provider, day, amount))

    def close(self, ref, actual=None):
        # Without a verified charge the full ceiling still counts against local caps.
        value = None if actual is None else micro(actual, up=True)
        with closing(self.connect()) as db, db:
            db.execute("UPDATE reservations SET active=0,settled=coalesce(settled,?) WHERE ref=?",
                       (value, ref))

    def settle(self, ref, actual):
        """Record one independently confirmed charge after the provider has stopped."""
        with closing(self.connect()) as db, db:
            row = db.execute("""UPDATE reservations SET settled=?
                WHERE ref=? AND active=0 AND settled IS NULL""", (micro(actual, up=True), ref))
            if not row.rowcount:
                raise ProviderError("Unknown, active or already settled reservation")

    def entries(self):
        with closing(self.connect()) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute("""SELECT ref,provider,day,active,
                reserved/1000000.0 AS ceiling, settled/1000000.0 AS confirmed FROM reservations
                ORDER BY day, ref""")]


def compare(local_seconds, setup_seconds, remote_seconds, tasks, *, expires_in=None,
            remaining_seconds=None, eligible=False):
    """Advisory only. Never start a job or treat an unverified balance as credit."""
    values = (local_seconds, setup_seconds, remote_seconds)
    if type(tasks) is not int or tasks < 1:
        raise ValueError("A positive task count is required")
    for value in values:
        micro(value)
    for value in (expires_in, remaining_seconds):
        if value is not None:
            micro(value)
    local = tasks * local_seconds
    remote = setup_seconds + tasks * remote_seconds
    fits = (eligible and remaining_seconds is not None and remote <= remaining_seconds
            and (expires_in is None or remote <= expires_in))
    expiring = bool(fits and expires_in is not None and remote <= expires_in < remaining_seconds)
    return dict(local_s=local, remote_s=remote, eligible=fits, expires_unused=expiring,
                prefer_remote=bool(fits and (remote < local or expiring)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    actions = parser.add_subparsers(dest="action")
    settle = actions.add_parser("settle", help="Record a verified usage amount for a closed reservation")
    settle.add_argument("ref")
    settle.add_argument("amount")
    advice = actions.add_parser("compare", help="Compare estimated durations. Never allocate resources")
    advice.add_argument("--tasks", type=int, required=True)
    for key in ("local", "setup", "remote", "remaining", "expires"):
        advice.add_argument("--" + key, type=float, required=key != "expires", metavar="SECONDS")
    advice.add_argument("--eligible", action="store_true")
    args = parser.parse_args()
    try:
        if args.action == "compare":
            result = compare(args.local, args.setup, args.remote, args.tasks, eligible=args.eligible,
                             remaining_seconds=args.remaining, expires_in=args.expires)
        else:
            local = Ledger(args.ledger)
            if args.action == "settle":
                local.settle(args.ref, args.amount)
            result = local.entries()
        print(json.dumps(result, indent=2))
    except (ProviderError, ValueError) as error:
        parser.error(str(error))
