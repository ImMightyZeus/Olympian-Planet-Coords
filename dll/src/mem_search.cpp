// Olympian Planet Coords — busqueda de texto en la memoria del juego (ver mem_search.hpp).
//
// Olympian Planet Coords — Copyright © 2026 MightyZeus · GPL-3.0 License
#include "mem_search.hpp"

#include <windows.h>

#include <algorithm>
#include <cctype>
#include <chrono>
#include <cstring>
#include <cstdio>
#include <vector>

#include "core.hpp"  // Json

namespace olympian {

namespace {

constexpr size_t kMaxHits = 40;
constexpr size_t kChunk = 4 << 20;    // se lee de a 4 MB
constexpr size_t kBefore = 0x200, kAfter = 0x100;

std::string Hex(const unsigned char* p, size_t n) {
    std::string s;
    char b[4];
    for (size_t i = 0; i < n; ++i) {
        std::snprintf(b, sizeof(b), "%02x", p[i]);
        s += b;
        if (i % 16 == 15) s += '\n';
        else if (i % 4 == 3) s += ' ';
    }
    return s;
}

std::string Printable(const unsigned char* p, size_t n) {
    std::string s;
    for (size_t i = 0; i < n; ++i) s += (p[i] >= 0x20 && p[i] < 0x7F) ? static_cast<char>(p[i]) : '.';
    return s;
}

const char* TypeName(DWORD t) { return t == MEM_IMAGE ? "image" : t == MEM_MAPPED ? "mapped" : "private"; }

bool ReadMem(uintptr_t a, void* out, size_t n) {
    SIZE_T got = 0;
    return ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<LPCVOID>(a), out, n, &got) && got == n;
}

}  // namespace

std::string MemSearchJson(const std::string& query, uintptr_t mod_base, uintptr_t mod_size) {
    auto t0 = std::chrono::steady_clock::now();
    if (query.size() < 4 || query.size() > 200) return Json{{"error", "q: entre 4 y 200 letras"}}.dump();
    // Patrones: el texto tal cual (UTF-8) y en UTF-16, sin distinguir mayusculas (solo ASCII).
    std::vector<unsigned char> p8(query.begin(), query.end());
    std::vector<unsigned char> p16;
    {
        int n = MultiByteToWideChar(CP_UTF8, 0, query.c_str(), static_cast<int>(query.size()), nullptr, 0);
        std::wstring w(static_cast<size_t>(std::max(0, n)), L'\0');
        if (n > 0) MultiByteToWideChar(CP_UTF8, 0, query.c_str(), static_cast<int>(query.size()), &w[0], n);
        for (wchar_t c : w) {
            p16.push_back(static_cast<unsigned char>(c & 0xFF));
            p16.push_back(static_cast<unsigned char>((c >> 8) & 0xFF));
        }
    }
    // tabla de minusculas (std::tolower por cada byte era lento: 15 GB tardaban 3 minutos)
    unsigned char lt[256];
    for (int c = 0; c < 256; ++c) lt[c] = static_cast<unsigned char>(c >= 'A' && c <= 'Z' ? c + 32 : c);
    auto match = [&](const unsigned char* d, const std::vector<unsigned char>& p) {
        for (size_t i = 1; i < p.size(); ++i)
            if (lt[d[i]] != lt[p[i]]) return false;
        return true;
    };
    const unsigned char first = lt[p8[0]];  // UTF-8 y UTF-16 empiezan con el mismo byte
    std::vector<unsigned char> buf(kChunk + 512);
    // Copias propias del texto buscado (no son del juego)
    auto own = [&](uintptr_t at) {
        auto in = [at](const void* p, size_t n) {
            uintptr_t b = reinterpret_cast<uintptr_t>(p);
            return at >= b && at < b + n;
        };
        return in(buf.data(), buf.size()) || in(p8.data(), p8.size()) || in(p16.data(), p16.size()) ||
               in(query.data(), query.size());
    };
    struct Hit {
        uintptr_t at, base, size;
        DWORD type, protect;
        bool utf8;
    };
    std::vector<Hit> found;  // primero solo direcciones: armar texto ahora crearia copias nuevas
    uint64_t scanned = 0, regions = 0;
    MEMORY_BASIC_INFORMATION mbi{};
    uintptr_t a = 0x10000;
    while (found.size() < kMaxHits && VirtualQuery(reinterpret_cast<LPCVOID>(a), &mbi, sizeof(mbi)) == sizeof(mbi)) {
        uintptr_t base = reinterpret_cast<uintptr_t>(mbi.BaseAddress), size = mbi.RegionSize;
        a = base + size;
        if (a <= base) break;
        const DWORD prot = mbi.Protect & 0xFF;
        bool readable = mbi.State == MEM_COMMIT && !(mbi.Protect & PAGE_GUARD) &&
                        (prot == PAGE_READONLY || prot == PAGE_READWRITE || prot == PAGE_WRITECOPY ||
                         prot == PAGE_EXECUTE_READ || prot == PAGE_EXECUTE_READWRITE);
        if (!readable) continue;
        ++regions;
        for (uintptr_t off = 0; off < size && found.size() < kMaxHits; off += kChunk) {
            size_t n = static_cast<size_t>(std::min<uintptr_t>(kChunk + 400, size - off));
            if (!ReadMem(base + off, buf.data(), n)) continue;
            scanned += std::min<uintptr_t>(kChunk, size - off);
            size_t limit = std::min<size_t>(n, kChunk);
            for (size_t i = 0; i < limit && found.size() < kMaxHits; ++i) {
                if (lt[buf[i]] != first) continue;
                bool w8 = i + p8.size() <= n && match(&buf[i], p8);
                bool w16 = !w8 && i + p16.size() <= n && match(&buf[i], p16);
                if (!w8 && !w16) continue;
                uintptr_t at = base + off + i;
                if (!own(at)) found.push_back(Hit{at, base, size, mbi.Type, mbi.Protect, w8});
                i += (w8 ? p8.size() : p16.size()) - 1;
            }
        }
    }
    Json out{{"query", query}, {"hits", Json::array()}};
    for (const auto& f : found) {
        Json h;
        char s[96];
        std::snprintf(s, sizeof(s), "0x%llx", static_cast<unsigned long long>(f.at));
        h["address"] = s;
        h["encoding"] = f.utf8 ? "utf8" : "utf16";
        std::snprintf(s, sizeof(s), "0x%llx (+0x%llx de 0x%llx)", static_cast<unsigned long long>(f.base),
                      static_cast<unsigned long long>(f.at - f.base), static_cast<unsigned long long>(f.size));
        h["region"] = s;
        h["region_type"] = TypeName(f.type);
        std::snprintf(s, sizeof(s), "0x%lx", static_cast<unsigned long>(f.protect));
        h["protect"] = s;
        std::vector<unsigned char> ctx(kBefore + kAfter, 0);
        uintptr_t from = f.at >= kBefore ? f.at - kBefore : 0;
        if (ReadMem(from, ctx.data(), ctx.size())) {
            std::string txt = Printable(ctx.data(), ctx.size());
            h["text_around"] = txt;
            if (!f.utf8) {  // misma zona leida como UTF-16 (alineada al texto encontrado)
                std::wstring w;
                for (size_t k = (f.at - from) & 1; k + 1 < ctx.size(); k += 2) {
                    wchar_t c = static_cast<wchar_t>(ctx[k] | (ctx[k + 1] << 8));
                    w.push_back(c >= 0x20 && c != 0x7F && !(c >= 0xD800 && c <= 0xDFFF) ? c : L'.');
                }
                int n = WideCharToMultiByte(CP_UTF8, 0, w.c_str(), static_cast<int>(w.size()), nullptr, 0, nullptr, nullptr);
                std::string u(static_cast<size_t>(std::max(0, n)), '\0');
                if (n > 0) WideCharToMultiByte(CP_UTF8, 0, w.c_str(), static_cast<int>(w.size()), &u[0], n, nullptr, nullptr);
                h["text_utf16"] = u;
            }
            // la peticion HTTP de esta misma busqueda (no es del juego)
            h["probably_this_request"] = txt.find("memsearch") != std::string::npos;
            h["hex_before"] = Hex(ctx.data(), kBefore);
            h["hex_after"] = Hex(ctx.data() + kBefore, kAfter);
            Json vt = Json::array();  // valores cercanos que apuntan dentro de NMS.exe (tablas de funciones?)
            for (size_t k = 0; k + 8 <= kBefore; k += 8) {
                size_t pos = kBefore - 8 - k;
                pos -= (from + pos) & 7;  // alineado a 8
                uint64_t v = 0;
                std::memcpy(&v, ctx.data() + pos, 8);
                if (mod_base && v >= mod_base && v < mod_base + mod_size) {
                    char e[80];
                    std::snprintf(e, sizeof(e), "texto-0x%llx: NMS.exe+0x%llx",
                                  static_cast<unsigned long long>(f.at - (from + pos)),
                                  static_cast<unsigned long long>(v - mod_base));
                    vt.push_back(e);
                }
            }
            h["exe_pointers_before"] = vt;
        }
        out["hits"].push_back(h);
    }
    out["regions_scanned"] = regions;
    out["mb_scanned"] = static_cast<double>(scanned) / (1024.0 * 1024.0);
    out["seconds"] = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    out["truncated"] = found.size() >= kMaxHits;
    return out.dump(2, ' ', false, Json::error_handler_t::replace);
}


// ---- comm balls -----------------------------------------------------------------------------------
namespace {

bool InImage(uintptr_t a, uintptr_t b, uintptr_t n) { return a >= b && a < b + n; }

// Recorre toda la memoria legible del proceso de a 8 bytes alineados y llama a fn(direccion, valor).
// skip: zonas propias (copias) que no cuentan.
template <class Fn>
uint64_t ScanQwords(std::vector<unsigned char>& buf, const std::vector<std::pair<uintptr_t, size_t>>& skip, Fn fn) {
    uint64_t scanned = 0;
    MEMORY_BASIC_INFORMATION mbi{};
    uintptr_t a = 0x10000;
    while (VirtualQuery(reinterpret_cast<LPCVOID>(a), &mbi, sizeof(mbi)) == sizeof(mbi)) {
        uintptr_t base = reinterpret_cast<uintptr_t>(mbi.BaseAddress), size = mbi.RegionSize;
        a = base + size;
        if (a <= base) break;
        const DWORD prot = mbi.Protect & 0xFF;
        bool readable = mbi.State == MEM_COMMIT && !(mbi.Protect & PAGE_GUARD) &&
                        (prot == PAGE_READONLY || prot == PAGE_READWRITE || prot == PAGE_WRITECOPY ||
                         prot == PAGE_EXECUTE_READ || prot == PAGE_EXECUTE_READWRITE);
        if (!readable) continue;
        for (uintptr_t off = 0; off < size; off += kChunk) {
            size_t n = static_cast<size_t>(std::min<uintptr_t>(kChunk, size - off)) & ~size_t(7);
            uintptr_t at = base + off;
            bool own = false;
            for (const auto& z : skip)
                if (at < z.first + z.second && z.first < at + n) own = true;
            if (own || n == 0 || !ReadMem(at, buf.data(), n)) continue;
            scanned += n;
            const uint64_t* q = reinterpret_cast<const uint64_t*>(buf.data());
            for (size_t i = 0; i < n / 8; ++i) fn(at + i * 8, q[i]);
        }
    }
    return scanned;
}

std::string Addr(uintptr_t a) {
    char s[32];
    std::snprintf(s, sizeof(s), "0x%llx", static_cast<unsigned long long>(a));
    return s;
}

}  // namespace

uintptr_t FindVtableByRtti(uintptr_t img, uintptr_t img_size, const char* name) {
    const size_t len = std::strlen(name);
    // copia de la imagen (las paginas que no se pueden leer quedan en cero: nunca se toca memoria invalida)
    std::vector<unsigned char> copy(img_size, 0);
    for (uintptr_t off = 0; off < img_size; off += 0x1000)
        ReadMem(img + off, copy.data() + off, static_cast<size_t>(std::min<uintptr_t>(0x1000, img_size - off)));
    const unsigned char* p = copy.data();
    auto rd32 = [&](uintptr_t rva) { uint32_t v; std::memcpy(&v, p + rva, 4); return v; };
    auto rd64 = [&](uintptr_t rva) { uint64_t v; std::memcpy(&v, p + rva, 8); return v; };
    // solo se mira lo que esta en memoria de la imagen (secciones mapeadas)
    for (uintptr_t i = 16; i + len + 1 < img_size; ++i) {
        if (p[i] != '.' || std::memcmp(p + i, name, len + 1) != 0) continue;
        const uint32_t td = static_cast<uint32_t>(i - 16);  // TypeDescriptor: vtable, spare, name
        for (uintptr_t c = 0; c + 24 <= img_size; c += 4) {
            // CompleteObjectLocator x64: sig=1, offset, cdOffset, pTypeDescriptor, pClassDescriptor, pSelf
            if (rd32(c + 12) != td || rd32(c) != 1 || rd32(c + 20) != c) continue;
            const uint64_t col_va = img + c;
            for (uintptr_t v = 0; v + 16 <= img_size; v += 8)
                if (rd64(v) == col_va) return img + v + 8;
        }
    }
    return 0;
}

std::string BeaconChainJson(uintptr_t mod, uintptr_t mod_size, const std::string& extra_json) {
    auto t0 = std::chrono::steady_clock::now();
    auto secs = [&] { return std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count(); };
    Json out;
    out["extra"] = Json::parse(extra_json, nullptr, false);
    const uintptr_t vt = FindVtableByRtti(mod, mod_size, ".?AV?$_Ref_count_obj2@VcGcMsgBeacon@@@std@@");
    out["ctl_vtable"] = vt ? "NMS.exe+" + Addr(vt - mod) : "no encontrado";
    out["seconds_rtti"] = secs();
    if (!vt) return out.dump(2, ' ', false, Json::error_handler_t::replace);

    std::vector<unsigned char> buf(kChunk + 16);
    constexpr size_t kMax = 400;
    std::vector<uintptr_t> targets, found;
    targets.reserve(kMax * 4);
    found.reserve(kMax * 4);
    std::vector<std::pair<uintptr_t, size_t>> skip = {
        {reinterpret_cast<uintptr_t>(buf.data()), buf.size()},
        {reinterpret_cast<uintptr_t>(targets.data()), targets.capacity() * 8},
        {reinterpret_cast<uintptr_t>(found.data()), found.capacity() * 8}};

    // Nivel 0: bloques de control con el vtable; el objeto esta 0x10 despues.
    Json beacons = Json::array();
    int discarded = 0;
    uint64_t mb = ScanQwords(buf, skip, [&](uintptr_t at, uint64_t v) {
        if (v == vt && found.size() < kMax) found.push_back(at);
    });
    for (uintptr_t ctl : found) {
        unsigned char b[0x80];
        if (!ReadMem(ctl, b, sizeof(b))) continue;
        uint32_t uses, weaks;
        float pos[4];
        std::memcpy(&uses, b + 8, 4);
        std::memcpy(&weaks, b + 12, 4);
        std::memcpy(pos, b + 0x10, 16);
        char text[65] = {};
        std::memcpy(text, b + 0x10 + 0x2c, 64);  // cTkFixedString<64> en objeto+0x2c
        text[64] = 0;
        Json e{{"ctl", Addr(ctl)}, {"object", Addr(ctl + 0x10)}, {"uses", uses}, {"weaks", weaks},
               {"pos", {pos[0], pos[1], pos[2]}}, {"w", pos[3]},
               {"text", std::string(text, strnlen(text, 64))}, {"bytes", Hex(b, sizeof(b))}};
        // valido: contadores de shared_ptr razonables y texto legible (descarta copias sueltas del vtable)
        std::string t(text, strnlen(text, 64));
        bool ok = uses >= 1 && uses < 100000 && weaks >= 1 && weaks < 100000 && !t.empty();
        for (unsigned char ch : t)
            if (ch < 0x20) ok = false;
        if (!ok) {
            ++discarded;
            continue;
        }
        beacons.push_back(e);
        targets.push_back(ctl + 0x10);
    }
    out["beacons"] = beacons;
    out["discarded"] = discarded;
    out["mb_per_pass"] = static_cast<double>(mb) / (1024.0 * 1024.0);

    // Niveles 1..5: quien apunta a lo anterior. Nivel 1 exacto (shared_ptr = objeto, bloque); nivel 2
    // exacto (inicio del arreglo de shared_ptr); despues "dentro de los 0x4000 bytes siguientes" (el
    // puntero apunta al inicio del objeto que contiene el campo).
    Json levels = Json::array();
    bool reached = false;
    for (int lvl = 1; lvl <= 5 && !targets.empty() && !reached; ++lvl) {
        const uintptr_t window = lvl <= 2 ? 0 : 0x4000;
        std::sort(targets.begin(), targets.end());
        targets.erase(std::unique(targets.begin(), targets.end()), targets.end());
        const uintptr_t lo = targets.front() - window, hi = targets.back();
        struct Ref { uintptr_t at, value, target; };
        std::vector<Ref> refs;
        refs.reserve(kMax);
        skip.push_back({reinterpret_cast<uintptr_t>(refs.data()), refs.capacity() * sizeof(Ref)});
        ScanQwords(buf, skip, [&](uintptr_t at, uint64_t v) {
            if (v < lo || v > hi || refs.size() >= kMax) return;
            auto it = std::lower_bound(targets.begin(), targets.end(), static_cast<uintptr_t>(v));
            if (it == targets.end() || *it - v > window) return;
            if (std::binary_search(targets.begin(), targets.end(), at)) return;  // se apunta a si mismo
            refs.push_back({at, static_cast<uintptr_t>(v), *it});
        });
        skip.pop_back();
        Json lv = Json::array();
        std::vector<uintptr_t> next;
        for (const auto& r : refs) {
            MEMORY_BASIC_INFORMATION mbi{};
            VirtualQuery(reinterpret_cast<LPCVOID>(r.at), &mbi, sizeof(mbi));
            Json e{{"at", Addr(r.at)}, {"points_to", Addr(r.value)}, {"target", Addr(r.target)},
                   {"field_offset", Addr(r.target - r.value)},
                   {"region", TypeName(mbi.Type)}};
            uint64_t neigh[4] = {};
            ReadMem(r.at, neigh, sizeof(neigh));
            e["next_qwords"] = {Addr(neigh[1]), Addr(neigh[2]), Addr(neigh[3])};
            if (InImage(r.at, mod, mod_size)) {
                e["nms_exe"] = "NMS.exe+" + Addr(r.at - mod);
                reached = true;
            }
            lv.push_back(e);
            next.push_back(r.at);
        }
        levels.push_back({{"level", lvl}, {"window", Addr(window)}, {"targets", targets.size()},
                          {"refs", lv}, {"truncated", refs.size() >= kMax}, {"seconds", secs()}});
        targets.swap(next);
    }
    out["levels"] = levels;
    out["reached_nms_exe"] = reached;
    out["seconds"] = secs();
    return out.dump(2, ' ', false, Json::error_handler_t::replace);
}

}  // namespace olympian
