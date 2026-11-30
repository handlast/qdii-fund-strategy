#!/usr/bin/env python3
"""Focused tests for conservative structured-evidence assembly."""

from __future__ import annotations

import json
import io
import sys
import types
import zipfile
from pathlib import Path


sys.path.insert(0, str(Path(__file__).parent))

from assemble_official_records import (  # noqa: E402
    CLAIM_ROUTE_SCOPES,
    main as assemble_main,
    claim_gap_assessment,
    parse_catalog_download,
    parse_efunds_history_script,
    parse_html_event_or_publication,
    parse_html_nav_table,
    parse_json_download,
    parse_xls_download,
    parse_xlsx_download,
    extract_official_inception_date,
    share_class_observations,
    target_binding_observations,
    _decoded_body_text,
)


def target() -> dict[str, str]:
    return {
        "fund_code": "002400",
        "catalog_name": "南方亚洲美元收益债券(QDII)A(人民币)",
        "share_class_expected_from_catalog": "A",
        "manager_legal_name_expected": "南方基金管理股份有限公司",
    }


def test_parse_html_nav_table_requires_local_headers_and_keeps_bounds_observed_only() -> None:
    payload = parse_html_nav_table(
        """
        <table><thead><tr><th>净值日期</th><th>单位净值</th><th>累计净值</th></tr></thead>
        <tbody>
          <tr><td>2026-08-03</td><td>6.6351</td><td>6.6351</td></tr>
          <tr><td>2026-07-31</td><td>6.5036</td><td>6.5036</td></tr>
        </tbody></table>
        """.encode("utf-8"),
        {"content_type": "text/html"},
    )
    assert payload is not None
    assert payload["format"] == "html_table"
    assert payload["parse_status"] == "PASS"
    assert {item["semantic"] for item in payload["field_observations"]} == {"unit_nav", "acc_nav"}
    assert payload["observed_coverage"] == {
        "start": "2026-07-31",
        "end": "2026-08-03",
        "data_row_count": 2,
        "date_rows": 2,
        "duplicate_date_rows": 0,
        "completeness_status": "UNKNOWN",
    }
    assert payload["nav_rows"] == [
        {
            "date": "2026-08-03",
            "raw_date": "2026-08-03",
            "unit_nav": "6.6351",
            "acc_nav": "6.6351",
            "row_locator": "html_table=0; header_row=0; row=1",
        },
        {
            "date": "2026-07-31",
            "raw_date": "2026-07-31",
            "unit_nav": "6.5036",
            "acc_nav": "6.5036",
            "row_locator": "html_table=0; header_row=0; row=2",
        },
    ]


def test_parse_html_nav_table_uses_declared_legacy_chinese_encoding() -> None:
    body = (
        "<html><head><meta charset='gb2312'></head><body>"
        "<table><tr><th>净值日期</th><th>单位净值(元)</th><th>累计净值(元)</th></tr>"
        "<tr><td>2026-08-04</td><td>1.2345</td><td>1.3456</td></tr></table>"
        "</body></html>"
    ).encode("gb18030")
    payload = parse_html_nav_table(
        body,
        {
            "scope": "historical_nav_candidate",
            "content_type": "text/html",
            "route_id": "legacy-gb2312-nav",
        },
    )
    assert payload is not None
    assert payload["parse_status"] == "PASS"
    assert payload["field_observations"][0]["raw_label"] == "单位净值(元)"
    assert payload["nav_rows"] == [{
        "date": "2026-08-04",
        "raw_date": "2026-08-04",
        "unit_nav": "1.2345",
        "acc_nav": "1.3456",
        "row_locator": "html_table=0; header_row=0; row=1",
    }]


def test_parse_efunds_history_script_preserves_source_order_and_bounds() -> None:
    body = (
        'mk_003721_all="0_1_2_3_4;'
        '20161216_-0.01234600_0.1440_0.1440_0.00;;'
        '20161220_-0.01234600_0.1440_0.1440_0.00;'
        '20260804_0.01234600_0.9951_0.9951_0.00;"'
    ).encode("utf-8")
    payload = parse_efunds_history_script(body, {
        "scope": "official_nav_history_script_candidate",
        "fund_code": "003721",
        "final_url": "https://cdn.efunds.com.cn/market/2.0/his/003721_all.js",
    })
    assert payload is not None
    assert payload["format"] == "javascript_nav_series"
    assert payload["parse_status"] == "PASS"
    assert payload["observed_coverage"] == {
        "start": "2016-12-16",
        "end": "2026-08-04",
        "data_row_count": 3,
        "date_rows": 3,
        "duplicate_date_rows": 0,
        "completeness_status": "UNKNOWN",
    }
    assert [row["date"] for row in payload["nav_rows"]] == [
        "2016-12-16",
        "2016-12-20",
        "2026-08-04",
    ]
    assert payload["nav_rows"][0]["unit_nav"] == "0.1440"
    assert payload["nav_rows"][0]["acc_nav"] == "0.1440"
    assert parse_efunds_history_script(body, {
        "scope": "historical_nav_candidate",
        "fund_code": "003721",
        "final_url": "https://cdn.efunds.com.cn/market/2.0/his/003721_all.js",
    }) is None


def test_parse_xls_download_retains_raw_nav_rows(monkeypatch) -> None:
    class FakeSheet:
        name = "NAV"
        nrows = 3
        ncols = 3

        @staticmethod
        def row_values(index):
            return [
                ["净值日期", "份额净值(元)", "份额累计净值(元)"],
                ["2020-01-02", "1.0000", "1.1000"],
                ["2020-01-03", "1.2000", "1.3000"],
            ][index]

    class FakeWorkbook:
        @staticmethod
        def sheets():
            return [FakeSheet()]

    fake_xlrd = types.SimpleNamespace(
        open_workbook=lambda **_: FakeWorkbook(),
    )
    monkeypatch.setitem(sys.modules, "xlrd", fake_xlrd)

    payload = parse_xls_download(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")

    assert payload is not None
    assert payload["parse_status"] == "PASS"
    assert payload["nav_rows"] == [
        {
            "date": "2020-01-02",
            "raw_date": "2020-01-02",
            "unit_nav": "1.0000",
            "acc_nav": "1.1000",
            "row_locator": "sheet='NAV'; row=1",
        },
        {
            "date": "2020-01-03",
            "raw_date": "2020-01-03",
            "unit_nav": "1.2000",
            "acc_nav": "1.3000",
            "row_locator": "sheet='NAV'; row=2",
        },
    ]
    assert payload["observed_coverage"]["date_rows"] == 2


def test_mixed_declared_encodings_choose_unique_best_decode() -> None:
    utf8_shell = (
        "<html><head><meta charset='UTF-8'>"
        "<title>official shell</title><meta charset='gb2312'></head><body>"
    ).encode("ascii")
    legacy_page = (
        "<table><tr><th>净值日期</th><th>单位净值(元)</th><th>累计净值(元)</th></tr>"
        "<tr><td>2026-08-04</td><td>1.2345</td><td>1.3456</td></tr></table>"
        "</body></html>"
    ).encode("gb18030")
    body = utf8_shell + legacy_page

    assert "单位净值(元)" in _decoded_body_text(body)
    payload = parse_html_nav_table(body, {
        "scope": "historical_nav_candidate",
        "content_type": "text/html",
        "route_id": "mixed-charset-nav",
    })
    assert payload is not None
    assert payload["parse_status"] == "PASS"
    assert payload["nav_rows"][0]["unit_nav"] == "1.2345"


def test_conflicting_declared_encodings_fail_closed_when_tied() -> None:
    body = b"<meta charset='UTF-8'><meta charset='gb2312'><title>ASCII</title>"
    assert _decoded_body_text(body) == ""


def test_html_pagination_is_explicit_and_repeatable() -> None:
    body = (
        '<div class="pager">共 3 页</div>'
        '<a class="on">2</a>'
        '<table><tr><th>净值日期</th><th>单位净值</th><th>累计净值</th></tr>'
        '<tr><td>2026-08-03</td><td>1.0</td><td>1.1</td></tr></table>'
    ).encode("utf-8")
    observation = {
        "content_type": "text/html",
        "request_url": "https://official.example/history?page=2",
    }
    first = parse_html_nav_table(body, observation)
    second = parse_html_nav_table(body, observation)
    assert first == second
    assert first is not None
    assert first["pagination"]["total_pages"] == 3
    assert first["pagination"]["current_page"] == 2
    assert "共 3 页" in first["pagination"]["total_pages_locator"]
    assert first["page_number"] == 2
    assert first["page_locator"] == "request_url_query=page=2"


def test_html_nav_parser_pairs_split_header_and_body_tables() -> None:
    payload = parse_html_nav_table(
        (
            "<table id='hoverBox1' class='table-head'><tr>"
            "<th>净值日期</th><th>单位净值</th><th>累计净值</th></tr></table>"
            "<table id='hoverBox1_1' class='table-cont'><tr>"
            "<td>2026-08-04</td><td><span>1.4023</span></td>"
            "<td><span>1.4023</span></td></tr></table>"
        ).encode("utf-8"),
        {"content_type": "text/html"},
    )
    assert payload is not None
    assert payload["nav_rows"] == [{
        "date": "2026-08-04",
        "raw_date": "2026-08-04",
        "unit_nav": "1.4023",
        "acc_nav": "1.4023",
        "row_locator": "html_table=1; header_table=0; header_row=0; row=0",
    }]
    assert payload["observed_coverage"]["start"] == "2026-08-04"
    assert payload["observed_coverage"]["end"] == "2026-08-04"


def test_html_pagination_reads_javascript_total_and_records_post_boundary() -> None:
    body = (
        "<form id='queryForm' action='fundLishijingzhi.do' method='post'>"
        "<table><tr><th>净值日期</th><th>单位净值</th><th>累计净值</th></tr>"
        "<tr><td>2026-08-03</td><td>1.0</td><td>1.1</td></tr></table></form>"
        "<script>let totalPage = '220'; let currentPage = '1';"
        "function nextPage(){var hidden = \"<input name='pageIndex' value='2' />\";"
        "$('#queryForm').append(hidden).submit();}"
        "function upPage(){var hidden = \"<input name='pageIndex' value='0' />\";"
        "$('#queryForm').append(hidden).submit();}"
        "function goPage(){var hidden = \"<input name='pageIndex' value='\"+goNum+\"' />\";"
        "$('#queryForm').append(hidden).submit();}</script>"
    ).encode("utf-8")
    payload = parse_html_nav_table(
        body,
        {
            "scope": "historical_nav_candidate",
            "content_type": "text/html",
            "request_url": "https://official.example/history?fundcode=000041",
        },
    )
    assert payload is not None
    pagination = payload["pagination"]
    assert pagination["total_pages"] == 220
    assert pagination["current_page"] == 1
    assert pagination["total_pages_source"] == "javascript_assignment"
    assert "javascript_assignment=totalPage" in pagination["total_pages_locator"]
    assert "javascript_assignment=currentPage" in pagination["current_page_assignment_locator"]
    assert pagination["termination_status"] == "UNKNOWN"
    dynamic = pagination["dynamic_endpoint"]
    assert dynamic["method"] == "POST"
    assert dynamic["action"] == "fundLishijingzhi.do"
    assert dynamic["page_parameter"] == "pageIndex"
    assert dynamic["declared_page_values"] == [0, 2]
    assert dynamic["dynamic_page_expressions"] == ["goNum"]
    assert dynamic["status"] == "DYNAMIC_ENDPOINT_NOT_CALLED"
    assert dynamic["network_called"] is False


def test_event_and_publication_html_parsers_keep_interface_limits_explicit() -> None:
    event_body = (
        "<form action='fundLishifenhong.do' method='post'>"
        "<table><tr><th>年份</th><th>权益登记日</th><th>每份分红（元）</th>"
        "<th>分红发放日</th></tr></table>"
        "<table><tr><td></td><td></td><td>合计:</td><td></td></tr></table>"
        "<script>let totalPage='1'; let currentPage='1';"
        "var hidden=\"<input name='pageIndex' value='2' />\";</script>"
        "</form>"
    ).encode("utf-8")
    event_payload = parse_html_event_or_publication(event_body, {
        "scope": "official_event_candidate",
        "content_type": "text/html",
    })
    assert event_payload is not None
    assert event_payload["event_rows"] == []
    assert event_payload["event_observation_status"] == "NO_EVENT_OBSERVED_IN_INTERFACE"
    assert event_payload["official_no_event_status"] == "UNKNOWN"
    assert event_payload["pagination"]["total_pages"] == 1
    assert event_payload["pagination"]["dynamic_endpoint"]["status"] == "DYNAMIC_ENDPOINT_NOT_CALLED"

    publication_body = (
        "<form action='publishGgList.do' method='post'>"
        "<div class='li middle-box'><div class='item'><a target='_blank' "
        "href='../c/2026-07-27/996949.shtml'> 华夏全球股票公告 </a></div>"
        "<div class='item'>2026-07-27</div></div>"
        "<script>var hidden=\"<input name='pageIndex' value='2' />\";</script></form>"
    ).encode("utf-8")
    publication_payload = parse_html_event_or_publication(publication_body, {
        "scope": "official_publication_candidate",
        "content_type": "text/html",
    })
    assert publication_payload is not None
    assert len(publication_payload["publication_rows"]) == 1
    publication_row = publication_payload["publication_rows"][0]
    assert publication_row["title"] == "华夏全球股票公告"
    assert publication_row["published_date"] == "2026-07-27"
    assert publication_row["href"] == "../c/2026-07-27/996949.shtml"
    assert publication_row["row_locator"].startswith("decoded_html_offset=")
    assert publication_payload["pagination"]["dynamic_endpoint"]["status"] == "DYNAMIC_ENDPOINT_NOT_CALLED"


def test_official_inception_date_requires_detail_local_label() -> None:
    body = (
        "<table><tr><td>基金成立日期</td><td>2021-08-05</td></tr></table>"
    ).encode("utf-8")
    result = extract_official_inception_date(
        body,
        {"scope": "fund_detail_candidate", "fund_code": "000001"},
    )
    assert result is not None
    assert result["inception_date"] == "2021-08-05"
    assert extract_official_inception_date(
        body, {"scope": "historical_nav_candidate", "fund_code": "000001"}
    ) is None


def test_claim_gap_assessment_stops_at_dynamic_and_permission_boundaries() -> None:
    assessment = claim_gap_assessment(
        claim_status={
            "identity": "UNKNOWN",
            "field_semantics": "PASS",
            "as_of": "UNKNOWN",
            "coverage": "UNKNOWN",
            "license": "UNKNOWN",
        },
        record={
            "identity_components": {"target_binding": "PARTIAL"},
            "observed_coverage": {"start": "2022-01-01", "end": "2026-01-01"},
        },
        target=target(),
        observations=[
            {
                "route_id": "dynamic-002400",
                "scope": "official_dynamic_endpoint_definition",
                "fund_code": "002400",
                "status": "PASS",
                "method": "GET",
            },
            {
                "route_id": "license-002400",
                "scope": "official_license_candidate",
                "fund_code": "002400",
                "status": "CREDENTIAL_REQUIRED",
                "method": "GET",
            },
        ],
        manifest={},
    )
    assert assessment["identity"]["gap_code"] == "TARGET_BINDING_INCOMPLETE"
    assert assessment["as_of"]["gap_code"] == "DYNAMIC_ENDPOINT_NOT_CALLED"
    assert assessment["as_of"]["stop_before_retry"] is True
    assert assessment["coverage"]["gap_code"] == "DYNAMIC_ENDPOINT_NOT_CALLED"
    assert assessment["license"]["gap_code"] == "CREDENTIAL_OR_LICENSE_REQUIRED"
    assert assessment["license"]["blocking_route_ids"] == ["license-002400"]


def test_claim_gap_assessment_keeps_observed_interval_unknown_for_completeness() -> None:
    assessment = claim_gap_assessment(
        claim_status={claim: "UNKNOWN" for claim in ("identity", "field_semantics", "as_of", "coverage", "license")},
        record={
            "identity_components": {"target_binding": "UNKNOWN"},
            "observed_coverage": {"start": "2022-01-01", "end": "2026-01-01"},
        },
        target=target(),
        observations=[
            {
                "route_id": "nav-002400",
                "scope": "official_nav_download_candidate",
                "fund_code": "002400",
                "status": "PASS",
                "method": "GET",
            },
        ],
    )
    assert assessment["coverage"]["gap_code"] == "OBSERVED_INTERVAL_NOT_COMPLETENESS"
    assert assessment["coverage"]["stop_before_retry"] is False
    assert assessment["field_semantics"]["observed_candidate_route_ids"] == ["nav-002400"]


def test_claim_gap_assessment_switches_away_from_transport_only_progress() -> None:
    assessment = claim_gap_assessment(
        claim_status={claim: "UNKNOWN" for claim in ("identity", "field_semantics", "as_of", "coverage", "license")},
        record={
            "official_nav_fields": {"unit_nav": "UNKNOWN", "acc_nav": "UNKNOWN"},
            "observed_coverage": {"start": "UNKNOWN", "end": "UNKNOWN"},
        },
        target=target(),
        observations=[
            {
                "route_id": "nav-002400",
                "scope": "official_nav_download_candidate",
                "fund_code": "002400",
                "status": "PASS",
                "method": "GET",
            },
        ],
    )
    field = assessment["field_semantics"]
    assert field["no_progress_route_ids"] == ["nav-002400"]
    assert field["route_strategy"] == "TRY_UNTRIED_SCOPE"
    assert field["next_route_scope"] in field["untried_scopes"]
    assert "no-progress routes" in field["next_action"]

    all_routes = [
        {
            "route_id": f"route-{scope}",
            "scope": scope,
            "fund_code": "002400",
            "status": "PASS",
            "method": "GET",
        }
        for scope in CLAIM_ROUTE_SCOPES["field_semantics"]
    ]
    exhausted = claim_gap_assessment(
        claim_status={claim: "UNKNOWN" for claim in ("identity", "field_semantics", "as_of", "coverage", "license")},
        record={"official_nav_fields": {"unit_nav": "UNKNOWN", "acc_nav": "UNKNOWN"}},
        target=target(),
        observations=all_routes,
    )["field_semantics"]
    assert exhausted["untried_scopes"] == []
    assert exhausted["route_strategy"] == "STOP_NO_UNTRIED_SCOPE"
    assert exhausted["stop_before_retry"] is True


def test_claim_gap_assessment_requires_unit_nav_for_strict_field_readiness() -> None:
    assessment = claim_gap_assessment(
        claim_status={
            "identity": "PASS",
            "field_semantics": "UNKNOWN",
            "as_of": "UNKNOWN",
            "coverage": "UNKNOWN",
            "license": "UNKNOWN",
        },
        record={
            "official_nav_fields": {
                "unit_nav": "UNKNOWN",
                "acc_nav": "acc_nav",
                "adjusted_nav": "UNKNOWN",
            },
            "observed_coverage": {"start": "UNKNOWN", "end": "UNKNOWN"},
        },
        target=target(),
        observations=[],
    )
    assert assessment["field_semantics"]["gap_code"] == "UNIT_NAV_FIELD_NOT_DECLARED"
    assert assessment["field_semantics"]["stop_before_retry"] is False


def test_browser_block_does_not_suggest_recovery_or_chrome() -> None:
    assessment = claim_gap_assessment(
        claim_status={claim: "UNKNOWN" for claim in ("identity", "field_semantics", "as_of", "coverage", "license")},
        record={"identity_components": {"target_binding": "UNKNOWN"}},
        target=target(),
        observations=[],
        manifest={"browser": {"status": "BROWSER_BLOCKED", "mode": "NO_BROWSER_GET_ONLY"}},
    )
    item = assessment["identity"]
    assert item["gap_code"] == "BROWSER_BLOCKED"
    assert item["stop_before_retry"] is True
    assert "recover" not in item["next_action"].lower()
    assert "chrome" not in item["next_action"].lower()


def test_assembly_writes_hashes_to_output_round(tmp_path, monkeypatch) -> None:
    input_root = tmp_path / "input_round"
    (input_root / "observations" / "bodies").mkdir(parents=True)
    manifest_path = input_root / "source_round_manifest.json"
    manifest_path.write_text(json.dumps({
        "targets": [{
            "fund_code": "002400",
            "catalog_name": "南方亚洲美元收益债券(QDII)A(人民币)",
            "share_class_expected_from_catalog": "A",
            "manager_key": "manager",
            "manager_legal_name_expected": "南方基金管理股份有限公司",
        }]
    }), encoding="utf-8")
    index_path = input_root / "observations" / "index.json"
    index_path.write_text(json.dumps({"observations": []}), encoding="utf-8")
    input_hash_path = input_root / "sha256.txt"
    input_hash_path.write_text("input-round-sentinel\n", encoding="utf-8")
    output_dir = tmp_path / "output_round" / "evidence"
    monkeypatch.setattr(sys, "argv", [
        "assemble_official_records.py",
        "--manifest", str(manifest_path),
        "--index", str(index_path),
        "--output-dir", str(output_dir),
    ])

    assert assemble_main() == 0
    assert input_hash_path.read_text(encoding="utf-8") == "input-round-sentinel\n"
    assert (output_dir.parent / "sha256.txt").is_file()


def test_official_search_mapping() -> None:
    body = json.dumps({
        "searchFundKeyDataStr": {
            "[002400]南方亚洲美元收益债券（QDII）A（人民币）": "002400",
            "002400": "002400",
        }
    }, ensure_ascii=False).encode("utf-8")
    payload = parse_json_download(body, {
        "content_type": "application/json",
        "route_id": "search-json",
    })
    assert payload is not None
    bindings = target_binding_observations(payload, target())
    assert len(bindings) == 1
    assert bindings[0]["name"] == "南方亚洲美元收益债券（QDII）A（人民币）"
    assert bindings[0]["share_class"] == "A"
    assert bindings[0]["manager"] == "UNKNOWN"
    assert "searchFundKeyDataStr" in bindings[0]["locator"]


def test_unbound_code_does_not_pass() -> None:
    body = json.dumps({"searchFundKeyDataStr": {"002400": "002400"}}).encode()
    payload = parse_json_download(body, {
        "content_type": "application/json",
        "route_id": "search-json",
    })
    assert payload is not None
    assert target_binding_observations(payload, target()) == []


def test_http_200_application_error_is_retained() -> None:
    payload = parse_json_download(
        b'{"code":"ETS-5BP99999","message":"system error","data":null}',
        {"content_type": "application/json", "route_id": "fund-list-get"},
    )
    assert payload is not None
    assert payload["parse_status"] == "PASS"
    assert payload["application_status"] == "ERROR"
    assert payload["application_code"] == "ETS-5BP99999"


def test_catalog_local_json_object_binds_manager_only_in_same_object() -> None:
    body = (
        '<script>var funds=[{"code":"002400",'
        '"name":"南方亚洲美元收益债券(QDII)A(人民币)",'
        '"manager":"南方基金管理股份有限公司"}]</script>'
    ).encode("utf-8")
    payload = parse_catalog_download(body, {
        "scope": "fund_catalog_candidate",
        "content_type": "text/html",
        "route_id": "catalog-json-object",
        "final_url": "https://official.example/funds",
        "raw_body_sha256": "a" * 64,
    })
    assert payload is not None
    bindings = target_binding_observations(payload, target())
    assert len(bindings) == 1
    assert bindings[0]["share_class"] == "A"
    assert bindings[0]["manager"] == "南方基金管理股份有限公司"
    assert bindings[0]["manager_observed_in_binding"] is True


def test_catalog_does_not_join_separate_json_objects() -> None:
    body = (
        '<script>var funds=[{"code":"002400"},'
        '{"name":"南方亚洲美元收益债券(QDII)A(人民币)"}]</script>'
    ).encode("utf-8")
    payload = parse_catalog_download(body, {
        "scope": "fund_catalog_candidate",
        "content_type": "text/html",
        "route_id": "catalog-split-object",
    })
    assert payload is not None
    assert target_binding_observations(payload, target()) == []


def test_chinaamc_nav_json_preserves_explicit_fields_and_coverage() -> None:
    body = json.dumps(
        {
            "ShowData": ["2007-10-12", "2026-08-03"],
            "danweijingzhiName": [1.009, 1.3663],
            "leijiJingzhiName": [1.009, 1.3663],
        }
    ).encode("utf-8")
    payload = parse_json_download(
        body,
        {
            "content_type": "application/javascript",
            "request_url": "https://www.chinaamc.com/fund/000041/zoust_all.js",
        },
    )
    assert payload is not None
    assert {item["semantic"] for item in payload["field_observations"]} == {
        "unit_nav",
        "acc_nav",
    }
    assert payload["observed_coverage"] == {
        "date_field": "ShowData",
        "nav_fields": ["danweijingzhiName", "leijiJingzhiName"],
        "start": "2007-10-12",
        "end": "2026-08-03",
        "data_row_count": 2,
        "date_rows": 2,
        "duplicate_date_rows": 0,
        "completeness_status": "UNKNOWN",
    }


def test_chinaamc_performance_json_is_not_nav() -> None:
    body = json.dumps(
        {
            "ShowData": ["2007-10-09"],
            "Ljfezzl": [0.1],
            "JiZhunName": [0.2],
        }
    ).encode("utf-8")
    payload = parse_json_download(
        body,
        {
            "content_type": "application/javascript",
            "request_url": "https://www.chinaamc.com/fund/000041/yjzoust_all.js",
        },
    )
    assert payload is not None
    assert payload["field_observations"] == []
    assert "observed_coverage" not in payload


def test_currency_share_class_is_only_observed_when_bound_to_target_code() -> None:
    observations = share_class_observations(
        "基金名称：华夏全球股票(QDII)(人民币)（基金代码：000041）",
        "000041",
        "UNKNOWN",
    )
    assert [item["label"] for item in observations] == ["人民币"]


def test_currency_prefixed_catalog_class_matches_official_c_class() -> None:
    observations = share_class_observations(
        "基金代码：012922；C类人民币份额",
        "012922",
        "人民币C",
    )
    assert [item["label"] for item in observations] == ["C"]


def test_target_bound_dom_class_excludes_neighboring_currency_class() -> None:
    observations = share_class_observations(
        '<li data-value="C类美元现汇份额" data-id="012923">C类美元现汇份额</li>'
        '<li data-value="C类人民币份额" data-id="012922">C类人民币份额</li>',
        "012922",
        "C",
    )
    assert observations
    assert {item["label"] for item in observations} == {"C"}
    assert all("人民币" in item["marker"] for item in observations)


def test_target_local_title_class_excludes_related_funds() -> None:
    observations = share_class_observations(
        "<title>汇添富全球移动互联混合（QDII）人民币A(001668)基金概况</title>"
        "<dd id='004419'>004419人民币A</dd><dd id='004420'>004420人民币C</dd>",
        "001668",
        "A",
    )
    assert [item["label"] for item in observations] == ["A"]
    assert "001668" in observations[0]["marker"]


def test_unbound_multiple_share_classes_remain_ambiguous() -> None:
    observations = share_class_observations(
        "基金代码：012922；A类人民币份额；C类人民币份额",
        "012922",
        "C",
    )
    assert {item["label"] for item in observations} == {"A", "C"}


def test_catalog_html_row_binds_name_class_and_same_row_manager() -> None:
    body = (
        "<table><tr><td>002400</td>"
        "<td>南方亚洲美元收益债券(QDII)A(人民币)</td>"
        "<td>南方基金管理股份有限公司</td></tr></table>"
    ).encode("utf-8")
    payload = parse_catalog_download(body, {
        "scope": "fund_catalog_candidate",
        "content_type": "text/html",
        "route_id": "catalog-html-row",
    })
    assert payload is not None
    bindings = target_binding_observations(payload, target())
    assert len(bindings) == 1
    assert bindings[0]["binding_type"] == "official_catalog_html_row"
    assert bindings[0]["manager_observed_in_binding"] is True


def test_catalog_manager_footer_does_not_close_identity() -> None:
    body = (
        "<table><tr><td>002400</td>"
        "<td>南方亚洲美元收益债券(QDII)A(人民币)</td></tr></table>"
        "<footer>南方基金管理股份有限公司</footer>"
    ).encode("utf-8")
    payload = parse_catalog_download(body, {
        "scope": "fund_catalog_candidate",
        "content_type": "text/html",
        "route_id": "catalog-footer",
    })
    assert payload is not None
    bindings = target_binding_observations(payload, target())
    assert len(bindings) == 1
    assert bindings[0]["manager"] == "UNKNOWN"
    assert bindings[0]["manager_observed_in_binding"] is False


def test_catalog_code_keyed_javascript_object_is_local_binding() -> None:
    catalog_target = {
        "fund_code": "000179",
        "catalog_name": "广发美国房地产指数人民币(QDII)A",
        "share_class_expected_from_catalog": "A",
        "manager_legal_name_expected": "广发基金管理有限公司",
    }
    body = (
        "var wcmFundinfos = {'000179': "
        "{fName: '广发美国房地产指数人民币（QDII）A', fManager: '389060'}};"
    ).encode("utf-8")
    payload = parse_catalog_download(body, {
        "scope": "fund_catalog_candidate",
        "content_type": "text/html",
        "route_id": "catalog-js-object",
        "raw_body_sha256": "b" * 64,
    })
    assert payload is not None
    bindings = target_binding_observations(payload, catalog_target)
    assert len(bindings) == 1
    assert bindings[0]["name"] == "广发美国房地产指数人民币（QDII）A"
    assert bindings[0]["manager"] == "UNKNOWN"


def test_xlsx_download_preserves_official_headers_and_observed_bounds() -> None:
    strings = [
        "基金代码",
        "基金名称",
        "净值日期",
        "单位净值(元)",
        "日涨跌",
        "累计净值(元)",
        "资产净值(元)",
        "012922",
        "易方达全球成长精选混合（QDII）C(人民币份额)",
        "2026-08-03",
        "3.5642",
        "0.03%",
        "2022-01-14",
        "1.0000",
        "0.00%",
        "100.00",
    ]

    def cell(reference: str, index: int) -> str:
        return f'<c r="{reference}" t="s"><v>{index}</v></c>'

    rows = [
        "<row r=\"1\">" + "".join(
            cell(reference, index)
            for reference, index in zip(
                ("A1", "B1", "C1", "D1", "E1", "F1", "G1"),
                range(7),
            )
        ) + "</row>",
        "<row r=\"2\">" + "".join(
            cell(reference, index)
            for reference, index in zip(
                ("A2", "B2", "C2", "D2", "E2", "F2", "G2"),
                (7, 8, 9, 10, 11, 13, 15),
            )
        ) + "</row>",
        "<row r=\"3\">" + "".join(
            cell(reference, index)
            for reference, index in zip(
                ("A3", "B3", "C3", "D3", "E3", "F3", "G3"),
                (7, 8, 12, 13, 14, 13, 6),
            )
        ) + "</row>",
    ]
    shared = "".join(f"<si><t>{value}</t></si>" for value in strings)
    sheet = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<dimension ref="A1:G3"/><sheetData>' + "".join(rows) + "</sheetData></worksheet>"
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="First" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    relationships = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Target="worksheets/sheet1.xml" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>'
        '</Relationships>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", relationships)
        archive.writestr("xl/sharedStrings.xml", f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">{shared}</sst>')
        archive.writestr("xl/worksheets/sheet1.xml", sheet)

    payload = parse_xlsx_download(buffer.getvalue())
    assert payload is not None
    assert payload["format"] == "xlsx"
    assert payload["parse_status"] == "PASS"
    assert payload["observed_coverage"] == {
        "start": "2022-01-14",
        "end": "2026-08-03",
        "data_row_count": 2,
        "date_rows": 2,
        "duplicate_date_rows": 0,
        "completeness_status": "UNKNOWN",
    }
    assert {item["semantic"] for item in payload["field_observations"]} == {
        "unit_nav",
        "acc_nav",
    }
    assert payload["sheets"][0]["name"] == "First"
    assert payload["sheets"][0]["data_row_count"] == 2
    assert payload["nav_rows"][0]["date"] == "2026-08-03"
    assert payload["nav_rows"][0]["unit_nav"] == "3.5642"
    assert payload["nav_rows"][0]["acc_nav"] == "1.0000"


def test_xlsx_download_recognizes_explicit_currency_nav_headers() -> None:
    strings = [
        "基金代码",
        "基金名称",
        "净值日期",
        "单位净值(美元)",
        "累计净值(美元)",
        "003721",
        "美元份额",
        "2026-08-04",
        "1.2345",
        "1.3456",
    ]

    def cell(reference: str, index: int) -> str:
        return f'<c r="{reference}" t="s"><v>{index}</v></c>'

    rows = [
        "<row r=\"1\">" + "".join(
            cell(reference, index)
            for reference, index in zip(
                ("A1", "B1", "C1", "D1", "E1"), range(5)
            )
        ) + "</row>",
        "<row r=\"2\">" + "".join(
            cell(reference, index)
            for reference, index in zip(
                ("A2", "B2", "C2", "D2", "E2"), (5, 6, 7, 8, 9)
            )
        ) + "</row>",
    ]
    shared = "".join(f"<si><t>{value}</t></si>" for value in strings)
    sheet = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<dimension ref="A1:E2"/><sheetData>' + "".join(rows) + "</sheetData></worksheet>"
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="First" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    relationships = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Target="worksheets/sheet1.xml" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>'
        '</Relationships>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", relationships)
        archive.writestr(
            "xl/sharedStrings.xml",
            f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">{shared}</sst>',
        )
        archive.writestr("xl/worksheets/sheet1.xml", sheet)

    payload = parse_xlsx_download(buffer.getvalue())
    assert payload is not None
    assert payload["parse_status"] == "PASS"
    assert {item["semantic"] for item in payload["field_observations"]} == {
        "unit_nav",
        "acc_nav",
    }
    assert payload["nav_rows"] == [{
        "date": "2026-08-04",
        "raw_date": "2026-08-04",
        "row_locator": "sheet='First'; row=2",
        "unit_nav": "1.2345",
        "acc_nav": "1.3456",
    }]


if __name__ == "__main__":
    test_parse_html_nav_table_requires_local_headers_and_keeps_bounds_observed_only()
    test_html_pagination_is_explicit_and_repeatable()
    test_parse_efunds_history_script_preserves_source_order_and_bounds()
    test_html_nav_parser_pairs_split_header_and_body_tables()
    test_html_pagination_reads_javascript_total_and_records_post_boundary()
    test_event_and_publication_html_parsers_keep_interface_limits_explicit()
    test_official_inception_date_requires_detail_local_label()
    test_claim_gap_assessment_stops_at_dynamic_and_permission_boundaries()
    test_claim_gap_assessment_keeps_observed_interval_unknown_for_completeness()
    test_claim_gap_assessment_requires_unit_nav_for_strict_field_readiness()
    test_official_search_mapping()
    test_unbound_code_does_not_pass()
    test_http_200_application_error_is_retained()
    test_catalog_local_json_object_binds_manager_only_in_same_object()
    test_catalog_does_not_join_separate_json_objects()
    test_currency_share_class_is_only_observed_when_bound_to_target_code()
    test_currency_prefixed_catalog_class_matches_official_c_class()
    test_target_bound_dom_class_excludes_neighboring_currency_class()
    test_target_local_title_class_excludes_related_funds()
    test_unbound_multiple_share_classes_remain_ambiguous()
    test_catalog_html_row_binds_name_class_and_same_row_manager()
    test_catalog_manager_footer_does_not_close_identity()
    test_catalog_code_keyed_javascript_object_is_local_binding()
    test_xlsx_download_preserves_official_headers_and_observed_bounds()
    test_xlsx_download_recognizes_explicit_currency_nav_headers()
    print("official structured-evidence tests: PASS")
