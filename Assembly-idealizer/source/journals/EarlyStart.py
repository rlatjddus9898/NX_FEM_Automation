# -*- coding: utf-8 -*-
"""NX takes long to start, so the program starts the next ones while the present one still works. Their journals wait here.

The program writes <name>.go when the work is ready. <name>.took tells it that this NX works on it, so an NX that ends
without that file had no licence, for example, and the program starts another one. nx.alive is touched while the program
runs. PartFem.cs and the AFM journal do the same.
"""
import io
import os
import time

ABANDONED = 60.  # Seconds.


def abandoned(work):
    """Whether the program has ended or needs no more NX."""
    try:
        return time.time() - os.path.getmtime(os.path.join(work, 'nx.alive')) > ABANDONED
    except OSError:
        return True


def wait(work, name):
    """The text of <name>.go, or None when nobody needs this NX any more."""
    go = os.path.join(work, name + '.go')
    while not os.path.isfile(go):
        if abandoned(work):
            return None
        time.sleep(.05)
    with io.open(go, encoding='utf-8') as file:
        text = file.read()
    with io.open(os.path.join(work, name + '.took'), 'w'):
        pass
    return text
