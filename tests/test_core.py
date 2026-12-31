"""The contract's rules for one place (SanAlert's API contract), with no Home Assistant."""
import datetime as dt

import pytest

from custom_components.sanalert import core

NOW = dt.datetime(2026, 9, 23, 21, 0, tzinfo=dt.timezone.utc)


def state(age_s=5, **over):
    doc = {"v": 1, "generated_at": (NOW - dt.timedelta(seconds=age_s)).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "levels_valid": True, "health": {"status": "ok", "sources": {n: {"status": "ok"} for n in ("rcb", "rso")}},
           "cells": {}, "official": [],
           "notice": {"pl": "Nieoficjalny.", "en": "Unofficial.", "uk": "Неофіційний."},
           "attribution": [{"name": "NEPTUN", "url": "https://neptun.in.ua"}]}
    doc.update(over)
    return doc


def test_grid_is_the_contracts_with_its_epsilon():
    assert core.cell_id(50.9, 23.1) == "509:154"          # 50.9 * 10 is 508.999… without the epsilon
    assert core.cell_id(51.143, 23.471) == "511:156"      # Chełm
    assert core.cell_id(49.8, 22.77) == "498:151"


def test_a_missing_cell_is_quiet_and_a_listed_one_is_its_level():
    assert core.level(state(), "511:156", True, NOW) == "quiet"
    s = state(cells={"511:156": {"level": "approaching", "risk": 60, "confidence": "medium", "drivers": []}})
    assert core.level(s, "511:156", True, NOW) == "approaching"


def test_blind_is_not_calm():
    assert core.level(None, "511:156", True, NOW) == "no_data"
    assert core.level(state(levels_valid=False), "511:156", True, NOW) == "no_data"
    assert core.level(state(health={"status": "unknown"}), "511:156", True, NOW) == "no_data"
    assert core.level(state(age_s=61), "511:156", True, NOW) == "no_data"
    assert core.level(state(age_s=59), "511:156", True, NOW) == "quiet"
    assert core.level(state(health={"status": "degraded"}), "511:156", True, NOW) == "quiet"
    assert core.degraded(state(health={"status": "degraded"}))


def without(key):
    return {k: v for k, v in state().items() if k != key}


@pytest.mark.parametrize("doc", [
    without("cells"), state(cells=None), state(cells=[]), state(cells={"511:156": None}), state(cells={"511:156": "near"}),
    state(cells={"511:156": {"risk": 60}}), state(cells={"498:151": {"level": "severe"}}),
    without("v"), state(v=2), without("levels_valid"), state(levels_valid="true"), without("generated_at"),
    without("health"), state(health="ok"), state(health={"status": "partial"}),
], ids=["no map", "map null", "map a list", "cell null", "cell a word", "cell with no level", "a level elsewhere we do not know",
        "no version", "version 2", "no levels_valid", "levels_valid a word", "no time", "no health", "health a word", "health we do not know"])
def test_a_document_that_cannot_be_read_is_no_data_never_quiet(doc):
    """Only a cell missing from a map we can read is quiet. Most of these read as quiet until 30.12.2026;
    the website and the apps refuse the same documents."""
    got = core.summary(doc, "511:156", "lubelskie", NOW, "pl")
    assert got["level"] == "no_data" and got["rank"] is None
    assert got["official"] is None                     # nor does it say that no message is in force


def test_outside_poland_is_out_of_range():
    assert core.level(state(), "504:240", False, NOW) == "out_of_range"


def test_official_in_force_for_the_voivodeship_only():
    msgs = [
        {"source": "rcb", "class": "shelter", "title": "Alert", "regions": ["lubelskie"], "date": "2026-09-23",
         "cancelled": False, "url": "u1", "first_seen": "2026-09-23T20:14:00Z"},
        {"source": "rcb", "class": "precaution", "title": "Old", "regions": ["lubelskie"], "date": "2026-09-22",
         "cancelled": False, "url": "u2"},
        {"source": "rcb", "class": "heightened", "title": "Off", "regions": ["lubelskie"], "date": "2026-09-23",
         "cancelled": True, "url": "u3"},
        {"source": "rso", "class": "exercise", "title": "Drill", "regions": ["lubelskie"], "url": "u4"},
        {"source": "rso", "class": "warning", "title": "RSO", "regions": ["podkarpackie"], "url": "u5"},
    ]
    got = core.current_official(state(official=msgs), "lubelskie", NOW)
    assert [m["url"] for m in got] == ["u1"] and got[0]["tier"] == 3
    assert [m["url"] for m in core.current_official(state(official=msgs), "podkarpackie", NOW)] == ["u5"]
    # With no time of ours for its sending, an RCB alert stands on its own date in Poland: 23:59 in
    # Poland on the 23rd is still the 23rd (UTC 21:59).
    undated = [{**msgs[0], "first_seen": None}]
    late = dt.datetime(2026, 9, 23, 21, 59, tzinfo=dt.timezone.utc)
    assert core.current_official(state(official=undated), "lubelskie", late)[0]["url"] == "u1"
    after_midnight = dt.datetime(2026, 9, 23, 22, 1, tzinfo=dt.timezone.utc)
    assert core.current_official(state(official=undated), "lubelskie", after_midnight) == []


def at_warsaw(day, hh, mm):
    """A September 2026 moment given in Polish time (CEST, UTC+2)."""
    return dt.datetime(2026, 9, day, hh, mm, tzinfo=core.WARSAW)


def test_an_rcb_alert_stands_overnight_until_its_end():
    # 24/25.09: the alert of 22:01 stood after midnight, and its end came at 05:40. The sensor went
    # off at 00:00 and automations fired "end".
    alert = {"source": "rcb", "class": "precaution", "title": "Alert RCB", "regions": ["lubelskie", "podkarpackie"],
             "date": "2026-09-24", "cancelled": False, "url": "u", "first_seen": "2026-09-24T20:01:00Z", "updates": []}
    for now in (at_warsaw(24, 22, 5), at_warsaw(25, 0, 30), at_warsaw(25, 5, 39)):
        assert [m["url"] for m in core.current_official(state(official=[alert]), "lubelskie", now)] == ["u"], now
    end = {"class": "cancellation", "text": "…", "regions": [], "ended": True, "again": False, "seen": "2026-09-25T03:40:00Z"}
    ended = {**alert, "cancelled": True, "cancelled_seen": "2026-09-25T03:40:00Z", "updates": [end], "regions_in_force": []}
    assert core.current_official(state(official=[ended]), "lubelskie", at_warsaw(25, 5, 41)) == []
    # With no end at all, 12 hours after its latest sending; an end is not a sending.
    assert core.current_official(state(official=[alert]), "lubelskie", at_warsaw(25, 10, 0))
    assert core.current_official(state(official=[alert]), "lubelskie", at_warsaw(25, 10, 1)) == []
    again = {**alert, "updates": [{"class": "precaution", "text": "…", "regions": ["lubelskie"], "ended": False,
                                   "again": True, "seen": "2026-09-25T06:13:00Z"}]}
    assert core.current_official(state(official=[again]), "lubelskie", at_warsaw(25, 12, 0))   # sent again: 12 h again


def test_an_end_for_part_of_the_area_leaves_the_rest_in_force():
    # 24.09, 07:05: the end went to lubelskie; podkarpackie stood (`regions_in_force`).
    alert = {"source": "rcb", "class": "heightened", "title": "Alert RCB", "regions": ["lubelskie", "podkarpackie"],
             "regions_in_force": ["podkarpackie"], "date": "2026-09-24", "cancelled": False, "url": "u",
             "first_seen": "2026-09-24T04:10:00Z",
             "updates": [{"class": "cancellation", "text": "…", "regions": ["lubelskie"], "ended": True, "again": False,
                          "seen": "2026-09-24T05:05:00Z"}]}
    now = at_warsaw(24, 7, 30)
    assert core.current_official(state(official=[alert]), "lubelskie", now) == []
    assert [m["tier"] for m in core.current_official(state(official=[alert]), "podkarpackie", now)] == [2]
    # `null`: the page's messages could not be told apart, so the whole of `regions` stands.
    unread = {**alert, "regions_in_force": None}
    assert core.current_official(state(official=[unread]), "lubelskie", now)


def test_the_official_layer_is_not_told_from_an_old_document_or_a_dead_feed():
    assert core.official_available(state(age_s=59), NOW)
    assert not core.official_available(None, NOW)
    assert not core.official_available(state(age_s=61), NOW)
    assert not core.official_available(state(health={"status": "ok", "sources": {"rcb": {"status": "unknown", "age_s": None}}}), NOW)
    assert not core.official_available(state(health={"status": "ok", "sources": {"rso": {"status": "unknown", "age_s": None}}}), NOW)
    # NEPTUN blind is not RCB blind: the official layer still stands on its own feeds.
    assert core.official_available(state(levels_valid=False, health={"status": "unknown", "sources": {
        "neptun": {"status": "unknown", "age_s": None}, "rcb": {"status": "ok", "age_s": 30}, "rso": {"status": "ok"}}}), NOW)
    # The level sensor says None, not "no message", when it cannot be told.
    assert core.summary(state(age_s=120), "511:156", "lubelskie", NOW, "pl")["official"] is None
    assert core.summary(state(), "511:156", "lubelskie", NOW, "pl")["official"] == []
    # Nor from a document without its list of messages; its level stands.
    unlisted = core.summary(without("official"), "511:156", "lubelskie", NOW, "pl")
    assert unlisted["official"] is None and unlisted["level"] == "quiet"


def test_the_reason_in_three_languages():
    d = [{"code": "object_toward", "kind": "drone", "km": 61, "eta_min": 20}]
    assert core.explain("pl", "approaching", d) == "Dron leci w tę stronę: około 20 min, 61 km."
    assert core.explain("en", "approaching", d) == "Drone is heading this way: about 20 min, 61 km."
    assert core.explain("uk", "approaching", d) == "Дрон летить у цей бік: приблизно 20 хв, 61 км."
    a = [{"code": "ua_alarm_adjacent", "oblast": "volyn", "raion": "Volodymyrskyi", "threat": "drone"}]
    assert core.explain("pl", "activity", a) == "Alarm w obwodzie wołyńskim za granicą, rejon Volodymyrskyi: zagrożenie dronami."
    assert core.explain("uk", "activity", a) == "Тривога у Волинській області, за кордоном, Volodymyrskyi район: загроза від дронів."
    a[0]["raion_names"] = {"pl": "włodzimierski", "uk": "Володимирський"}
    assert "rejon włodzimierski" in core.explain("pl", "activity", a)
    assert "Володимирський район" in core.explain("uk", "activity", a)
    assert "Volodymyrskyi raion" in core.explain("en", "activity", a)
    w = [{"code": "area_warning", "kind": "drone", "oblast": "crimea"}]
    assert core.explain("uk", "activity", w) == "Попередження для всього Криму: дрони. Джерело не знає, де вони."
    assert core.explain("en", "no_data", []).startswith("We have no data")
    assert core.explain("pl", "activity", [{"code": "something_new"}]) == ""


def test_an_unknown_course_and_a_lost_track_are_told_as_such():
    # API 0.20: an object with no course is never "not heading this way".
    unknown = [{"code": "object_nearby", "kind": "cruise_missile", "km": 122, "course_known": False}]
    assert core.explain("pl", "approaching", unknown) == "Pocisk manewrujący w odległości około 122 km, kierunek nieznany."
    assert core.explain("en", "approaching", unknown) == "Cruise missile about 122 km away, direction unknown."
    assert core.explain("uk", "approaching", unknown) == "Крилата ракета приблизно за 122 км, напрямок невідомий."
    for known in ({"course_known": True}, {}):            # true, or an API older than 0.20
        d = [{"code": "object_nearby", "kind": "drone", "km": 90, **known}]
        assert core.explain("pl", "activity", d) == "Dron w odległości około 90 km, nie leci w tę stronę."
    # A track that was heading here and vanished: the time in Poland, the kind in lower case.
    lost = [{"code": "track_lost", "object": "n-17", "kind": "drone", "km": 48, "lost_at": "2026-09-28T07:22:00Z"}]
    assert core.explain("pl", "activity", lost) == ("Źródła straciły ślad obiektu (dron) o 09:22, około 48 km stąd. "
                                                    "Leciał w tę stronę i mógł lecieć dalej.")
    assert core.explain("en", "activity", lost) == ("The sources lost track of an object (drone) at 09:22, about 48 km from here. "
                                                    "It was heading this way and may have continued.")
    assert core.explain("uk", "activity", lost) == ("Джерела втратили слід об’єкта (дрон) о 09:22, приблизно за 48 км звідси. "
                                                    "Він летів у цей бік і міг летіти далі.")
    assert core.explain("pl", "activity", [{**lost[0], "lost_at": None}]) == ""     # unreadable: the level alone
    s = state(cells={"511:156": {"level": "activity", "risk": 30, "confidence": "medium", "drivers": lost}})
    got = core.summary(s, "511:156", "lubelskie", NOW, "en")
    assert got["reason_code"] == "track_lost" and got["lost_at"] == "2026-09-28T07:22:00Z" and got["km"] == 48


def test_summary_for_automations():
    s = state(cells={"511:156": {"level": "near", "risk": 90, "confidence": "high",
                                 "drivers": [{"code": "object_near", "kind": "cruise_missile", "km": 18}]}})
    got = core.summary(s, "511:156", "lubelskie", NOW, "en")
    assert got["level"] == "near" and got["rank"] == 3 and got["km"] == 18 and got["risk"] == 90
    assert got["reason"] == "Cruise missile is near, about 18 km from here."
    assert got["notice"] == "Unofficial." and "NEPTUN (https://neptun.in.ua)" in got["attribution"]
    blind = core.summary(state(age_s=120, cells=s["cells"]), "511:156", "lubelskie", NOW, "pl")
    assert blind["level"] == "no_data" and blind["rank"] is None and blind["risk"] is None and blind["km"] is None


def test_the_attribution_names_each_source_with_its_role_and_link():
    s = state(attribution=[{"name": "NEPTUN", "url": "https://neptun.in.ua", "role": "tracked objects, UA alarms"},
                           {"name": "adsb.lol", "url": "https://adsb.lol", "role": "military aircraft (ADS-B), ODbL 1.0"}])
    assert core.attribution(s) == ("SanAlert (sanalert.pl), NEPTUN — tracked objects, UA alarms (https://neptun.in.ua), "
                                   "adsb.lol — military aircraft (ADS-B), ODbL 1.0 (https://adsb.lol)")
    assert core.attribution(None) == "SanAlert (sanalert.pl), NEPTUN (https://neptun.in.ua)"


def test_the_attribution_says_each_role_in_the_readers_language_when_the_state_has_it():
    """API 0.26.3 `roles`: a Polish entity no longer shows an English role; without `roles`, `role` as before."""
    s = {"attribution": [{"name": "NEPTUN", "url": "https://neptun.in.ua", "role": "tracked objects, UA alarms",
                          "roles": {"pl": "śledzone obiekty, alarmy w Ukrainie", "en": "tracked objects, UA alarms",
                                    "uk": "відстежувані об’єкти, тривоги в Україні"}},
                         {"name": "RCB", "url": "https://www.gov.pl/web/rcb", "role": "official layer"}]}
    assert core.attribution(s, "pl") == ("SanAlert (sanalert.pl), NEPTUN — śledzone obiekty, alarmy w Ukrainie "
                                         "(https://neptun.in.ua), RCB — official layer (https://www.gov.pl/web/rcb)")
    assert "tracked objects" in core.attribution(s)


def test_full_official_messages_only_when_asked():
    msg = {"source": "rso", "class": "other_air", "title": "T", "text": "X", "url": "u", "regions": ["lubelskie"]}
    small = core.current_official(state(official=[msg]), "lubelskie", NOW)[0]
    assert "text" not in small and set(small) == {"source", "tier", "title", "url", "first_seen"}
    full = core.current_official(state(official=[msg]), "lubelskie", NOW, full=True)[0]
    assert full["text"] == "X" and full["class"] == "other_air" and full["regions_in_force"] == ["lubelskie"] and full["powiats"] == []


@pytest.mark.parametrize("odd", [{"v": True}, {"v": 1.0}, {"cells": {"511,156": {"level": "near"}}},
                                 {"cells": {"0511:156": {"level": "near"}}}])
def test_only_canonical_cells_can_default_to_quiet(odd):
    assert core.level(state(**odd), "511:156", True, NOW) == "no_data"


def test_an_unreadable_official_layer_leaves_the_level_alone():
    message = {"source": "rso", "class": "new", "regions": ["lubelskie"]}
    for doc in (state(health={"status": "ok"}), state(official=[None]), state(official=[{"class": "shelter"}]),
                state(official=[dict(message, regions=[])]), state(official=[dict(message, regions=None)]),
                state(official=[dict(message, source=" ")]),
                state(official=[dict(message, **{"class": None})])):
        got = core.summary(doc, "511:156", "lubelskie", NOW, "pl")
        assert got["level"] == "quiet" and got["official"] is None
    assert core.summary(state(official=[message]), "511:156", "lubelskie", NOW, "pl")["official"]


@pytest.mark.parametrize("bad", [{"regions": ["lubelskie "]}, {"regions_in_force": ["Lubelskie"]},
                                 {"first_seen": "2026-09-23"}, {"first_seen": "2026-09-23T00:01:00"},
                                 {"updates": [{"seen": "2026-09-23", "ended": False}]}])
def test_an_indeterminate_alert_cannot_clear_the_official_sensor(bad):
    msg = {"source": "rcb", "class": "shelter", "regions": ["lubelskie"], "first_seen": NOW.isoformat()}
    doc = state(official=[msg], cells={"511:156": {"level": "near"}})
    assert core.summary(doc, "511:156", "lubelskie", NOW, "pl")["official"]
    msg.update(bad)
    got = core.summary(doc, "511:156", "lubelskie", NOW, "pl")
    assert got["level"] == "near" and got["official"] is None


def test_regional_warnings_beside_the_cell_owner():
    for lat, lon, county in [(51.167, 23.070, "0603"), (51.150, 23.025, "0617"), (50.670, 22.330, "0605"),
                             (51.143, 23.471, "0662"), (51.246, 22.568, "0663")]:
        cell = core.cell_id(lat, lon)
        owner = "podkarpackie" if cell == "506:148" else "lubelskie"
        others = ["lubelskie"] if owner == "podkarpackie" else []
        alert = {"source": "rcb", "class": "shelter", "title": "Alert", "regions": ["lubelskie"],
                 "powiats": [county], "date": NOW.date().isoformat(), "cancelled": False, "url": "u",
                 "first_seen": NOW.isoformat(), "updates": []}
        out = core.summary(state(official=[alert]), cell, owner, NOW, "en", others)
        assert bool(out["official"]) == (owner == "lubelskie")
        assert [m["url"] for m in out["other_voivodeships"].get("lubelskie", [])] == (["u"] if others else [])


def test_additive_official_source_keeps_rcb():
    alert = {"source": "rcb", "class": "shelter", "regions": ["lubelskie"], "first_seen": NOW.isoformat()}
    doc = state(official=[alert, dict(alert, source="other", first_seen=None)])
    got = core.summary(doc, "511:156", "lubelskie", NOW, "pl")
    assert [m["source"] for m in got["official"]] == ["rcb", "other"]
    assert got["other_voivodeships"] is None


def test_official_scope_matches_the_catalog():
    import json
    from pathlib import Path
    project = Path(__file__).resolve().parent.parent
    root = project.parent.parent
    catalog = root / "contract" / "copy.v1.json"
    if not catalog.exists() and not (root / "contract" / "README.md").exists():
        pytest.skip("The standalone Home Assistant repository ships without the SanAlert copy catalog.")
    scope = json.loads(catalog.read_text(encoding="utf-8"))["strings"]["haOfficialScope"]
    for lang in ("pl", "en", "uk"):
        assert core.summary(state(), "511:156", "lubelskie", NOW, lang)["official_note"] == scope[lang]


def test_an_extra_channel_leaves_the_existing_summary_unchanged():
    doc = state()
    assert core.summary(dict(doc, cap={"items": [{"id": "extra"}]}), "511:156", "lubelskie", NOW, "pl") == core.summary(
        doc, "511:156", "lubelskie", NOW, "pl")
