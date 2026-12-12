#
# Copyright (c) 2026 IndustryFusion Foundation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

"""How the page tests find their browser: skipped locally without one, failed
when CI requires one (SEMFORGE_REQUIRE_CHROME). And how they ask it for a
page's DOM: a run that dumped none is asked again (gh-1305)."""

import subprocess

import pytest

import headless_chromium


@pytest.fixture
def no_browser(monkeypatch, tmp_path):
    """No SEMFORGE_CHROME and an empty home, so no Playwright Chromium either."""
    monkeypatch.delenv('SEMFORGE_CHROME', raising=False)
    monkeypatch.delenv('SEMFORGE_REQUIRE_CHROME', raising=False)
    monkeypatch.setenv('HOME', str(tmp_path))


def _fake_browser(tmp_path, *parts):
    path = tmp_path.joinpath(*parts)
    path.parent.mkdir(parents=True)
    path.write_text('')
    return str(path)


def test_without_a_browser_the_page_test_is_skipped(no_browser):
    with pytest.raises(pytest.skip.Exception, match=r'no headless Chromium \(set SEMFORGE_CHROME\)'):
        headless_chromium.chrome()


@pytest.mark.parametrize('flag', ['1', 'true', 'yes'])
def test_without_a_browser_a_required_page_test_fails(no_browser, monkeypatch, flag):
    monkeypatch.setenv('SEMFORGE_REQUIRE_CHROME', flag)
    with pytest.raises(pytest.fail.Exception, match='SEMFORGE_REQUIRE_CHROME is set'):
        headless_chromium.chrome()


@pytest.mark.parametrize('flag', ['', '0', 'false', 'no'])
def test_a_flag_that_says_no_still_skips(no_browser, monkeypatch, flag):
    monkeypatch.setenv('SEMFORGE_REQUIRE_CHROME', flag)
    with pytest.raises(pytest.skip.Exception):
        headless_chromium.chrome()


def test_a_required_browser_that_is_not_there_fails(no_browser, monkeypatch, tmp_path):
    monkeypatch.setenv('SEMFORGE_REQUIRE_CHROME', '1')
    monkeypatch.setenv('SEMFORGE_CHROME', str(tmp_path / 'no-such-chrome'))
    with pytest.raises(pytest.fail.Exception, match='no-such-chrome'):
        headless_chromium.chrome()


def test_semforge_chrome_names_the_browser(no_browser, monkeypatch, tmp_path):
    browser = _fake_browser(tmp_path, 'bin', 'google-chrome')
    _fake_browser(tmp_path, '.cache', 'ms-playwright', 'chromium-1', 'chrome-linux64', 'chrome')
    monkeypatch.setenv('SEMFORGE_CHROME', browser)
    monkeypatch.setenv('SEMFORGE_REQUIRE_CHROME', '1')
    assert headless_chromium.chrome() == browser


def test_otherwise_playwrights_chromium_is_used(no_browser, tmp_path):
    browser = _fake_browser(tmp_path, '.cache', 'ms-playwright', 'chromium-1', 'chrome-linux64',
                            'chrome')
    assert headless_chromium.chrome() == browser


# --- the DOM of a page ---------------------------------------------------------------------
#
# Headless Chromium whose page load fails exits 0 with nothing on stdout; the
# page tests then failed with `assert None` on an attribute of the page, the
# same commit green on the rerun.

def _runs(monkeypatch, outputs):
    asked = []

    def run(args, **kwargs):
        asked.append(args)
        return subprocess.CompletedProcess(args, 0, outputs.pop(0), 'Page load failed: net::ERR_X')
    monkeypatch.setattr(headless_chromium, 'chrome', lambda: '/bin/chrome')
    monkeypatch.setattr(headless_chromium.subprocess, 'run', run)
    return asked


def test_a_browser_that_dumped_nothing_is_asked_again(monkeypatch, tmp_path):
    asked = _runs(monkeypatch, ['', '<html data-x="1"><body></body></html>\n'])
    dom = headless_chromium.dump_dom(tmp_path / 'page.html', 2500)
    assert dom.startswith('<html data-x="1">') and len(asked) == 2
    assert asked[0] == ['/bin/chrome', '--headless=new', '--no-sandbox', '--disable-gpu',
                        '--virtual-time-budget=2500', '--dump-dom', f'file://{tmp_path}/page.html']


def test_one_that_never_dumps_fails_with_what_it_said(monkeypatch):
    asked = _runs(monkeypatch, [''] * headless_chromium.ATTEMPTS)
    with pytest.raises(pytest.fail.Exception, match='ERR_X'):
        headless_chromium.dump_dom('file:///nowhere/page.html')
    assert len(asked) == headless_chromium.ATTEMPTS


def test_a_real_page(tmp_path):
    headless_chromium.chrome()                     # skips without one
    page = tmp_path / 'page.html'
    page.write_text('<html><body><script>setTimeout(function () {'
                    ' document.documentElement.dataset.done = "yes"; }, 500);</script></body></html>')
    assert 'data-done="yes"' in headless_chromium.dump_dom(page, 2000)
