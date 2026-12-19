import re

import i18n
import logic


def test_every_language_has_the_same_keys():
    en = set(i18n.STRINGS["en"])
    for lang, d in i18n.STRINGS.items():
        assert set(d) == en, lang


def test_placeholders_match_english():
    ph = lambda s: set(re.findall(r"\{(\w+)\}", s))
    for lang, d in i18n.STRINGS.items():
        for k, v in d.items():
            assert ph(v) == ph(i18n.STRINGS["en"][k]), (lang, k)


def test_every_logic_code_has_text():
    for code in (logic.LOWER_THAN_PREVIOUS, logic.HIGHER_THAN_NEXT, logic.BEFORE_CYCLE_START):
        assert "err." + code in i18n.STRINGS["en"]
    for code in (logic.DUPLICATE_DATE, logic.LARGE_JUMP, logic.AFTER_CYCLE_END):
        assert "confirm." + code in i18n.STRINGS["en"]
    for code in (logic.NON_MONOTONIC, logic.CYCLE_ENDED):
        assert "warn." + code in i18n.STRINGS["en"]


def test_rtl_flags():
    assert i18n.is_rtl("ur") and not i18n.is_rtl("en") and not i18n.is_rtl("roman_ur")
