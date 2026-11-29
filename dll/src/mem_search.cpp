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

}  // namespace olympian
