"""The vest wearer's profile drives energy and heart zones; nothing is assumed."""

import json

import numpy as np
import pytest

from soccer_analytics.sensors import wearer
from soccer_analytics.sensors.hub import HR_BINS, HR_LOW, GpsLoad, heart_zones


def test_wearer_is_the_squad_player_holding_the_vest(tmp_path):
    squad = tmp_path / "squad.json"
    squad.write_text(json.dumps({"team_name": "Us", "players": [
        {"name": "Asha", "number": 7, "vest": 2, "mass_kg": 68.25, "age": 24},
        {"name": "Ravi", "number": 9, "vest": None, "mass_kg": 80}]}))
    assert wearer.load(2, squad) == {"name": "Asha", "number": 7, "mass_kg": 68.2, "age": 24}
    assert wearer.load(3, squad) == {}                             # nobody holds vest 3: nothing made up
    assert wearer.load(2, tmp_path / "missing.json") == {}
    with pytest.raises(ValueError):
        wearer.clean_body({"mass_kg": 400})
    with pytest.raises(ValueError):
        wearer.clean_body({"age": "old"})


def test_maximum_heart_rate_comes_from_a_test_or_age_never_a_default():
    assert wearer.hr_max({"hr_max": 196, "age": 30}) == (196, "tested")
    assert wearer.hr_max({"age": 30}) == (187, "age")             # Tanaka: 208 - 0.7 x 30
    assert wearer.hr_max({}) == (None, "unknown")


def test_heart_zones_use_the_wearers_maximum_and_wait_without_one():
    s = np.zeros(HR_BINS)
    s[80 - HR_LOW] = 600                 # 42 % of 190: below the zones
    s[150 - HR_LOW] = 300                # 79 %: zone 3
    s[185 - HR_LOW] = 60                 # 97 %: zone 5
    z = heart_zones(s, {"age": 25})
    assert z["hr_max"] == 190 and z["seconds"] == [0.0, 0.0, 300.0, 0.0, 60.0]
    assert z["trimp"] == pytest.approx(300 / 60 * 3 + 60 / 60 * 5)
    unknown = heart_zones(s, {})
    assert unknown["seconds"] is None and unknown["trimp"] is None and unknown["recorded_s"] == 960


def test_gps_load_counts_a_held_sprint_and_realistic_energy():
    g = GpsLoad()
    speeds = [3.0] * 50 + [min(7.5, 3 + i * 0.3) for i in range(20)] + [7.5] * 15 \
        + [max(2.0, 7.5 - i * 0.75) for i in range(10)] + [2.0] * 20
    for i, v in enumerate(speeds):                                 # 5 a second
        g.update(i * 0.2, v)
    out = g.summary(70)
    assert out["sprints"] == 1 and out["top_kmh"] == 27.0
    assert 30 < out["high_speed_m"] < 60
    assert 3.0 < out["max_decel"] < 4.5                            # 0.75 m/s per 0.2 s, over a second
    # about 90 m of running: 4-6 J/kg/m on grass, so 5-10 kcal for 70 kg
    assert 5 <= out["energy_kcal"] <= 10
    assert g.summary(None)["energy_kcal"] is None                  # no weight, no kcal


def test_a_brief_burst_is_not_a_sprint():
    g = GpsLoad()
    for i, v in enumerate([3.0] * 10 + [7.4] * 4 + [3.0] * 10):  # 0.8 s above 25.2 km/h
        g.update(i * 0.2, v)
    assert g.summary(70)["sprints"] == 0
