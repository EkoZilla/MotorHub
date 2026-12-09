//! MotorHub HUD: the overlay over the game as a native window (no web view).
//! Reads the running MotorHub app (http://127.0.0.1:8765/api/live, 10 times a second) and draws the same Strip HUD as
//! app/src/overlay.html. One window for its whole life: Lock only switches click-through on and off, so it never moves,
//! shrinks or takes the focus. Prototype: run it next to MotorHub (`motorhub-hud`, `--glow` for the OpenGL renderer,
//! `--port N` for another dashboard port).
#![cfg_attr(all(windows, not(debug_assertions)), windows_subsystem = "windows")]

use eframe::egui::{
    self, Align2, Color32, FontFamily, FontId, Mesh, Pos2, Rect, Sense, Shape, Stroke, StrokeKind, Vec2, ViewportCommand,
    pos2, vec2,
};
use serde_json::Value;
use std::io::Write;
use std::str::FromStr;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

const TITLE: &str = "MotorHub HUD";
// the pieces of the HUD, by the ids the app keeps in settings.json overlay_hide (same as overlay.html)
const PIECES: [(&str, &str); 7] = [("tires", "Tires"), ("fuelg", "Fuel"), ("lampsL", "ABS, TC, P, LIM"), ("mid", "Speed and gear"),
                                   ("laps", "Lap times"), ("lampsR", "Hot, shift"), ("boostg", "Boost")];
// tried in order: Ctrl+Shift+O is the app's own, the others for when another program has it
const HOTKEYS: [(&str, &str); 3] = [("ctrl+shift+KeyO", "Ctrl+Shift+O"), ("ctrl+alt+KeyO", "Ctrl+Alt+O"), ("ctrl+shift+F10", "Ctrl+Shift+F10")];

const TXT: Color32 = Color32::from_rgb(0xf2, 0xf5, 0xfb);
const WARN: Color32 = Color32::from_rgb(0xff, 0xb0, 0x20);
const BAD: Color32 = Color32::from_rgb(0xff, 0x45, 0x45);
const RPM: Color32 = Color32::from_rgb(0xfa, 0xcc, 0x15);
const BEST: Color32 = Color32::from_rgb(0xc0, 0x84, 0xfc);
fn dim() -> Color32 { Color32::from_rgba_unmultiplied(225, 232, 245, 140) }
fn off() -> Color32 { Color32::from_rgba_unmultiplied(225, 232, 245, 56) }
fn glass(a: f32) -> Color32 { Color32::from_rgba_unmultiplied(6, 9, 16, (a * 255.0) as u8) }

fn log(msg: &str) {
    eprintln!("{msg}");
    let dir = std::env::current_exe().ok().and_then(|p| p.parent().map(|d| d.to_path_buf())).unwrap_or_default();
    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(dir.join("motorhub-hud.log")) {
        let _ = writeln!(f, "{msg}");
    }
}

// ---------- data: polled from the app in a thread ----------

#[derive(Default)]
struct Shared {
    snap: Option<Value>,   // /api/live snap, None while the game sends nothing
    app_up: bool,          // the MotorHub app answered
    hide: Vec<String>,     // pieces switched off (the app's settings)
}

fn poller(shared: Arc<Mutex<Shared>>, ctx: egui::Context, base: String) {
    let agent: ureq::Agent = ureq::Agent::config_builder().timeout_global(Some(Duration::from_millis(800))).build().into();
    let get = |path: &str| -> Option<Value> {
        let mut r = agent.get(format!("{base}{path}")).call().ok()?;
        serde_json::from_str(&r.body_mut().read_to_string().ok()?).ok()
    };
    for n in 0u64.. {
        let live = get("/api/live");
        let hide = if n % 10 == 0 { get("/api/app") } else { None };
        {
            let mut s = shared.lock().unwrap();
            s.app_up = live.is_some();
            s.snap = live.and_then(|v| v.get("snap").cloned()).filter(|s| s.get("error").is_none() && !s.is_null());
            if let Some(h) = hide.as_ref().and_then(|a| a.pointer("/overlay/hide")).and_then(|h| h.as_array()) {
                s.hide = h.iter().filter_map(|x| x.as_str().map(String::from)).collect();
            }
        }
        ctx.request_repaint();
        std::thread::sleep(Duration::from_millis(100));
    }
}

fn post_hide(base: String, hide: Vec<String>) {
    std::thread::spawn(move || {
        let body = serde_json::json!({"do": "overlay", "cmd": "hide", "hide": hide}).to_string();
        let _ = ureq::post(format!("{base}/api/app")).header("Content-Type", "application/json").send(body);
    });
}

fn num(v: &Value, path: &str) -> Option<f64> { v.pointer(path).and_then(|x| x.as_f64()) }
fn flag(v: &Value, path: &str) -> bool { v.pointer(path).and_then(|x| x.as_bool()).unwrap_or(false) }
fn lap(s: Option<f64>) -> String {
    match s {
        Some(s) if s > 0.0 => format!("{}:{:04.1}", (s / 60.0).floor() as i64, s % 60.0),
        _ => "-".into(),
    }
}

// tires.js: light blue cold, blue cool, yellow medium, orange warm, red hot (40 to 130 °C); off-road mostly brown
const TIRE: [[f32; 4]; 6] = [[0.0, 134.0, 187.0, 216.0], [0.2, 11.0, 123.0, 193.0], [0.4, 237.0, 196.0, 19.0], [0.58, 237.0, 196.0, 19.0],
                             [0.78, 244.0, 120.0, 79.0], [1.0, 216.0, 96.0, 101.0]];
fn tire_col(c: f64, surface: i64) -> Color32 {
    let f = (((c - 40.0) / 90.0).clamp(0.0, 1.0)) as f32;
    let j = TIRE.iter().position(|r| r[0] >= f).unwrap_or(5).max(1);
    let (a, b) = (TIRE[j - 1], TIRE[j]);
    let m = (f - a[0]) / (b[0] - a[0]);
    let offroad = [1, 2, 10, 11].contains(&surface);
    let ch = |i: usize, brown: f32| {
        let v = a[i] + (b[i] - a[i]) * m;
        (if offroad { v * 0.35 + brown * 0.65 } else { v }).round() as u8
    };
    Color32::from_rgb(ch(1, 110.0), ch(2, 72.0), ch(3, 38.0))
}

// ---------- drawing: everything in units of u (the page's rem: the window height / 7) ----------

struct Draw<'a> {
    p: &'a egui::Painter,
    u: f32,
}

impl Draw<'_> {
    fn mono(&self, size: f32) -> FontId { FontId::new(size * self.u, FontFamily::Monospace) }
    fn prop(&self, size: f32) -> FontId { FontId::new(size * self.u, FontFamily::Proportional) }
    fn width(&self, s: &str, font: FontId) -> f32 { self.p.layout_no_wrap(s.to_string(), font, TXT).size().x }

    /// text with a thin black edge, readable over bright scenery (the page's text-shadow)
    fn text(&self, pos: Pos2, anchor: Align2, s: &str, font: FontId, col: Color32) -> Rect {
        let g = self.p.layout_no_wrap(s.to_string(), font, col);
        let r = anchor.anchor_size(pos, g.size());
        let e = (self.u * 0.035).max(1.0);
        let edge = Color32::from_rgba_unmultiplied(0, 0, 0, (col.a() as f32 * 0.85) as u8);
        for (dx, dy) in [(-e, 0.0), (e, 0.0), (0.0, -e), (0.0, e), (-e, -e), (e, e), (-e, e), (e, -e)] {
            self.p.galley_with_override_text_color(r.min + vec2(dx, dy), g.clone(), edge);
        }
        self.p.galley(r.min, g, col);
        r
    }

    /// a horizontal gradient through (x, colour) stops, top to bottom of `y`
    fn hgrad(&self, y: (f32, f32), stops: &[(f32, Color32)]) {
        let mut m = Mesh::default();
        for (i, &(x, c)) in stops.iter().enumerate() {
            m.colored_vertex(pos2(x, y.0), c);
            m.colored_vertex(pos2(x, y.1), c);
            if i > 0 {
                let k = (i as u32) * 2;
                m.add_triangle(k - 2, k - 1, k);
                m.add_triangle(k - 1, k, k + 1);
            }
        }
        self.p.add(Shape::mesh(m));
    }

    /// a semicircle gauge (fuel, boost): f of it filled from the left, the number inside, a label under it
    fn arc(&self, x: f32, cy: f32, f: f32, col: Color32, value: &str, label: &str) {
        let u = self.u;
        let (c, r, w) = (pos2(x + 1.6 * u, cy + 0.36 * u), 1.28 * u, 0.32 * u);
        let pts = |a: f32, b: f32| -> Vec<Pos2> {
            (0..=40).map(|i| { let t = std::f32::consts::PI * (1.0 - (a + (b - a) * i as f32 / 40.0)); c + vec2(t.cos(), -t.sin()) * r }).collect()
        };
        let line = |pts: Vec<Pos2>, col: Color32| {
            self.p.circle_filled(pts[0], w / 2.0, col);
            self.p.circle_filled(*pts.last().unwrap(), w / 2.0, col);
            self.p.add(Shape::line(pts, Stroke::new(w, col)));
        };
        line(pts(0.0, 1.0), off());
        if f > 0.005 { line(pts(0.0, f.min(1.0)), col); }
        self.text(pos2(x + 1.6 * u, c.y - 0.34 * u), Align2::CENTER_CENTER, value, self.mono(0.62), TXT);
        self.text(pos2(x + 1.6 * u, c.y + 0.35 * u), Align2::CENTER_TOP, label, self.mono(0.45), dim());
    }

    /// a lamp pill: dim outline when off, filled when on
    fn pill(&self, rect: Rect, s: &str, on: bool, red: bool) {
        let u = self.u;
        let fill = if red { BAD } else { WARN };
        if on { self.p.rect_filled(rect, rect.height() / 2.0, fill); }
        self.p.rect_stroke(rect, rect.height() / 2.0, Stroke::new(1.5, if on { fill } else { off() }), StrokeKind::Inside);
        let col = if on { Color32::from_rgb(0x0a, 0x0d, 0x14) } else { off() };
        self.p.text(rect.center(), Align2::CENTER_CENTER, s, FontId::new(0.42 * u, FontFamily::Monospace), col);
    }
}

// sizes of the pieces in u, as in overlay.html
fn piece_size(id: &str) -> Vec2 {
    match id {
        "tires" => vec2(3.3, 3.55),
        "fuelg" | "boostg" => vec2(3.2, 2.6),
        "lampsL" => vec2(3.0, 1.7),
        "mid" => vec2(13.0, 4.2),
        "laps" => vec2(3.6, 1.9),
        "lampsR" => vec2(3.5, 0.75),
        _ => vec2(0.0, 0.0),
    }
}

fn draw_hud(d: &Draw, area: Rect, snap: Option<&Value>, app_up: bool, hide: &[String]) {
    let u = d.u;
    let shown: Vec<&str> = PIECES.iter().map(|p| p.0).filter(|id| !hide.iter().any(|h| h == id)).collect();
    let msg = if !app_up { Some("MotorHub isn't running: start it, then this shows the game") }
              else if snap.is_none() { Some("Waiting for the game\u{2026}") }
              else if shown.is_empty() { Some("Nothing picked: unlock the overlay and open Pieces.") } else { None };
    let (w, h) = match msg {
        Some(m) => (d.width(m, d.prop(0.6)), 0.8),
        None => {
            let w: f32 = shown.iter().map(|id| piece_size(id).x).sum::<f32>() + 1.4 * (shown.len() as f32 - 1.0);
            let h = shown.iter().map(|id| piece_size(id).y).fold(0.0, f32::max);
            (w * u, h)
        }
    };
    // the band: dark in the middle, fading out to both ends, a faint line on top
    let band_h = (h + 0.65) * u;
    let (x0, x1) = (area.center().x - w / 2.0 - 3.0 * u, area.center().x + w / 2.0 + 3.0 * u);
    let (y0, y1) = (area.center().y - band_h / 2.0, area.center().y + band_h / 2.0);
    d.hgrad((y0, y1), &[(x0, glass(0.0)), (x0 + 3.0 * u, glass(0.62)), ((x0 + x1) / 2.0, glass(0.72)), (x1 - 3.0 * u, glass(0.62)), (x1, glass(0.0))]);
    let line = Color32::from_rgba_unmultiplied(255, 255, 255, 71);
    let bw = x1 - x0;
    d.hgrad((y0, y0 + 1.0), &[(x0, Color32::TRANSPARENT), (x0 + bw * 0.2, line), (x1 - bw * 0.2, line), (x1, Color32::TRANSPARENT)]);
    if let Some(m) = msg {
        d.text(area.center(), Align2::CENTER_CENTER, m, d.prop(0.6), dim());
        return;
    }
    let s = snap.unwrap();
    let cy = area.center().y;
    let f = match (num(s, "/rpm"), num(s, "/max_rpm")) { (Some(r), Some(m)) if m > 0.0 => (r / m) as f32, _ => 0.0 };
    let mut x = area.center().x - w / 2.0;
    for id in shown {
        let sz = piece_size(id) * u;
        let top = cy - sz.y / 2.0;
        match id {
            "tires" => {
                // the car seen from above: a faint outline between the wheels, four blocks, tread left beside them
                let (tw, th, gap) = (1.05 * u, 1.6 * u, 1.2 * u);
                let body = Rect::from_center_size(pos2(x + sz.x / 2.0, cy), vec2(0.5 * u, sz.y * 0.7));
                d.p.rect_stroke(body, 0.25 * u, Stroke::new(1.0, off()), StrokeKind::Inside);
                let wheels: Vec<&Value> = s.get("wheels").and_then(|w| w.as_object()).map(|o| o.values().take(4).collect()).unwrap_or_default();
                for (i, t) in wheels.iter().enumerate() {
                    let (col, row) = ((i % 2) as f32, (i / 2) as f32);
                    let r = Rect::from_min_size(pos2(x + col * (tw + gap), top + row * (th + 0.35 * u)), vec2(tw, th));
                    let c = tire_col(t.get("tire_c").and_then(|v| v.as_f64()).unwrap_or(0.0), t.get("surface").and_then(|v| v.as_i64()).unwrap_or(0));
                    d.p.rect_filled(r, 0.3 * u, c);
                    // a soft sheen over the heat colour: lighter on top, a touch darker at the bottom
                    let sheen = Rect::from_min_max(r.min + vec2(0.0, 0.0), pos2(r.max.x, r.min.y + th * 0.45));
                    d.p.rect_filled(sheen.shrink2(vec2(0.0, 0.0)), egui::CornerRadius { nw: (0.3 * u) as u8, ne: (0.3 * u) as u8, sw: 0, se: 0 },
                                    Color32::from_rgba_unmultiplied(255, 255, 255, 40));
                    d.p.rect_stroke(r, 0.3 * u, Stroke::new(1.0, Color32::from_rgba_unmultiplied(255, 255, 255, 38)), StrokeKind::Inside);
                    let tread = format!("{}", (100.0 * (1.0 - t.get("tire_dmg").and_then(|v| v.as_f64()).unwrap_or(0.0))).round());
                    let (lx, anchor) = if col == 0.0 { (r.min.x - 0.2 * u, Align2::RIGHT_CENTER) } else { (r.max.x + 0.2 * u, Align2::LEFT_CENTER) };
                    d.text(pos2(lx, r.center().y), anchor, &tread, d.mono(0.42), dim());
                }
            }
            "fuelg" => {
                let (fuel, cap) = (num(s, "/fuel_l"), num(s, "/fuel_cap_l").unwrap_or(0.0));
                let ff = if cap > 0.0 { (fuel.unwrap_or(0.0) / cap) as f32 } else { 0.0 };
                let col = if cap > 0.0 && ff < 0.12 { BAD } else { TXT };
                d.arc(x, top + 0.9 * u, ff, col, &fuel.map(|v| format!("{}", v.round())).unwrap_or("-".into()), "FUEL L");
            }
            "boostg" => {
                let b = num(s, "/boost_bar");
                d.arc(x, top + 0.9 * u, b.unwrap_or(0.0) as f32 / 2.0, TXT, &b.map(|v| format!("{v:.1}")).unwrap_or("-".into()), "BOOST BAR");
            }
            "lampsL" => {
                let lamps = [("ABS", "/aids/abs", false), ("TC", "/aids/tc", false), ("P", "/aids/handbrake", true), ("LIM", "/aids/limiter", false)];
                for (i, (name, path, red)) in lamps.iter().enumerate() {
                    let (col, row) = ((i % 2) as f32, (i / 2) as f32);
                    let r = Rect::from_min_size(pos2(x + col * 1.65 * u, top + row * 1.0 * u), vec2(1.35 * u, 0.7 * u));
                    d.pill(r, name, flag(s, path), *red);
                }
            }
            "lampsR" => {
                d.pill(Rect::from_min_size(pos2(x, top), vec2(1.35 * u, 0.7 * u)), "HOT", flag(s, "/aids/overheat"), true);
                d.pill(Rect::from_min_size(pos2(x + 1.65 * u, top), vec2(1.85 * u, 0.7 * u)), "SHIFT", f > 0.95, false);
            }
            "mid" => {
                // rev bar on top, speed | gear in the middle, km/h and rpm under them
                let inner = Rect::from_min_size(pos2(x + u, top), vec2(11.0 * u, sz.y));
                let rev = Rect::from_min_size(inner.min, vec2(inner.width(), 0.22 * u));
                d.p.rect_filled(rev, 0.1 * u, off());
                let rc = if f > 0.95 { BAD } else if f > 0.8 { RPM } else { TXT };
                d.p.rect_filled(Rect::from_min_size(rev.min, vec2(rev.width() * f.clamp(0.0, 1.0), rev.height())), 0.1 * u, rc);
                let midy = rev.max.y + 0.25 * u + 1.5 * u;
                let sep_x = inner.center().x - 0.4 * u;
                let spd = num(s, "/speed_kmh").map(|v| format!("{}", v.round())).unwrap_or("0".into());
                d.text(pos2(sep_x - 0.8 * u, midy), Align2::RIGHT_CENTER, &spd, d.prop(2.5), TXT);
                d.p.rect_filled(Rect::from_center_size(pos2(sep_x, midy), vec2(2.0, 2.4 * u)), 0.0, TXT.gamma_multiply(0.8));
                let g = num(s, "/gear").unwrap_or(0.0) as i64;
                let gear = if g < 0 { "R".to_string() } else if g == 0 { "N".to_string() } else { g.to_string() };
                let gc = if f > 0.95 { BAD } else { TXT };
                for dx in [0.0, 0.035 * u] {   // a bolder gear, the default font has no bold weight
                    d.text(pos2(sep_x + 0.8 * u + dx, midy), Align2::LEFT_CENTER, &gear, d.prop(3.0), gc);
                }
                let uy = midy + 1.5 * u + 0.25 * u;
                let rpm = format!("{} rpm", num(s, "/rpm").unwrap_or(0.0).round());
                d.text(pos2(sep_x - 1.2 * u, uy), Align2::RIGHT_TOP, "km/h", d.mono(0.45), dim());
                d.text(pos2(sep_x + 1.2 * u, uy), Align2::LEFT_TOP, &rpm, d.mono(0.45), dim());
            }
            "laps" => {
                let rows = [("LAP", lap(num(s, "/race/lap_time_s")), TXT), ("LAST", lap(num(s, "/race/last_lap_s")), TXT),
                            ("BEST", lap(num(s, "/race/best_lap_s")), BEST)];
                for (i, (k, v, c)) in rows.iter().enumerate() {
                    let y = top + 0.2 * u + i as f32 * 0.6 * u;
                    d.text(pos2(x + 1.0 * u, y), Align2::RIGHT_CENTER, k, d.mono(0.42), dim());
                    d.text(pos2(x + 1.5 * u, y), Align2::LEFT_CENTER, v, d.mono(0.5), *c);
                }
            }
            _ => {}
        }
        x += sz.x + 1.4 * u;
    }
}

// ---------- the app ----------

struct Hud {
    shared: Arc<Mutex<Shared>>,
    base: String,
    locked: bool,
    sent_lock: Option<bool>,
    hotkeys: Option<global_hotkey::GlobalHotKeyManager>,
    hotkey_ids: Vec<u32>,
    hotkey_name: Option<&'static str>,
    placed: bool,
    #[cfg(windows)]
    win: Option<isize>,
    last_top: Instant,
}

impl Hud {
    fn new(cc: &eframe::CreationContext, base: String) -> Self {
        cc.egui_ctx.set_theme(egui::Theme::Dark);   // not the system's light theme: the buttons would be white on white
        let shared = Arc::new(Mutex::new(Shared::default()));
        let (s2, ctx, b2) = (shared.clone(), cc.egui_ctx.clone(), base.clone());
        std::thread::spawn(move || poller(s2, ctx, b2));
        // the hotkey: the first one no other program has taken
        let mut hotkey_ids = vec![];
        let mut hotkey_name = None;
        let hotkeys = global_hotkey::GlobalHotKeyManager::new().map_err(|e| log(&format!("hotkeys unavailable: {e}"))).ok();
        if let Some(m) = &hotkeys {
            for (spec, name) in HOTKEYS {
                match global_hotkey::hotkey::HotKey::from_str(spec).map(|k| (k.id(), m.register(k))) {
                    Ok((id, Ok(()))) => { hotkey_ids.push(id); hotkey_name = Some(name); log(&format!("hotkey {name}")); break; }
                    Ok((_, Err(e))) => log(&format!("hotkey {name} taken: {e}")),
                    Err(e) => log(&format!("hotkey {name}: {e}")),
                }
            }
        }
        let placed = cc.storage.and_then(|s| s.get_string("placed")).is_some();
        Hud { shared, base, locked: false, sent_lock: None, hotkeys, hotkey_ids, hotkey_name, placed,
              #[cfg(windows)] win: None, last_top: Instant::now() }
    }

    fn set_locked(&mut self, ctx: &egui::Context, locked: bool) {
        self.locked = locked;
        ctx.send_viewport_cmd(ViewportCommand::MousePassthrough(locked));
        log(if locked { "locked" } else { "unlocked" });
    }
}

impl eframe::App for Hud {
    fn clear_color(&self, _: &egui::Visuals) -> [f32; 4] { [0.0; 4] }   // the window itself is see-through

    fn save(&mut self, storage: &mut dyn eframe::Storage) { storage.set_string("placed", "1".into()); }

    fn logic(&mut self, ctx: &egui::Context, frame: &mut eframe::Frame) {
        let _ = &self.hotkeys;
        while let Ok(ev) = global_hotkey::GlobalHotKeyEvent::receiver().try_recv() {
            if self.hotkey_ids.contains(&ev.id) && ev.state == global_hotkey::HotKeyState::Pressed {
                let l = !self.locked;
                self.set_locked(ctx, l);
            }
        }
        if self.sent_lock != Some(self.locked) {   // first frame, and after every change
            if self.sent_lock.is_none() {   // the level given at creation doesn't reach X11: set it on the live window
                ctx.send_viewport_cmd(ViewportCommand::WindowLevel(egui::WindowLevel::AlwaysOnTop));
            }
            ctx.send_viewport_cmd(ViewportCommand::MousePassthrough(self.locked));
            self.sent_lock = Some(self.locked);
        }
        if !self.placed {   // first start: along the bottom of the screen, like the app's overlay
            if let Some(m) = ctx.input(|i| i.viewport().monitor_size) {
                let hh = (m.y * 156.0 / 1080.0).max(90.0);
                let ww = m.x.min(hh * 1338.0 / 156.0);
                ctx.send_viewport_cmd(ViewportCommand::InnerSize(vec2(ww, hh)));
                ctx.send_viewport_cmd(ViewportCommand::OuterPosition(pos2((m.x - ww) / 2.0, m.y - hh - m.y / 30.0)));
                self.placed = true;
            }
        }
        #[cfg(windows)]
        {
            if self.win.is_none() {
                self.win = win::hwnd(frame);
                if let Some(h) = self.win { win::no_backdrop(h); win::black_background(h); log("windows: backdrop off, background black"); }
            }
            if let Some(h) = self.win {
                if self.locked { win::keep_visible(h); }
                if self.last_top.elapsed() > Duration::from_secs(2) { win::on_top(h); self.last_top = Instant::now(); }
            }
        }
        #[cfg(not(windows))]
        { let _ = (frame, &self.last_top); }
        ctx.request_repaint_after(Duration::from_millis(200));
    }

    fn ui(&mut self, ui: &mut egui::Ui, _frame: &mut eframe::Frame) {
        let area = ui.max_rect();
        let u = (area.height() / 7.0).min(area.width() / 62.0);
        let (snap, app_up, mut hide) = {
            let s = self.shared.lock().unwrap();
            (s.snap.clone(), s.app_up, s.hide.clone())
        };
        let painter = ui.painter().clone();
        let d = Draw { p: &painter, u };
        if !self.locked {
            // unlocked: drag anywhere to move, the corner to resize; a faint outline shows the window
            // on the press itself: the OS move only works while the button is freshly down, and a drag threshold
            // first would make the window lag behind the mouse
            let bg = ui.interact(area, ui.scope_id().with("move"), Sense::drag());
            if bg.hovered() && ui.input(|i| i.pointer.primary_pressed()) { ui.ctx().send_viewport_cmd(ViewportCommand::StartDrag); }
        }
        draw_hud(&d, area, snap.as_ref(), app_up, &hide);
        if self.locked { return; }
        painter.rect_stroke(area, 0.0, Stroke::new(1.0, Color32::from_rgba_unmultiplied(255, 255, 255, 41)), StrokeKind::Inside);
        let gs = (0.9 * u).max(14.0);
        let grip = Rect::from_min_max(area.max - vec2(gs, gs), area.max);
        let gr = ui.interact(grip, ui.scope_id().with("grip"), Sense::drag()).on_hover_cursor(egui::CursorIcon::ResizeNwSe);
        if gr.hovered() && ui.input(|i| i.pointer.primary_pressed()) {
            ui.ctx().send_viewport_cmd(ViewportCommand::BeginResize(egui::viewport::ResizeDirection::SouthEast));
        }
        for k in [0.5, 0.75] {
            let a = grip.max - vec2(gs * k, 2.0);
            painter.line_segment([a, grip.max - vec2(2.0, gs * k)], Stroke::new(1.5, Color32::from_rgba_unmultiplied(255, 255, 255, 140)));
        }
        // the bar: lock, pieces, close
        let fs = (0.5 * u).max(12.0);
        let mut lock = false;
        let mut close = false;
        let mut changed = false;
        egui::Area::new(ui.scope_id().with("bar")).fixed_pos(pos2(area.min.x + area.width() * 0.02, area.min.y + 0.15 * u)).show(ui.ctx(), |ui| {
            egui::Frame::new().fill(glass(0.92)).stroke(Stroke::new(1.0, Color32::from_rgba_unmultiplied(255, 255, 255, 56)))
                .corner_radius(99.0).inner_margin(egui::Margin::symmetric((fs * 0.6) as i8, (fs * 0.25) as i8)).show(ui, |ui| {
                ui.horizontal(|ui| {
                    ui.style_mut().override_font_id = Some(FontId::proportional(fs));
                    ui.visuals_mut().override_text_color = Some(TXT);
                    let how = match self.hotkey_name {
                        Some(k) => format!("Drag to move, corner to resize, then lock. {k} locks and unlocks."),
                        None => "No free hotkey: once locked, quit this window to unlock it.".into(),
                    };
                    ui.label(egui::RichText::new(how).color(Color32::from_rgba_unmultiplied(225, 232, 245, 204)));
                    if ui.add(egui::Button::new(egui::RichText::new("Lock").color(Color32::from_rgb(6, 8, 13))).fill(TXT).corner_radius(99.0)).clicked() { lock = true; }
                    ui.menu_button("Pieces", |ui| {
                        for (id, name) in PIECES {
                            let mut on = !hide.iter().any(|h| h == id);
                            if ui.checkbox(&mut on, name).changed() {
                                hide.retain(|h| h != id);
                                if !on { hide.push(id.to_string()); }
                                changed = true;
                            }
                        }
                    });
                    if ui.add(egui::Button::new("Close").corner_radius(99.0)).clicked() { close = true; }
                });
            });
        });
        if changed {
            self.shared.lock().unwrap().hide = hide.clone();
            post_hide(self.base.clone(), hide);
        }
        if lock { self.set_locked(ui.ctx(), true); }
        if close { ui.ctx().send_viewport_cmd(ViewportCommand::Close); }
    }
}

#[cfg(windows)]
mod win {
    use windows_sys::Win32::Graphics::Dwm::{DWMWA_SYSTEMBACKDROP_TYPE, DwmSetWindowAttribute};
    use windows_sys::Win32::Graphics::Gdi::{BLACK_BRUSH, GetStockObject, RDW_ERASE, RDW_ERASENOW, RDW_INVALIDATE, RedrawWindow};
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        GCLP_HBRBACKGROUND, GWL_EXSTYLE, GetLayeredWindowAttributes, GetWindowLongW, HWND_TOPMOST, LWA_ALPHA, SWP_NOACTIVATE,
        SWP_NOMOVE, SWP_NOSIZE, SetClassLongPtrW, SetLayeredWindowAttributes, SetWindowPos, WS_EX_LAYERED,
    };

    pub fn hwnd(frame: &eframe::Frame) -> Option<isize> {
        use raw_window_handle::{HasWindowHandle, RawWindowHandle};
        match frame.window_handle().ok()?.as_raw() {
            RawWindowHandle::Win32(h) => Some(h.hwnd.get()),
            _ => None,
        }
    }
    /// Windows 11 fills see-through parts with its system backdrop (flat grey); DWMSBT_NONE turns it off
    pub fn no_backdrop(h: isize) {
        let none: i32 = 1;
        unsafe { DwmSetWindowAttribute(h as _, DWMWA_SYSTEMBACKDROP_TYPE as u32, &none as *const i32 as _, 4) };
    }
    /// winit leaves the window's own surface unpainted (white) under the DirectComposition picture; painted black it
    /// is see-through, as winit asks Windows to show black parts as clear (blur-behind with an empty region)
    pub fn black_background(h: isize) {
        unsafe {
            SetClassLongPtrW(h as _, GCLP_HBRBACKGROUND, GetStockObject(BLACK_BRUSH) as isize);
            RedrawWindow(h as _, std::ptr::null(), std::ptr::null_mut(), RDW_INVALIDATE | RDW_ERASE | RDW_ERASENOW);
        }
    }
    /// back on top of everything, also of a game that is itself always on top, without taking the focus
    pub fn on_top(h: isize) {
        unsafe { SetWindowPos(h as _, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE) };
    }
    /// click-through makes the window layered, and a layered window is invisible until it gets an opacity
    pub fn keep_visible(h: isize) {
        unsafe {
            if GetWindowLongW(h as _, GWL_EXSTYLE) as u32 & WS_EX_LAYERED != 0 {
                let (mut key, mut alpha, mut flags) = (0u32, 0u8, 0u32);
                if GetLayeredWindowAttributes(h as _, &mut key, &mut alpha, &mut flags) == 0 || flags & LWA_ALPHA == 0 {
                    SetLayeredWindowAttributes(h as _, 0, 255, LWA_ALPHA);
                }
            }
        }
    }
}

fn main() -> eframe::Result {
    let args: Vec<String> = std::env::args().collect();
    let port = args.iter().position(|a| a == "--port").and_then(|i| args.get(i + 1).cloned())
        .or_else(|| std::env::var("MT_DASH_PORT").ok()).unwrap_or("8765".into());
    let glow = args.iter().any(|a| a == "--glow");
    log(&format!("MotorHub HUD {} on {}, renderer {}, app at 127.0.0.1:{port}", env!("CARGO_PKG_VERSION"), std::env::consts::OS,
                 if glow { "glow" } else { "wgpu" }));
    #[allow(unused_mut)]   // changed on Linux and Windows only
    let mut opts = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default().with_title(TITLE).with_app_id("motorhub-hud").with_inner_size([1338.0, 156.0])
            .with_min_inner_size([200.0, 60.0]).with_decorations(false).with_transparent(true).with_always_on_top().with_resizable(true),
        renderer: if glow { eframe::Renderer::Glow } else { eframe::Renderer::Wgpu },
        ..Default::default()
    };
    #[cfg(windows)]
    {
        // DirectX 12 through DirectComposition: the only Windows surface with alpha (one made from the window handle,
        // or Vulkan, is opaque: a solid box). Needs no OpenGL driver, so it also runs in a VM or over Remote Desktop.
        use eframe::{egui_wgpu, wgpu};
        let mut setup = egui_wgpu::WgpuSetupCreateNew::without_display_handle();
        setup.instance_descriptor.backends = wgpu::Backends::DX12;
        setup.instance_descriptor.backend_options.dx12.presentation_system = wgpu::Dx12SwapchainKind::DxgiFromVisual;
        opts.wgpu_options.wgpu_setup = egui_wgpu::WgpuSetup::CreateNew(setup);
    }
    #[cfg(target_os = "linux")]
    if std::env::var_os("DISPLAY").is_some() {
        // X11 (XWayland on a Wayland desktop): there "always on top" and the global hotkey work, as for the game
        opts.event_loop_builder = Some(Box::new(|b| { use winit::platform::x11::EventLoopBuilderExtX11; b.with_x11(); }));
    }
    let base = format!("http://127.0.0.1:{port}");
    let r = eframe::run_native(TITLE, opts, Box::new(move |cc| Ok(Box::new(Hud::new(cc, base)))));
    if let Err(e) = &r { log(&format!("can't start: {e}")); }
    r
}
