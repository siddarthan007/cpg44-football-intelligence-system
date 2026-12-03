"""Tests for the ESP32 hub -> vision fusion bridge (no GPU, no FastAPI server)."""

from soccer_analytics.sensors.hub import relay_envelope_to_packet
from soccer_analytics.sensors.hub_bridge import sample_to_observation, snapshot_to_sample


def test_snapshot_to_sample_converts_units_and_vitals():
    state = {
        "device": {"connected": True},
        "vitals": {
            "stable_15s": {"valid": True, "bpm": 148.0},
            "rolling": {"valid": True, "bpm": 151.0, "rmssd_ms": 42.0},
        },
        "imu": {
            "valid": True,
            "accel_body_mps2": [0.0, 0.0, 9.80665],
            "gyro_body_rads": [0.0, 0.0, 3.1415926535],
            "timestamp": {
                "host_unix_ns": 1_700_000_000_500_000_000,
                "transport_delay_ms": 48.5,
            },
        },
        "gps": {"fix": True, "lat": 30.1, "lon": 76.2, "alt_m": 312.0},
        "server": {"host_unix_ns": 1_700_000_000_500_000_000},
    }
    s = snapshot_to_sample(state, player_id=7)
    assert s is not None
    assert s.player_id == 7
    assert s.source == "esp32-hub"
    assert abs(s.hr - 148.0) < 1e-6
    assert abs(s.rmssd - 42.0) < 1e-6
    assert abs(s.accel[2] - 1.0) < 1e-6          # 1 g
    assert abs(s.gyro[2] - 180.0) < 0.01         # rad/s -> deg/s
    assert s.gps == (30.1, 76.2)
    assert abs(s.t - 1_700_000_000.5) < 1e-6
    assert s.transport_delay_ms == 48.5
    assert s.sample_age_ms == 0.0

    obs = sample_to_observation(s, match_id="MATCH_001")
    assert obs["match_id"] == "MATCH_001"
    assert obs["global_player_id"] == "PLAYER_7"
    assert obs["source"] == "wearable"
    assert obs["timestamp"] == s.t
    assert obs["metrics"]["heart_rate_bpm"] == 148.0


def test_empty_offline_snapshot_is_ignored():
    assert snapshot_to_sample({"device": {"connected": False}}, player_id=7) is None


def test_invalid_vitals_are_not_forwarded_as_measurements():
    state = {
        "device": {"connected": True},
        "vitals": {
            "stable_15s": {"valid": False, "bpm": 172.0},
            "rolling": {"valid": False, "bpm": 170.0, "rmssd_ms": 30.0},
        },
        "imu": {"valid": False},
        "gps": {"fix": False},
    }
    sample = snapshot_to_sample(state, player_id=7)
    assert sample is not None
    assert sample.hr is None
    assert sample.rmssd is None


def test_low_quality_ecg_values_and_stale_imu_are_withheld():
    state = {
        "device": {"connected": True},
        "vitals": {
            "stable_15s": {
                "valid": True,
                "bpm": 160.0,
                "quality": 0.2,
            }
        },
        "imu": {
            "valid": True,
            "accel_body_mps2": [0.0, 0.0, 9.80665],
            "timestamp": {
                "host_unix_ns": 1_700_000_000_000_000_000,
                "clock_synced": True,
                "transport_delay_ms": 62.0,
            },
        },
        "server": {"host_unix_ns": 1_700_000_003_500_000_000},
    }
    sample = snapshot_to_sample(state, player_id=7)
    assert sample is not None
    assert sample.hr is None and sample.rmssd is None
    assert sample.accel is None
    assert sample.clock_synced is True
    assert sample.transport_delay_ms == 62.0
    assert sample.sample_age_ms == 3500.0


def test_raw_relay_envelope_becomes_sensor_packet():
    packet = relay_envelope_to_packet({
        "relay_seq": 42,
        "match_id": "trial-01",
        "player_id": 7,
        "device_boot_id": "boot-4",
        "source_seq": 18,
        "source_timestamp_ns": 1_700_000_000_500_000_000,
        "relay_received_ns": 1_700_000_000_510_000_000,
        "sample_type": "ecg",
        "payload": {"device_us": 900_000, "fs": 250, "v": [2048, 2051, 2300], "lead_off": False},
        "clock": {"valid": True, "method": "sntp_esp_timer_anchor"},
    })
    assert packet["t"] == "ecg"
    assert packet["v"] == [2048, 2051, 2300]
    assert packet["source_unix_ns"] == 1_700_000_000_500_000_000
    assert packet["relay_seq"] == 42


if __name__ == "__main__":
    test_snapshot_to_sample_converts_units_and_vitals()
    test_empty_offline_snapshot_is_ignored()
    print("hub_bridge tests passed")


def test_pulse_oximeter_packets_are_not_accepted():
    """The vest carries a chest ECG; optical PPG packets are not part of the protocol."""
    assert relay_envelope_to_packet({"sample_type": "ppg", "payload": {"red": 1, "ir": 2}}) is None
