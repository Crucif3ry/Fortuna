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

from . import alerts, jobs, photos

log = logging.getLogger("market")
_running = threading.Lock()


def _compute() -> None:
    try:
        jobs.compute_all()
    except Exception:  # noqa: BLE001 — les étapes suivantes (indices, photos) restent utiles
        log.exception("Calcul en erreur")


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
        # calcul dès que les cours récents sont là : valorisations visibles sans attendre le rattrapage 5 ans
        _compute()
        try:
            jobs.curate_spain()
        except Exception:  # noqa: BLE001
            log.exception("Curation Espagne en erreur")
        try:
            if jobs.backfill_prices(http):
                _compute()  # performance 1 an / 5 ans avec l'historique rattrapé
        except Exception:  # noqa: BLE001
            log.exception("Rattrapage de l'historique en erreur")
    finally:
        http.close()
        _running.release()
    benchmarks_job()


_bench_lock = threading.Lock()


def benchmarks_job() -> None:
    """Indices de référence (S&P 500, CAC 40…) : tâche à part, lancée au démarrage, pour que les courbes de
    surperformance aient leur indice sans attendre la fin du premier pipeline (qui peut durer des heures)."""
    if not _bench_lock.acquire(blocking=False):
        return
    http = RateLimitedClient()
    try:
        jobs.refresh_benchmarks(http)
    except Exception:  # noqa: BLE001
        log.exception("Indices de référence en erreur")
    finally:
        http.close()
        _bench_lock.release()


_photos_lock = threading.Lock()


def photos_job() -> None:
    """Photos : planifiées à part du pipeline (qui peut durer des heures au premier passage) pour qu'elles
    apparaissent dès que les collecteurs ont créé les personnes, et jamais bloquées par une autre étape."""
    if not _photos_lock.acquire(blocking=False):
        return
    http = RateLimitedClient()
    try:
        photos.refresh_photos(http)
    except Exception:  # noqa: BLE001
        log.exception("Photos en erreur")
    finally:
        http.close()
        _photos_lock.release()


def on_new_data() -> None:
    if jobs.ingest_changed_since_last_compute():
        log.info("Nouvelles déclarations détectées : recalcul")
        pipeline()


def main() -> None:
    setup_logging()
    ap = argparse.ArgumentParser(prog="market")
    ap.add_argument("cmd", choices=["pipeline", "analytics", "schedule", "photos", "curate"])
    ap.add_argument("folder", nargs="?", help="dossier de photos <slug>.jpg (commande photos)")
    args = ap.parse_args()
    wait_for_db()
    if args.cmd == "pipeline":
        pipeline()
        photos_job()
    elif args.cmd == "photos":
        if not args.folder:
            ap.error("photos : dossier requis")
        photos.import_photos(args.folder)
    elif args.cmd == "analytics":
        jobs.compute_all()
    elif args.cmd == "curate":
        jobs.curate_spain()
    else:
        s = BlockingScheduler(timezone="UTC")
        if os.environ.get("RUN_ON_START", "true").lower() == "true":
            threading.Thread(target=photos_job, daemon=True).start()
            threading.Thread(target=benchmarks_job, daemon=True).start()
            pipeline()
        s.add_job(pipeline, CronTrigger.from_crontab(os.environ.get("PRICES_CRON", "30 22 * * 1-5"), timezone="UTC"),
                  max_instances=1, coalesce=True, id="pipeline")
        s.add_job(on_new_data, IntervalTrigger(minutes=int(os.environ.get("WATCH_MINUTES", "10"))),
                  max_instances=1, coalesce=True, id="watch")
        s.add_job(photos_job, IntervalTrigger(minutes=int(os.environ.get("PHOTOS_EVERY_MINUTES", "30"))),
                  max_instances=1, coalesce=True, id="photos")
        s.add_job(benchmarks_job, IntervalTrigger(hours=6), max_instances=1, coalesce=True, id="benchmarks")
        s.add_job(alerts.dispatch, IntervalTrigger(minutes=int(os.environ.get("ALERTS_EVERY_MINUTES", "5"))),
                  max_instances=1, coalesce=True, id="alerts")
        log.info("Service market planifié")
        s.start()


if __name__ == "__main__":
    main()
