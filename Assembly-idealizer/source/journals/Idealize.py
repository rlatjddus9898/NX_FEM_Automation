# -*- coding: utf-8 -*-
"""Runs the unmodified NX_Assy_37.py with name patterns in exclude_text.

V#### means V and exactly four digits, so V4501-125 is skipped and V45012 is not. The letters may not continue a word,
and "V 2004", "V-2004" and "V_2004" count too. A pattern with M counts only at the start of a name (M4104), because M
and digits elsewhere are often a size. The assembly itself is never skipped for its name.
"""
import importlib.util
import io
import json
import os
import re

WORK = __WORK__
spec = importlib.util.spec_from_file_location('NX_Assy_37', os.path.join(WORK, 'NX_Assy_37.py'))
journal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(journal)
plain = journal.excluded_name
with io.open(os.path.join(WORK, 'job.json'), encoding='utf-8-sig') as file:
    TOP = os.path.basename(json.load(file)['input']).casefold()


def pattern(word):
    """The expression for a word such as V####, or None for a plain text."""
    found = re.match(r'([^\W\d_]+)[ _-]?(#+)$', word)
    if not found:
        return None
    letters, digits = found.groups()
    start = '^' if letters == 'm' else r'(?<![^\W\d_])'
    return start + letters + r'[ _-]?[0-9]{%d}(?![0-9])' % len(digits)


def excluded_name(value, words):
    leaf = str(value or '').replace('\\', '/').rsplit('/', 1)[-1].casefold()
    if leaf == TOP:
        return ''
    for word in words:
        expression = pattern(word)
        if re.search(expression, leaf) if expression else plain(leaf, (word,)):
            return word
    return ''


journal.excluded_name = excluded_name
if __name__ == '__main__':
    journal.main()
