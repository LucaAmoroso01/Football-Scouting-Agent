from abc import ABC, abstractmethod
from datetime import UTC, datetime

import pandas as pd


class BaseDataProvider(ABC):
    """Contratto astratto per tutte le fonti dati (CSV, DB, API esterne)."""

    @abstractmethod
    def load_raw_data(self) -> pd.DataFrame:
        """Restituisce un DataFrame grezzo con i dati dei calciatori."""

    @abstractmethod
    def get_provenance(self) -> dict:
        """Restituisce i metadati di tracciamento della fonte dati."""
        return {
            "name": "unknown",
            "source_type": "unknown",
            "source_url": None,
            "last_updated_at": datetime.now(UTC).replace(tzinfo=None),
            "notes": None,
        }