from __future__ import annotations

import json
from datetime import UTC, datetime

from src.agent.llm_client import LLMClientProtocol
from src.agent.tools import ScoutingTools
from src.schemas.player import DataProvenance, EligibilityDiagnostics, RankedPlayer
from src.schemas.report import ScoutingReport
from src.schemas.scouting_request import ScoutingRequest

REPORT_SYSTEM_INSTRUCTION = (
    "You are a senior football scouting analyst preparing a formal, board-ready scouting report "
    "in Markdown strictly grounded in the deterministic JSON output provided below.\n\n"
    "MANDATORY GROUNDING RULES:\n"
    "1. Cite ONLY verified numbers, percentiles, market values, clubs, ages, and warnings from the JSON.\n"
    "2. NEVER fabricate statistics, match events, injury history, or contract details not in the JSON.\n"
    "3. If market_value_eur or any metric is null, explicitly write 'N/A' — NEVER replace null with 0.\n"
    "4. Structure the report with: Executive Summary, Top Recommended Candidates (with quantitative strengths "
    "and caveats/warnings), Risk & Data Completeness Notes, and Data Provenance (listing every source_name "
    "and last_updated_at).\n"
    "5. Write in concise, professional English without emojis."
)


def _format_eur(val: int | None) -> str:
    if val is None:
        return "N/A"
    if val >= 1_000_000:
        return f"€{val / 1_000_000:.1f}M"
    if val >= 1_000:
        return f"€{val / 1_000:.0f}K"
    return f"€{val}"


def _build_deterministic_markdown(
    request: ScoutingRequest,
    shortlist: list[RankedPlayer],
    diagnostics: EligibilityDiagnostics,
    provenance: list[DataProvenance],
) -> str:
    """Build a structured, grounded Markdown scouting report without requiring an LLM."""
    hc = request.hard_constraints
    lines: list[str] = [
        f"# Scouting Report — Season {request.season}",
        "",
        "## 1. Search Scope & Eligibility",
        f"- **Position Group:** {hc.position_group or 'Any'}"
        + (f" ({hc.detailed_position})" if hc.detailed_position else ""),
        f"- **Age Range:** {hc.min_age or 16}–{hc.max_age or 40}",
        f"- **Transfer Budget Cap:** {_format_eur(hc.max_transfer_budget_eur) if hc.max_transfer_budget_eur is not None else 'No cap'}",
        f"- **Minimum Minutes:** {hc.min_minutes:,}",
        f"- **Pool Evaluated:** {diagnostics.total_candidates:,} candidates → **{diagnostics.eligible_count:,} eligible** (Top {len(shortlist)} shown)",
        "",
        "## 2. Ranked Shortlist",
        "| Rank | Player | Age | Club | League | Role | Value | Minutes | Match Score |",
        "|---:|---|---:|---|---|---|---:|---:|---:|",
    ]
    for r in shortlist:
        p = r.player
        role = p.detailed_position or p.primary_position
        lines.append(
            f"| {r.rank} | {p.full_name} | {p.age if p.age is not None else 'N/A'} | "
            f"{p.current_club or 'N/A'} | {p.league or 'N/A'} | {role} | "
            f"{_format_eur(p.market_value_eur)} | {r.metrics.minutes_played:,} | **{r.compatibility_score:.1f}** |"
        )

    lines.extend(["", "## 3. Candidate Breakdown & Data Warnings"])
    for r in shortlist[:5]:
        p = r.player
        pct_str = ", ".join(
            f"{k.removeprefix('pct_').replace('_', ' ').title()}: {v:.1f}"
            for k, v in sorted(r.metrics.percentiles.items(), key=lambda kv: kv[1], reverse=True)
        )
        lines.append(f"### #{r.rank} {p.full_name} ({p.current_club or 'N/A'}) — Score {r.compatibility_score:.1f}/100")
        lines.append(f"- **Cohort Percentiles:** {pct_str or 'N/A'}")
        if r.warnings:
            lines.append(f"- **Data Notices:** {' | '.join(r.warnings)}")

    lines.extend(["", "## 4. Data Provenance"])
    if provenance:
        for src in provenance:
            lines.append(f"- **{src.source_name}** ({src.source_type.upper()}) — Updated `{src.last_updated_at.strftime('%Y-%m-%d')}`")
    else:
        lines.append("- No data source metadata recorded.")

    return "\n".join(lines)


class ScoutingReportGenerator:
    """Generates grounded ScoutingReport objects (LLM-enhanced or deterministic fallback)."""

    def __init__(self, llm_client: LLMClientProtocol | None = None) -> None:
        self.llm_client = llm_client

    def generate(
        self,
        request: ScoutingRequest,
        shortlist: list[RankedPlayer],
        diagnostics: EligibilityDiagnostics,
    ) -> ScoutingReport:
        seen_sources: set[str] = set()
        provenance_list: list[DataProvenance] = []
        for item in shortlist:
            for prov in item.provenance:
                if prov.source_name not in seen_sources:
                    seen_sources.add(prov.source_name)
                    provenance_list.append(prov)

        if self.llm_client is not None and shortlist:
            payload = ScoutingTools.serialize_shortlist_for_llm(shortlist, diagnostics, request)
            prompt = (
                f"Generate a formal scouting report for season {request.season} based strictly on this JSON:\n\n"
                f"{payload}"
            )
            markdown = self.llm_client.generate_text(
                system_instruction=REPORT_SYSTEM_INSTRUCTION,
                prompt=prompt,
                temperature=0.2,
            )
            model_used = self.llm_client.model_name
        else:
            markdown = _build_deterministic_markdown(request, shortlist, diagnostics, provenance_list)
            model_used = "deterministic-template"

        return ScoutingReport(
            created_at=datetime.now(UTC),
            request=request,
            shortlist=shortlist,
            summary_markdown=markdown,
            model_used=model_used,
            data_sources=provenance_list,
        )

    @staticmethod
    def serialize_for_db(report: ScoutingReport) -> tuple[str, str]:
        req_json = report.request.model_dump_json()
        shortlist_json = json.dumps([r.model_dump(mode="json") for r in report.shortlist])
        return req_json, shortlist_json


def _pdf_safe_text(text: str) -> str:
    """Normalize Markdown and Unicode punctuation into clean Latin-1 text for portable PDF output."""
    replacements = {
        "€": "EUR ",
        "—": " - ",
        "–": "-",
        "→": "->",
        "≤": "<=",
        "≥": ">=",
        "·": "|",
        "’": "'",
        "‘": "'",
        "“": '"',
        "”": '"',
        "…": "...",
    }
    out = text
    for src, dst in replacements.items():
        out = out.replace(src, dst)
    # Strip basic Markdown inline markers (**bold**, `code`)
    out = out.replace("**", "").replace("`", "")
    return out.encode("latin-1", "replace").decode("latin-1")


def export_report_pdf_bytes(
    markdown_text: str,
    title: str = "ScoutIQ — Football Scouting Report",
    subtitle: str | None = None,
) -> bytes:
    """Render a Markdown scouting report into a clean, board-ready PDF byte buffer."""
    from fpdf import FPDF

    class _ReportPDF(FPDF):
        def header(self) -> None:
            self.set_fill_color(24, 28, 35)
            self.rect(0, 0, 210, 22, "F")
            self.set_xy(12, 6)
            self.set_font("Helvetica", "B", 13)
            self.set_text_color(243, 244, 246)
            self.cell(0, 6, _pdf_safe_text(title), new_x="LMARGIN", new_y="NEXT")
            if subtitle:
                self.set_x(12)
                self.set_font("Helvetica", "", 8.5)
                self.set_text_color(156, 163, 175)
                self.cell(0, 5, _pdf_safe_text(subtitle), new_x="LMARGIN", new_y="NEXT")
            self.ln(8)

        def footer(self) -> None:
            self.set_y(-13)
            self.set_font("Helvetica", "", 8)
            self.set_text_color(125, 133, 147)
            self.cell(0, 8, f"ScoutIQ Deterministic & AI Scouting Engine  |  Page {self.page_no()}", align="C")

    pdf = _ReportPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.set_margins(12, 26, 12)
    pdf.add_page()

    lines = markdown_text.splitlines()
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            pdf.ln(2.5)
            continue

        # Skip Markdown table separator lines (|---|---|)
        if line.startswith("|") and set(line.replace("|", "").replace("-", "").replace(":", "").strip()) == set():
            continue

        pdf.set_x(pdf.l_margin)
        if line.startswith("# "):
            pdf.set_font("Helvetica", "B", 13)
            pdf.set_text_color(17, 24, 39)
            pdf.multi_cell(pdf.epw, 7, _pdf_safe_text(line[2:]), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1.5)
        elif line.startswith("## "):
            pdf.ln(2)
            pdf.set_x(pdf.l_margin)
            pdf.set_font("Helvetica", "B", 11)
            pdf.set_text_color(30, 58, 95)
            pdf.multi_cell(pdf.epw, 6.5, _pdf_safe_text(line[3:]), new_x="LMARGIN", new_y="NEXT")
            pdf.set_draw_color(209, 213, 219)
            pdf.line(12, pdf.get_y(), 198, pdf.get_y())
            pdf.ln(2)
        elif line.startswith("### "):
            pdf.ln(1.5)
            pdf.set_x(pdf.l_margin)
            pdf.set_font("Helvetica", "B", 10)
            pdf.set_text_color(31, 41, 55)
            pdf.multi_cell(pdf.epw, 5.5, _pdf_safe_text(line[4:]), new_x="LMARGIN", new_y="NEXT")
        elif line.startswith("|") and line.endswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if cells:
                col_w = pdf.epw / len(cells)
                pdf.set_font("Helvetica", "", 7.5)
                pdf.set_text_color(31, 41, 55)
                for c in cells:
                    pdf.cell(col_w, 5.5, _pdf_safe_text(c)[:22], border=1)
                pdf.ln(5.5)
        elif line.startswith("- ") or line.startswith("* "):
            pdf.set_font("Helvetica", "", 9.5)
            pdf.set_text_color(31, 41, 55)
            pdf.multi_cell(pdf.epw, 5, _pdf_safe_text(f"  - {line[2:]}"), new_x="LMARGIN", new_y="NEXT")
        else:
            pdf.set_font("Helvetica", "", 9.5)
            pdf.set_text_color(31, 41, 55)
            pdf.multi_cell(pdf.epw, 5, _pdf_safe_text(line), new_x="LMARGIN", new_y="NEXT")

    return bytes(pdf.output())
