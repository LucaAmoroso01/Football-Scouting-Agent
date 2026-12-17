# ScoutIQ — AI Football Scouting Agent

An end-to-end football scouting platform combining a **deterministic quantitative scouting engine** (Python / Pandas / SQLAlchemy) with a **Single Orchestrator AI Agent** (Google Gemini API) and a Wyscout-inspired dark graphite Streamlit interface.

---

## Core Architectural Principles

1. **4-Layer Modular Architecture:**
   - **Data Access (`src/data_access/`):** SQLAlchemy 2.0 ORM (`PRAGMA foreign_keys=ON`), CSV adapters (FBref, Transfermarkt, Sofascore match-by-match stats), and live REST API providers (`transfermarkt-api`).
   - **Deterministic Scouting Engine (`src/processing/`, `src/engine/`):** per-90' normalization, role-cohort percentiles (`0–100`), hard-constraint eligibility filtering with exclusion diagnostics, YAML-driven weighted scoring, and vector-based player similarity. **No numerical computation is ever delegated to the LLM.**
   - **Agentic Layer (`src/agent/`):** Single Orchestrator Agent powered by Gemini Structured Output (with automatic retry & model fallback), grounded synthesis strictly constrained to verified engine JSON, and grounded Markdown/PDF report generation.
   - **Service Facade & UI (`src/services/`, `app/`):** `ScoutingService` facade decouples the engine from Streamlit so Phase 1 deterministic workflows remain independently invocable and testable.
2. **Strict Grounding & Data Provenance:** every player profile, chat response, and scouting report cites its registered `data_sources` and update timestamps.
3. **Transparent Missing-Data Handling:** missing values (e.g. `market_value_eur` or unavailable metrics) are **never** replaced with `0`; weights renormalize transparently over available dimensions and surface explicit warnings.

---

## Features

- **Player Search:** Hard constraints (position group, specific role, age range, transfer budget cap, contract expiry year, minimum minutes, leagues) + soft preferences (playing style archetypes, priority attributes, preferred foot) + **Value-for-Money Map** scatter plot + 1-click live Transfermarkt market value refresh.
- **Scouting Assistant:** Conversational scouting brief parser backed by deterministic tools (`search_players` and `find_similar_players` for named replacements like *"Find a U23 replacement for Anguissa under €15M"*), clarification prompts for incomplete briefs, and deterministic constraint-relaxation hints when `eligible_count == 0`.
- **Player Comparison & Similarity:** Head-to-head multi-player Plotly radar chart (0–100 cohort percentiles) and a deterministic **Replacement Finder** with optional budget, age, league, and exact-role constraints.
- **Scouting Reports:** Generate and archive grounded reports (Gemini AI or offline deterministic template), export to **Markdown** and **PDF**, and record 1–5 scout feedback ratings.
- **Saved Shortlists:** Organize target players with scout notes, export to CSV, and refresh live Transfermarkt market values on demand.

---

## Quick Start

### 1. Environment Setup
```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

### 2. Configure `.env`
Create a `.env` file in the project root:
```env
GEMINI_API_KEY=your_google_ai_studio_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
TRANSFERMARKT_API_URL=https://transfermarkt-api.fly.dev
```
*(The deterministic Player Search, Player Comparison, Saved Shortlists, and offline Scouting Reports work even without a Gemini API key.)*

### 3. Data Ingestion & Enrichment
**Quick sample dataset:**
```bash
python scripts/ingest_data.py --generate-sample --reset-db
```

**Real Top-5 Leagues dataset (FBref + Transfermarkt + Sofascore match stats):**
```bash
python scripts/ingest_data.py \
  --csv data/raw/players_data-2026_2027.csv \
  --transfermarkt-csv data/raw/players.csv \
  --preset fbref \
  --source-name "FBref Top 5 Leagues 2026-2027" \
  --season "2026-2027" \
  --reset-db

python scripts/enrich_external.py \
  --match-stats-csv data/raw/top5_player_match_stats_2026_27.csv \
  --season "2026-2027"
```

**Optional live Transfermarkt market value refresh:**
```bash
python scripts/enrich_external.py --transfermarkt-player "Trey Nyoni"
# Or paginated batch refresh:
python scripts/enrich_external.py --refresh-tm-batch --batch-size 50 --offset 0 --delay 0.45
```

### 4. Run the Dashboard
```bash
streamlit run app/main.py
```

### 5. Run Tests
```bash
pytest -v
```

---

## Project Structure

```text
├── .streamlit/
│   └── config.toml                 # Dark graphite theme configuration
├── app/                            # Streamlit UI (Wyscout Dark Graphite theme)
│   ├── main.py                     # st.navigation shell & Data Sources popover
│   ├── charts.py                   # Reusable Plotly Value-for-Money scatter chart
│   ├── labels.py                   # Centralized human-readable display label registry
│   ├── styles.py                   # Custom CSS & component styling
│   └── views/
│       ├── player_search.py        # Player Search, quick lookup, profile & Value-for-Money
│       ├── scouting_assistant.py   # Conversational Gemini agent + Save as Report
│       ├── player_comparison.py    # Radar Chart comparison & Replacement Finder
│       ├── scouting_reports.py     # Saved reports, Markdown/PDF export & feedback loop
│       └── saved_shortlists.py     # Target shortlists, CSV export & live TM refresh
├── configs/
│   ├── settings.py                 # Pydantic settings (.env, paths, thresholds, models)
│   ├── position_weights.yaml       # Role-specific base weights (GK, DF, MF, FW)
│   └── playing_styles.yaml         # Tactical archetypes & attribute-to-percentile map
├── data/
│   ├── raw/                        # Raw CSV datasets (sample_players.csv + local Kaggle CSVs)
│   └── scouting.db                 # Local SQLite database (auto-created by ETL)
├── scripts/
│   ├── ingest_data.py              # CSV (FBref + Transfermarkt) -> SQLite ETL pipeline
│   └── enrich_external.py          # Sofascore match-stats & live Transfermarkt API refresh
├── src/
│   ├── agent/                      # GeminiClient, RequirementExtractor, ScoutingTools, Orchestrator, ReportGenerator
│   ├── data_access/                # SQLAlchemy models, DB engine, CSV/API providers, match-stats enrichment, repositories
│   ├── engine/                     # EligibilityFilter, WeightedScorer, PlayerSimilarityEngine
│   ├── processing/                 # Cleaner & per-90' / cohort percentile feature engineering
│   ├── schemas/                    # Pydantic v2 contracts (ScoutingRequest, Player, Report)
│   └── services/                   # ScoutingService facade
├── tests/
│   └── unit/                       # 28 deterministic unit & mocked-LLM integration tests
├── pyproject.toml                  # Dependencies & pytest configuration
└── README.md
```
