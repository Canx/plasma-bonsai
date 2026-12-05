import importlib.util
import io
import json
import os
from unittest import mock

import pytest

PATH = os.path.join(os.path.dirname(__file__), "..", "plasmoid", "contents", "code", "tools.py")
spec = importlib.util.spec_from_file_location("bonsai_tools", PATH)
tools = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tools)


SAMPLE_YT_HTML = """
<html><head></head><body><script>
var ytInitialData = {
  "contents": {
    "twoColumnSearchResultsRenderer": {
      "primaryContents": {
        "sectionListRenderer": {
          "contents": [{
            "itemSectionRenderer": {
              "contents": [
                {
                  "videoRenderer": {
                    "videoId": "jfKfPfyJRdk",
                    "title": {"runs": [{"text": "lofi hip hop radio"}]},
                    "ownerText": {"runs": [{"text": "Lofi Girl"}]},
                    "lengthText": {"simpleText": "LIVE"}
                  }
                },
                {
                  "videoRenderer": {
                    "videoId": "dQw4w9WgXcQ",
                    "title": {"simpleText": "Second Video"},
                    "longBylineText": {"runs": [{"text": "Channel Two"}]},
                    "lengthText": {"simpleText": "3:33"}
                  }
                }
              ]
            }
          }]
        }
      }
    }
  }
};
</script></body></html>
"""


class FakeHTTPResponse:
    def __init__(self, html):
        self._data = html.encode("utf-8")

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_direct_youtube_url_opens_without_searching():
    opened = []
    with mock.patch.object(tools, "_open_url", side_effect=lambda u: opened.append(u)), \
         mock.patch.object(tools, "search_youtube") as mock_search:
        res = tools.play_youtube("https://youtu.be/jfKfPfyJRdk")
    assert res["success"] is True
    assert res["url"] == "https://youtu.be/jfKfPfyJRdk"
    assert opened == ["https://youtu.be/jfKfPfyJRdk"]
    mock_search.assert_not_called()


def test_play_uses_ytdlp_when_available():
    ytdlp_out = json.dumps({
        "id": "jfKfPfyJRdk",
        "title": "lofi hip hop radio",
        "channel": "Lofi Girl",
        "duration": 225,
    }) + "\n"
    opened = []
    with mock.patch.object(tools, "get_bin", side_effect=lambda c: "/usr/bin/yt-dlp" if "yt-dlp" in c else "/usr/bin/kde-open"), \
         mock.patch.object(tools.subprocess, "check_output", return_value=ytdlp_out), \
         mock.patch.object(tools, "_open_url", side_effect=lambda u: opened.append(u)):
        res = tools.play_youtube("lofi hip hop")
    assert res["success"] is True
    assert res["url"] == "https://www.youtube.com/watch?v=jfKfPfyJRdk"
    assert res["title"] == "lofi hip hop radio"
    assert res["channel"] == "Lofi Girl"
    assert opened == ["https://www.youtube.com/watch?v=jfKfPfyJRdk"]


def test_play_falls_back_to_http_when_ytdlp_missing():
    opened = []
    with mock.patch.object(tools, "_search_youtube_ytdlp", return_value=None), \
         mock.patch("urllib.request.urlopen", return_value=FakeHTTPResponse(SAMPLE_YT_HTML)), \
         mock.patch.object(tools, "_open_url", side_effect=lambda u: opened.append(u)):
        res = tools.play_youtube("lofi hip hop")
    assert res["success"] is True
    assert res["url"] == "https://www.youtube.com/watch?v=jfKfPfyJRdk"
    assert res["title"] == "lofi hip hop radio"
    assert opened == ["https://www.youtube.com/watch?v=jfKfPfyJRdk"]


def test_parse_yt_initial_data_regex_fallback():
    html = '<html>"videoId":"abc123DEF45" ... "videoId":"abc123DEF45" ... "videoId":"xyz987UVW12"</html>'
    res = tools._parse_yt_initial_data(html, limit=5)
    assert [r["id"] for r in res] == ["abc123DEF45", "xyz987UVW12"]
    assert res[0]["url"] == "https://www.youtube.com/watch?v=abc123DEF45"


def test_play_falls_back_to_search_page_when_no_results():
    opened = []
    with mock.patch.object(tools, "search_youtube", return_value=[]), \
         mock.patch.object(tools, "_open_url", side_effect=lambda u: opened.append(u)):
        res = tools.play_youtube("kde plasma 6")
    assert res["success"] is True
    assert res["fallback"] is True
    assert res["url"] == "https://www.youtube.com/results?search_query=kde+plasma+6"
    assert opened == ["https://www.youtube.com/results?search_query=kde+plasma+6"]


def test_search_lists_results_without_opening_browser():
    with mock.patch.object(tools, "_search_youtube_ytdlp", return_value=None), \
         mock.patch("urllib.request.urlopen", return_value=FakeHTTPResponse(SAMPLE_YT_HTML)), \
         mock.patch.object(tools, "_open_url") as mock_open:
        res = tools.play_youtube("lofi", action="search", limit=2)
    assert res["success"] is True
    assert res["action"] == "search"
    assert res["found"] == 2
    assert len(res["results"]) == 2
    assert "lofi hip hop radio" in res["message"]
    assert "Second Video" in res["message"]
    mock_open.assert_not_called()


def test_search_empty_returns_failure():
    with mock.patch.object(tools, "search_youtube", return_value=[]):
        res = tools.play_youtube("something unknown", action="search")
    assert res["success"] is False
    assert res["found"] == 0


def test_empty_query_fails():
    assert tools.play_youtube("")["success"] is False
    assert tools.play_youtube("   ")["success"] is False


def test_registered_in_tools_and_dispatch():
    names = [t["function"]["name"] for t in tools.get_tool_definitions()]
    assert "play_youtube" in names

    with mock.patch.object(tools, "play_youtube", return_value={"success": True, "ok": 1}) as mock_play:
        r1 = tools.execute_tool("play_youtube", {"query": "jazz"})
        assert r1["success"] is True
        mock_play.assert_called_with("jazz", action="play", limit=5)

        tools.execute_tool("search_youtube", {"query": "jazz", "limit": 3})
        mock_play.assert_called_with("jazz", action="search", limit=3)

        tools.execute_tool("youtube", {"url": "https://youtu.be/jfKfPfyJRdk"})
        mock_play.assert_called_with("https://youtu.be/jfKfPfyJRdk", action="play", limit=5)
