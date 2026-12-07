"""Service market.

  python -m market pipeline   # enrichissement + cours + calcul (une fois)
  python -m market analytics  # recalcul des portefeuilles seulement
  python -m market schedule   # planificateur (mode conteneur)
  python -m market photos DIR # importe des photos fournies à la main (DIR/<slug>.jpg)
  python -m market committees # commissions parlementaires des élus américains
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

from . import alerts, committees, convergence, digest, jobs, photos

log = logging.getLogger("market")
_running = threading.Lock()


def _compute(person_ids: list[int] | None = None) -> None:
    try:
        jobs.compute_all(person_ids)
    except Exception:  # noqa: BLE001 — les étapes suivantes (indices, photos) restent utiles
        log.exception("Calcul en erreur")


def _step(fn, *args, **kw) -> None:
    try:
        fn(*args, **kw)
    except Exception:  # noqa: BLE001 — une source de marché indisponible ne bloque pas le calcul
        log.exception("Étape %s en erreur", fn.__name__)


def pipeline() -> None:
    """Ordre pensé pour que les portefeuilles d'une collecte fraîche soient valorisés en quelques minutes :
      1. recalcul ciblé immédiat des personnes touchées (cours déjà connus) ;
      2. change, premier passage d'enrichissement court (gros titres d'abord), cours des titres jamais cotés,
         puis nouveau recalcul ciblé ;
      3. enrichissement complet, cours de tous les titres, recalcul complet ;
      4. curation, rattrapage de l'historique 5 ans, recalcul."""
    if not _running.acquire(blocking=False):
        log.info("Calcul déjà en cours, ignoré")
        return
    http = RateLimitedClient()
    try:
        changed = jobs.persons_changed_since_last_compute()
        if changed:
            _compute(changed)
            _step(convergence.refresh_scores)  # nouvelles opérations : scores à jour avant les alertes
        _step(jobs.refresh_fx, http)
        first = float(os.environ.get("ENRICH_FIRST_MINUTES", "5"))
        _step(jobs.enrich, http, budget_minutes=first)
        _step(jobs.refresh_prices, http, only_new=True)
        if changed:
            _compute(changed)
        rest = max(float(os.environ.get("ENRICH_MAX_MINUTES", "30")) - first, 0)
        _step(jobs.enrich, http, budget_minutes=rest)
        _step(jobs.refresh_prices, http)
        # calcul dès que les cours récents sont là : valorisations visibles sans attendre le rattrapage 5 ans
        _compute()
        _step(convergence.refresh_scores)
        _step(jobs.curate_all)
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


_committees_lock = threading.Lock()


def committees_job() -> None:
    """Commissions du Congrès (congress-legislators) : au démarrage puis chaque semaine, à part du pipeline."""
    if not _committees_lock.acquire(blocking=False):
        return
    http = RateLimitedClient()
    try:
        committees.refresh(http)
    except Exception:  # noqa: BLE001
        log.exception("Commissions en erreur")
    finally:
        http.close()
        _committees_lock.release()


def on_new_data() -> None:
    if jobs.ingest_changed_since_last_compute():
        log.info("Nouvelles déclarations détectées : recalcul")
        pipeline()


def main() -> None:
    setup_logging()
    ap = argparse.ArgumentParser(prog="market")
    ap.add_argument("cmd", choices=["pipeline", "analytics", "schedule", "photos", "curate", "committees", "digest"])
    ap.add_argument("folder", nargs="?", help="dossier de photos <slug>.jpg (commande photos)")
    ap.add_argument("--force", action="store_true", help="digest : envoyer tout de suite le numéro de la semaine écoulée")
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
        jobs.curate_all()
    elif args.cmd == "committees":
        committees_job()
    elif args.cmd == "digest":
        log.info("Récap des Insiders : %d envoi(s)", digest.send_weekly(force=args.force))
    else:
        s = BlockingScheduler(timezone="UTC")
        if os.environ.get("RUN_ON_START", "true").lower() == "true":
            threading.Thread(target=photos_job, daemon=True).start()
            threading.Thread(target=benchmarks_job, daemon=True).start()
            threading.Thread(target=committees_job, daemon=True).start()
            pipeline()
        s.add_job(pipeline, CronTrigger.from_crontab(os.environ.get("PRICES_CRON", "30 22 * * 1-5"), timezone="UTC"),
                  max_instances=1, coalesce=True, id="pipeline")
        s.add_job(on_new_data, IntervalTrigger(minutes=int(os.environ.get("WATCH_MINUTES", "10"))),
                  max_instances=1, coalesce=True, id="watch")
        s.add_job(photos_job, IntervalTrigger(minutes=int(os.environ.get("PHOTOS_EVERY_MINUTES", "30"))),
                  max_instances=1, coalesce=True, id="photos")
        s.add_job(benchmarks_job, IntervalTrigger(hours=6), max_instances=1, coalesce=True, id="benchmarks")
        s.add_job(committees_job, IntervalTrigger(hours=int(os.environ.get("COMMITTEES_EVERY_HOURS", "168"))),
                  max_instances=1, coalesce=True, id="committees")
        s.add_job(alerts.dispatch, IntervalTrigger(minutes=int(os.environ.get("ALERTS_EVERY_MINUTES", "5"))),
                  max_instances=1, coalesce=True, id="alerts")
        # récap hebdomadaire : vérifié toutes les heures, envoyé le lundi à DIGEST_HOUR h (Paris), une fois par abonné
        s.add_job(digest.send_weekly, IntervalTrigger(hours=1), max_instances=1, coalesce=True, id="digest")
        log.info("Service market planifié")
        s.start()


if __name__ == "__main__":
    main()
