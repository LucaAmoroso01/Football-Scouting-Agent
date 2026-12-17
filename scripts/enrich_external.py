import argparse
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from sqlalchemy import select

from configs.settings import settings
from src.data_access.api_provider import (
    TransfermarktAPIProvider,
    UnderstatProvider,
    enrich_season_with_understat,
)
from src.data_access.db import SessionLocal, init_db
from src.data_access.match_stats_enrichment import enrich_season_with_match_stats
from src.data_access.models import Player


def main() -> None:
    parser = argparse.ArgumentParser(description="Enrich local SQLite scouting DB via external APIs.")
    parser.add_argument("--understat", action="store_true", help="Fetch xG/xAG/key_passes from Understat.")
    parser.add_argument("--match-stats-csv", type=Path, default=None, help="Enrich DB from Sofascore match-by-match CSV.")
    parser.add_argument("--season-year", type=int, default=2026, help="Season start year for Understat (e.g. 2026 for 2026-2027).")
    parser.add_argument("--season", type=str, default=settings.default_season)
    parser.add_argument("--transfermarkt-player", type=str, default=None, help="Refresh live market value for a player by name.")
    parser.add_argument("--refresh-tm-league", type=str, default=None, help="Filter batch refresh to a single league (e.g. 'Serie A').")
    parser.add_argument("--refresh-tm-batch", action="store_true", help="Run a polite sequential batch refresh starting at --offset.")
    parser.add_argument("--batch-size", type=int, default=50, help="Number of players to refresh per batch (default: 50).")
    parser.add_argument("--offset", type=int, default=0, help="Starting offset in the player list ordered by minutes played (default: 0).")
    parser.add_argument("--delay", type=float, default=0.4, help="Seconds to wait between API requests (default: 0.4).")
    parser.add_argument("--refresh-tm-active", action="store_true", help="Batch-refresh live market values for all active players (>= min-minutes).")
    parser.add_argument("--min-minutes", type=int, default=450, help="Min minutes filter for batch refresh.")
    parser.add_argument("--workers", type=int, default=2, help="Concurrent HTTP workers for --refresh-tm-active.")
    parser.add_argument("--refresh-tm-limit", type=int, default=50, help="Alias for --batch-size when using --refresh-tm-league.")
    parser.add_argument("--transfermarkt-url", type=str, default=settings.transfermarkt_api_url)
    args = parser.parse_args()

    init_db()

    if args.match_stats_csv is not None:
        with SessionLocal() as session:
            matched = enrich_season_with_match_stats(
                session=session,
                csv_path=args.match_stats_csv,
                season=args.season,
            )
        print(f"Match-stats enrichment complete: {matched} players updated for season {args.season}.")

    if args.understat:
        provider = UnderstatProvider(season_start_year=args.season_year)
        us_df = provider.load_raw_data()
        with SessionLocal() as session:
            matched = enrich_season_with_understat(
                session=session,
                understat_df=us_df,
                provenance=provider.get_provenance(),
                season=args.season,
            )
        print(f"Understat enrichment complete: {matched} players updated for season {args.season}.")

    if args.transfermarkt_player:
        tm_provider = TransfermarktAPIProvider(base_url=args.transfermarkt_url)
        with SessionLocal() as session:
            matches = session.scalars(
                select(Player).where(Player.full_name.ilike(f"%{args.transfermarkt_player}%"))
            ).all()
            if not matches:
                print(f"No player found matching '{args.transfermarkt_player}'.")
                return
            res = tm_provider.refresh_players(session, [p.player_id for p in matches])
            for p in matches:
                val = res.get(p.player_id)
                print(f"{p.full_name} ({p.current_club}): {val if val is not None else 'N/A'} EUR")

    if args.refresh_tm_batch or args.refresh_tm_league:
        from src.data_access.models import PlayerSeasonStat

        limit = args.batch_size if args.refresh_tm_batch else args.refresh_tm_limit
        tm_provider = TransfermarktAPIProvider(base_url=args.transfermarkt_url, timeout=15)
        with SessionLocal() as session:
            stmt = (
                select(Player)
                .join(PlayerSeasonStat, Player.player_id == PlayerSeasonStat.player_id)
                .where(
                    PlayerSeasonStat.season == args.season,
                    PlayerSeasonStat.minutes_played >= args.min_minutes,
                )
            )
            if args.refresh_tm_league:
                stmt = stmt.where(Player.league.ilike(args.refresh_tm_league))

            players = session.scalars(
                stmt.order_by(PlayerSeasonStat.minutes_played.desc(), Player.player_id.asc())
                .offset(args.offset)
                .limit(limit)
            ).all()

            if not players:
                print(f"No players remaining at offset {args.offset}. All matching players have been processed!")
                return

            scope = args.refresh_tm_league or "All Top 5 Leagues"
            print(
                f"Refreshing {len(players)} players in {scope} "
                f"(offset={args.offset}, delay={args.delay}s)...",
                flush=True,
            )
            updated_cnt = 0
            for idx, p in enumerate(players, start=1):
                res = tm_provider.refresh_players(session, [p.player_id])
                if res.get(p.player_id) is not None:
                    updated_cnt += 1
                if idx % 10 == 0 or idx == len(players):
                    print(f"[{idx}/{len(players)}] Updated {updated_cnt} players...", flush=True)
                if idx < len(players) and args.delay > 0:
                    time.sleep(args.delay)

        next_offset = args.offset + len(players)
        print(
            f"Batch complete: {updated_cnt}/{len(players)} updated. "
            f"Next pass: --offset {next_offset}",
            flush=True,
        )

    if args.refresh_tm_active:
        from src.data_access.models import PlayerSeasonStat
        from src.data_access.repositories import upsert_data_source

        tm_provider = TransfermarktAPIProvider(base_url=args.transfermarkt_url, timeout=15)
        with SessionLocal() as session:
            target_rows = session.execute(
                select(Player.player_id, Player.full_name, Player.age)
                .join(PlayerSeasonStat, Player.player_id == PlayerSeasonStat.player_id)
                .where(
                    PlayerSeasonStat.season == args.season,
                    PlayerSeasonStat.minutes_played >= args.min_minutes,
                )
                .order_by(PlayerSeasonStat.minutes_played.desc())
            ).all()

        total = len(target_rows)
        print(f"Starting live Transfermarkt refresh for {total} active players (>= {args.min_minutes} min)...")

        def _fetch_one(row):
            pid, name, age = row
            try:
                return pid, tm_provider.fetch_player_market_value(name, age=age)
            except Exception:
                return pid, None

        updated_total = 0
        processed = 0
        pending_updates: dict[int, int] = {}

        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futures = [pool.submit(_fetch_one, row) for row in target_rows]
            for fut in as_completed(futures):
                pid, mv = fut.result()
                processed += 1
                if mv is not None:
                    pending_updates[pid] = mv
                    updated_total += 1
                if len(pending_updates) >= 50 or processed == total:
                    if pending_updates:
                        with SessionLocal() as session:
                            db_players = session.scalars(
                                select(Player).where(Player.player_id.in_(list(pending_updates.keys())))
                            ).all()
                            for p in db_players:
                                p.market_value_eur = pending_updates[p.player_id]
                            upsert_data_source(session, tm_provider.get_provenance())
                            session.commit()
                        pending_updates.clear()
                    if processed % 100 == 0 or processed == total:
                        print(f"[{processed}/{total}] Live values updated: {updated_total}")

        print(f"Active Transfermarkt refresh complete: {updated_total}/{total} players updated.")


if __name__ == "__main__":
    main()
