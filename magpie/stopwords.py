"""Two small frozen sets of filler words, English and Polish, already folded (no accents)."""
from __future__ import annotations

EN = frozenset("""
the and what which who whom whose how why when where for with from into about over under
that this these those are was were been being have has had does did doing can could should
would will shall may might must not any some all each more most than then there their they
them you your our ours its his her she him but also just only very such per via use used
using get got
""".split())

PL = frozenset("""
i w na do jak co czy ktore ktora ktory ktorych dla oraz z ze od po za przez pod nad bez o u
sie jest sa byl byla bylo byly to ten ta te tego tych tym czego jaki jaka jakie jakich
gdzie kiedy dlaczego ale lub albo tez tylko bardzo czym nie tak jako przy miedzy
""".split())
