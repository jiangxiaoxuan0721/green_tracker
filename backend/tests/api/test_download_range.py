"""下载 Range 头解析测试。"""
import pytest

from api.download_stream import parse_range_header


def test_no_range_returns_none():
    assert parse_range_header(None, 100) is None
    assert parse_range_header("", 100) is None


def test_standard_ranges():
    assert parse_range_header("bytes=0-99", 100) == (0, 99)
    assert parse_range_header("bytes=10-20", 100) == (10, 20)
    assert parse_range_header("bytes=50-", 100) == (50, 99)
    assert parse_range_header("bytes=-10", 100) == (90, 99)
    # 超过末尾按实际大小截断
    assert parse_range_header("bytes=90-500", 100) == (90, 99)
    assert parse_range_header("bytes=-500", 100) == (0, 99)


@pytest.mark.parametrize("header", [
    "items=0-10",
    "bytes=",
    "bytes=100-110",
    "bytes=20-10",
    "bytes=0-10,20-30",
    "bytes=abc-def",
    "bytes=-0",
])
def test_invalid_ranges(header):
    with pytest.raises(ValueError):
        parse_range_header(header, 100)


def test_empty_object_range_invalid():
    with pytest.raises(ValueError):
        parse_range_header("bytes=0-0", 0)
