// Olympian Planet Coords — lectura segura de la memoria del juego. Ver game_reader.hpp.
// Olympian Planet Coords — Copyright © 2026 MightyZeus · GPL-3.0 License

#include "game_reader.hpp"

#include <windows.h>

#include <cmath>
#include <cstring>

#include "nms_offsets.h"

namespace olympian {

namespace {

template <typename T>
bool Rd(uintptr_t addr, T* out) {
    if (addr < 0x10000) return false;
    SIZE_T got = 0;
    return ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<LPCVOID>(addr), out, sizeof(T), &got) &&
           got == sizeof(T);
}

bool RdVec3(uintptr_t addr, geo::Vec3* v) {
    float f[3];
    if (!Rd(addr, &f)) return false;
    v->x = f[0];
    v->y = f[1];
    v->z = f[2];
    return true;
}

}  // namespace

bool ReadCommBeacons(uintptr_t app, uint32_t gs_beacons, std::vector<CommBeacon>* out) {
    using namespace nmsoff;
    out->clear();
    if (!gs_beacons) return false;
    uintptr_t data = 0, mgr = 0, arr = 0;
    uint32_t count = 0;
    if (!Rd(app + APP_MPDATA, &data) || data < 0x10000) return false;
    if (!Rd(data + DATA_GAMESTATE + gs_beacons, &mgr) || mgr < 0x10000) return false;
    if (!Rd(mgr + 0x14, &count) || !Rd(mgr + 0x18, &arr)) return false;
    if (count == 0) return true;
    if (count > 512 || arr < 0x10000) return false;
    for (uint32_t i = 0; i < count; ++i) {
        uintptr_t obj = 0;
        if (!Rd(arr + i * 16ull, &obj) || obj < 0x10000) continue;
        float pos[3];
        char text[64];
        if (!Rd(obj, &pos) || !Rd(obj + 0x2c, &text)) continue;
        if (!std::isfinite(pos[0]) || !std::isfinite(pos[1]) || !std::isfinite(pos[2])) continue;
        size_t n = 0;
        while (n < sizeof(text) && text[n]) ++n;
        if (n == 0 || n == sizeof(text)) continue;  // sin texto o sin fin: no es un mensaje valido
        out->push_back(CommBeacon{geo::Vec3{pos[0], pos[1], pos[2]}, std::string(text, n)});
    }
    return true;
}

bool ResolveCameraLayout(uintptr_t app, uintptr_t mod, uintptr_t mod_size, CameraLayout* l) {
    using namespace nmsoff;
    if (!l->mgr) return false;
    uintptr_t data = 0, vt = 0, fn = 0;
    if (!Rd(app + APP_MPDATA, &data) || data < 0x10000) return false;
    if (!Rd(data + l->mgr, &vt) || vt < mod || vt >= mod + mod_size) return false;
    if (!Rd(vt + 0x48, &fn) || fn < mod || fn >= mod + mod_size) return false;
    unsigned char b[26];
    if (!Rd(fn, &b)) return false;
    // 80 B9 <flag> 00 | 48 8D 91 <alt> | 48 8D 81 <main> | 48 0F 45 C2 | C3
    static const unsigned char k0[] = {0x80, 0xB9}, k1[] = {0x00, 0x48, 0x8D, 0x91}, k2[] = {0x48, 0x8D, 0x81},
                               k3[] = {0x48, 0x0F, 0x45, 0xC2, 0xC3};
    if (memcmp(b, k0, 2) || memcmp(b + 6, k1, 4) || memcmp(b + 14, k2, 3) || memcmp(b + 21, k3, 5)) return false;
    uint32_t flag, alt, main;
    memcpy(&flag, b + 2, 4);
    memcpy(&alt, b + 10, 4);
    memcpy(&main, b + 17, 4);
    if (flag > 0x100000 || alt > 0x100000 || main > 0x100000) return false;
    l->flag = flag;
    l->alt = alt;
    l->main = main;
    return true;
}

bool ReadCamera(uintptr_t app, const CameraLayout& l, geo::Vec3* at, geo::Vec3* pos) {
    using namespace nmsoff;
    if (!l.mgr || !l.main) return false;
    uintptr_t data = 0;
    if (!Rd(app + APP_MPDATA, &data) || data < 0x10000) return false;
    uintptr_t cam = data + l.mgr;
    unsigned char flag = 0;
    if (!Rd(cam + l.flag, &flag)) return false;
    uintptr_t m = cam + (flag ? l.alt : l.main);
    if (!RdVec3(m + 0x20, at) || !RdVec3(m + 0x30, pos)) return false;
    double len = std::sqrt(at->x * at->x + at->y * at->y + at->z * at->z);
    return std::isfinite(len) && std::fabs(len - 1.0) < 0.05 && std::isfinite(pos->x) && std::isfinite(pos->y) &&
           std::isfinite(pos->z);
}

uintptr_t ReadPointer(uintptr_t addr) {
    uintptr_t v = 0;
    return Rd(addr, &v) ? v : 0;
}

bool Readable(uintptr_t addr, size_t n) {
    if (addr < 0x10000 || n == 0 || n > 0x10000) return false;
    static thread_local unsigned char tmp[0x10000];
    SIZE_T got = 0;
    return ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<LPCVOID>(addr), tmp, n, &got) && got == n;
}

bool PlausibleView(const GameView& v) {
    if (!v.have_player_env || v.location < 0 || v.location > 15) return false;
    auto unit = [](const geo::Vec3& a) {
        double l = geo::Length(a);
        return std::isfinite(l) && l > 0.9 && l < 1.1;
    };
    auto finite = [](const geo::Vec3& a) {
        return std::isfinite(a.x) && std::isfinite(a.y) && std::isfinite(a.z) && std::fabs(a.x) < 1e9 &&
               std::fabs(a.y) < 1e9 && std::fabs(a.z) < 1e9;
    };
    return unit(v.tm_right) && unit(v.tm_up) && unit(v.tm_at) && finite(v.tm_pos) && finite(v.nearest_planet_pos);
}

bool ReadGameView(uintptr_t app, GameView* out) {
    using namespace nmsoff;
    *out = GameView{};
    uintptr_t data = 0;
    if (!Rd(app + APP_MPDATA, &data) || data < 0x10000) return false;
    uintptr_t sim = data + DATA_SIMULATION;
    uintptr_t penv = sim + SIM_ENVIRONMENT + ENV_PLAYERENV;

    int loc = -1;
    if (!Rd(penv + PENV_LOCATION_STABLE, &loc)) return false;
    if (!RdVec3(penv + PENV_PLAYERTM + TM_RIGHT, &out->tm_right) || !RdVec3(penv + PENV_PLAYERTM + TM_UP, &out->tm_up) ||
        !RdVec3(penv + PENV_PLAYERTM + TM_AT, &out->tm_at) || !RdVec3(penv + PENV_PLAYERTM + TM_POS, &out->tm_pos) ||
        !RdVec3(penv + PENV_NEAREST_PLANET_POS, &out->nearest_planet_pos) ||
        !Rd(penv + PENV_NEAREST_PLANET_INDEX, &out->nearest_planet_index) ||
        !Rd(penv + PENV_DISTANCE_FROM_PLANET, &out->distance_from_planet) ||
        !Rd(penv + PENV_NEAREST_PLANET_SEALEVEL, &out->sealevel))
        return false;
    uint8_t atm = 0;
    Rd(penv + PENV_INSIDE_ATMOSPHERE, &atm);
    out->inside_atmosphere = atm != 0;
    out->location = loc;
    out->have_player_env = true;

    uintptr_t gpos = sim + SIM_PLAYER + PLAYER_GRAPHICS_MATRIX + GM_POS;
    out->have_player = RdVec3(gpos + REL_LOCAL, &out->graphics_local) && RdVec3(gpos + REL_OFFSET, &out->graphics_offset);

    uintptr_t loca = data + DATA_GAMESTATE + GAMESTATE_PLAYERSTATE + PSTATE_LOCATION;
    uintptr_t ga = loca + LOC_GALACTIC_ADDRESS;
    out->have_address = Rd(loca + LOC_REALITY_INDEX, &out->reality) && Rd(ga + GA_VOXEL_X, &out->voxel_x) &&
                        Rd(ga + GA_VOXEL_Y, &out->voxel_y) && Rd(ga + GA_VOXEL_Z, &out->voxel_z) &&
                        Rd(ga + GA_SOLAR_SYSTEM_INDEX, &out->system);
    return true;
}

}  // namespace olympian
