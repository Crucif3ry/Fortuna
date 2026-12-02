"""Service market.

  python -m market pipeline   # enrichissement + cours + calcul (une fois)
  python -m market analytics  # recalcul des portefeuilles seulement
  python -m market schedule   # planificateur (mode conteneur)
  python -m market photos DIR # importe des photos fournies à la main (DIR/<slug>.jpg)
"""
from __future__ import annotations

import argparse
import logging
import os
import threading

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from fortuna_common.http import RateLimitedClient
from fortuna_common.logs import setup_logging
from fortuna_common.migrate import wait_for_db

from . import jobs, photos

log = logging.getLogger("market")
_running = threading.Lock()


def pipeline() -> None:
    if not _running.acquire(blocking=False):
        log.info("Calcul déjà en cours, ignoré")
        return
    http = RateLimitedClient()
    try:
        for step in (jobs.refresh_fx, jobs.enrich, jobs.refresh_prices):
            try:
                step(http)
            except Exception:  # noqa: BLE001 — une source de marché indisponible ne bloque pas le calcul
                log.exception("Étape %s en erreur", step.__name__)
        jobs.compute_all()
        try:
            photos.refresh_photos(http)
        except Exception:  # noqa: BLE001
            log.exception("Photos en erreur")
    finally:
        http.close()
        _running.release()


def on_new_data() -> None:
    if jobs.ingest_changed_since_last_compute():
        log.info("Nouvelles déclarations détectées : recalcul")
        pipeline()


def main() -> None:
    setup_logging()
    ap = argparse.ArgumentParser(prog="market")
    ap.add_argument("cmd", choices=["pipeline", "analytics", "schedule", "photos"])
    ap.add_argument("folder", nargs="?", help="dossier de photos <slug>.jpg (commande photos)")
    args = ap.parse_args()
    wait_for_db()
    if args.cmd == "pipeline":
        pipeline()
    elif args.cmd == "photos":
        if not args.folder:
            ap.error("photos : dossier requis")
        photos.import_photos(args.folder)
    elif args.cmd == "analytics":
        jobs.compute_all()
    else:
        if os.environ.get("RUN_ON_START", "true").lower() == "true":
            pipeline()
        s = BlockingScheduler(timezone="UTC")
        s.add_job(pipeline, CronTrigger.from_crontab(os.environ.get("PRICES_CRON", "30 22 * * 1-5"), timezone="UTC"),
                  max_instances=1, coalesce=True, id="pipeline")
        s.add_job(on_new_data, IntervalTrigger(minutes=int(os.environ.get("WATCH_MINUTES", "10"))),
                  max_instances=1, coalesce=True, id="watch")
        log.info("Service market planifié")
        s.start()


if __name__ == "__main__":
    main()
