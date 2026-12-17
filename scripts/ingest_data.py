import argparse
from pathlib import Path

import pandas as pd

from configs.settings import settings
from src.data_access.csv_provider import CSVDataProvider
from src.data_access.db import SessionLocal, engine, init_db
from src.data_access.models import Base
from src.data_access.repositories import save_engineered_dataset
from src.processing.cleaner import clean_and_validate
from src.processing.feature_engineering import compute_features


def create_sample_csv(path: Path) -> None:
    """Generate a small realistic sample dataset covering all roles, a missing market value, and a low-sample player."""
    rows = [
        # Midfielders (MF)
        {"full_name": "Marco Valenti", "age": 21, "nationality": "Italy", "current_club": "Bologna", "league": "Serie A", "position": "CM", "preferred_foot": "Right", "market_value_eur": 12000000, "minutes_played": 2160, "goals": 4, "assists": 7, "xg": 3.5, "xag": 6.1, "pass_completion_pct": 88.5, "progressive_passes": 140, "progressive_carries": 72, "key_passes": 44, "tackles": 52, "interceptions": 34, "recoveries": 148},
        {"full_name": "Lucas Moreau", "age": 22, "nationality": "France", "current_club": "Lille", "league": "Ligue 1", "position": "CM", "preferred_foot": "Left", "market_value_eur": 14500000, "minutes_played": 1980, "goals": 3, "assists": 5, "xg": 2.8, "xag": 4.9, "pass_completion_pct": 86.0, "progressive_passes": 115, "progressive_carries": 85, "key_passes": 35, "tackles": 64, "interceptions": 40, "recoveries": 165},
        {"full_name": "Javi Ortega", "age": 26, "nationality": "Spain", "current_club": "Real Betis", "league": "La Liga", "position": "DM", "preferred_foot": "Right", "market_value_eur": 22000000, "minutes_played": 2520, "goals": 1, "assists": 3, "xg": 1.2, "xag": 2.9, "pass_completion_pct": 91.2, "progressive_passes": 165, "progressive_carries": 40, "key_passes": 22, "tackles": 70, "interceptions": 48, "recoveries": 190},
        {"full_name": "Tomás Silva", "age": 19, "nationality": "Portugal", "current_club": "Braga", "league": "Primeira Liga", "position": "CM", "preferred_foot": "Right", "market_value_eur": None, "minutes_played": 270, "goals": 2, "assists": 1, "xg": 0.9, "xag": 0.6, "pass_completion_pct": 82.0, "progressive_passes": 18, "progressive_carries": 10, "key_passes": 6, "tackles": 7, "interceptions": 4, "recoveries": 15},
        # Defenders (DF)
        {"full_name": "Matteo Rinaldi", "age": 23, "nationality": "Italy", "current_club": "Torino", "league": "Serie A", "position": "CB", "preferred_foot": "Left", "market_value_eur": 14000000, "minutes_played": 2430, "goals": 2, "assists": 1, "xg": 1.8, "xag": 0.7, "pass_completion_pct": 89.0, "progressive_passes": 110, "progressive_carries": 38, "key_passes": 10, "tackles": 55, "interceptions": 46, "recoveries": 170},
        {"full_name": "Jan Kowalski", "age": 25, "nationality": "Poland", "current_club": "Freiburg", "league": "Bundesliga", "position": "CB", "preferred_foot": "Right", "market_value_eur": 9000000, "minutes_played": 2250, "goals": 1, "assists": 0, "xg": 1.1, "xag": 0.2, "pass_completion_pct": 83.4, "progressive_passes": 62, "progressive_carries": 18, "key_passes": 4, "tackles": 68, "interceptions": 52, "recoveries": 185},
        # Forwards (FW)
        {"full_name": "Karim Benali", "age": 22, "nationality": "Morocco", "current_club": "Lens", "league": "Ligue 1", "position": "ST", "preferred_foot": "Right", "market_value_eur": 16000000, "minutes_played": 2070, "goals": 15, "assists": 4, "xg": 13.8, "xag": 3.5, "pass_completion_pct": 76.5, "progressive_passes": 35, "progressive_carries": 58, "key_passes": 26, "tackles": 14, "interceptions": 7, "recoveries": 52},
        {"full_name": "Nico Lindholm", "age": 20, "nationality": "Denmark", "current_club": "Bologna", "league": "Serie A", "position": "LW", "preferred_foot": "Right", "market_value_eur": 11000000, "minutes_played": 1800, "goals": 9, "assists": 8, "xg": 7.9, "xag": 6.8, "pass_completion_pct": 80.1, "progressive_passes": 58, "progressive_carries": 95, "key_passes": 42, "tackles": 20, "interceptions": 11, "recoveries": 68},
        # Goalkeepers (GK)
        {"full_name": "Lorenzo Conti", "age": 24, "nationality": "Italy", "current_club": "Empoli", "league": "Serie A", "position": "GK", "preferred_foot": "Right", "market_value_eur": 8000000, "minutes_played": 2700, "pass_completion_pct": 78.0, "saves": 98, "save_pct": 76.5, "clean_sheets": 11},
        {"full_name": "Hugo Vermeulen", "age": 27, "nationality": "Belgium", "current_club": "Genk", "league": "Pro League", "position": "GK", "preferred_foot": "Left", "market_value_eur": 6500000, "minutes_played": 2520, "pass_completion_pct": 84.5, "saves": 82, "save_pct": 73.0, "clean_sheets": 9},
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(path, index=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run CSV -> SQLite ETL pipeline for Football Scouting Agent.")
    parser.add_argument("--csv", type=Path, default=settings.raw_data_dir / "sample_players.csv")
    parser.add_argument("--source-name", type=str, default="sample_dataset_v1")
    parser.add_argument("--season", type=str, default=settings.default_season)
    parser.add_argument(
        "--preset",
        type=str,
        choices=["fbref"],
        default=None,
        help="Apply a built-in column mapping preset (e.g. 'fbref').",
    )
    parser.add_argument(
        "--transfermarkt-csv",
        type=Path,
        default=None,
        help="Optional Transfermarkt players.csv for market value, preferred foot, and detailed role enrichment.",
    )
    parser.add_argument("--notes", type=str, default=None, help="Optional provenance notes.")
    parser.add_argument(
        "--reset-db",
        action="store_true",
        help="Drop and recreate database tables before ingestion (useful when replacing sample data).",
    )
    parser.add_argument(
        "--generate-sample",
        action="store_true",
        help="Generate the sample mini-dataset before import.",
    )
    args = parser.parse_args()

    if args.generate_sample:
        create_sample_csv(args.csv)
        print(f"Sample dataset generated at: {args.csv}")

    if args.reset_db:
        Base.metadata.drop_all(bind=engine)

    init_db()
    provider = CSVDataProvider(
        csv_path=args.csv,
        source_name=args.source_name,
        preset=args.preset,
        transfermarkt_csv_path=args.transfermarkt_csv,
        notes=args.notes,
    )
    raw_df = provider.load_raw_data()
    clean_df = clean_and_validate(raw_df)
    featured_df = compute_features(clean_df)

    extra_provs = []
    enrichment_prov = provider.get_enrichment_provenance()
    if enrichment_prov is not None:
        extra_provs.append(enrichment_prov)

    with SessionLocal() as session:
        count = save_engineered_dataset(
            session=session,
            df=featured_df,
            provenance=provider.get_provenance(),
            season=args.season,
            extra_provenances=extra_provs,
        )

    mv_count = int(featured_df["market_value_eur"].notna().sum()) if "market_value_eur" in featured_df.columns else 0
    print(
        f"Ingestion complete: {count} players saved for season {args.season} "
        f"({mv_count} with market value) in {settings.database_url}"
    )


if __name__ == "__main__":
    main()
