"""Send synthetic Motor Town v1.2 packets (a fake car doing laps) so you can test the
connector without the game. These are NOT real game data.

    python simulate.py --port 33330 --seconds 30 [--rear-slip 1.0]
"""
import argparse
import math
import socket
import time

import protocol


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
        "steering": 0.5 if corner else 0.0, "handbrake": 0, "flags": 0x02 | 0x20 * 0,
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
    return protocol.encode_v12(p)


DUAL = lambda f: ((f, -1.1), (f, -0.8), (f, 0.8), (f, 1.1))
LAYOUTS = {  # name, wheel (forward m, right m)
    "car": ("Sim Coupe", ((1.4, -0.8), (1.4, 0.8), (-1.3, -0.8), (-1.3, 0.8))),
    "truck": ("Sim Box Truck", ((2.2, -1.0), (2.2, 1.0)) + DUAL(-2.0)),
    "semi": ("Sim Semi", ((2.6, -1.0), (2.6, 1.0)) + DUAL(-1.6) + DUAL(-2.9)),
}


def main():
    ap = argparse.ArgumentParser()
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


if __name__ == "__main__":
    main()
