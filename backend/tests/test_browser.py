from types import SimpleNamespace

from tools import browser


def test_is_safe_url_rejects_any_private_dns_answer(monkeypatch):
    monkeypatch.setattr(
        browser.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (None, None, None, None, ("93.184.216.34", 0)),
            (None, None, None, None, ("127.0.0.1", 0)),
        ],
    )
    assert browser._is_safe_url("https://example.test/") is False


def test_read_page_refuses_redirects_without_following(monkeypatch):
    class FakeSession:
        trust_env = True

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def get(self, url, **kwargs):
            assert url == "https://example.com/start"
            assert kwargs["allow_redirects"] is False
            return SimpleNamespace(is_redirect=True, raise_for_status=lambda: None)

    monkeypatch.setattr(browser, "_is_safe_url", lambda _url: True)
    monkeypatch.setattr(browser.requests, "Session", FakeSession)

    assert browser._read_page("https://example.com/start") == (
        "Refused: redirects are not followed when reading pages."
    )
