import json
from datetime import UTC, datetime

import pandas as pd
import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from src.agent.report_generator import ScoutingReportGenerator
from src.data_access.api_provider import (
    TransfermarktAPIProvider,
    UnderstatProvider,
    _parse_tm_market_value,
    enrich_season_with_understat,
)
from src.data_access.db import create_db_engine, init_db
from src.data_access.models import DataSource, Player, PlayerEngineeredFeature
from src.data_access.repositories import (
    add_player_to_shortlist,
    create_shortlist,
    delete_scouting_report,
    delete_shortlist,
    get_shortlist_items,
    list_scouting_reports,
    list_shortlists,
    list_user_feedback,
    remove_player_from_shortlist,
    save_engineered_dataset,
    save_scouting_report,
    save_user_feedback,
)
from src.processing.cleaner import clean_and_validate
from src.processing.feature_engineering import compute_features
from src.schemas.scouting_request import HardConstraints, ScoutingRequest
from src.services.scouting_service import ScoutingService


class _FakeHTTPResponse:
    def __init__(self, text: str = "", json_data=None, status_code: int = 200) -> None:
        self.text = text
        self._json = json_data
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._json


def _build_session_with_players():
    engine = create_db_engine("sqlite:///:memory:")
    init_db(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    # Simulate FBref 2026-2027 without Opta xG/xAG/key_passes
    raw = pd.DataFrame([
        {
            "full_name": "Trey Nyoni", "age": 19, "nationality": "England", "current_club": "Liverpool",
            "league": "Premier League", "position": "CM", "preferred_foot": "Right", "market_value_eur": 8_000_000,
            "minutes_played": 900, "goals": 1, "assists": 2, "tackles_won": 15, "interceptions": 10,
        },
        {
            "full_name": "Marco Valenti", "age": 21, "nationality": "Italy", "current_club": "Bologna",
            "league": "Serie A", "position": "CM", "preferred_foot": "Right", "market_value_eur": 12_000_000,
            "minutes_played": 1800, "goals": 4, "assists": 5, "tackles_won": 35, "interceptions": 25,
        },
    ])
    cleaned = clean_and_validate(raw)
    featured = compute_features(cleaned)
    prov = {
        "name": "fbref_base_test",
        "source_type": "csv",
        "source_url": "memory",
        "last_updated_at": datetime.now(UTC).replace(tzinfo=None),
        "notes": "phase 4 test",
    }
    save_engineered_dataset(session, featured, prov, season="2026-2027")
    return session


def test_understat_provider_and_db_enrichment_recomputes_percentiles():
    session = _build_session_with_players()

    payload = [
        {
            "player_name": "Trey Nyoni",
            "team_title": "Liverpool",
            "time": "900",
            "goals": "1",
            "assists": "2",
            "xG": "1.50",
            "xA": "2.20",
            "shots": "12",
            "key_passes": "18",
        }
    ]
    encoded = json.dumps(payload).encode("unicode_escape").decode("ascii")
    fake_html = f"<script>var playersData = JSON.parse('{encoded}');</script>"

    provider = UnderstatProvider(
        season_start_year=2026,
        leagues=["EPL"],
        http_get=lambda url, **kwargs: _FakeHTTPResponse(text=fake_html),
    )
    us_df = provider.load_raw_data()
    matched = enrich_season_with_understat(session, us_df, provider.get_provenance(), season="2026-2027")

    assert matched == 1
    nyoni = session.execute(select(Player).where(Player.full_name == "Trey Nyoni")).scalar_one()
    feat = session.execute(
        select(PlayerEngineeredFeature).where(PlayerEngineeredFeature.player_id == nyoni.player_id)
    ).scalar_one()

    # 900 min = 10 nineties -> key_passes=18 -> 1.80/90, xG=1.50 -> 0.15/90
    assert pytest.approx(feat.key_passes_p90, abs=1e-4) == 1.80
    assert pytest.approx(feat.xg_p90, abs=1e-4) == 0.15
    assert feat.pct_passing is not None

    sources = session.scalars(select(DataSource)).all()
    assert any("Understat" in s.name for s in sources)


def test_transfermarkt_api_provider_refreshes_market_value():
    assert _parse_tm_market_value("€18.00m") == 18_000_000
    assert _parse_tm_market_value("€750k") == 750_000
    assert _parse_tm_market_value("-") is None
    assert _parse_tm_market_value(None) is None

    session = _build_session_with_players()
    nyoni = session.execute(select(Player).where(Player.full_name == "Trey Nyoni")).scalar_one()

    fake_search = {
        "results": [
            {"id": "999", "name": "Trey Nyoni", "age": 19, "marketValue": "€18.00m"},
        ]
    }
    tm_provider = TransfermarktAPIProvider(
        base_url="http://mock-tm-api",
        http_get=lambda url, **kwargs: _FakeHTTPResponse(json_data=fake_search),
    )
    refreshed = tm_provider.refresh_players(session, [nyoni.player_id])

    assert refreshed[nyoni.player_id] == 18_000_000
    session.refresh(nyoni)
    assert nyoni.market_value_eur == 18_000_000


def test_scouting_report_shortlist_and_feedback_persistence():
    session = _build_session_with_players()
    service = ScoutingService(session)

    req = ScoutingRequest(
        hard_constraints=HardConstraints(position_group="MF", max_age=25, min_minutes=450),
        season="2026-2027",
    )
    ranked, diag = service.search_players(req)

    # 1. Deterministic grounded report generation + DB persistence + PDF export
    from src.agent.report_generator import export_report_pdf_bytes

    gen = ScoutingReportGenerator(llm_client=None)
    report = gen.generate(req, ranked, diag)
    assert "Trey Nyoni" in report.summary_markdown
    assert "fbref_base_test" in report.summary_markdown

    pdf_bytes = export_report_pdf_bytes(report.summary_markdown, title="ScoutIQ Test Report")
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 500

    req_json, sl_json = gen.serialize_for_db(report)
    saved_rep = save_scouting_report(session, req_json, sl_json, report.summary_markdown, report.model_used)
    assert len(list_scouting_reports(session)) == 1

    # 2. User feedback linked to report
    fb = save_user_feedback(session, rating=5, comment="Spot-on shortlist", report_id=saved_rep.report_id)
    assert fb.rating == 5
    assert len(list_user_feedback(session, report_id=saved_rep.report_id)) == 1

    assert delete_scouting_report(session, saved_rep.report_id) is True

    # 3. Shortlist CRUD
    sl = create_shortlist(session, name="Summer CM Targets", description="U23 options")
    assert len(list_shortlists(session)) == 1

    nyoni_id = ranked[0].player.player_id
    add_player_to_shortlist(session, sl.shortlist_id, nyoni_id, notes="Priority target")
    items = get_shortlist_items(session, sl.shortlist_id)
    assert len(items) == 1
    assert items[0][0].notes == "Priority target"

    assert remove_player_from_shortlist(session, sl.shortlist_id, nyoni_id) is True
    assert get_shortlist_items(session, sl.shortlist_id) == []
    assert delete_shortlist(session, sl.shortlist_id) is True


def test_match_stats_enrichment_populates_all_outfield_dimensions(tmp_path):
    from src.data_access.match_stats_enrichment import enrich_season_with_match_stats

    session = _build_session_with_players()
    ms_csv = tmp_path / "match_stats.csv"
    pd.DataFrame([
        {
            "jogador": "Trey Nyoni",
            "campeonato": "Premier League",
            "minutos_jogados": 90,
            "passes": 50,
            "passes_certos": 45,
            "passes_decisivos": 2,
            "accurate_opposition_half_passes": 20,
            "progressive_ball_carries_count": 5,
            "xg": 0.25,
            "xa": 0.30,
            "ball_recovery": 6,
            "desarmes": 3,
        },
        {
            "jogador": "Marco Valenti",
            "campeonato": "Serie A (Itália)",
            "minutos_jogados": 180,
            "passes": 100,
            "passes_certos": 88,
            "passes_decisivos": 4,
            "accurate_opposition_half_passes": 36,
            "progressive_ball_carries_count": 8,
            "xg": 0.40,
            "xa": 0.50,
            "ball_recovery": 14,
            "desarmes": 6,
        },
    ]).to_csv(ms_csv, index=False)

    matched = enrich_season_with_match_stats(session, ms_csv, season="2026-2027")
    assert matched == 2

    nyoni = session.execute(select(Player).where(Player.full_name == "Trey Nyoni")).scalar_one()
    feat = session.execute(
        select(PlayerEngineeredFeature).where(PlayerEngineeredFeature.player_id == nyoni.player_id)
    ).scalar_one()

    assert feat.pct_passing is not None
    assert feat.pct_progression is not None
    assert feat.pct_ball_retention is not None
    assert feat.pct_defensive is not None
    assert feat.pct_attacking is not None
    assert pytest.approx(feat.key_passes_p90, abs=1e-2) == 2.0
    assert pytest.approx(feat.prg_carries_p90, abs=1e-2) == 5.0
