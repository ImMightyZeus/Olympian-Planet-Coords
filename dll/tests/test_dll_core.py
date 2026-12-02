"""Pruebas del nucleo del DLL contra la version Python v0.0.3 (la referencia probada en el juego).

Tests for the DLL core against the Python v0.0.3 version (the reference tested in game).

Compila dll/tests/core_harness.cpp con g++ (Linux) y compara:
  * la matematica (lat/lon, distancia, rumbo, cardinal, giro/inclinacion) con las funciones Python;
  * las respuestas /coords del DLL con lo que calcula la version Python para el mismo jugador;
  * el formato de datos.json en ambos sentidos (Python <-> DLL);
  * el servidor HTTP con el cliente real del overlay (ModClient).
Si existe wine y mingw, tambien compila el banco para Windows y prueba ReadGameView con
estructuras armadas en memoria con los desplazamientos reales (modo fakegame).

Uso: python dll/tests/test_dll_core.py   (desde la raiz del repositorio, con nmspy instalado)

Olympian Planet Coords — Copyright © 2026 MightyZeus · GPL-3.0 License
"""

import importlib.util
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DLL = os.path.join(ROOT, "dll")
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ.setdefault("OLYMPIAN_LANG", "es")
import winstubs  # noqa: E402,F401


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


py = load(os.path.join(ROOT, "mod", "OlympianPlanetCoords.py"), "OlympianPlanetCoords_ref")
ov = load(os.path.join(ROOT, "overlay", "olympian_overlay.py"), "olympian_overlay_ref")

BUILD = tempfile.mkdtemp(prefix="opc_dll_")
SRCS = ["tests/core_harness.cpp", "src/core.cpp", "src/http_server.cpp", "src/ingame_ui.cpp"]
FLAGS = ["-O1", "-std=c++17", "-Wall", "-Wextra", "-Isrc", "-Ithird_party"]


def build_native():
    exe = os.path.join(BUILD, "core_harness")
    cmd = ["g++", *FLAGS, *[os.path.join(DLL, s) for s in SRCS], "-o", exe, "-pthread"]
    subprocess.run(cmd, cwd=DLL, check=True)
    return exe


class Harness:
    def __init__(self, args):
        self.p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")

    def ask(self, obj):
        self.p.stdin.write(json.dumps(obj) + "\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=5)


def close(a, b, tol=1e-9):
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


R = 3000.0
CENTER = (100.0, -50.0, 20.0)
KEY = "G0:10:-3:7:42:P1"


def pos_at(lat, lon, radius=R, conv=0, inv=False):
    u = py.latlon_to_unit(lat, lon, conv, inv)
    return [CENTER[0] + u[0] * radius, CENTER[1] + u[1] * radius, CENTER[2] + u[2] * radius]


def frame(lat, lon, t, location=3, radius=R, **kw):
    f = {"pos": pos_at(lat, lon, radius), "center": list(CENTER), "t": t, "location": location}
    f.update(kw)
    return f


TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


@test
def test_geo_igual_a_python(exe):
    h = Harness([exe, "geo"])
    rnd = random.Random(7)
    for _ in range(400):
        rel = [rnd.uniform(-5000, 5000) for _ in range(3)]
        conv, inv = rnd.randrange(4), rnd.random() < 0.5
        lat, lon = h.ask({"fn": "v2ll", "rel": rel, "conv": conv, "inv": inv})
        plat, plon = py.vector_to_latlon(tuple(rel), py.LonConvention(conv), inv)
        assert close(lat, plat) and close(lon, plon), (rel, conv, inv, lat, lon, plat, plon)
        la, lo = rnd.uniform(-90, 90), rnd.uniform(-180, 180)
        u = h.ask({"fn": "ll2u", "lat": la, "lon": lo, "conv": conv, "inv": inv})
        pu = py.latlon_to_unit(la, lo, py.LonConvention(conv), inv)
        assert all(close(a, b) for a, b in zip(u, pu)), (u, pu)
        a, b = [rnd.uniform(-90, 90), rnd.uniform(-180, 180)], [rnd.uniform(-90, 90), rnd.uniform(-180, 180)]
        r = rnd.uniform(100, 500000)
        assert close(h.ask({"fn": "dist", "a": a, "b": b, "r": r}), py.surface_distance(*a, *b, r))
        brg = h.ask({"fn": "brg", "a": a, "b": b})
        assert close(brg, py.initial_bearing(*a, *b), 1e-9), (brg, py.initial_bearing(*a, *b))
        for lang in ("es", "en"):
            assert h.ask({"fn": "card", "b": brg, "lang": lang}) == py.cardinal(brg, lang)
        vecs = {k: [rnd.uniform(-10, 10) for _ in range(3)] for k in ("o", "t", "r", "u", "at")}
        flip = rnd.random() < 0.5
        y, p = h.ask({"fn": "reldir", **vecs, "flip": flip})
        py_, pp = py.relative_direction(vecs["o"], vecs["t"], vecs["r"], vecs["u"], vecs["at"], flip)
        assert close(y, py_) and close(p, pp)
    for b in (0, 22.4999, 22.5, 67.5, 359.99, 360, -10, 720.5):
        for lang in ("es", "en"):
            assert h.ask({"fn": "card", "b": b, "lang": lang}) == py.cardinal(b, lang), (b, lang)
    for v, d in ((2.675, 2), (0.125, 2), (12.345, 2), (-3.14159, 1), (1234.55, 1), (2.5, 0), (3.5, 0)):
        assert close(h.ask({"fn": "round", "v": v, "d": d}), round(v, d)), (v, d)
    h.close()


@test
def test_coords_igual_que_python(exe):
    base = tempfile.mkdtemp()
    path = os.path.join(base, "datos.json")
    h = Harness([exe, "core", path])
    s = h.ask({"none": True, "t": 0})
    assert s["on_planet"] is False and s["reason"] == "esperando al juego" and s["lat"] is None, s
    assert s["version"] == "0.3.1-beta" and s["lang"] == "es" and s["hotkey"] == "f9", s
    assert s["hotkey_saved"] == "f9" and s["input_request_id"] == 0, s
    assert s["history"] == [] and s["last_result"] == {"ok": None, "message": "", "seq": 0}
    for lat, lon in ((12.3456, -45.6789), (-80.1, 179.9), (0.0, 0.0), (45.0, -179.99), (89.0, 10.0)):
        s = h.ask(frame(lat, lon, 1))
        plat, plon = py.vector_to_latlon(tuple(a - b for a, b in zip(pos_at(lat, lon), CENTER)), py.LonConvention(0), False)
        assert s["on_planet"] is True and s["in_orbit"] is False and s["reason"] == "", s
        assert s["lat"] == round(plat, 2) and s["lon"] == round(plon, 2), (s, plat, plon)
        assert s["planet_key"] == KEY and s["destination"] is None
    with open(path, encoding="utf-8") as f:
        saved = json.load(f)
    assert abs(saved["radii"][KEY] - R) < 0.1, saved["radii"]
    # fuera del planeta (espacio) cerca: orbita con el radio guardado; lejos: no estas en un planeta
    s = h.ask(frame(10, 20, 2, location=1, radius=2.5 * R))
    assert s["in_orbit"] is True and s["on_planet"] is False and s["lat"] == 10.0 and s["lon"] == 20.0, s
    s = h.ask(frame(10, 20, 3, location=1, radius=3.5 * R))
    assert s["in_orbit"] is False and s["reason"] == "no estas en un planeta", s
    s = h.ask(frame(10, 20, 3, location=2))  # estacion espacial
    assert s["reason"] == "no estas en un planeta", s
    h.close()


@test
def test_destino_y_llegada_igual_que_python(exe):
    base = tempfile.mkdtemp()
    path = os.path.join(base, "datos.json")
    data = json.loads(json.dumps(py.DEFAULT_DATA))
    data["destinations"][KEY] = {"lat": 15.0, "lon": -40.0, "name": "Torre"}
    data["history"] = [{"lat": 15.0, "lon": -40.0, "name": "Torre"}]
    data["settings"]["arrow_flip"] = True
    py.save_data(path, data)  # escrito por la version Python
    h = Harness([exe, "core", path])
    lat, lon = 12.0, -45.0
    at = [0.3, 0.1, 0.95]
    s = h.ask(frame(lat, lon, 0.0, at=at, right=[0.95, 0, -0.3], up=[0, 1, 0]))
    d = s["destination"]
    dist = py.surface_distance(lat, lon, 15.0, -40.0, R)
    brg = py.initial_bearing(lat, lon, 15.0, -40.0)
    u = py.latlon_to_unit(15.0, -40.0, 0, False)
    target = tuple(c + k * R for c, k in zip(CENTER, u))
    yaw, pitch = py.surface_direction(tuple(pos_at(lat, lon)), CENTER, target, (0.95, 0, -0.3), tuple(at), True,
                                      dist, R)
    assert d["name"] == "Torre" and d["lat"] == 15.0 and d["lon"] == -40.0, d
    assert abs(d["distance_m"] - round(dist, 1)) <= 0.1, (d, dist)
    assert d["bearing"] == round(brg) and d["cardinal"] == py.cardinal(brg, "es"), (d, brg)
    assert abs(d["yaw"] - round(yaw, 1)) <= 0.1 and abs(d["pitch"] - round(pitch, 1)) <= 0.1, (d, yaw, pitch)
    assert s["history"] == data["history"]
    # a menos de 50 m pero recien llegado (no estable): todavia no cuenta
    near = (15.0 + 0.0003, -40.0)
    s = h.ask(frame(*near, 0.5))
    assert s["destination"] is not None, s
    s = h.ask(frame(*near, 1.6))
    assert s["destination"] is None and s["last_result"]["message"] == "Llegaste a Torre", s
    assert s["last_result"]["ok"] is True and s["last_result"]["seq"] == 1
    loaded = py.load_data(path)  # la version Python lee lo que escribio el DLL
    # la lista vieja (sin planeta) tomo el planeta de su destino, igual que adopt_legacy_history()
    assert KEY not in loaded["destinations"] and loaded["history"] == [dict(data["history"][0], planet=KEY)]
    assert py.adopt_legacy_history(data["history"], data["destinations"]) == loaded["history"]
    assert loaded["settings"]["arrow_flip"] is True and abs(loaded["radii"][KEY] - R) < 0.1
    h.close()


@test
def test_idioma_y_peticiones(exe):
    base = tempfile.mkdtemp()
    path = os.path.join(base, "datos.json")
    data = json.loads(json.dumps(py.DEFAULT_DATA))
    data["destinations"][KEY] = {"lat": 12.0, "lon": -30.0, "name": ""}
    py.save_data(path, data)
    h = Harness([exe, "core", path])
    assert h.ask({"put": "lang", "query": {"code": "fr"}}) == {"saved": False, "message": "idioma no valido"}
    assert h.ask({"put": "lang", "query": {"code": "EN"}}) == {"saved": True, "lang": "en", "gui_lang": "en"}
    s = h.ask(frame(12.0, -45.0, 0))
    assert s["lang"] == "en" and s["destination"]["cardinal"] == "E", s
    s = h.ask(frame(12.0, -45.0, 0, location=2))
    assert s["reason"] == "you're not on a planet", s
    s = h.ask(frame(12.0, -30.0002, 0.2))
    s = h.ask(frame(12.0, -30.0002, 1.5))
    assert s["last_result"]["message"] == "You reached +12.00, -30.00", s
    with open(path, encoding="utf-8") as f:
        assert json.load(f)["settings"]["lang"] == "en"
    h.close()


@test
def test_datos_danados_y_utf8(exe):
    base = tempfile.mkdtemp()
    path = os.path.join(base, "datos.json")
    with open(path, "w", encoding="utf-8") as f:
        f.write("{esto no es json")
    h = Harness([exe, "core", path])
    s = h.ask(frame(1, 2, 0))
    assert s["on_planet"] is True
    assert os.path.exists(path + ".bak"), "el archivo danado se guarda como .bak"
    h.close()
    data = json.loads(json.dumps(py.DEFAULT_DATA))
    data["destinations"][KEY] = {"lat": 5.0, "lon": 5.0, "name": "Montaña Ñandú 星"}
    py.save_data(path, data)
    h = Harness([exe, "core", path])
    s = h.ask(frame(1, 2, 0))
    assert s["destination"]["name"] == "Montaña Ñandú 星", s
    h.close()


def wait_port(port, timeout=10.0):
    import socket

    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.3).close()
            return True
        except OSError:
            time.sleep(0.1)
    return False


@test
def test_destinos_historial_tecla_y_marcador(exe):
    """PUT /marker, /clear y /hotkey, el historial y el marcador del HUD, contra la version Python."""
    base = tempfile.mkdtemp()
    path = os.path.join(base, "datos.json")
    h = Harness([exe, "core", path])
    # sin juego: se acepta la peticion, pero el resultado dice por que no se puso
    r = h.ask({"put": "marker", "query": {"lat": "10", "lon": "20", "name": "x"}})
    assert r == {"queued": True}, r
    s = h.ask({"none": True, "t": 0})
    assert s["last_result"]["ok"] is False and s["last_result"]["message"] == "esperando al juego", s
    # fuera de rango / no es numero (Python: out_of_range)
    for q in ({"lat": "91", "lon": "0"}, {"lat": "0", "lon": "-180.5"}, {"lat": "abc", "lon": "1"}, {"lon": "1"}):
        r = h.ask({"put": "marker", "query": q})
        assert r == {"queued": False, "message": py.tr("out_of_range", "es")}, (q, r)
    s = h.ask(frame(12.0, -45.0, 0.0))
    assert h.ask({"marker": True})["valid"] is False
    # poner destino: mismo mensaje, mismo datos.json y mismo historial que Python
    name = "  Torre Ñandú del valle con un nombre largo largo largo largo largo largo  "
    r = h.ask({"put": "marker", "query": {"lat": "15.006", "lon": "-40,004", "name": name}})
    assert r == {"queued": True}, r
    pname = name.strip()[:60]
    s = h.ask(frame(12.0, -45.0, 0.5))
    exp_msg = py.tr("dest_set", "es", coords=f"{15.006:+.2f}, {-40.004:+.2f}" + f" {pname}")
    assert s["last_result"] == {"ok": True, "message": exp_msg, "seq": 2}, s["last_result"]
    d = s["destination"]
    assert d["lat"] == round(15.006, 2) and d["lon"] == round(-40.004, 2) and d["name"] == pname, d
    exp_hist = py.push_history([], 15.006, -40.004, pname)
    assert s["history"] == exp_hist, (s["history"], exp_hist)
    saved = py.load_data(path)
    assert saved["destinations"][KEY] == {"lat": 15.01, "lon": -40.0, "name": pname}, saved["destinations"]
    # el marcador aparece 1 s despues de llegar al planeta (como _sync_marker con ctx["stable"])
    assert h.ask({"marker": True})["valid"] is False
    h.ask(frame(12.0, -45.0, 1.2))
    m = h.ask({"marker": True})
    u = py.latlon_to_unit(15.01, -40.0, 0, False)
    exp = [c + k * R for c, k in zip(CENTER, u)]  # radio = distancia al centro medida (3000)
    assert m["valid"] is True and all(abs(a - b) < 0.01 for a, b in zip(m["local"], exp)), (m, exp)
    assert m["offset"] == [0.0, 0.0, 0.0], m
    assert m["label"] == pname.encode("utf-8")[:63].decode("utf-8", "ignore"), m["label"]
    assert len(m["label"].encode("utf-8")) <= 63
    # sin nombre: "Destino +lat,+lon" (como Python)
    h.ask({"put": "marker", "query": {"lat": "-3.5", "lon": "7"}})
    h.ask(frame(12.0, -45.0, 1.3))
    assert h.ask({"marker": True})["label"] == "Destino -3.50,+7.00"
    # historial: el repetido sube al principio, maximo 10
    hist = s["history"]
    for i, (la, lo) in enumerate([(1, 1), (2, 2), (15.01, -40.0), *[(k, k) for k in range(3, 12)]]):
        h.ask({"put": "marker", "query": {"lat": str(la), "lon": str(lo), "name": f"n{i}"}})
        hist = py.push_history(hist if i else py.push_history(exp_hist, -3.5, 7, ""), la, lo, f"n{i}")
    s = h.ask(frame(12.0, -45.0, 1.4))
    assert s["history"] == hist and len(hist) == 10, (s["history"], hist)
    # quitar
    assert h.ask({"put": "clear", "query": {}}) == {"queued": True}
    s = h.ask(frame(12.0, -45.0, 1.5))
    assert s["destination"] is None and s["last_result"]["message"] == py.tr("dest_cleared", "es"), s
    assert h.ask({"marker": True})["valid"] is False
    h.ask({"put": "clear", "query": {}})
    s = h.ask(frame(12.0, -45.0, 1.6))
    assert s["last_result"] == {"ok": False, "message": py.tr("no_dest_here", "es"), "seq": s["last_result"]["seq"]}
    # al cambiar de planeta el marcador espera 1 s otra vez
    h.ask({"put": "marker", "query": {"lat": "1", "lon": "1"}})
    h.ask(frame(12.0, -45.0, 3.0))
    assert h.ask({"marker": True})["valid"] is True
    h.ask(frame(12.0, -45.0, 3.1, planet_index=2))
    assert h.ask({"marker": True})["valid"] is False  # otro planeta, sin destino
    h.ask(frame(12.0, -45.0, 3.2))  # de vuelta al planeta 1: recien llegado
    assert h.ask({"marker": True})["valid"] is False
    h.ask(frame(12.0, -45.0, 4.3))
    assert h.ask({"marker": True})["valid"] is True
    h.ask({"none": True, "t": 4.4})  # pantalla de carga / menu: sin marcador
    assert h.ask({"marker": True})["valid"] is False
    # tecla: F9 por defecto (VK 0x78); se cambia al momento (sin Reload Mod)
    assert h.ask({"marker": True})["vk"] == 0x78
    assert h.ask({"put": "hotkey", "query": {"key": "F12"}}) == {"saved": False, "message": py.tr("bad_hotkey", "es")}
    r = h.ask({"put": "hotkey", "query": {"key": " F7 "}})
    assert r == {"saved": True, "hotkey": "f7", "hotkey_saved": "f7", "pending_reload": False}, r
    assert h.ask({"marker": True})["vk"] == 0x76
    assert py.configured_hotkey(path) == "f7"  # la version Python lee la misma tecla
    # pulsaciones: cuenta al bajar la tecla, con el juego en primer plano; mantenerla no repite
    s = h.ask({"key": True, "focused": True})
    assert s["input_request_id"] == 1 and s["hotkey"] == "f7" and s["hotkey_saved"] == "f7", s
    assert h.ask({"key": True, "focused": True})["input_request_id"] == 1
    assert h.ask({"key": False})["input_request_id"] == 1
    assert h.ask({"key": True, "focused": False})["input_request_id"] == 1  # otra ventana tenia el foco
    h.ask({"key": False})
    assert h.ask({"key": True, "focused": True})["input_request_id"] == 2
    r = h.ask({"put": "hotkey", "query": {"key": "ninguna"}})
    assert r["saved"] is True and h.ask({"marker": True})["vk"] == 0
    h.close()
    # al reiniciar, todo sigue ahi (y en ingles los textos cambian)
    h = Harness([exe, "core", path])
    h.ask({"put": "lang", "query": {"code": "en"}})
    s = h.ask(frame(12.0, -45.0, 0))
    assert s["hotkey"] == "ninguna" and s["destination"]["lat"] == 1.0 and len(s["history"]) == 10, s
    h.ask(frame(12.0, -45.0, 1.1))
    h.ask({"put": "marker", "query": {"lat": "2", "lon": "3"}})
    h.ask(frame(12.0, -45.0, 1.2))
    assert h.ask({"marker": True})["label"] == "Destination +2.00,+3.00"
    h.close()


@test
def test_lista_por_planeta_igual_que_python(exe):
    """Cada planeta con su lista de 10; mismas reglas que push_history / visible_history de Python."""
    path = os.path.join(tempfile.mkdtemp(), "datos.json")
    data = json.loads(json.dumps(py.DEFAULT_DATA))
    hist = []
    for i in range(12):
        hist = py.push_history(hist, i, 0, f"otro{i}", "OTRO-PLANETA")
    data["history"] = hist + [{"lat": 9.0, "lon": 9.0, "name": "vieja"}]
    py.save_data(path, data)
    h = Harness([exe, "core", path])
    s = h.ask(frame(12.0, -45.0, 0))
    assert s["history"] == [], s["history"]  # los de otro planeta (y los viejos sin planeta) no se ven
    exp = data["history"]
    for i in range(12):
        h.ask({"put": "marker", "query": {"lat": str(i), "lon": "1", "name": f"aqui{i}"}})
        h.ask(frame(12.0, -45.0, 0.1 * (i + 1)))
        exp = py.push_history(exp, i, 1, f"aqui{i}", KEY)
    s = h.ask(frame(12.0, -45.0, 2.0))
    assert s["history"] == py.visible_history(exp, KEY) and len(s["history"]) == 10, s["history"]
    assert py.load_data(path)["history"] == exp
    h.close()


@test
def test_flecha_igual_que_python(exe):
    """La flecha del recuadro dentro del juego es la misma geometria que la del recuadro .exe."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ov", os.path.join(ROOT, "overlay", "olympian_overlay.py"))
    ov = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ov)
    h = Harness([exe, "core", os.path.join(tempfile.mkdtemp(), "datos.json")])
    rnd = random.Random(3)
    casos = [(0, 0, 0), (90, 0, 0), (180, 0, 0), (-90, 30, 0), (45, -60, 0), (0, 0, 1), (10, 5, 0.5), (0, 0, 0.99)]
    casos += [(rnd.uniform(-180, 180), rnd.uniform(-89, 89), rnd.choice([0, 0, 0.3, 1])) for _ in range(60)]
    for yaw, pitch, morph in casos:
        got = h.ask({"arrow": [yaw, pitch, morph]})
        want = ov.arrow_geometry(yaw, pitch, morph)
        assert abs(got["ring_r"] - want["ring_r"]) < 1e-9
        assert len(got["faces"]) == len(want["faces"]) and len(got["sphere"]) == len(want["sphere"]), (yaw, pitch, morph)
        for g, w in zip(got["faces"], want["faces"]):
            assert g["fill"] == w["fill"] and abs(g["z"] - w["z"]) < 1e-9, (g, w)
            for a, b in zip(g["points"], w["points"]):
                assert abs(a[0] - b[0]) < 1e-9 and abs(a[1] - b[1]) < 1e-9, (g, w)
        for g, w in zip(got["sphere"], want["sphere"]):
            assert g["fill"] == w["fill"] and abs(g["r"] - w["r"]) < 1e-9 and abs(g["cx"] - w["cx"]) < 1e-9
    h.close()


def py_ov_tr(lang, key, **kw):
    """Texto del recuadro .exe (para comparar con el recuadro dentro del juego)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ov", os.path.join(ROOT, "overlay", "olympian_overlay.py"))
    ov = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ov)
    return ov.STRINGS[lang][key].format(**kw)


@test
def test_recuadro_de_siempre_destino_y_flecha(exe):
    """Recuadro con el panel cerrado: coordenadas, coordenadas del destino (azul), nombre/distancia/rumbo,
    flecha hacia el destino (esfera si no hay) y tamano Grande."""
    h = Harness([exe, "core", os.path.join(tempfile.mkdtemp(), "datos.json")])
    h.ask(frame(12.0, -45.0, 0))
    r = h.ask({"box": True})
    assert r["text"].split("\n") == ["\x1a0.0;0.0;1", "\x10OLYMPIAN PLANET COORDS", "\x11\x01AHORA\t+12.00, -45.00"], r
    h.ask({"put": "marker", "query": {"lat": "20", "lon": "54", "name": "test 001"}})
    s = h.ask(frame(12.0, -45.0, 2.0))
    d = s["destination"]
    lines = h.ask({"box": True})["text"].split("\n")
    assert lines[0] == f"\x1a{d['yaw']:.1f};{d['pitch']:.1f};0", lines
    # como el .exe: fila AHORA, fila DESTINO con el nombre al lado y debajo "a X km · rumbo N° NE"
    assert lines[2] == "\x11\x01AHORA\t+12.00, -45.00" and lines[3] == "\x19\x01DESTINO\t+20.00, +54.00  test 001", lines
    assert lines[4] == "\x1c" + py_ov_tr("es", "dest_info", dist=f"{d['distance_m'] / 1000:.1f} km",
                                         bearing=d["bearing"], cardinal=d["cardinal"]), lines
    h.ask({"put": "size", "query": {"size": "grande"}})
    h.ask(frame(12.0, -45.0, 2.1))
    assert h.ask({"box": True})["text"].startswith("\x1bG\n")
    assert h.ask({"put": "size", "query": {"size": "enorme"}})["saved"] is False
    # en una estacion: sin flecha, nombre y debajo sistema / galaxia
    s = h.ask(frame(12.0, -45.0, 3.0, location=2, reality=9))
    lines = h.ask({"box": True})["text"].split("\n")
    assert lines[0] == "\x1bG" and lines[1] == "\x10OLYMPIAN PLANET COORDS" and lines[2] == "\x11Estacion espacial", lines
    assert lines[3] == "\x12Eissentam", lines
    h.close()


@test
def test_comm_ball_en_la_mira_y_en_el_recuadro(exe):
    """Comm balls: la que esta dentro de +-10 grados de hacia donde mira el jugador (sobre el suelo o en 3D),
    la mas cercana si empatan, nada si esta fuera; y el texto con la distancia en el recuadro (es/en)."""
    h = Harness([exe, "core", os.path.join(tempfile.mkdtemp(), "datos.json")])
    C, O = [0, 0, 0], [0, 1000, 0]  # planeta de radio 1000, jugador arriba; mira hacia +z
    def sight(points, at=(0, 0, 1), **kw):
        return h.ask({"sight": {"origin": O, "center": C, "at": list(at), "points": points, **kw}})
    def deg(a, dist=500.0, h_up=0.0):  # punto a 'a' grados a la derecha (+x) del frente, sobre el suelo
        r = math.radians(a)
        return [dist * math.sin(r), 1000 + h_up, dist * math.cos(r)]
    r = sight([deg(90), deg(8), deg(-30)])
    assert r["index"] == 1 and abs(r["angle"] - 8) < 0.01 and abs(r["dist"] - 500) < 0.01, r
    assert sight([deg(10.5), deg(170)])["index"] == -1  # fuera de los 10 grados
    assert sight([deg(5)], flip=True)["index"] == -1  # con "flecha al reves" el frente es -at
    assert sight([deg(185)], flip=True)["index"] == 0
    # en el suelo la altura no cuenta (una comm ball en una loma al frente sigue al frente)
    r = sight([deg(0, 500, 300)])
    assert r["index"] == 0 and r["angle"] < 1e-6, r
    # en 3D (espacio) si cuenta
    assert sight([deg(0, 500, 300)], on_planet=False)["index"] == -1
    # empate de angulo: la mas cercana
    r = sight([deg(3, 4000), deg(3.1, 40)])
    assert r["index"] == 1, r
    assert sight([])["index"] == -1 and sight([O])["index"] == -1  # vacia, o justo encima
    # recuadro: MENSAJE + texto; debajo "a 4.1 km" (o "4.1 km away")
    h.ask(frame(12.0, -45.0, 0))
    lines = h.ask({"box": {"comm_message": {"text": "Hope this one doesnt glitch too lol", "distance_m": 4122.0}}})["text"].split("\n")
    assert "\x19MENSAJE\tHope this one doesnt glitch too lol" in lines, lines
    assert "\x1ca 4.1 km" in lines, lines
    lines = h.ask({"box": {"comm_message": {"text": "Ab\ncd", "distance_m": 31.4}}})["text"].split("\n")
    assert "\x19MENSAJE\tAb cd" in lines and "\x1ca 31 m" in lines, lines
    h.ask({"put": "lang", "query": {"code": "en"}})
    lines = h.ask({"box": {"comm_message": {"text": "Hello", "distance_m": 90004.0}}})["text"].split("\n")
    assert "\x19MESSAGE\tHello" in lines and "\x1c90.0 km away" in lines, lines
    assert "MESSAGE" not in h.ask({"box": True})["text"]  # sin comm ball en la mira, nada
    # ruso: СООБЩЕНИЕ y la distancia sola (como la fila del destino en ruso: "{dist} · курс ...")
    h.ask({"put": "lang", "query": {"code": "ru"}})
    lines = h.ask({"box": {"comm_message": {"text": "Привет", "distance_m": 4122.0}}})["text"].split("\n")
    assert "\x19СООБЩЕНИЕ\tПривет" in lines and "\x1c4.1 km" in lines, lines
    h.close()


@test
def test_cruz_de_la_lista(exe):
    """PUT /forget (cruz de la lista de destinos): mismos mensajes y datos que la version Python."""
    path = os.path.join(tempfile.mkdtemp(), "datos.json")
    h = Harness([exe, "core", path])
    h.ask(frame(12.0, -45.0, 0.0))
    h.ask({"put": "marker", "query": {"lat": "10", "lon": "20", "name": "A"}})
    h.ask({"put": "marker", "query": {"lat": "30.004", "lon": "-40", "name": "B"}})
    h.ask(frame(12.0, -45.0, 1.2))
    assert h.ask({"marker": True})["valid"] is True
    # no es el destino activo: solo sale de la lista
    assert h.ask({"put": "forget", "query": {"lat": "10", "lon": "20"}}) == {"queued": True}
    s = h.ask(frame(12.0, -45.0, 1.3))
    assert [x["name"] for x in s["history"]] == ["B"] and s["destination"]["name"] == "B", s
    assert s["last_result"]["message"] == py.tr("history_removed", "es", coords="+10.00, +20.00")
    # el destino activo (redondeo a 2 decimales): sale de la lista y deja de ser destino
    h.ask({"put": "forget", "query": {"lat": "30.0", "lon": "-40.001"}})
    s = h.ask(frame(12.0, -45.0, 1.4))
    assert s["history"] == [] and s["destination"] is None, s
    assert s["last_result"]["message"] == py.tr("history_removed_dest", "es", coords="+30.00, -40.00")
    assert h.ask({"marker": True})["valid"] is False
    assert py.load_data(path)["history"] == [] and KEY not in py.load_data(path)["destinations"]
    # no esta en la lista / fuera de rango
    h.ask({"put": "forget", "query": {"lat": "1", "lon": "1"}})
    s = h.ask(frame(12.0, -45.0, 1.5))
    assert s["last_result"]["ok"] is False and s["last_result"]["message"] == py.tr("not_in_history", "es")
    r = h.ask({"put": "forget", "query": {"lat": "91", "lon": "0"}})
    assert r == {"queued": False, "message": py.tr("out_of_range", "es")}, r
    # fuera del planeta: la lista es de cada planeta, no se ve ni se quita nada (igual que Python)
    h.ask({"put": "marker", "query": {"lat": "5", "lon": "5", "name": "C"}})
    h.ask({"none": True, "t": 2.0})
    h.ask({"put": "forget", "query": {"lat": "5", "lon": "5"}})
    s = h.ask({"none": True, "t": 2.1})
    assert s["history"] == [] and s["last_result"]["message"] == py.tr("not_in_history", "es"), s
    assert py.load_data(path)["destinations"][KEY]["name"] == "C"
    assert py.load_data(path)["history"] == [{"lat": 5.0, "lon": 5.0, "name": "C", "planet": KEY}]
    # mismo resultado que la funcion de Python
    assert py.remove_from_history([{"lat": 1.0, "lon": 2.0, "name": ""}], 1.004, 1.996) == ([], True)
    h.close()


@test
def test_idioma_ruso(exe):
    """Ruso en el DLL: mismos mensajes y puntos cardinales que la version Python."""
    path = os.path.join(tempfile.mkdtemp(), "datos.json")
    h = Harness([exe, "core", path])
    assert h.ask({"put": "lang", "query": {"code": "ru"}}) == {"saved": True, "lang": "ru", "gui_lang": "ru"}
    s = h.ask(frame(12.0, -45.0, 0, location=2))
    assert s["lang"] == "ru" and s["reason"] == py.tr("not_on_planet", "ru"), s
    h.ask(frame(12.0, -45.0, 0.1))
    h.ask({"put": "marker", "query": {"lat": "12", "lon": "-30", "name": "Башня"}})
    s = h.ask(frame(12.0, -45.0, 0.2))
    assert s["last_result"]["message"] == py.tr("dest_set", "ru", coords="+12.00, -30.00 Башня"), s
    assert s["destination"]["cardinal"] == py.cardinal(s["destination"]["bearing"], "ru") == "В", s
    r = h.ask({"put": "forget", "query": {"lat": "1", "lon": "1"}})
    s = h.ask(frame(12.0, -45.0, 0.3))
    assert s["last_result"]["message"] == py.tr("not_in_history", "ru"), s
    r = h.ask({"put": "hotkey", "query": {"key": "x"}})
    assert r == {"saved": False, "message": py.tr("bad_hotkey", "ru")}, r
    h.close()
    # idioma de Windows ruso por defecto
    h = Harness([exe, "core", os.path.join(tempfile.mkdtemp(), "d.json"), "ru"])
    s = h.ask({"none": True, "t": 0})
    assert s["lang"] == "ru" and s["reason"] == py.tr("waiting", "ru"), s
    h.close()


@test
def test_lugar_estacion_y_espacio_igual_que_python(exe):
    """Nombre de la estacion / sistema y galaxia cuando no hay planeta: mismo resultado que Python."""
    path = os.path.join(tempfile.mkdtemp(), "datos.json")
    h = Harness([exe, "core", path])
    g = h.ask({"galaxy": [9, -2047, 127, 2047, 4095, 5]})
    assert g["names"][1:257] == list(py.GALAXY_NAMES), "misma tabla de galaxias"
    assert g["names"][0] == py.galaxy_name(-1) and g["names"][257] == py.galaxy_name(256) == "#257"
    assert int(g["ua"]) == py.universe_address(9, -2047, 127, 2047, 4095, 5)
    # sin fuente de nombres: textos de reserva
    s = h.ask(frame(12.0, -45.0, 0, location=2, reality=9))
    assert s["reason"] == py.tr("not_on_planet", "es") and s["lat"] is None, s
    assert s["place"] == {"kind": "station", "title": "Estacion espacial", "subtitle": "Eissentam", "station": "",
                          "system": "", "galaxy": "Eissentam"}, s["place"]
    h.close()
    h = Harness([exe, "core", path])
    h.ask({"names": {"system": "Hamsonde XIV", "station": "ua"}})
    s = h.ask(frame(12.0, -45.0, 0, location=2, reality=9))
    ua = py.universe_address(9, 10, -3, 7, 42)
    assert s["place"] == {"kind": "station", "title": f"{ua:x}", "subtitle": "Hamsonde XIV · Eissentam",
                          "station": f"{ua:x}", "system": "Hamsonde XIV", "galaxy": "Eissentam"}, s["place"]
    n = h.ask({"name_calls": True})["name_calls"]
    for i in range(10):
        h.ask(frame(12.0, -45.0, 0.1 + i * 0.1, location=2, reality=9))
    assert h.ask({"name_calls": True})["name_calls"] == n, "no pide nombres al juego en cada frame"
    h.ask(frame(12.0, -45.0, 5.0, location=2, reality=9))
    assert h.ask({"name_calls": True})["name_calls"] == n + 2, "vuelve a pedirlos pasados unos segundos"
    # volando en el espacio, lejos del planeta: sistema y debajo la galaxia
    s = h.ask(frame(12.0, -45.0, 5.1, location=1, radius=R * 10, reality=9))
    assert s["place"]["kind"] == "space" and s["place"]["title"] == "Hamsonde XIV", s["place"]
    assert s["place"]["subtitle"] == "Eissentam" and s["lat"] is None
    # en un planeta: sin lugar; carguero: sin lugar
    s = h.ask(frame(12.0, -45.0, 5.2))
    assert s["place"] is None and s["lat"] == 12.0
    s = h.ask(frame(12.0, -45.0, 5.3, location=9))
    assert s["place"] is None
    # interruptor en datos.json: location_names = false -> no llama al juego
    h.close()
    d = json.load(open(path, encoding="utf-8"))
    d["settings"]["location_names"] = False
    json.dump(d, open(path, "w", encoding="utf-8"))
    h = Harness([exe, "core", path])
    h.ask({"names": {"system": "X", "station": "Y"}})
    s = h.ask(frame(12.0, -45.0, 0, location=1, radius=R * 10, reality=3))
    assert h.ask({"name_calls": True})["name_calls"] == 0 and s["place"]["title"] == "Hesperius Dimension", s
    h.close()


@test
def test_panel_lectura_de_coordenadas_igual_que_python(exe):
    """El panel lee lo escrito igual que parse_coords() de Python (y del recuadro .exe)."""
    h = Harness([exe, "core", os.path.join(tempfile.mkdtemp(), "datos.json")])
    casos = ["+12.34, -56.78", "12.34,-56.78", "12.34 -56.78", "  -1 2  ", "12,34; -56,78", "12,34;-56,78 Torre",
             "12.5, -40 Torre Ñandú", "12.5, -40, Mi base", "90, 180", "-90.00, -180.00", "90.01, 0", "0, 180.5",
             "abc", "", "12", "12.34; ", "1e3, 2", "+-1, 2", "12.34 , -56.78 ,  nombre con  espacios  ",
             "12.3.4, 5", "５, 6", "５, ６.５ Base", "12.34;-56.78;Base", "\t7\t8\t"]
    rnd = random.Random(7)
    for _ in range(300):
        casos.append("".join(rnd.choice("0123456789.,;-+ aZ") for _ in range(rnd.randint(0, 14))))
    for c in casos:
        got = h.ask({"parse": c})
        try:
            lat, lon, name = py.parse_coords(c)
            want = {"ok": True, "lat": lat, "lon": lon, "name": name, "error": ""}
        except py.CoordsError as e:
            want = {"ok": False, "error": e.code}
        if want["ok"]:
            assert got["ok"] and abs(got["lat"] - want["lat"]) < 1e-12 and abs(got["lon"] - want["lon"]) < 1e-12 \
                and got["name"] == want["name"], (c, got, want)
        else:
            assert not got["ok"] and got["error"] == want["error"], (c, got, want)
    h.close()


@test
def test_panel_destinos_lista_y_ajustes(exe):
    """Panel dentro del juego con el teclado: escribir, fijar, lista (ir / quitar), ajustes, errores."""
    path = os.path.join(tempfile.mkdtemp(), "datos.json")
    h = Harness([exe, "core", path])
    h.ask(frame(12.0, -45.0, 0))
    h.ask(frame(12.0, -45.0, 2.0))  # posicion estable: se puede fijar destino
    r = h.ask({"panel": "open"})
    assert r["open"] and r["input"] == "" and r["page"] == 0 and r["sel"] == -1
    lines = r["text"].split("\n")
    assert lines[0] == "\x10OLYMPIAN PLANET COORDS · DESTINO", lines
    assert lines[1] == "\x11\x01+12.00, -45.00", lines
    assert "\x17> _" in lines and "\x16Todavia no hay destinos guardados" in lines, lines
    # error de formato: se queda abierto y avisa
    r = h.ask({"panel": "", "keys": ["hola", "Enter"]})
    assert r["open"] and r["text"].endswith("\x15" + "formato: usa  +12.34, -56.78  (o 12,34; -56,78)"), r["text"]
    r = h.ask({"panel": "", "keys": ["Back", "Back", "Back", "Back", "95, 3", "Enter"]})
    assert r["open"] and r["text"].endswith("\x15latitud fuera de rango (-90..90)"), r["text"]
    # destino bueno: se fija y el panel se cierra
    r = h.ask({"panel": "", "keys": ["Back"] * 5 + ["12.5, -40 Torre Ñ", "Enter"]})
    assert not r["open"], r
    s = h.ask(frame(12.0, -45.0, 2.1))
    assert s["destination"]["lat"] == 12.5 and s["destination"]["name"] == "Torre Ñ", s["destination"]
    # segundo destino y lista: el mas reciente arriba
    h.ask({"panel": "open", "keys": ["-3, 7", "Enter"]})
    r = h.ask({"panel": "open"})
    lines = r["text"].split("\n")
    assert "\x16Destinos guardados" in lines and "\x13  -3.00, +7.00" in lines and "\x13  +12.50, -40.00  Torre Ñ" in lines, lines
    # flechas: elegir el segundo (Torre) e ir
    r = h.ask({"panel": "", "keys": ["Down", "Down"]})
    assert r["sel"] == 1 and "\x14» +12.50, -40.00  Torre Ñ   [Enter: ir]  [Supr: quitar]" in r["text"].split("\n"), r
    r = h.ask({"panel": "", "keys": ["Enter"]})
    assert not r["open"]
    s = h.ask(frame(12.0, -45.0, 2.2))
    assert s["destination"]["name"] == "Torre Ñ" and s["history"][0]["name"] == "Torre Ñ", s
    # Supr en la lista: lo quita (y si es el destino, tambien el destino)
    r = h.ask({"panel": "open", "keys": ["Down", "Del"]})
    assert r["open"] and "\x18" in r["text"], r["text"]
    s = h.ask(frame(12.0, -45.0, 2.3))
    assert len(s["history"]) == 1 and s["destination"] is None, s
    # tras quitar, la eleccion pasa a la fila siguiente; flecha arriba vuelve a la casilla y otra vez al ultimo
    r = h.ask({"panel": "", "keys": []})
    assert r["sel"] == 0, r
    r = h.ask({"panel": "", "keys": ["Up"]})
    assert r["sel"] == -1, r
    r = h.ask({"panel": "", "keys": ["Up"]})
    assert r["sel"] == 0, r
    r = h.ask({"panel": "", "keys": ["x"]})
    assert r["sel"] == -1 and r["input"] == "x"
    # Ajustes: idioma y tecla al momento
    r = h.ask({"panel": "", "keys": ["Tab"]})
    assert r["page"] == 1 and "\x14» Idioma: ‹ Español ›" in r["text"].split("\n"), r["text"]
    r = h.ask({"panel": "", "keys": ["Right"]})
    assert "LANGUAGE" not in r["text"] and "\x14» Language: ‹ English ›" in r["text"].split("\n"), r["text"]
    assert r["text"].split("\n")[0] == "\x10OLYMPIAN PLANET COORDS · SETTINGS"
    r = h.ask({"panel": "", "keys": ["Left", "Down", "Right"]})
    assert "\x14» Tecla del panel: ‹ F10 ›" in r["text"].split("\n"), r["text"]
    s = h.ask(frame(12.0, -45.0, 2.4))
    assert s["hotkey"] == "f10" and s["lang"] == "es", s
    # "ninguna" no se ofrece en el panel (sin tecla no se podria volver a abrir): F11 -> F5
    r = h.ask({"panel": "", "keys": ["Right", "Right"]})
    assert "‹ F5 ›" in r["text"], r["text"]
    # tamano del recuadro: Normal <-> Grande (y el panel tambien crece)
    r = h.ask({"panel": "", "keys": ["Down", "Right"]})
    assert "\x14» Tamaño del recuadro: ‹ Grande ›" in r["text"].split("\n") and r["text"].startswith("\x1bG\n"), r["text"]
    assert h.ask(frame(12.0, -45.0, 2.45))["box_size"] == "grande"
    r = h.ask({"panel": "", "keys": ["Enter"]})
    assert "‹ Normal ›" in r["text"] and not r["text"].startswith("\x1b"), r["text"]
    # quitar destino de este planeta (no hay): aviso
    r = h.ask({"panel": "", "keys": ["Down", "Enter"]})
    assert r["text"].split("\n")[-1].startswith("\x15"), r["text"]
    # Esc cierra; Tab vuelve a destinos al abrir de nuevo
    r = h.ask({"panel": "", "keys": ["Esc"]})
    assert not r["open"] and r["text"] == ""
    r = h.ask({"panel": "toggle"})
    assert r["open"] and r["page"] == 0 and r["input"] == ""
    # lo escrito no pasa de 80 letras
    r = h.ask({"panel": "", "keys": ["1" * 100]})
    assert len(r["input"]) == 80
    # fuera de un planeta: no fija y avisa con el motivo
    h.ask({"panel": "close"})
    h.ask(frame(12.0, -45.0, 3.0, location=9))
    r = h.ask({"panel": "open", "keys": ["1, 2", "Enter"]})
    assert r["open"] and r["text"].split("\n")[-1].startswith("\x15"), r["text"]
    h.close()


def check_server_with_overlay_client(port):
    client = ov.ModClient("127.0.0.1", port)
    s = client.get_coords()
    assert s["on_planet"] is True and s["planet_key"] == KEY and isinstance(s["lat"], float), s
    assert client.set_lang("en") == {"saved": True, "lang": "en", "gui_lang": "en"}
    r = client.place_marker(10.0, 20.0, "Tower ñ")
    assert r == {"queued": True}, r
    r = client.set_hotkey("f6")
    assert r == {"saved": True, "hotkey": "f6", "hotkey_saved": "f6", "pending_reload": False}, r
    import urllib.error
    import urllib.request

    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/nada", timeout=1)
        raise AssertionError("debe dar 404")
    except urllib.error.HTTPError as e:
        assert e.code == 404
    d = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/OlympianPlanetCoords/debug", timeout=1).read())
    assert d["credits"]["license"] == "GPL-3.0" and d["context"]["planet_key"] == KEY, d.keys()
    s2 = client.get_coords()
    assert s2["lang"] == "en" and s2["hotkey"] == "f6", s2
    assert s2["last_result"]["message"] == "Destination: +10.00, +20.00 Tower ñ", s2["last_result"]
    assert s2["history"][0] == {"lat": 10.0, "lon": 20.0, "name": "Tower ñ"}, s2["history"]
    return s2


@test
def test_servidor_http_con_el_cliente_del_overlay(exe):
    base = tempfile.mkdtemp()
    port = 5077
    p = subprocess.Popen([exe, "serve", os.path.join(base, "datos.json"), str(port)], stdout=subprocess.PIPE, text=True)
    try:
        assert wait_port(port), "el servidor no abrio"
        time.sleep(0.2)
        check_server_with_overlay_client(port)
        # muchas peticiones seguidas, como el overlay (cada 60 ms)
        client = ov.ModClient("127.0.0.1", port)
        for _ in range(200):
            client.get_coords()
    finally:
        p.terminate()
        p.wait(timeout=5)


@test
def test_windows_wine_fakegame(exe):
    if not (shutil.which("wine") and shutil.which("x86_64-w64-mingw32-g++")):
        print("   (sin wine/mingw: se omite)")
        return
    wexe = os.path.join(BUILD, "core_harness.exe")
    srcs = SRCS + ["src/game_reader.cpp"]
    subprocess.run(["x86_64-w64-mingw32-g++", *FLAGS, *[os.path.join(DLL, s) for s in srcs], "-o", wexe,
                    "-static", "-lws2_32"], cwd=DLL, check=True)
    base = tempfile.mkdtemp()
    port = 5078
    env = dict(os.environ, WINEDEBUG="-all")
    p = subprocess.Popen(["wine", wexe, "fakegame", os.path.join(base, "datos.json"), str(port)],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env)
    try:
        first = p.stdout.readline().strip()
        assert first == "empty_app_read=0", first  # sin mpData: no lee nada (esperando al juego)
        assert wait_port(port, 30), "el servidor (wine) no abrio"
        time.sleep(0.5)
        s = check_server_with_overlay_client(port)
        assert -14.5 < s["lat"] < 14.5 and -46 < s["lon"] < 0, s  # el jugador falso camina desde (12, -45)
    finally:
        p.terminate()
        p.wait(timeout=10)


@test
def test_dll_completo_bajo_wine_con_nms_falso(exe):
    """El winmm.dll real cargado por un NMS.exe falso (version 187408, las 9 funciones en .text, un
    cTkFSM señuelo y la aplicacion verdadera; Update recibe basura en rcx, como en el juego real)."""
    if not (shutil.which("wine") and shutil.which("x86_64-w64-mingw32-g++")):
        print("   (sin wine/mingw: se omite)")
        return
    subprocess.run(["sh", "build.sh"], cwd=DLL, check=True, stdout=subprocess.DEVNULL)
    fake = os.path.join(DLL, "tests", "fake_nms")
    subprocess.run([sys.executable, os.path.join(fake, "gen_fake.py")], check=True, stdout=subprocess.DEVNULL)
    game = tempfile.mkdtemp(prefix="fakegame_")
    res = os.path.join(BUILD, "fake_res.o")
    subprocess.run(["x86_64-w64-mingw32-windres", os.path.join(fake, "fake_nms.rc"), "-O", "coff", "-o", res], check=True)
    subprocess.run(["x86_64-w64-mingw32-g++", "-O1", "-std=c++17", os.path.join(fake, "fake_nms.cpp"),
                    os.path.join(fake, "sigs.S"), res, "-o", os.path.join(game, "NMS.exe"), "-lwinmm"], check=True)
    shutil.copy(os.path.join(DLL, "build", "winmm.dll"), game)
    env = dict(os.environ, WINEDEBUG="-all", WINEDLLOVERRIDES="winmm=n,b")
    p = subprocess.Popen(["wine", "NMS.exe", "12"], cwd=game, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         text=True, env=env)
    try:
        assert wait_port(5000, 30), "el DLL no abrio el puerto 5000"
        deadline = time.time() + 15
        s = {}
        while time.time() < deadline:
            s = ov.ModClient("127.0.0.1", 5000).get_coords()
            if s.get("on_planet"):
                break
            time.sleep(0.3)
        assert s.get("on_planet") is True and s["planet_key"] == KEY, s
        import urllib.request

        d = json.loads(urllib.request.urlopen("http://127.0.0.1:5000/OlympianPlanetCoords/debug", timeout=2).read())
        assert d["dll"]["functions_found"] == d["dll"]["functions_total"] == 9, d["dll"]
        # comm balls: el DLL encontro el gestor por la firma y ve la que esta en la mira
        assert d["comm"]["gestor_offset"] == 0x3000 and d["comm"]["loaded"] == 2, d["comm"]
        cm = d["comm"]["in_sight"]
        # ...pero manda la CAMARA (mira a la derecha), no el cuerpo (mira al frente): ve "Segunda bola"
        assert d["comm"]["camera"] is True, d["comm"]
        assert cm and cm["text"] == "Segunda bola" and cm["camera"] is True and 480 < cm["distance_m"] < 520 \
            and cm["angle"] < 1, d["comm"]
        assert d["dll"]["fsm_candidates"] == 2 and d["dll"]["frames_with_game"] > 0, d["dll"]
        # recuadro dentro del juego: sin dispositivo de Vulkan (Wine sin GPU) no hace nada
        assert d["overlay"]["device"] is False and d["overlay"]["drawn"] == 0 and d["overlay"]["broken"] is False, d
        # destino lejos del jugador simulado (no llega antes de terminar)
        client = ov.ModClient("127.0.0.1", 5000)
        assert client.place_marker(-20.0, 100.0, "Torre Ñ") == {"queued": True}
        time.sleep(2.5)
        d = json.loads(urllib.request.urlopen("http://127.0.0.1:5000/OlympianPlanetCoords/debug", timeout=2).read())
        assert d["active_marker"] is True and d["marker_frames_drawn"] > 0, d
        assert d["marker_frames_skipped"] > 0 and d["dll"]["bbm_frames"] > 0, d  # el BBM sin datos se salta
        base = "http://127.0.0.1:5000/OlympianPlanetCoords/memsearch"
        if not d["research"]:
            # compilacion normal (la publicada): la busqueda en memoria NO existe
            try:
                urllib.request.urlopen(base + "?q=mazacuata", timeout=3)
                raise AssertionError("memsearch no debe existir en la compilacion normal")
            except urllib.error.HTTPError as e:
                assert e.code == 404, e.code
        else:
            # memsearch (investigacion de balizas): encuentra el texto UTF-16 del heap y el puntero al exe antes
            base = "http://127.0.0.1:5000/OlympianPlanetCoords/memsearch"
            st = json.loads(urllib.request.urlopen(base + "?q=mazacuata", timeout=3).read())  # responde al instante
            assert st["status"] == "busqueda iniciada", st
            again = json.loads(urllib.request.urlopen(base + "?q=mazacuata", timeout=3).read())
            assert again["status"] in ("ya hay una busqueda en curso", "busqueda iniciada"), again
            m = {}
            for _ in range(120):
                m = json.loads(urllib.request.urlopen(base, timeout=3).read())
                if "hits" in m:
                    break
                time.sleep(0.5)
            assert "hits" in m, m
            game_hits = [h for h in m["hits"] if not h.get("probably_this_request")]
            heap = [h for h in game_hits if h["encoding"] == "utf16" and h["region_type"] == "private"
                    and "Prueba MAZACUATA en la playa" in h.get("text_utf16", "")]
            assert heap, [(h["address"], h["region_type"], h["encoding"]) for h in m["hits"]]
            # el puntero al exe esta 0x4e antes de la palabra (0x40 de cabecera + "Prueba " en UTF-16)
            assert any(e.startswith("texto-0x4e: NMS.exe+0x") for e in heap[0]["exe_pointers_before"]), heap[0]["exe_pointers_before"]
            assert any(h["region_type"] == "image" for h in game_hits)  # la constante del exe tambien aparece
            assert m["mb_scanned"] > 1 and m["truncated"] is False, m
            assert json.loads(urllib.request.urlopen("http://127.0.0.1:5000/OlympianPlanetCoords/memsearch?q=ab",
                                                     timeout=5).read()).get("error"), "q corto debe dar error"
            assert os.path.exists(os.path.join(game, "Olympian", "memsearch.json"))
            # comm balls: las encuentra por su tipo (RTTI) y sigue el camino hasta el puntero global del exe
            st = json.loads(urllib.request.urlopen(base + "?beacons=1", timeout=3).read())
            assert st["status"] == "busqueda de comm balls iniciada", st
            bj = {}
            for _ in range(240):
                bj = json.loads(urllib.request.urlopen(base + "?result=beacons", timeout=3).read())
                if "levels" in bj or "ctl_vtable" in bj and bj.get("ctl_vtable") == "no encontrado":
                    break
                time.sleep(0.5)
            assert bj.get("ctl_vtable", "").startswith("NMS.exe+0x"), bj
            texts = sorted(b["text"] for b in bj["beacons"])
            assert texts == ["Hola DreamXplorer", "Segunda bola"], bj["beacons"]
            b0 = [b for b in bj["beacons"] if b["text"] == "Hola DreamXplorer"][0]
            pp = bj["extra"]["player_pos"]
            assert 400 < sum((a - b) ** 2 for a, b in zip(b0["pos"], pp)) ** 0.5 < 600, (b0, pp)
            assert bj["reached_nms_exe"] is True, json.dumps(bj["levels"], indent=1)[:3000]
            # (el NMS falso guarda las comm balls tambien en un arreglo propio: el camino llega al exe por ahi)
            assert any(r.get("nms_exe") for r in bj["levels"][-1]["refs"]), bj["levels"][-1]["refs"]
            assert bj["extra"]["have_view"] is True and len(bj["extra"]["player_pos"]) == 3, bj["extra"]
            assert os.path.exists(os.path.join(game, "Olympian", "beacons.json"))
        out, _ = p.communicate(timeout=30)
        assert "timeGetTime=" in out and "frames=" in out, out  # el winmm real sigue funcionando
        log = open(os.path.join(game, "Olympian", "olympian.log"), encoding="utf-8").read()
        assert "cGcApplication reconocido (candidato 2 de 2)" in log, log
        assert "Hook cGcBaseBuildingManager::Update (marcador del HUD): MH_OK" in log, log
        # el NMS falso no trae las funciones de nombres (opcionales): el mod sigue igual sin ellas
        assert "Nombres del juego: sistema NO (rva=0x0), estacion NO (rva=0x0)" in log, log
        assert "Comm balls: OK (gestor en mGameState+0x3000, 1 coincidencias)" in log, log
        assert "Camara: firma OK (cGcCameraManager en mpData+0x20000, 1 coincidencias)" in log, log
        assert "Camara: OK (mpData+0x20000, matriz +0x130 / +0x230 segun +0x330)" in log, log
        # teclado del panel: al menos los 4 de user32 (el NMS falso no carga xinput9_1_0)
        assert re.search(r"Teclado del panel: [56] de 6 enganches", log), log
        # sonda de Vulkan: engancha el cargador y ve pasar la instancia que crea el "juego"
        assert "[vk] gancho vkQueuePresentKHR: MH_OK" in log, log
        if "vkCreateInstance=no_loader" not in out:
            assert "[vk] vkCreateInstance -> " in log and "No Man's Sky (falso)" in log, log
        res = dict(kv.split("=", 1) for line in out.splitlines() for kv in line.split(" ") if "=" in kv)
        assert int(res["hud_calls"]) > 0 and res["hud_bad_this"] == "0", out
        assert int(res["bbm_body"]) >= 2 * int(res["hud_calls"]), out  # el juego sigue haciendo lo suyo
        assert res["type"] == "0x35" and res["colour"] == "0" and res["hud_right"] == "1.0,0.0,0.0", out
        assert out.split("hud_name=", 1)[1].splitlines()[0] == "Torre Ñ", out
        u = py.latlon_to_unit(-20.0, 100.0, 0, False)
        exp = [c + k * R for c, k in zip(CENTER, u)]
        got = [float(x) for x in res["hud_local"].split(",")]
        assert all(abs(a - b) < 0.05 for a, b in zip(got, exp)), (got, exp)
        assert res["hud_offset"] == "0.000,0.000,0.000", out
    finally:
        if p.poll() is None:
            p.terminate()
            p.wait(timeout=10)


@test
def test_teclado_del_panel_bajo_wine(exe):
    """Teclas de Raw Input -> panel, teclas vacias para el juego y enganches reales (MinHook) bajo Wine."""
    if not (shutil.which("wine") and shutil.which("x86_64-w64-mingw32-g++")):
        print("   (sin wine/mingw: se omite)")
        return
    out = os.path.join(BUILD, "input_harness.exe")
    objs = []
    for f in ("buffer", "hook", "trampoline"):
        o = os.path.join(BUILD, f"mh_{f}.o")
        subprocess.run(["x86_64-w64-mingw32-gcc", "-O2", "-c", f"third_party/src/{f}.c", "-Ithird_party/include", "-o", o],
                       cwd=DLL, check=True)
        objs.append(o)
    o = os.path.join(BUILD, "mh_hde64.o")
    subprocess.run(["x86_64-w64-mingw32-gcc", "-O2", "-c", "third_party/src/hde/hde64.c", "-o", o], cwd=DLL, check=True)
    objs.append(o)
    subprocess.run(["x86_64-w64-mingw32-g++", "-O1", "-std=c++17", "-Wall", "-Wextra", "-Isrc", "-Ithird_party",
                    "-Ithird_party/include", "tests/input_harness.cpp", "src/input_hook.cpp", *objs, "-o", out,
                    "-static"], cwd=DLL, check=True)
    cmd = ["wine", out]
    if shutil.which("xvfb-run") and not os.environ.get("DISPLAY"):
        cmd = ["xvfb-run", "-a", *cmd]
    r = subprocess.run(cmd, cwd=DLL, capture_output=True, text=True, timeout=180,
                       env=dict(os.environ, WINEDEBUG="-all"))
    print("   " + r.stdout.strip().replace("\n", "\n   "))
    assert r.returncode == 0 and "OK teclado" in r.stdout, r.stdout + r.stderr


@test
def test_recuadro_en_el_juego_con_vulkan_simulado(exe):
    """vk_overlay.cpp contra un Vulkan simulado: semaforos, copia, pixeles, BGRA y los casos sin tocar nada."""
    if not (shutil.which("wine") and shutil.which("x86_64-w64-mingw32-g++")):
        print("   (sin wine/mingw: se omite)")
        return
    wexe = os.path.join(BUILD, "overlay_harness.exe")
    subprocess.run(["x86_64-w64-mingw32-g++", "-O2", "-std=c++17", "-Wall", "-Wextra", "-Ithird_party",
                    "-Ithird_party/vulkan", "tests/overlay_harness.cpp", "src/vk_overlay.cpp", "src/fonts.S", "-o", wexe,
                    "-static", "-lgdi32"], cwd=DLL, check=True)
    env = dict(os.environ, WINEDEBUG="-all")
    r = subprocess.run(["wine", wexe], cwd=DLL, capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0 and "TODO OK" in r.stdout, r.stdout + r.stderr


if __name__ == "__main__":
    exe = build_native()
    fails = 0
    for t in TESTS:
        t0 = time.time()
        try:
            t(exe)
            print(f"OK   {t.__name__} ({time.time() - t0:.1f}s)")
        except Exception:
            fails += 1
            print(f"FAIL {t.__name__}")
            traceback.print_exc()
    print(f"FALLOS: {fails}")
    sys.exit(1 if fails else 0)
