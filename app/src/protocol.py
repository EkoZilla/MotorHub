"""Decoder for Motor Town native telemetry (MTTM) v1.0 / v1.1 / v1.2, plus a v1.2 encoder and a fake car
(simulate) that the tests and `motorhub --simulate` use: synthetic packets to test without the game, NOT real game data.

Layout follows MotorTownTelemetryProtocol.md (doc revision 3). Little-endian,
no padding. Offsets in comments are from byte 0 of the datagram.
"""
import argparse
import math
import socket
import struct
import time

MAGIC = b"MTTM"
HEADER = struct.Struct("<4sBBH")  # 0..7

# 8..152: v1.0 payload (145 bytes)
V10 = struct.Struct("<qIqI 3f 4f 3f 3f 3f 3f ff ii f ffff B I f")
V10_NAMES = (
    "timestamp_us", "frame_number", "vehicle_id", "vehicle_class_hash",
    "position_cm", "rotation_xyzw", "velocity_world_cm_s", "velocity_local_cm_s",
    "angular_velocity_local_rad_s", "acceleration_local_cm_s2",
    "engine_rpm", "engine_max_rpm", "current_gear", "max_forward_gear",
    "speed_kmh", "throttle", "brake", "clutch", "steering",
    "handbrake", "flags", "fuel_ratio",
)
V10_GROUPS = (1, 1, 1, 1, 3, 4, 3, 3, 3, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1)
assert len(V10_GROUPS) == len(V10_NAMES) and sum(V10_GROUPS) == 35
assert V10.size == 145, V10.size

# 153..292: v1.1 scalar block, then wheel_count at 292
V11A = struct.Struct("<I 9B 14f d 8f HHBB hh 3f q B")
V11A_NAMES = (
    "flags2", "autopilot_mode", "turn_signal", "transmission_type", "fuel_type",
    "mission_type", "weather", "destination_kind", "race_source", "num_reverse_gears",
    "coolant_temp_c", "engine_torque_nm", "engine_power_kw", "boost_bar",
    "engine_damage", "current_gear_ratio", "cruise_target_kmh",
    "speed_limiter_target_kmh", "autopilot_max_speed_kmh", "fuel_amount",
    "fuel_capacity", "fuel_rate_lph", "fuel_economy_kpl", "ev_power_ratio",
    "odometer_km", "road_speed_limit_kmh", "destination_distance_m",
    "gross_weight_kg", "cargo_weight_kg", "race_elapsed_s", "lap_time_s",
    "last_lap_s", "best_lap_s", "lap_number", "total_laps", "race_position",
    "num_racers", "section_index", "section_count", "time_of_day_h", "air_temp_c",
    "rain_strength", "money", "wheel_count",
)
assert V11A.size == 140, V11A.size

WHEEL = struct.Struct("<11f BB")  # 46 bytes
WHEEL_NAMES = (
    "angular_velocity_rad_s", "slip_ratio", "slip_angle_deg", "suspension_travel_m",
    "suspension_ratio", "tire_temp_c", "brake_temp_c", "vertical_load_n",
    "tire_damage", "local_forward_m", "local_right_m", "surface", "contact",
)
assert WHEEL.size == 46
WHEEL_SLOTS = 10
V11_TAIL = struct.Struct("<64s32s")  # 753 name, 817 key
V12 = struct.Struct("<ffB")  # 849..857

MIN_PAYLOAD = 145


class DecodeError(ValueError):
    pass


def _text(b: bytes) -> str:
    return b.split(b"\0", 1)[0].decode("utf-8", "replace")


def decode(data: bytes) -> dict:
    if len(data) < HEADER.size:
        raise DecodeError("datagram shorter than header")
    magic, major, minor, payload_size = HEADER.unpack_from(data, 0)
    if magic != MAGIC:
        raise DecodeError("bad magic (Forza-compatible output selected?)")
    if major != 1:
        raise DecodeError(f"unsupported major version {major}")
    if payload_size < MIN_PAYLOAD or len(data) != 8 + payload_size:
        raise DecodeError(f"length mismatch: payload_size={payload_size} len={len(data)}")

    out = {"version": (major, minor)}
    vals = V10.unpack_from(data, 8)
    i = 0
    for name, n in zip(V10_NAMES, V10_GROUPS):
        if n == 1:
            out[name] = vals[i]
        else:
            out[name] = vals[i:i + n]
        i += n

    if payload_size >= 841:
        v = V11A.unpack_from(data, 153)
        out.update(zip(V11A_NAMES, v))
        wheels = []
        count = min(out["wheel_count"], WHEEL_SLOTS)
        for n in range(count):
            w = WHEEL.unpack_from(data, 293 + 46 * n)
            wheels.append(dict(zip(WHEEL_NAMES, w)))
        out["wheels"] = wheels
        name, key = V11_TAIL.unpack_from(data, 753)
        out["vehicle_name_en"] = _text(name)
        out["vehicle_key"] = _text(key)
    if payload_size >= 850:
        a, b, c = V12.unpack_from(data, 849)
        out["combination_gross_weight_kg"] = a
        out["trailers_cargo_weight_kg"] = b
        out["trailer_count"] = c
    if not _finite(out):
        raise DecodeError("non-finite float in packet")
    return out


def _finite(v) -> bool:
    if isinstance(v, float):
        return math.isfinite(v)
    if isinstance(v, dict):
        return all(_finite(x) for x in v.values())
    if isinstance(v, (list, tuple)):
        return all(_finite(x) for x in v)
    return True


# ---- encoder, used only by tests / the simulator --------------------------------

def encode_v12(p: dict) -> bytes:
    """Build a v1.2 datagram from a dict shaped like decode() output."""
    core = []
    for name, n in zip(V10_NAMES, V10_GROUPS):
        v = p[name]
        core.extend(v if n > 1 else [v])
    body = V10.pack(*core)
    body += V11A.pack(*[p[n] for n in V11A_NAMES])
    wb = b""
    for n in range(WHEEL_SLOTS):
        if n < len(p["wheels"]):
            wb += WHEEL.pack(*[p["wheels"][n][k] for k in WHEEL_NAMES])
        else:
            wb += b"\0" * 46
    body += wb
    body += V11_TAIL.pack(p["vehicle_name_en"].encode(), p["vehicle_key"].encode())
    body += V12.pack(p["combination_gross_weight_kg"], p["trailers_cargo_weight_kg"],
                     p["trailer_count"])
    return HEADER.pack(MAGIC, 1, 2, len(body)) + body


# ---- human-readable names for enums and flag bits (doc tables) --------------------

FLAGS = {0x01: "paused", 0x02: "vehicle_present", 0x04: "reverse", 0x08: "headlights",
         0x10: "abs_active", 0x20: "tc_active", 0x40: "cruise_active"}
FLAGS2 = {
    0x00001: "autopilot_selected", 0x00002: "ai_driving", 0x00004: "engine_overheated",
    0x00008: "ignition_on", 0x00010: "rev_limiter", 0x00020: "shifting",
    0x00040: "auto_shift", 0x00080: "high_beam", 0x00100: "brake_lights", 0x00200: "horn",
    0x00400: "parking_brake", 0x00800: "wrong_way", 0x01000: "speed_limiter",
    0x02000: "trailer_attached", 0x04000: "in_event_race", 0x08000: "race_finished",
    0x10000: "disqualified", 0x20000: "is_police", 0x40000: "is_suspect",
}
ENUMS = {
    "autopilot_mode": ["off", "cruise control", "autopilot"],
    "turn_signal": ["off", "left", "right", "hazard"],
    "transmission_type": ["standard", "Eaton Fuller 18-speed", "Eaton Fuller 13-speed", "CVT"],
    "fuel_type": ["none", "gasoline", "diesel", "electric", "water"],
    "mission_type": ["none", "time attack", "autocross", "delivery", "race", "police"],
    "weather": ["sunny", "rain", "fog"],
    "destination_kind": ["none", "quest", "cargo", "mail", "passenger", "bus stop", "towing",
                         "police/getaway", "fire", "escort", "event", "custom marker"],
    "race_source": ["none", "event race", "time attack", "autocross"],
}
SURFACES = ["default", "grass", "dirt", "vehicle", "metal", "asphalt", "wood", "snow",
            "rubber", "plastic", "sand", "mud", "water"]


def enum_name(field, v):
    names = SURFACES if field == "surface" else ENUMS.get(field, [])
    return names[v] if 0 <= v < len(names) else ("unknown" if v == 255 else f"new value {v}")


def flag_names(value, table):
    return [n for m, n in table.items() if value & m]


# ---- fake car: synthetic packets for tests and motorhub --simulate ----

def make_packet(t, frame, rear_slip=1.0, layout="car", lap_period=20.0, vehicle=None):
    ph = (t % lap_period) / lap_period
    corner = math.sin(ph * 2 * math.pi * 3) > 0.2       # three "corners" per lap
    spd = 90 + 40 * math.sin(ph * 2 * math.pi * 3 + 1)
    gear = 1 + int(spd // 30)
    rpm = 2000 + (spd % 30) / 30 * 5500
    lat = 7.0 if corner else 0.3                          # m/s^2
    slowing = -math.cos(ph * 2 * math.pi * 3 + 1)         # > 0 while speed is falling: brake into corners
    thr, brk = (0.0, round(min(1.0, slowing), 2)) if slowing > 0.6 else (0.3 if corner else 1.0, 0.0)
    wheels = []
    for fwd, right in LAYOUTS[layout][1]:
        front = fwd > 0
        wheels.append({
            "angular_velocity_rad_s": spd / 3.6 / 0.33,
            "slip_ratio": 0.02 + (0.4 if (rpm > 7300 and not front) else 0),
            "slip_angle_deg": (3.0 if front else 3.0 * rear_slip) if corner else 0.3,
            "suspension_travel_m": 0.02, "suspension_ratio": 0.5 + (0.2 if corner and right > 0 else 0),
            "tire_temp_c": 70 + (12 if corner else 0) + (5 if right > 0 else 0),
            "brake_temp_c": 150 + (250 if corner and front else 0) + 40 * fwd, "vertical_load_n": 4000 + (800 if front else 0),
            "tire_damage": 0.0, "local_forward_m": fwd, "local_right_m": right,
            "surface": 5, "contact": 1})
    lap_no = 1 + int(t // lap_period)
    ang = ph * 2 * math.pi                                # loop shape for the track map
    rad = 30000 * (1 + 0.25 * math.sin(3 * ang))          # cm
    pos = (rad * math.cos(ang), rad * math.sin(ang) * 0.7, 0.0)
    yaw = ang + math.pi / 2
    quat = (0.0, 0.0, math.sin(yaw / 2), math.cos(yaw / 2))
    p = {
        "timestamp_us": int(t * 1e6), "frame_number": frame, "vehicle_id": 7,
        "vehicle_class_hash": 123456, "position_cm": pos,
        "rotation_xyzw": quat, "velocity_world_cm_s": (spd / 3.6 * 100, 0, 0),
        "velocity_local_cm_s": (spd / 3.6 * 100, 0, 0), "angular_velocity_local_rad_s": (0, 0, 0.3 if corner else 0),
        "acceleration_local_cm_s2": (150.0, lat * 100, 0.0),
        "engine_rpm": rpm, "engine_max_rpm": 8000.0, "current_gear": gear, "max_forward_gear": 6,
        "speed_kmh": spd, "throttle": thr, "brake": brk, "clutch": 0.0,
        "steering": 0.5 if corner else 0.0, "handbrake": 0, "flags": 0x02,
        "fuel_ratio": 0.8,
        "flags2": 0x08 | (0x10 if rpm > 7800 else 0), "autopilot_mode": 0, "turn_signal": 0,
        "transmission_type": 0, "fuel_type": 1, "mission_type": 4, "weather": 0,
        "destination_kind": 0, "race_source": 1, "num_reverse_gears": 1,
        "coolant_temp_c": 88.0, "engine_torque_nm": 300 - abs(rpm - 5500) / 20,
        "engine_power_kw": (300 - abs(rpm - 5500) / 20) * rpm / 9549, "boost_bar": 0.0,
        "engine_damage": 0.0, "current_gear_ratio": 2.0, "cruise_target_kmh": 0.0,
        "speed_limiter_target_kmh": 0.0, "autopilot_max_speed_kmh": 0.0, "fuel_amount": 40.0,
        "fuel_capacity": 50.0, "fuel_rate_lph": 18.0, "fuel_economy_kpl": 5.0, "ev_power_ratio": 0.0,
        "odometer_km": 1234.5, "road_speed_limit_kmh": 0.0, "destination_distance_m": -1.0,
        "gross_weight_kg": 1500.0, "cargo_weight_kg": 0.0, "race_elapsed_s": t,
        "lap_time_s": t % lap_period, "last_lap_s": lap_period if t >= lap_period else 0.0,
        "best_lap_s": lap_period if t >= lap_period else 0.0, "lap_number": lap_no, "total_laps": 5,
        "race_position": 1, "num_racers": 1, "section_index": -1, "section_count": 0,
        "time_of_day_h": 12.0, "air_temp_c": 20.0, "rain_strength": 0.0, "money": 1000,
        "wheel_count": len(wheels), "wheels": wheels, "vehicle_name_en": vehicle or LAYOUTS[layout][0],
        "vehicle_key": vehicle.replace(" ", "_") if vehicle else "sim_coupe" if layout == "car" else "sim_" + layout,
        "combination_gross_weight_kg": 1500.0, "trailers_cargo_weight_kg": 0.0, "trailer_count": 1 if layout == "semi" else 0,
    }
    return encode_v12(p)


DUAL = lambda f: ((f, -1.1), (f, -0.8), (f, 0.8), (f, 1.1))
LAYOUTS = {  # name, wheel (forward m, right m)
    "car": ("Sim Coupe", ((1.4, -0.8), (1.4, 0.8), (-1.3, -0.8), (-1.3, 0.8))),
    "truck": ("Sim Box Truck", ((2.2, -1.0), (2.2, 1.0)) + DUAL(-2.0)),
    "semi": ("Sim Semi", ((2.6, -1.0), (2.6, 1.0)) + DUAL(-1.6) + DUAL(-2.9)),
}


def simulate():
    """motorhub --simulate [--port 33330 --seconds 30 --rear-slip 1.0 --layout car|truck|semi --vehicle NAME]"""
    ap = argparse.ArgumentParser(prog="motorhub --simulate")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=33330)
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--rear-slip", type=float, default=1.0)
    ap.add_argument("--layout", choices=LAYOUTS, default="car", help="car 4, truck 6, semi 10 wheels")
    ap.add_argument("--vehicle", help="vehicle name to send, e.g. a real game name like Fortem (default: Sim ...)")
    a = ap.parse_args()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    t0 = time.monotonic()
    n = 0
    while (t := time.monotonic() - t0) < a.seconds:
        s.sendto(make_packet(t, n, a.rear_slip, a.layout, vehicle=a.vehicle), (a.host, a.port))
        n += 1
        time.sleep(1 / 60)

