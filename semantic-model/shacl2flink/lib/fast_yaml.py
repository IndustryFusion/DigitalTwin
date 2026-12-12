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
"""ruamel.yaml's round-trip dumper, writing long strings faster, byte for byte the same.

The generated ConfigMaps hold the SQL as double-quoted multi-line strings, 11 MB
for the generated opcua-pumps package. ruamel's pure-Python emitter looks at every
character twice -- once to choose the style (analyze_scalar), once to write it
(write_double_quoted) -- 10 s of a build. The C emitter is fast but folds long
lines differently, so the YAML would change.

FastEmitter changes neither decision nor output, only the work:

- A string with a line break, in no explicit style, is always written double
  quoted: analyze_scalar marks it multiline and never plain, and
  choose_scalar_style then returns '"' without reading anything else. So its
  analysis is built without the scan.
- write_double_quoted acts only at a space, at a character it escapes and right
  after one; everywhere else its loop just moves on. The port visits only those
  positions, with the same state, and does the same at each.

tests/test_fast_yaml.py compares both with ruamel's own emitter. ruamel.yaml is
pinned (requirements.txt); a new version needs that test to pass again.
"""

import re

import ruamel.yaml
from ruamel.yaml.emitter import Emitter, ScalarAnalysis
from ruamel.yaml.events import ScalarEvent

_ALWAYS_ESCAPED = '"\\\\\x85\u2028\u2029\ufeff'
# The characters write_double_quoted escapes, with and without allow_unicode.
_ESCAPED = {
    True: re.compile('[' + _ALWAYS_ESCAPED + ']|[^\x20-\x7E\xA0-\ud7ff\ue000-\ufffd]'),
    False: re.compile('[' + _ALWAYS_ESCAPED + ']|[^\x20-\x7E]'),
}
# A space or an escaped character: where write_double_quoted may act.
_ACTIVE = {unicode: re.compile(' |' + pattern.pattern) for unicode, pattern in _ESCAPED.items()}
_LINE_BREAKS = re.compile('[\n\x85\u2028\u2029]')
_SPACES = re.compile(' +')
# What analyze_scalar counts as whitespace around an indicator.
_WS = '\0 \t\r\n\x85\u2028\u2029'
_FLOW_INSIDE = re.compile(r'[,\[\]{}]')
_COLON_BEFORE_WS = re.compile(':(?=[' + _WS + r']|\Z)')
_HASH_AFTER_WS = re.compile('(?<=[' + _WS + '])#')
# The characters that make a scalar special, by (allow_unicode, unicode_supplementary).
# With supplementary characters allowed: those of the BMP that are not allowed.
# (The patterns name only BMP characters: code scanning reads one beyond
# U+FFFF as U+FFFD and reports an overlapping range.)
_SPECIAL_UNICODE_BMP = '[^\n\x20-\x7E\x85\xA0-\ud7ff\ue000-\ufefe\uff00-\ufffd]'
_SPECIAL = {
    (True, True): re.compile(_SPECIAL_UNICODE_BMP + '(?<=[\x00-\uffff])'),
    (True, False): re.compile(_SPECIAL_UNICODE_BMP),
    (False, True): re.compile('[^\n\x20-\x7E]'),
    (False, False): re.compile('[^\n\x20-\x7E]'),
}


class FastEmitter(Emitter):
    """ruamel.yaml's Emitter, with the two character loops above made fast."""

    def analyze_scalar(self, scalar):
        event = self.event
        if isinstance(event, ScalarEvent) and event.value is scalar and not event.style \
                and '\n' in scalar:
            # What the scan would find that the choice of style reads: not
            # empty, multiline, never plain. allow_single_quoted and
            # allow_block are not read on the way to '"' (see the docstring).
            return ScalarAnalysis(scalar=scalar, empty=False, multiline=True,
                                  allow_flow_plain=False, allow_block_plain=False,
                                  allow_single_quoted=False, allow_double_quoted=True,
                                  allow_block=False)
        if scalar and not _LINE_BREAKS.search(scalar):
            return self._analyze_one_line(scalar)
        return super().analyze_scalar(scalar)

    def _analyze_one_line(self, scalar):
        """analyze_scalar for a non-empty scalar without a line break, by
        searching for what its loop looks for. Without a line break there is
        no multiline, no leading or trailing break and no space next to one."""
        version_1_1 = self.serializer.use_version == (1, 1)
        block_indicators = flow_indicators = False
        if scalar.startswith('---') or scalar.startswith('...'):
            block_indicators = flow_indicators = True
        first = scalar[0]
        followed_by_whitespace = len(scalar) == 1 or scalar[1] in _WS
        if first in '#,[]{}&*!|>\'"%@`':
            flow_indicators = block_indicators = True
        if first in '?:':
            if version_1_1:
                flow_indicators = True
            elif len(scalar) == 1:
                flow_indicators = True
            if followed_by_whitespace:
                block_indicators = True
        if first == '-' and followed_by_whitespace:
            flow_indicators = block_indicators = True
        if _FLOW_INSIDE.search(scalar, 1) or (version_1_1 and '?' in scalar[1:]):
            flow_indicators = True
        if _COLON_BEFORE_WS.search(scalar, 1) or _HASH_AFTER_WS.search(scalar, 1):
            flow_indicators = block_indicators = True
        special_characters = bool(
            _SPECIAL[(bool(self.allow_unicode), bool(self.unicode_supplementary))].search(scalar))
        leading_space = first == ' '
        trailing_space = scalar[-1] == ' '

        allow_flow_plain = allow_block_plain = allow_single_quoted = allow_block = True
        if leading_space or trailing_space:
            allow_flow_plain = allow_block_plain = False
        if trailing_space:
            allow_block = False
        if special_characters:
            allow_flow_plain = allow_block_plain = allow_single_quoted = allow_block = False
        if flow_indicators:
            allow_flow_plain = False
        if block_indicators:
            allow_block_plain = False
        return ScalarAnalysis(scalar=scalar, empty=False, multiline=False,
                              allow_flow_plain=allow_flow_plain, allow_block_plain=allow_block_plain,
                              allow_single_quoted=allow_single_quoted, allow_double_quoted=True,
                              allow_block=allow_block)

    def write_plain(self, text, split=True):
        """write_plain for a text without a line break: each word is written,
        and each run of spaces -- or, for a single space past the width, a
        line break and the indent instead."""
        if _LINE_BREAKS.search(text):
            return super().write_plain(text, split)
        if self.root_context:
            if self.requested_indent is not None:
                self.write_line_break()
                if self.requested_indent != 0:
                    self.write_indent()
            else:
                self.open_ended = True
        if not text:
            return
        if not self.whitespace:
            self._write(' ')
        self.whitespace = False
        self.indention = False
        position = 0
        for spaces in _SPACES.finditer(text):
            start, end = spaces.span()
            if start > position:
                self._write(text[position:start])
            if end - start == 1 and self.column > self.best_width and split:
                self.write_indent()
                self.whitespace = False
                self.indention = False
            else:
                self._write(text[start:end])
            position = end
        if position < len(text):
            self._write(text[position:])

    def _write(self, data):
        self.column += len(data)
        if bool(self.encoding):
            data = data.encode(self.encoding)
        self.stream.write(data)

    def write_double_quoted(self, text, split=True):
        if self.root_context:
            if self.requested_indent is not None:
                self.write_line_break()
                if self.requested_indent != 0:
                    self.write_indent()
        self.write_indicator('"', True)
        escaped = _ESCAPED[bool(self.allow_unicode)]
        length = len(text)
        start = 0
        # The positions the original loop acts on, in order: a space, an
        # escaped character, and the one after an escaped character.
        positions = [m.start() for m in _ACTIVE[bool(self.allow_unicode)].finditer(text)]
        index = 0
        after_escape = None
        while True:
            if after_escape is not None and (index >= len(positions) or positions[index] > after_escape):
                end, after_escape = after_escape, None
            elif index < len(positions):
                end = positions[index]
                index += 1
                if after_escape == end:
                    after_escape = None
            else:
                break
            ch = text[end] if end < length else None
            if ch is not None and ch != ' ' and escaped.match(ch):
                if start < end:
                    self._write(text[start:end])
                    start = end
                if ch in self.ESCAPE_REPLACEMENTS:
                    data = '\\' + self.ESCAPE_REPLACEMENTS[ch]
                elif ch <= '\xFF':
                    data = '\\x{:02X}'.format(ord(ch))
                elif ch <= '\uffff':
                    data = '\\u{:04X}'.format(ord(ch))
                else:
                    data = '\\U{:08X}'.format(ord(ch))
                self._write(data)
                start = end + 1
                if end + 1 < length:
                    after_escape = end + 1
            if 0 < end < length - 1 and (ch == ' ' or start >= end) and \
                    self.column + (end - start) > self.best_width and split:
                data = text[start:end] + '\\'
                if start < end:
                    start = end
                self._write(data)
                self.write_indent()
                self.whitespace = False
                self.indention = False
                if text[start] == ' ':
                    self._write('\\')
        if start < length:
            self._write(text[start:length])
        self.write_indicator('"', False)


def yaml_dumper():
    """A ruamel.yaml.YAML() for dumping, the same output, written by FastEmitter."""
    yaml = ruamel.yaml.YAML()
    yaml.Emitter = FastEmitter
    return yaml
