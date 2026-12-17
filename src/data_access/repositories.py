import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from src.data_access.models import (
    DataSource,
    Player,
    PlayerEngineeredFeature,
    PlayerSeasonStat,
    ScoutingReportRecord,
    Shortlist,
    ShortlistItem,
    UserFeedback,
)


def _to_int(val) -> int | None:
    return None if pd.isna(val) else int(round(float(val)))


def _to_float(val) -> float | None:
    return None if pd.isna(val) else float(val)


def _to_str(val) -> str | None:
    return None if pd.isna(val) else str(val).strip()


def upsert_data_source(session: Session, provenance: dict) -> DataSource:
    stmt = select(DataSource).where(DataSource.name == provenance["name"])
    existing = session.execute(stmt).scalar_one_or_none()
    if existing:
        existing.last_updated_at = provenance["last_updated_at"]
        existing.source_url = provenance.get("source_url")
        existing.notes = provenance.get("notes")
        return existing

    source = DataSource(**provenance)
    session.add(source)
    session.flush()
    return source


def save_engineered_dataset(
    session: Session,
    df: pd.DataFrame,
    provenance: dict,
    season: str,
    extra_provenances: list[dict] | None = None,
) -> int:
    """Salva giocatori, statistiche stagionali e feature ingegnerizzate in SQLite."""
    source = upsert_data_source(session, provenance)
    if extra_provenances:
        for extra in extra_provenances:
            upsert_data_source(session, extra)
    inserted_count = 0

    for row in df.to_dict(orient="records"):
        # 1. Upsert Player su normalized_name
        stmt = select(Player).where(Player.normalized_name == row["normalized_name"])
        player = session.execute(stmt).scalar_one_or_none()
        if player is None:
            player = Player(
                external_id=_to_str(row.get("external_id")),
                full_name=row["full_name"],
                normalized_name=row["normalized_name"],
                birth_year=_to_int(row.get("birth_year")),
                age=_to_int(row.get("age")),
                nationality=_to_str(row.get("nationality")),
                current_club=_to_str(row.get("current_club")),
                league=_to_str(row.get("league")),
                primary_position=row["primary_position"],
                detailed_position=_to_str(row.get("detailed_position")),
                preferred_foot=_to_str(row.get("preferred_foot")),
                market_value_eur=_to_int(row.get("market_value_eur")),
                contract_expires=_to_str(row.get("contract_expires")),
                source_id=source.source_id,
            )
            session.add(player)
            session.flush()
        else:
            player.full_name = row["full_name"]
            player.birth_year = _to_int(row.get("birth_year")) or player.birth_year
            player.age = _to_int(row.get("age"))
            player.nationality = _to_str(row.get("nationality")) or player.nationality
            player.current_club = _to_str(row.get("current_club"))
            player.league = _to_str(row.get("league"))
            player.primary_position = row["primary_position"]
            player.detailed_position = _to_str(row.get("detailed_position"))
            player.preferred_foot = _to_str(row.get("preferred_foot"))
            player.market_value_eur = _to_int(row.get("market_value_eur"))
            player.contract_expires = _to_str(row.get("contract_expires"))
            player.source_id = source.source_id

        # 2. Sostituisce eventuali statistiche pregresse per (player, season, source)
        existing_stat = session.execute(
            select(PlayerSeasonStat).where(
                PlayerSeasonStat.player_id == player.player_id,
                PlayerSeasonStat.season == season,
                PlayerSeasonStat.source_id == source.source_id,
            )
        ).scalar_one_or_none()
        if existing_stat:
            session.delete(existing_stat)
            session.flush()

        stat = PlayerSeasonStat(
            player_id=player.player_id,
            season=season,
            matches_played=_to_int(row.get("matches_played")),
            starts=_to_int(row.get("starts")),
            minutes_played=_to_int(row.get("minutes_played")) or 0,
            ninety_mins=_to_float(row.get("ninety_mins")),
            goals=_to_int(row.get("goals")),
            assists=_to_int(row.get("assists")),
            xg=_to_float(row.get("xg")),
            xag=_to_float(row.get("xag")),
            shots=_to_int(row.get("shots")),
            passes_completed=_to_int(row.get("passes_completed")),
            passes_attempted=_to_int(row.get("passes_attempted")),
            pass_completion_pct=_to_float(row.get("pass_completion_pct")),
            progressive_passes=_to_int(row.get("progressive_passes")),
            progressive_carries=_to_int(row.get("progressive_carries")),
            key_passes=_to_int(row.get("key_passes")),
            tackles=_to_int(row.get("tackles")),
            tackles_won=_to_int(row.get("tackles_won")),
            interceptions=_to_int(row.get("interceptions")),
            blocks=_to_int(row.get("blocks")),
            clearances=_to_int(row.get("clearances")),
            recoveries=_to_int(row.get("recoveries")),
            saves=_to_int(row.get("saves")),
            save_pct=_to_float(row.get("save_pct")),
            clean_sheets=_to_int(row.get("clean_sheets")),
            missing_fields_count=_to_int(row.get("missing_fields_count")) or 0,
            source_id=source.source_id,
        )
        session.add(stat)

        # 3. Sostituisce eventuali feature pregresse per (player, season, position_group)
        existing_feat = session.execute(
            select(PlayerEngineeredFeature).where(
                PlayerEngineeredFeature.player_id == player.player_id,
                PlayerEngineeredFeature.season == season,
                PlayerEngineeredFeature.position_group == row["primary_position"],
            )
        ).scalar_one_or_none()
        if existing_feat:
            session.delete(existing_feat)
            session.flush()

        feat = PlayerEngineeredFeature(
            player_id=player.player_id,
            season=season,
            position_group=row["primary_position"],
            is_low_sample=bool(row["is_low_sample"]),
            goals_p90=_to_float(row.get("goals_p90")),
            assists_p90=_to_float(row.get("assists_p90")),
            xg_p90=_to_float(row.get("xg_p90")),
            xag_p90=_to_float(row.get("xag_p90")),
            prg_passes_p90=_to_float(row.get("prg_passes_p90")),
            prg_carries_p90=_to_float(row.get("prg_carries_p90")),
            key_passes_p90=_to_float(row.get("key_passes_p90")),
            tackles_int_p90=_to_float(row.get("tackles_int_p90")),
            recoveries_p90=_to_float(row.get("recoveries_p90")),
            pct_passing=_to_float(row.get("pct_passing")),
            pct_progression=_to_float(row.get("pct_progression")),
            pct_defensive=_to_float(row.get("pct_defensive")),
            pct_attacking=_to_float(row.get("pct_attacking")),
            pct_ball_retention=_to_float(row.get("pct_ball_retention")),
            pct_goalkeeping=_to_float(row.get("pct_goalkeeping")),
        )
        session.add(feat)
        inserted_count += 1

    session.commit()
    return inserted_count


# --- SHORTLISTS CRUD ---


def create_shortlist(session: Session, name: str, description: str | None = None) -> Shortlist:
    shortlist = Shortlist(name=name.strip(), description=description.strip() if description else None)
    session.add(shortlist)
    session.commit()
    session.refresh(shortlist)
    return shortlist


def list_shortlists(session: Session) -> list[Shortlist]:
    return list(session.scalars(select(Shortlist).order_by(Shortlist.created_at.desc())).all())


def delete_shortlist(session: Session, shortlist_id: int) -> bool:
    sl = session.get(Shortlist, shortlist_id)
    if sl is None:
        return False
    session.delete(sl)
    session.commit()
    return True


def add_player_to_shortlist(
    session: Session,
    shortlist_id: int,
    player_id: int,
    notes: str | None = None,
) -> ShortlistItem:
    existing = session.execute(
        select(ShortlistItem).where(
            ShortlistItem.shortlist_id == shortlist_id,
            ShortlistItem.player_id == player_id,
        )
    ).scalar_one_or_none()
    if existing is not None:
        if notes is not None:
            existing.notes = notes.strip() or None
        session.commit()
        return existing

    item = ShortlistItem(
        shortlist_id=shortlist_id,
        player_id=player_id,
        notes=notes.strip() if notes else None,
    )
    session.add(item)
    session.commit()
    return item


def remove_player_from_shortlist(session: Session, shortlist_id: int, player_id: int) -> bool:
    existing = session.execute(
        select(ShortlistItem).where(
            ShortlistItem.shortlist_id == shortlist_id,
            ShortlistItem.player_id == player_id,
        )
    ).scalar_one_or_none()
    if existing is None:
        return False
    session.delete(existing)
    session.commit()
    return True


def get_shortlist_items(session: Session, shortlist_id: int) -> list[tuple[ShortlistItem, Player]]:
    stmt = (
        select(ShortlistItem, Player)
        .join(Player, ShortlistItem.player_id == Player.player_id)
        .where(ShortlistItem.shortlist_id == shortlist_id)
        .order_by(ShortlistItem.added_at.desc())
    )
    return list(session.execute(stmt).all())


# --- SCOUTING REPORTS CRUD ---


def save_scouting_report(
    session: Session,
    request_json: str,
    ranked_players_json: str,
    report_markdown: str,
    model_used: str | None = None,
) -> ScoutingReportRecord:
    record = ScoutingReportRecord(
        request_json=request_json,
        ranked_players_json=ranked_players_json,
        report_markdown=report_markdown,
        model_used=model_used,
    )
    session.add(record)
    session.commit()
    session.refresh(record)
    return record


def list_scouting_reports(session: Session) -> list[ScoutingReportRecord]:
    return list(
        session.scalars(
            select(ScoutingReportRecord).order_by(ScoutingReportRecord.created_at.desc())
        ).all()
    )


def delete_scouting_report(session: Session, report_id: int) -> bool:
    rec = session.get(ScoutingReportRecord, report_id)
    if rec is None:
        return False
    session.execute(delete(UserFeedback).where(UserFeedback.report_id == report_id))
    session.delete(rec)
    session.commit()
    return True


# --- USER FEEDBACK CRUD ---


def save_user_feedback(
    session: Session,
    rating: int,
    comment: str | None = None,
    report_id: int | None = None,
    player_id: int | None = None,
) -> UserFeedback:
    fb = UserFeedback(
        report_id=report_id,
        player_id=player_id,
        rating=int(rating),
        comment=comment.strip() if comment else None,
    )
    session.add(fb)
    session.commit()
    session.refresh(fb)
    return fb


def list_user_feedback(
    session: Session,
    report_id: int | None = None,
    player_id: int | None = None,
) -> list[UserFeedback]:
    stmt = select(UserFeedback).order_by(UserFeedback.created_at.desc())
    if report_id is not None:
        stmt = stmt.where(UserFeedback.report_id == report_id)
    if player_id is not None:
        stmt = stmt.where(UserFeedback.player_id == player_id)
    return list(session.scalars(stmt).all())