import pandas as pd
import pytest

from src.data_access.csv_provider import CSVDataProvider
from src.processing.cleaner import clean_and_validate
from src.processing.feature_engineering import compute_features


def test_fbref_preset_and_transfermarkt_enrichment(tmp_path):
    fbref_csv = tmp_path / "fbref.csv"
    tm_csv = tmp_path / "players.csv"

    pd.DataFrame([
        {
            "Player": "Nicolò Barella",
            "Nation": "it ITA",
            "Pos": "MF",
            "Squad": "Inter",
            "Comp": "it Serie A",
            "Age": "29",
            "Born": 1997,
            "MP": 15,
            "Starts": 15,
            "Min": 1350,
            "Gls": 3,
            "Ast": 4,
            "Sh": 22,
            "Int": 18,
            "TklW": 27,
        },
        {
            "Player": "Young Debutant",
            "Nation": "es ESP",
            "Pos": "FW,MF",
            "Squad": "Valencia",
            "Comp": "es La Liga",
            "Age": "18-045",
            "Born": 2008,
            "MP": 5,
            "Starts": 2,
            "Min": 180,
            "Gls": 1,
            "Ast": 0,
            "Sh": 6,
            "Int": 1,
            "TklW": 2,
        },
    ]).to_csv(fbref_csv, index=False)

    pd.DataFrame([
        {
            "name": "Nicolo Barella",
            "date_of_birth": "1997-02-07",
            "last_season": 2026,
            "market_value_in_eur": 80_000_000,
            "foot": "right",
            "sub_position": "Central Midfield",
            "contract_expiration_date": "2029-06-30",
            "country_of_citizenship": "Italy",
        },
        {
            # Homonym born in a different year — must NOT match Barella
            "name": "Nicolo Barella",
            "date_of_birth": "2005-05-01",
            "last_season": 2026,
            "market_value_in_eur": 100_000,
            "foot": "left",
            "sub_position": "Left-Back",
            "contract_expiration_date": "2027-06-30",
            "country_of_citizenship": "San Marino",
        },
    ]).to_csv(tm_csv, index=False)

    provider = CSVDataProvider(
        csv_path=fbref_csv,
        source_name="FBref Test 2026-2027",
        preset="fbref",
        transfermarkt_csv_path=tm_csv,
    )
    raw = provider.load_raw_data()
    cleaned = clean_and_validate(raw)
    featured = compute_features(cleaned, min_minutes_threshold=450)

    barella = featured[featured["full_name"] == "Nicolò Barella"].iloc[0]
    debutant = featured[featured["full_name"] == "Young Debutant"].iloc[0]

    # Prefix stripping & Transfermarkt enrichment
    assert barella["league"] == "Serie A"
    assert barella["nationality"] == "Italy"
    assert barella["primary_position"] == "MF"
    assert barella["detailed_position"] == "CM"
    assert barella["preferred_foot"] == "Right"
    assert barella["market_value_eur"] == 80_000_000
    assert barella["contract_expires"] == "2029-06-30"

    # tackles_won fallback feeds tackles_int_p90: (27 + 18) / (1350/90) = 3.00
    assert pytest.approx(barella["tackles_int_p90"], abs=1e-4) == 3.0

    # Unmatched debutant keeps missing market_value_eur as NaN (never 0) and cleans FBref fields
    assert debutant["league"] == "La Liga"
    assert debutant["nationality"] == "ESP"
    assert debutant["age"] == 18
    assert debutant["primary_position"] == "FW"
    assert debutant["detailed_position"] == "FW"
    assert pd.isna(debutant["market_value_eur"])
    assert bool(debutant["is_low_sample"]) is True

    # Enrichment provenance is exposed separately
    enrichment_prov = provider.get_enrichment_provenance()
    assert enrichment_prov is not None
    assert "Transfermarkt" in enrichment_prov["name"]


def test_primary_position_aligns_with_transfermarkt_sub_position(tmp_path):
    fbref_csv = tmp_path / "fbref_pos.csv"
    tm_csv = tmp_path / "tm_pos.csv"

    # FBref tags a winger and a left-back as 'MF', while Transfermarkt has exact sub-positions
    pd.DataFrame([
        {"Player": "Winger One", "Pos": "MF", "Comp": "fr Ligue 1", "Age": 22, "Born": 2004, "Min": 900},
        {"Player": "Fullback One", "Pos": "MF", "Comp": "de Bundesliga", "Age": 22, "Born": 2004, "Min": 900},
    ]).to_csv(fbref_csv, index=False)

    pd.DataFrame([
        {"name": "Winger One", "date_of_birth": "2004-03-01", "last_season": 2026, "sub_position": "Left Winger", "market_value_in_eur": 10_000_000, "foot": "right"},
        {"name": "Fullback One", "date_of_birth": "2004-04-01", "last_season": 2026, "sub_position": "Left-Back", "market_value_in_eur": 8_000_000, "foot": "left"},
    ]).to_csv(tm_csv, index=False)

    provider = CSVDataProvider(csv_path=fbref_csv, source_name="test", preset="fbref", transfermarkt_csv_path=tm_csv)
    cleaned = clean_and_validate(provider.load_raw_data())

    winger = cleaned[cleaned["full_name"] == "Winger One"].iloc[0]
    fullback = cleaned[cleaned["full_name"] == "Fullback One"].iloc[0]

    assert winger["detailed_position"] == "LW"
    assert winger["primary_position"] == "FW"
    assert fullback["detailed_position"] == "LB"
    assert fullback["primary_position"] == "DF"
