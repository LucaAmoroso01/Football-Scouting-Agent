import re
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from src.data_access.base_provider import BaseDataProvider
from src.processing.cleaner import normalize_name

FBREF_COLUMN_MAPPING: dict[str, str] = {
    "Player": "full_name",
    "Age": "age",
    "Born": "birth_year",
    "Nation": "nationality",
    "Squad": "current_club",
    "Comp": "league",
    "Pos": "position",
    "MP": "matches_played",
    "Starts": "starts",
    "Min": "minutes_played",
    "Gls": "goals",
    "Ast": "assists",
    "xG": "xg",
    "xAG": "xag",
    "Sh": "shots",
    "Cmp": "passes_completed",
    "Att": "passes_attempted",
    "Cmp%": "pass_completion_pct",
    "PrgP": "progressive_passes",
    "PrgC": "progressive_carries",
    "KP": "key_passes",
    "Tkl": "tackles",
    "TklW": "tackles_won",
    "Int": "interceptions",
    "Blocks": "blocks",
    "Clr": "clearances",
    "Recov": "recoveries",
    "Saves": "saves",
    "Save%": "save_pct",
    "CS": "clean_sheets",
}

TRANSFERMARKT_SUB_POSITION_MAP: dict[str, str] = {
    "Goalkeeper": "GK",
    "Centre-Back": "CB",
    "Left-Back": "LB",
    "Right-Back": "RB",
    "Defensive Midfield": "DM",
    "Central Midfield": "CM",
    "Attacking Midfield": "AM",
    "Left Midfield": "LM",
    "Right Midfield": "RM",
    "Left Winger": "LW",
    "Right Winger": "RW",
    "Second Striker": "SS",
    "Centre-Forward": "CF",
}

TRANSFERMARKT_FOOT_MAP: dict[str, str] = {
    "right": "Right",
    "left": "Left",
    "both": "Both",
}


def _strip_fbref_prefix(value) -> str | None:
    """Strip lowercase country prefix from FBref fields like 'it Serie A' or 'us USA'."""
    if pd.isna(value):
        return None
    text = str(value).strip()
    if not text:
        return None
    return re.sub(r"^[a-z]{2,3}\s+", "", text)


def _parse_fbref_age(value) -> float | None:
    """Parse FBref age values (supports both '24' and '24-120')."""
    if pd.isna(value):
        return None
    token = str(value).strip().split("-")[0]
    try:
        return float(token)
    except ValueError:
        return None


def enrich_with_transfermarkt(fbref_df: pd.DataFrame, tm_df: pd.DataFrame) -> pd.DataFrame:
    """Enrich FBref player stats with Transfermarkt metadata (market value, foot, sub-position).

    Uses exact (normalized_name, birth_year) join first, then a safe fallback on
    unique normalized_name among recent active players (last_season >= 2024).
    Missing values remain NaN (never replaced with 0).
    """
    out = fbref_df.copy()
    out["_norm_name"] = out["full_name"].apply(normalize_name)
    out["_birth_year"] = pd.to_numeric(out.get("birth_year"), errors="coerce")

    tm = tm_df.copy()
    tm["_norm_name"] = tm["name"].apply(normalize_name)
    tm["_birth_year"] = pd.to_datetime(tm.get("date_of_birth"), errors="coerce").dt.year
    tm["_last_season"] = pd.to_numeric(tm.get("last_season"), errors="coerce").fillna(0)
    tm["_mv"] = pd.to_numeric(tm.get("market_value_in_eur"), errors="coerce")

    tm_sorted = tm.sort_values(["_last_season", "_mv"], ascending=[False, False], na_position="last")

    # 1. Exact join on (normalized_name, birth_year)
    tm_by_name_year = tm_sorted.dropna(subset=["_birth_year"]).drop_duplicates(
        subset=["_norm_name", "_birth_year"], keep="first"
    )
    enrich_cols = [
        "market_value_in_eur",
        "foot",
        "sub_position",
        "contract_expiration_date",
        "country_of_citizenship",
    ]
    available_enrich = [c for c in enrich_cols if c in tm_by_name_year.columns]

    merged = out.merge(
        tm_by_name_year[["_norm_name", "_birth_year", *available_enrich]],
        on=["_norm_name", "_birth_year"],
        how="left",
    )

    # 2. Safe fallback on unique active normalized_name for unmatched rows
    unmatched_mask = merged["sub_position"].isna() if "sub_position" in merged.columns else pd.Series(True, index=merged.index)
    if unmatched_mask.any():
        active_tm = tm_sorted[tm_sorted["_last_season"] >= 2024]
        name_counts = active_tm["_norm_name"].value_counts()
        unique_active_names = set(name_counts[name_counts == 1].index)
        tm_unique = active_tm[active_tm["_norm_name"].isin(unique_active_names)].set_index("_norm_name")

        for col in available_enrich:
            fallback_vals = merged.loc[unmatched_mask, "_norm_name"].map(tm_unique[col])
            merged.loc[unmatched_mask, col] = merged.loc[unmatched_mask, col].combine_first(fallback_vals)

    # Map enriched columns into canonical schema
    if "market_value_in_eur" in merged.columns:
        mv = pd.to_numeric(merged["market_value_in_eur"], errors="coerce")
        if "market_value_eur" in merged.columns:
            merged["market_value_eur"] = pd.to_numeric(merged["market_value_eur"], errors="coerce").fillna(mv)
        else:
            merged["market_value_eur"] = mv

    if "foot" in merged.columns:
        mapped_foot = merged["foot"].astype(str).str.strip().str.lower().map(TRANSFERMARKT_FOOT_MAP)
        if "preferred_foot" in merged.columns:
            merged["preferred_foot"] = merged["preferred_foot"].fillna(mapped_foot)
        else:
            merged["preferred_foot"] = mapped_foot

    if "sub_position" in merged.columns:
        mapped_sub = merged["sub_position"].map(TRANSFERMARKT_SUB_POSITION_MAP)
        if "detailed_position" in merged.columns:
            merged["detailed_position"] = merged["detailed_position"].fillna(mapped_sub)
        else:
            merged["detailed_position"] = mapped_sub

    if "contract_expiration_date" in merged.columns:
        parsed_dates = pd.to_datetime(merged["contract_expiration_date"], errors="coerce")
        # Discard stale pre-season expired dates (< 2026-09-01) rather than showing impossible past expiries
        parsed_dates = parsed_dates.where(parsed_dates >= pd.Timestamp("2026-09-01"))
        contract_dates = parsed_dates.dt.strftime("%Y-%m-%d")
        if "contract_expires" in merged.columns:
            merged["contract_expires"] = merged["contract_expires"].fillna(contract_dates)
        else:
            merged["contract_expires"] = contract_dates

    if "country_of_citizenship" in merged.columns:
        # Prefer full country name from Transfermarkt when available, keeping FBref code as fallback
        if "nationality" in merged.columns:
            merged["nationality"] = merged["country_of_citizenship"].fillna(merged["nationality"])
        else:
            merged["nationality"] = merged["country_of_citizenship"]

    drop_cols = ["_norm_name", "_birth_year", *available_enrich]
    return merged.drop(columns=[c for c in drop_cols if c in merged.columns])


class CSVDataProvider(BaseDataProvider):
    def __init__(
        self,
        csv_path: str | Path,
        source_name: str,
        column_mapping: dict[str, str] | None = None,
        source_url: str | None = None,
        notes: str | None = None,
        preset: str | None = None,
        transfermarkt_csv_path: str | Path | None = None,
    ) -> None:
        self.csv_path = Path(csv_path)
        self.source_name = source_name
        self.preset = preset
        self.column_mapping = dict(FBREF_COLUMN_MAPPING) if preset == "fbref" else {}
        if column_mapping:
            self.column_mapping.update(column_mapping)
        self.source_url = source_url
        self.notes = notes
        self.transfermarkt_csv_path = Path(transfermarkt_csv_path) if transfermarkt_csv_path else None

    def load_raw_data(self) -> pd.DataFrame:
        if not self.csv_path.exists():
            raise FileNotFoundError(f"CSV dataset not found: {self.csv_path}")

        df = pd.read_csv(self.csv_path)
        if self.column_mapping:
            applicable = {k: v for k, v in self.column_mapping.items() if k in df.columns}
            df = df.rename(columns=applicable)

        if self.preset == "fbref":
            if "league" in df.columns:
                df["league"] = df["league"].apply(_strip_fbref_prefix)
            if "nationality" in df.columns:
                df["nationality"] = df["nationality"].apply(_strip_fbref_prefix)
            if "age" in df.columns:
                df["age"] = df["age"].apply(_parse_fbref_age)

        if self.transfermarkt_csv_path is not None:
            if not self.transfermarkt_csv_path.exists():
                raise FileNotFoundError(f"Transfermarkt CSV not found: {self.transfermarkt_csv_path}")
            tm_df = pd.read_csv(self.transfermarkt_csv_path)
            df = enrich_with_transfermarkt(df, tm_df)

        return df

    def get_provenance(self) -> dict:
        mtime = datetime.fromtimestamp(self.csv_path.stat().st_mtime, tz=UTC).replace(tzinfo=None)
        return {
            "name": self.source_name,
            "source_type": "csv",
            "source_url": self.source_url or str(self.csv_path),
            "last_updated_at": mtime,
            "notes": self.notes,
        }

    def get_enrichment_provenance(self) -> dict | None:
        if self.transfermarkt_csv_path is None or not self.transfermarkt_csv_path.exists():
            return None
        mtime = datetime.fromtimestamp(
            self.transfermarkt_csv_path.stat().st_mtime, tz=UTC
        ).replace(tzinfo=None)
        return {
            "name": "Transfermarkt Player Valuations (davidcariboo/player-scores)",
            "source_type": "csv",
            "source_url": str(self.transfermarkt_csv_path),
            "last_updated_at": mtime,
            "notes": "Enrichment source for market value (EUR), preferred foot, detailed role, and contract expiry.",
        }
