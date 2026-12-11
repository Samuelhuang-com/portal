"""臺北月均溫解析：以 CWA 月統計片段的「臺北」列驗算（2026-10 = 26.0、2026-11 = 22.1）。"""
import pytest

from app.services.utility_cwa_temp import parse_taipei_avg_temp


def test_parse_2026_11_row():
    html = "<tr><td>臺北</td><td>22.1</td><td>31.3/05</td><td>15.9/21</td><td>39.0</td></tr>"
    assert parse_taipei_avg_temp(html) == 22.1


def test_parse_2026_10_row_with_newlines():
    html = "<td>臺北</td>\n<td> 26.0 </td><td>34.7/19</td>"
    assert parse_taipei_avg_temp(html) == 26.0


def test_missing_station_raises():
    with pytest.raises(ValueError):
        parse_taipei_avg_temp("<td>彰化</td><td>21.0</td>")
