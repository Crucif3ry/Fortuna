"""Point d'entrée du collecteur.

  python -m collector list                 # sources disponibles
  python -m collector run sec_13f us_house # exécution immédiate
  python -m collector schedule             # planificateur (mode conteneur), sources = $SOURCES
"""
from __future__ import annotations

import argparse
import logging
import os
import sys

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from fortuna_common.logs import setup_logging
from fortuna_common.migrate import wait_for_db

from .connectors.de_bafin import DeBafinConnector
from .connectors.es_cnmv import EsCnmvConnector
from .connectors.fr_amf import FrAmfConnector
from .connectors.fr_hatvp import FrHatvpConnector
from .connectors.sec_13f import Sec13FConnector
from .connectors.sec_form4 import SecForm4Connector
from .connectors.us_house import UsHouseConnector
from .connectors.uk_parliament import UkParliamentConnector
from .connectors.us_oge import UsOgeConnector
from .connectors.us_senate import UsSenateConnector

CONNECTORS = {c.name: c for c in (Sec13FConnector, SecForm4Connector, UsHouseConnector, UsSenateConnector,
                                  UsOgeConnector, FrHatvpConnector, FrAmfConnector, UkParliamentConnector,
                                  DeBafinConnector, EsCnmvConnector)}
log = logging.getLogger("collector")


def run_sources(names: list[str]) -> int:
    failures = 0
    for name in names:
        cls = CONNECTORS.get(name)
        if not cls:
            log.error("Source inconnue : %s (disponibles : %s)", name, ", ".join(CONNECTORS))
            failures += 1
            continue
        try:
            cls().execute()
        except Exception:  # noqa: BLE001 — déjà journalisé, on continue avec les autres sources
            failures += 1
    return failures


def main() -> None:
    setup_logging()
    ap = argparse.ArgumentParser(prog="collector")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    r = sub.add_parser("run")
    r.add_argument("sources", nargs="*")
    sub.add_parser("schedule")
    args = ap.parse_args()

    env_sources = [s.strip() for s in os.environ.get("SOURCES", "").split(",") if s.strip()]
    if args.cmd == "list":
        for name, cls in CONNECTORS.items():
            print(f"{name:12} {cls.description}")
        return
    wait_for_db()
    if args.cmd == "run":
        sys.exit(1 if run_sources(args.sources or env_sources) else 0)

    if not env_sources:
        log.error("Variable SOURCES vide : rien à planifier")
        sys.exit(1)
    cron = os.environ.get("SCHEDULE_CRON", "0 3 * * *")
    if os.environ.get("RUN_ON_START", "true").lower() == "true":
        run_sources(env_sources)
    sched = BlockingScheduler(timezone="UTC")
    sched.add_job(run_sources, CronTrigger.from_crontab(cron, timezone="UTC"), args=[env_sources],
                  max_instances=1, coalesce=True, id="collect")
    log.info("Collecteur planifié (%s) pour : %s", cron, ", ".join(env_sources))
    sched.start()


if __name__ == "__main__":
    main()
