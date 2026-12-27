"""Offline unit tests for NSE XBRL shareholding parser (KPI §12.2).

Run without pytest:
  cd backend && .venv/bin/python -c \\
    "import tests.test_nse_xbrl_adapter as t; \\
     [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
"""

from __future__ import annotations

from app.services.shareholding.nse_xbrl_adapter import (
    NseXbrlAdapter,
    parse_shareholding_xbrl,
)

# Trimmed SEBI SHP instance modelled on DIXON Jun-2026 filing structure
# (fractions 0–1 under ShareholdingAsAPercentageOfTotalNumberOfShares +
# CategoryOfShareholdersAxis contexts). Numbers match the live filing.
_DIXON_FIXTURE = """<?xml version="1.0" encoding="UTF-8"?>
<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"
 xmlns:in-bse-shp="http://www.bseindia.com/xbrl/shp/2025-10-31/in-bse-shp"
 xmlns:xbrldi="http://xbrl.org/2006/xbrldi">
  <xbrli:context id="MainI">
    <xbrli:entity><xbrli:identifier scheme="http://www.bseindia.com/in-bse-shp/ScripCode">540699</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:instant>2026-06-30</xbrli:instant></xbrli:period>
  </xbrli:context>
  <xbrli:context id="Promoter_ContextI">
    <xbrli:entity><xbrli:identifier scheme="http://www.bseindia.com/in-bse-shp/ScripCode">540699</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:instant>2026-06-30</xbrli:instant></xbrli:period>
    <xbrli:scenario>
      <xbrldi:explicitMember dimension="in-bse-shp:CategoryOfShareholdersAxis">in-bse-shp:ShareholdingOfPromoterAndPromoterGroupMember</xbrldi:explicitMember>
    </xbrli:scenario>
  </xbrli:context>
  <xbrli:context id="FII_ContextI">
    <xbrli:entity><xbrli:identifier scheme="http://www.bseindia.com/in-bse-shp/ScripCode">540699</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:instant>2026-06-30</xbrli:instant></xbrli:period>
    <xbrli:scenario>
      <xbrldi:explicitMember dimension="in-bse-shp:CategoryOfShareholdersAxis">in-bse-shp:InstitutionsForeignMember</xbrldi:explicitMember>
    </xbrli:scenario>
  </xbrli:context>
  <xbrli:context id="DII_ContextI">
    <xbrli:entity><xbrli:identifier scheme="http://www.bseindia.com/in-bse-shp/ScripCode">540699</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:instant>2026-06-30</xbrli:instant></xbrli:period>
    <xbrli:scenario>
      <xbrldi:explicitMember dimension="in-bse-shp:CategoryOfShareholdersAxis">in-bse-shp:InstitutionsDomesticMember</xbrldi:explicitMember>
    </xbrli:scenario>
  </xbrli:context>
  <xbrli:context id="MF_ContextI">
    <xbrli:entity><xbrli:identifier scheme="http://www.bseindia.com/in-bse-shp/ScripCode">540699</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:instant>2026-06-30</xbrli:instant></xbrli:period>
    <xbrli:scenario>
      <xbrldi:explicitMember dimension="in-bse-shp:CategoryOfShareholdersAxis">in-bse-shp:MutualFundsOrUTIMember</xbrldi:explicitMember>
    </xbrli:scenario>
  </xbrli:context>
  <xbrli:context id="Ins_ContextI">
    <xbrli:entity><xbrli:identifier scheme="http://www.bseindia.com/in-bse-shp/ScripCode">540699</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:instant>2026-06-30</xbrli:instant></xbrli:period>
    <xbrli:scenario>
      <xbrldi:explicitMember dimension="in-bse-shp:CategoryOfShareholdersAxis">in-bse-shp:InsuranceCompaniesMember</xbrldi:explicitMember>
    </xbrli:scenario>
  </xbrli:context>
  <xbrli:context id="NonInst_ContextI">
    <xbrli:entity><xbrli:identifier scheme="http://www.bseindia.com/in-bse-shp/ScripCode">540699</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:instant>2026-06-30</xbrli:instant></xbrli:period>
    <xbrli:scenario>
      <xbrldi:explicitMember dimension="in-bse-shp:CategoryOfShareholdersAxis">in-bse-shp:NonInstitutionsMember</xbrldi:explicitMember>
    </xbrli:scenario>
  </xbrli:context>
  <in-bse-shp:DateOfReport contextRef="MainI">2026-06-30</in-bse-shp:DateOfReport>
  <in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares contextRef="Promoter_ContextI" unitRef="pure" decimals="4">0.2855</in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares>
  <in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares contextRef="FII_ContextI" unitRef="pure" decimals="4">0.1787</in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares>
  <in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares contextRef="DII_ContextI" unitRef="pure" decimals="4">0.2839</in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares>
  <in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares contextRef="MF_ContextI" unitRef="pure" decimals="4">0.2005</in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares>
  <in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares contextRef="Ins_ContextI" unitRef="pure" decimals="4">0.0566</in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares>
  <in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares contextRef="NonInst_ContextI" unitRef="pure" decimals="4">0.2519</in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares>
  <in-bse-shp:WhetherAnySharesHeldByPromotersAreEncumberedUnderPledged contextRef="MainI">false</in-bse-shp:WhetherAnySharesHeldByPromotersAreEncumberedUnderPledged>
  <in-bse-shp:PercentageOfSharesPledgedOrOtherwiseEncumbered contextRef="Promoter_ContextI" unitRef="pure" decimals="4">0</in-bse-shp:PercentageOfSharesPledgedOrOtherwiseEncumbered>
</xbrli:xbrl>
"""


def test_parse_dixon_fixture_core_buckets():
    parsed = parse_shareholding_xbrl(_DIXON_FIXTURE)
    assert parsed["available"] is True, parsed
    assert parsed["source"] == "nse_xbrl"
    assert parsed["as_of"] == "2026-06-30"
    assert parsed["quarter"] == "2026Q2"
    assert parsed["promoter_holding"] == 28.55
    assert parsed["fii_holding"] == 17.87
    assert parsed["dii_holding"] == 28.39
    assert parsed["mutual_fund_holding"] == 20.05
    assert parsed["insurance_holding"] == 5.66
    assert parsed["retail_holding"] == 25.19
    assert parsed["pledged_pct"] == 0.0
    assert parsed["confidence"] >= 0.9
    assert parsed["error"] is None


def test_parse_empty_and_garbage_never_raises():
    assert parse_shareholding_xbrl("")["available"] is False
    assert parse_shareholding_xbrl("   ")["available"] is False
    bad = parse_shareholding_xbrl("<not>valid xbrl")
    assert bad["available"] is False
    assert bad["source"] == "nse_xbrl"
    assert bad["error"]


def test_parse_prefers_non_institutions_over_public_total():
    """PublicShareholding includes FII+DII; retail must use NonInstitutions."""
    xml = _DIXON_FIXTURE.replace(
        "</xbrli:xbrl>",
        """  <xbrli:context id="Public_ContextI">
    <xbrli:entity><xbrli:identifier scheme="http://www.bseindia.com/in-bse-shp/ScripCode">540699</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:instant>2026-06-30</xbrli:instant></xbrli:period>
    <xbrli:scenario>
      <xbrldi:explicitMember dimension="in-bse-shp:CategoryOfShareholdersAxis">in-bse-shp:PublicShareholdingMember</xbrldi:explicitMember>
    </xbrli:scenario>
  </xbrli:context>
  <in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares contextRef="Public_ContextI" unitRef="pure" decimals="4">0.7145</in-bse-shp:ShareholdingAsAPercentageOfTotalNumberOfShares>
</xbrli:xbrl>""",
    )
    parsed = parse_shareholding_xbrl(xml)
    assert parsed["available"] is True
    assert parsed["retail_holding"] == 25.19  # not 71.45


def test_parse_already_scaled_percent_passthrough():
    xml = _DIXON_FIXTURE.replace(">0.2855<", ">28.55<")
    parsed = parse_shareholding_xbrl(xml)
    assert parsed["available"] is True
    assert parsed["promoter_holding"] == 28.55


def test_parse_promoter_pledge_from_current_field():
    """Per-person and whole-company percentages sit in the same file; only the promoter group's counts."""
    def context(cid, member):
        return (
            f'<xbrli:context id="{cid}"><xbrli:entity><xbrli:identifier scheme="x">1</xbrli:identifier></xbrli:entity>'
            '<xbrli:period><xbrli:instant>2026-06-30</xbrli:instant></xbrli:period><xbrli:scenario>'
            '<xbrldi:explicitMember dimension="in-bse-shp:CategoryOfShareholdersAxis">'
            f'in-bse-shp:{member}</xbrldi:explicitMember></xbrli:scenario></xbrli:context>'
        )

    def fact(cid, value):
        tag = "in-bse-shp:EncumberedShareUnderPledgedAsPercentageOfTotalNumberOfShares"
        return f'<{tag} contextRef="{cid}" unitRef="pure">{value}</{tag}>'

    xml = _DIXON_FIXTURE.replace(">false<", ">true<").replace(
        ">0</in-bse-shp:PercentageOfSharesPledgedOrOtherwiseEncumbered>",
        "></in-bse-shp:PercentageOfSharesPledgedOrOtherwiseEncumbered>",
    ).replace(
        "</xbrli:xbrl>",
        context("Person_ContextI", "IndividualsOrHinduUndividedFamilyMember")
        + context("Whole_ContextI", "ShareholdingPatternMember")
        + context("Group_ContextI", "ShareholdingOfPromoterAndPromoterGroupMember")
        + fact("Person_ContextI", "0.391") + fact("Whole_ContextI", "0.1778") + fact("Group_ContextI", "0.3557")
        + "</xbrli:xbrl>",
    )
    assert parse_shareholding_xbrl(xml)["pledged_pct"] == 35.57


def test_parse_filing_dated_between_quarter_ends_is_kept():
    parsed = parse_shareholding_xbrl(_DIXON_FIXTURE.replace("2026-06-30", "2026-10-26"))
    assert parsed["quarter"] == "2026Q4"
    assert parsed["quarter_end"] == "2026-10-26"


def test_newest_entry_without_a_file_is_passed_over():
    adapter = NseXbrlAdapter()
    adapter._warm_session = lambda client: True
    adapter._get_master_json = lambda client, symbol: [
        {"xbrl": "https://nsearchives.nseindia.in/corporate/xbrl/-"},
        {"xbrl": "https://nsearchives.nseindia.in/corporate/xbrl/SHP_1.xml"},
    ]
    assert adapter._latest_filing("X")["xbrl"].endswith("SHP_1.xml")


def test_adapter_interface_matches_peers():
    adapter = NseXbrlAdapter()
    assert adapter.name == "nse_xbrl"
    assert adapter.enabled is True
    assert callable(adapter.fetch)
    # Empty symbol must soft-fail
    assert adapter.fetch("") == []
    assert adapter.fetch("   ") == []


def test_adapter_fetch_never_raises_on_bogus_symbol():
    adapter = NseXbrlAdapter()
    # Intentionally absurd ticker — network may 200 with [] or fail; must not raise.
    rows = adapter.fetch("ZZZZNOPE999")
    assert isinstance(rows, list)
