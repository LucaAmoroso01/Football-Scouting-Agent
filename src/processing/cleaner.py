import unicodedata

import pandas as pd

REQUIRED_COLUMNS = {"full_name", "position", "minutes_played"}

NUMERIC_STAT_COLUMNS = [
    "matches_played", "starts", "minutes_played",
    "goals", "assists", "xg", "xag", "shots",
    "passes_completed", "passes_attempted", "pass_completion_pct",
    "progressive_passes", "progressive_carries", "key_passes",
    "tackles", "tackles_won", "interceptions", "blocks", "clearances", "recoveries",
    "saves", "save_pct", "clean_sheets",
]

POSITION_MAP = {
    "GK": "GK",
    "DF": "DF", "CB": "DF", "LB": "DF", "RB": "DF", "LWB": "DF", "RWB": "DF", "FB": "DF",
    "MF": "MF", "CM": "MF", "DM": "MF", "CDM": "MF", "AM": "MF", "CAM": "MF", "LM": "MF", "RM": "MF",
    "FW": "FW", "ST": "FW", "CF": "FW", "LW": "FW", "RW": "FW", "SS": "FW", "W": "FW",
}


def normalize_name(name: str) -> str:
    """Converte un nome in ASCII minuscolo per facilitare il matching tra dataset."""
    text = unicodedata.normalize("NFKD", str(name).strip())
    ascii_text = text.encode("ascii", "ignore").decode("ascii")
    return " ".join(ascii_text.lower().split())


def map_primary_position(raw_pos: str) -> tuple[str, str]:
    """Estrae (primary_position, detailed_position) gestendo anche formati tipo 'MF,FW'."""
    if pd.isna(raw_pos) or not str(raw_pos).strip():
        return "MF", "UNKNOWN"

    first_token = str(raw_pos).split(",")[0].split("/")[0].strip().upper()
    primary = POSITION_MAP.get(first_token, "MF")
    return primary, first_token


def clean_and_validate(df: pd.DataFrame) -> pd.DataFrame:
    """Valida lo schema minimo, rimuove duplicati e normalizza i tipi numerici."""
    missing_req = REQUIRED_COLUMNS - set(df.columns)
    if missing_req:
        raise ValueError(f"Colonne obbligatorie mancanti nel CSV: {sorted(missing_req)}")

    cleaned = df.copy()
    cleaned = cleaned.dropna(subset=["full_name"]).copy()
    cleaned["full_name"] = cleaned["full_name"].astype(str).str.strip()
    cleaned["normalized_name"] = cleaned["full_name"].apply(normalize_name)

    # Standardizzazione ruoli: se detailed_position è arricchito (es. da Transfermarkt), allinea anche primary_position
    mapped_pos = cleaned["position"].apply(map_primary_position)
    fallback_primary = mapped_pos.apply(lambda x: x[0])
    fallback_detailed = mapped_pos.apply(lambda x: x[1])
    if "detailed_position" in cleaned.columns:
        cleaned["detailed_position"] = cleaned["detailed_position"].fillna(fallback_detailed)
    else:
        cleaned["detailed_position"] = fallback_detailed

    cleaned["primary_position"] = cleaned["detailed_position"].apply(
        lambda d: POSITION_MAP.get(str(d).strip().upper()) if pd.notna(d) else None
    ).fillna(fallback_primary)

    # Conversione sicura delle colonne numeriche (valori non validi -> NaN, mai 0)
    for col in NUMERIC_STAT_COLUMNS + ["age", "birth_year", "market_value_eur"]:
        if col in cleaned.columns:
            cleaned[col] = pd.to_numeric(cleaned[col], errors="coerce")

    # Minuti giocati: scarta righe con minuti mancanti o negativi
    cleaned = cleaned[cleaned["minutes_played"].notna() & (cleaned["minutes_played"] >= 0)].copy()

    # Rimuove duplicati (es. doppio record da trasferimento): tiene la riga con più minuti
    cleaned = (
        cleaned.sort_values("minutes_played", ascending=False)
        .drop_duplicates(subset=["normalized_name"], keep="first")
        .reset_index(drop=True)
    )

    # Conta quanti campi statistici chiave mancano per trasparenza
    present_stat_cols = [c for c in NUMERIC_STAT_COLUMNS if c in cleaned.columns]
    cleaned["missing_fields_count"] = cleaned[present_stat_cols].isna().sum(axis=1).astype(int)

    return cleaned