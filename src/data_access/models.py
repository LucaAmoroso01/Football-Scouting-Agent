from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class DataSource(Base):
    __tablename__ = "data_sources"

    source_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    source_type: Mapped[str] = mapped_column(String(30), nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class Player(Base):
    __tablename__ = "players"

    player_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    external_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    birth_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    age: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    nationality: Mapped[str | None] = mapped_column(String(80), nullable=True)
    current_club: Mapped[str | None] = mapped_column(String(120), nullable=True)
    league: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    primary_position: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    detailed_position: Mapped[str | None] = mapped_column(String(20), nullable=True)
    preferred_foot: Mapped[str | None] = mapped_column(String(20), nullable=True)
    market_value_eur: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    contract_expires: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("data_sources.source_id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utc_now)

    season_stats: Mapped[list["PlayerSeasonStat"]] = relationship(back_populates="player")
    engineered_features: Mapped[list["PlayerEngineeredFeature"]] = relationship(back_populates="player")


class PlayerSeasonStat(Base):
    __tablename__ = "player_season_stats"
    __table_args__ = (UniqueConstraint("player_id", "season", "source_id", name="uq_player_season_source"),)

    stat_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.player_id"), nullable=False, index=True)
    season: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    matches_played: Mapped[int | None] = mapped_column(Integer)
    starts: Mapped[int | None] = mapped_column(Integer)
    minutes_played: Mapped[int] = mapped_column(Integer, nullable=False)
    ninety_mins: Mapped[float | None] = mapped_column(Float)

    # Fase offensiva
    goals: Mapped[int | None] = mapped_column(Integer)
    assists: Mapped[int | None] = mapped_column(Integer)
    xg: Mapped[float | None] = mapped_column(Float)
    xag: Mapped[float | None] = mapped_column(Float)
    shots: Mapped[int | None] = mapped_column(Integer)

    # Passaggi e progressione
    passes_completed: Mapped[int | None] = mapped_column(Integer)
    passes_attempted: Mapped[int | None] = mapped_column(Integer)
    pass_completion_pct: Mapped[float | None] = mapped_column(Float)
    progressive_passes: Mapped[int | None] = mapped_column(Integer)
    progressive_carries: Mapped[int | None] = mapped_column(Integer)
    key_passes: Mapped[int | None] = mapped_column(Integer)

    # Fase difensiva
    tackles: Mapped[int | None] = mapped_column(Integer)
    tackles_won: Mapped[int | None] = mapped_column(Integer)
    interceptions: Mapped[int | None] = mapped_column(Integer)
    blocks: Mapped[int | None] = mapped_column(Integer)
    clearances: Mapped[int | None] = mapped_column(Integer)
    recoveries: Mapped[int | None] = mapped_column(Integer)

    # Portieri
    saves: Mapped[int | None] = mapped_column(Integer)
    save_pct: Mapped[float | None] = mapped_column(Float)
    clean_sheets: Mapped[int | None] = mapped_column(Integer)

    missing_fields_count: Mapped[int] = mapped_column(Integer, default=0)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("data_sources.source_id"))

    player: Mapped["Player"] = relationship(back_populates="season_stats")


class PlayerEngineeredFeature(Base):
    __tablename__ = "player_engineered_features"
    __table_args__ = (UniqueConstraint("player_id", "season", "position_group", name="uq_player_feature_cohort"),)

    feature_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.player_id"), nullable=False, index=True)
    season: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    position_group: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    is_low_sample: Mapped[bool] = mapped_column(Boolean, default=False)

    # Metriche per 90 minuti
    goals_p90: Mapped[float | None] = mapped_column(Float)
    assists_p90: Mapped[float | None] = mapped_column(Float)
    xg_p90: Mapped[float | None] = mapped_column(Float)
    xag_p90: Mapped[float | None] = mapped_column(Float)
    prg_passes_p90: Mapped[float | None] = mapped_column(Float)
    prg_carries_p90: Mapped[float | None] = mapped_column(Float)
    key_passes_p90: Mapped[float | None] = mapped_column(Float)
    tackles_int_p90: Mapped[float | None] = mapped_column(Float)
    recoveries_p90: Mapped[float | None] = mapped_column(Float)

    # Percentili normalizzati per ruolo (0.0 - 100.0)
    pct_passing: Mapped[float | None] = mapped_column(Float)
    pct_progression: Mapped[float | None] = mapped_column(Float)
    pct_defensive: Mapped[float | None] = mapped_column(Float)
    pct_attacking: Mapped[float | None] = mapped_column(Float)
    pct_ball_retention: Mapped[float | None] = mapped_column(Float)
    pct_goalkeeping: Mapped[float | None] = mapped_column(Float)
    computed_at: Mapped[datetime] = mapped_column(DateTime, default=_utc_now)

    player: Mapped["Player"] = relationship(back_populates="engineered_features")


class Shortlist(Base):
    __tablename__ = "shortlists"

    shortlist_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utc_now)


class ShortlistItem(Base):
    __tablename__ = "shortlist_items"

    shortlist_id: Mapped[int] = mapped_column(
        ForeignKey("shortlists.shortlist_id", ondelete="CASCADE"), primary_key=True
    )
    player_id: Mapped[int] = mapped_column(ForeignKey("players.player_id"), primary_key=True)
    notes: Mapped[str | None] = mapped_column(Text)
    added_at: Mapped[datetime] = mapped_column(DateTime, default=_utc_now)


class ScoutingReportRecord(Base):
    __tablename__ = "scouting_reports"

    report_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_json: Mapped[str] = mapped_column(Text, nullable=False)
    ranked_players_json: Mapped[str] = mapped_column(Text, nullable=False)
    report_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    model_used: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utc_now)


class UserFeedback(Base):
    __tablename__ = "user_feedback"
    __table_args__ = (CheckConstraint("rating BETWEEN 1 AND 5", name="ck_rating_range"),)

    feedback_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[int | None] = mapped_column(ForeignKey("scouting_reports.report_id"))
    player_id: Mapped[int | None] = mapped_column(ForeignKey("players.player_id"))
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utc_now)