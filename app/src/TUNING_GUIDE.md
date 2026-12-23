# Motor Town tuning guide

Used by the `advise` MCP tool. These are general vehicle-dynamics rules mapped to Motor Town part
types. They are starting points: confirm every change with an A/B run (same route, same driving). Edit this file freely when running from source; `advise` reads it every call (the built app carries its own copy).

## Reading the telemetry (every goal)

| Symptom in `analyze` | Likely cause | Try |
|---|---|---|
| `handling.tendency_heuristic` oversteer-ish (rear slides more) | rear too stiff vs front, too much rear grip loss | softer rear AntiRollBar / Suspension_Spring, or stiffer front; LSD with less lock |
| understeer-ish (front slides more) | front too stiff, front tires overloaded | softer front AntiRollBar / spring, stiffer rear; more front tire |
| `wheels.per_wheel.*.bottomed_pct` > 2 | springs too soft or car too low for the road | stiffer Suspension_Spring or raise Suspension_RideHeight |
| `topped_out_pct` high, `off_ground_pct` high | springs too stiff / rebound too high for bumps | softer springs, lower ReboundDampingRate |
| `load_n.stdev` high on one axle | axle bouncing | more damping (Suspension_Damper) on that axle |
| `braking.lockup_pct_of_hard_braking` high, rear slip > front | brake bias too far rear | BrakeBalance toward front (higher F number) |
| lockups on the front | bias too far front or too much brake power | BrakeBalance toward rear, or lower BrakePower |
| `brake_temp_max_c` near BrakePad FadeTemperature | brakes fading | pad with higher FadeTemperature / CoolingMultiplier |
| `wheelspin_pct_of_hard_throttle` high | too much torque for grip | better Tire, LSD, longer FinalDriveRatio (lower number) |
| `engine.rev_limiter_pct` high and in top gear | gearing too short | lower FinalDriveRatio number (taller) |
| top gear never used, slow acceleration | gearing too tall | higher FinalDriveRatio number |
| `engine.upshifts.avg_rpm_pct_of_max` far below peak-power rpm | shifting early (driver or auto) | shift later; or gearing to keep rpm near peak power |
| `engine.coolant_c.max` > ~105 or `overheated_pct` > 0 | cooling | bigger CoolantRadiator; turbo raises heat (HeatingMultiplier) |
| `engine_damage_max` rising | overheating / over-revving | cooling, shift earlier |

FinalDriveRatio: higher number = shorter gearing = more acceleration and pulling force, lower top speed.
BrakeBalance: F number = front brake % of stock (F70 = front ×0.7, rear ×1.3: rear-biased; F130 = front-biased).
Ride height: RideHeight_-10 … RideHeight_+10 cm. Springs Spring50 … Spring500, dampers DamperXXX_YYY (bump %, rebound %).

## race

Track: lap time, grip, consistency.
- Tire: PerformanceTire (KM2) for grip; Sideway only for drifting.
- Springs/dampers: stiffer (200–400 %), dampers roughly matching springs; keep bottoming under ~2 %.
- AntiRollBar: stiffer for less body roll; balance front/rear with the oversteer/understeer rows above.
- Ride height: lower (negative) for a lower centre of gravity, but not into bottoming.
- LSD: 1.5-way clutch pack (racing); 1-way if it pushes wide on corner exit.
- Brakes: more BrakePower, pads with high FadeTemperature, bias set so neither axle locks first.
- Gearing: final drive so top gear just reaches the rev limiter at the end of the longest straight.
- Aero: spoiler/wing (negative AeroLift) adds rear grip at speed, costs drag (AirDragMultiplier).
- Engine/turbo: most power the car accepts; watch coolant.

## street

Everyday driving, comfort, fuel, mixed roads.
- Springs 100–150 %, dampers to match; ride height stock or slightly lower.
- Tire: BasicTire or PerformanceTire; high profile (65) rides softer than low profile (45).
- LSD: 1-way clutch pack ("Street & Racing") or open.
- Gearing: taller final drive (lower number) for low rpm cruising and fuel economy.
- Engine: enough power to keep up; bigger engines raise fuel use (check `fuel_lph_avg_moving`).
- Brakes: stock-ish power, balance so the rear never locks first.

## offroad

Dirt, grass, mud, sand, jumps (`surface` in wheels, airborne %).
- Tire: Offroad.
- Springs soft (80–120 %) for wheel travel; dampers moderate so it doesn't bounce.
- Ride height: raised (positive RideHeight) for clearance; check bottoming % on rough sections.
- AntiRollBar: soft (or weakest) so wheels stay on the ground (`off_ground_pct`).
- LSD: Lockable ("For Offroad").
- Gearing: shorter final drive (higher number) for low-speed torque and climbing.
- Bullbar/winch for recovery if the vehicle takes them.

## trucking

Hauling cargo in the vehicle itself or on a semi (deliveries, long distance).
- Watch `mass_kg_avg` / telemetry `combination_gross_weight_kg`: settings that work empty may bottom loaded.
- Tire: high-load (HeavyDuty_Load1 / KMH2) for heavy cargo.
- Springs: stiffer for the loaded weight; check bottoming % with a full load, not empty.
- Engine: the highest-HP heavy/medium-duty engine for the class; torque matters more than top rpm.
- Transmission: 13 or 18 speed (Eaton Fuller) on heavy trucks keeps rpm in the band on hills.
- Gearing: shorter final drive (higher number) if it can't hold speed uphill loaded; taller if it sits at the limiter on flat roads.
- Brakes: more BrakePower; heavy loads overheat brakes on descents (brake temps); use engine braking.
- Cooling: radiator upgrade if coolant climbs on long climbs; turbo (HeavyDuty Stage 1) adds torque and heat.

## towing

Pulling trailers / towing other vehicles (`trailer_count`, `combination_gross_weight_kg`).
- Same as trucking, plus: the tow vehicle needs rear spring/damper stiffness for the hitch load.
- Gearing: shorter final drive (higher number) for starting and climbing with the trailer.
- Brakes: much more BrakePower; brake balance slightly toward the front of the tow vehicle; watch brake temperature.
- Stability: if the trailer sways, slow down and stiffen the rear; a softer rear ARB can reduce snap oversteer when loaded.
- Cooling: radiator upgrade; towing at high load heats the engine fast.
- Lockable LSD helps pulling on loose surfaces.
