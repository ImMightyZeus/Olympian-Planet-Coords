#include <cstdint>
// "NMS.exe" falso para probar el DLL completo bajo Wine: version 187408, los patrones de las
// funciones del juego en .text y un cGcApplication armado en memoria con los desplazamientos reales.
// Fake "NMS.exe" to test the whole DLL under Wine.
// Olympian Planet Coords — Copyright © 2026 MightyZeus · GPL-3.0 License
#include <windows.h>
#include <mmsystem.h>
#include <cmath>
#include <cstdio>
#include <cstring>
#include "../../src/nms_offsets.h"

extern "C" void FakeUpdate(void* app);
extern "C" void FakeStateChange(void* fsm, void* state, void* data, unsigned long long force);
extern "C" void FakeSignatures();
extern "C" void FakeBbmUpdate(void* bbm, float dt);
extern "C" void FakeAddHudMarker(void* bbm, int type, const void* mat, int colour, const char* name);

// cGcBaseBuildingManager falso: this+0x60 -> objeto con +0x1e8 -> tabla de colores (como el juego).
static unsigned char g_bbm[0x100];
static unsigned char g_bbm_inner[0x200];
static unsigned char g_colours[0x100];
static unsigned char g_bbm_bad[0x100];  // sin +0x60: el DLL no debe llamar a AddHUDMarker
static unsigned long g_hud_calls = 0, g_hud_bad_this = 0, g_bbm_body = 0;
static int g_hud_type = -1, g_hud_colour = -1;
static float g_hud_local[3], g_hud_offset[3], g_hud_right[3];
static char g_hud_name[65];

extern "C" void FakeBbmBody(void* self, float dt) {
    (void)self;
    (void)dt;
    ++g_bbm_body;
}

extern "C" void FakeAddHudBody(void* self, int type, const void* mat, int colour, const char* name) {
    if (self != g_bbm) ++g_hud_bad_this;
    ++g_hud_calls;
    g_hud_type = type & 0xFF;  // el juego solo usa dl
    g_hud_colour = colour;
    const float* m = (const float*)mat;
    memcpy(g_hud_right, m, sizeof(g_hud_right));
    memcpy(g_hud_local, m + 12, sizeof(g_hud_local));   // +0x30
    memcpy(g_hud_offset, m + 16, sizeof(g_hud_offset));  // +0x40
    memcpy(g_hud_name, name, 64);
    g_hud_name[64] = 0;
}

static unsigned char g_app[0x100];
static unsigned char g_decoy[0x100];  // otro cTkFSM (no es la aplicacion)
static unsigned char g_decoy_data[0x1000];
static unsigned char* g_data;
alignas(16) static unsigned char g_rtti_td[0x80];
alignas(16) static unsigned char g_rtti_col[0x20];
alignas(16) static uint64_t g_rtti_vt[4];
static void* volatile g_beacon_mgr;
extern "C" void FakeCamGetter();
static void* g_cam_vtable[16];  // cGcCameraManager falso: posicion 0x48 = FakeCamGetter
static unsigned char* g_beacon_obj[2];  // posiciones que se mueven con el jugador  // "puntero global" al gestor de comm balls

static void put3(unsigned char* p, double x, double y, double z) {
    float f[3] = {(float)x, (float)y, (float)z};
    memcpy(p, f, sizeof(f));
}
static void puti(unsigned char* p, int v) { memcpy(p, &v, 4); }

int main(int argc, char** argv) {
    using namespace nmsoff;
    double seconds = argc > 1 ? atof(argv[1]) : 10.0;
    DWORD t0 = timeGetTime();  // importa winmm.dll: Windows carga el proxy de Olympian
    printf("timeGetTime=%lu\n", (unsigned long)t0);
    fflush(stdout);
    volatile void* keep = (void*)&FakeSignatures;
    (void)keep;
    // comm balls falsas con RTTI al estilo MSVC (como en el NMS.exe real): TypeDescriptor, COL y vtable
    // en la imagen; bloques de make_shared en el heap; arreglo de shared_ptr; "gestor" en el heap con el
    // arreglo en +0x28; y un puntero global en la imagen al gestor. El DLL debe seguir todo el camino.
    {
        uintptr_t img = (uintptr_t)GetModuleHandleW(nullptr);
        static const char nm[] = ".?AV?$_Ref_count_obj2@VcGcMsgBeacon@@@std@@";
        memcpy(g_rtti_td + 16, nm, sizeof(nm));
        uint32_t col[6] = {1, 0, 0, (uint32_t)((uintptr_t)g_rtti_td - img), 0, (uint32_t)((uintptr_t)g_rtti_col - img)};
        memcpy(g_rtti_col, col, sizeof(col));
        g_rtti_vt[0] = (uint64_t)(uintptr_t)g_rtti_col;
        const char* texts[2] = {"Hola DreamXplorer", "Segunda bola"};
        unsigned char* arr = (unsigned char*)HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, 0x40);
        for (int k = 0; k < 2; ++k) {
            unsigned char* ctl = (unsigned char*)HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, 0x100);
            uint64_t vt = (uint64_t)(uintptr_t)&g_rtti_vt[1];
            memcpy(ctl, &vt, 8);
            uint32_t one = 1;
            memcpy(ctl + 8, &one, 4);
            memcpy(ctl + 12, &one, 4);
            float pos[4] = {9359.073f + k, -7751.4214f, -131864.42f, 1.0f};
            memcpy(ctl + 0x10, pos, 16);
            g_beacon_obj[k] = ctl + 0x10;
            strcpy((char*)ctl + 0x10 + 0x2c, texts[k]);
            uint64_t obj = (uint64_t)(uintptr_t)(ctl + 0x10), c = (uint64_t)(uintptr_t)ctl;
            memcpy(arr + 16 * k, &obj, 8);
            memcpy(arr + 16 * k + 8, &c, 8);
        }
        // gestor como en el juego: +0x14 cantidad (u32), +0x18 arreglo de shared_ptr
        unsigned char* mgr = (unsigned char*)HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, 0x100);
        uint64_t ap = (uint64_t)(uintptr_t)arr;
        uint32_t an = 2;
        memcpy(mgr + 0x18, &ap, 8);
        memcpy(mgr + 0x14, &an, 4);
        g_beacon_mgr = mgr;
    }
    // "mensaje de baliza" de prueba para memsearch: objeto en el heap con un puntero al exe y texto UTF-16
    {
        unsigned char* msg = (unsigned char*)HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, 0x200);
        void* vt = (void*)&g_app;
        memcpy(msg, &vt, 8);
        const wchar_t* txt = L"Prueba MAZACUATA en la playa";
        memcpy(msg + 0x40, txt, (wcslen(txt) + 1) * 2);
        volatile unsigned char* keep_msg = msg;
        (void)keep_msg;
    }
    size_t size = DATA_SIMULATION + SIM_PLAYER + PLAYER_GRAPHICS_MATRIX + 0x100;
    g_data = (unsigned char*)VirtualAlloc(nullptr, size, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    unsigned char* penv = g_data + DATA_SIMULATION + SIM_ENVIRONMENT + ENV_PLAYERENV;
    unsigned char* loca = g_data + DATA_GAMESTATE + GAMESTATE_PLAYERSTATE + PSTATE_LOCATION;
    puti(loca + LOC_REALITY_INDEX, 0);
    puti(loca + LOC_GALACTIC_ADDRESS + GA_VOXEL_X, 10);
    puti(loca + LOC_GALACTIC_ADDRESS + GA_VOXEL_Y, -3);
    puti(loca + LOC_GALACTIC_ADDRESS + GA_VOXEL_Z, 7);
    puti(loca + LOC_GALACTIC_ADDRESS + GA_SOLAR_SYSTEM_INDEX, 42);
    puti(penv + PENV_NEAREST_PLANET_INDEX, 1);
    puti(penv + PENV_LOCATION_STABLE, LOC_PLANETONFOOT);
    put3(penv + PENV_PLAYERTM + TM_RIGHT, 1, 0, 0);
    put3(penv + PENV_PLAYERTM + TM_UP, 0, 1, 0);
    put3(penv + PENV_PLAYERTM + TM_AT, 0, 0, 1);
    put3(penv + PENV_NEAREST_PLANET_POS, 100, -50, 20);

    // Como el juego: varios cTkFSM cambian de estado; uno es la aplicacion. El "otro" apunta a datos
    // vacios y no debe confundirse con la aplicacion.
    uintptr_t dd = (uintptr_t)g_decoy_data;
    memcpy(g_decoy + APP_MPDATA, &dd, sizeof(dd));
    uintptr_t inner = (uintptr_t)g_bbm_inner, colours = (uintptr_t)g_colours;
    memcpy(g_bbm + 0x60, &inner, sizeof(inner));
    memcpy(g_bbm_inner + 0x1e8, &colours, sizeof(colours));
    volatile void* keep2 = (void*)&FakeAddHudMarker;
    (void)keep2;
    Sleep(1500);  // el DLL instala sus hooks al cargar
    // Como el juego: crea una instancia de Vulkan con el cargador (la sonda del DLL la debe ver pasar).
    {
        HMODULE vk = LoadLibraryA("vulkan-1.dll");
        typedef int (*CreateInstanceFn)(const void*, const void*, void**);
        CreateInstanceFn ci = vk ? (CreateInstanceFn)(void*)GetProcAddress(vk, "vkCreateInstance") : nullptr;
        if (ci) {
            struct { int sType; const void* pNext; const char* app; unsigned av; const char* eng; unsigned ev; unsigned api; }
                ai = {0, nullptr, "No Man's Sky (falso)", 1, "fake", 1, (1u << 22) | (2u << 12)};
            struct { int sType; const void* pNext; unsigned flags; const void* pApp; unsigned lc; const char* const* ln;
                     unsigned ec; const char* const* en; } info = {1, nullptr, 0, &ai, 0, nullptr, 0, nullptr};
            void* inst = nullptr;
            printf("vkCreateInstance=%d\n", ci(&info, nullptr, &inst));
        } else {
            printf("vkCreateInstance=no_loader\n");
        }
        fflush(stdout);
    }
    FakeStateChange(g_decoy, nullptr, nullptr, 0);
    FakeStateChange(g_app, nullptr, nullptr, 0);

    // Primeros 2 s: menu (sin mpData). Despues: jugador caminando en un planeta de radio 3000.
    DWORD start = GetTickCount();
    unsigned long frames = 0;
    for (;;) {
        double t = (GetTickCount() - start) / 1000.0;
        if (t > seconds) break;
        if (t > 2.0) {
            uintptr_t d = (uintptr_t)g_data;
            memcpy(g_app + APP_MPDATA, &d, sizeof(d));
            double lat = 12.0 + 2.0 * sin(t * 0.3), lon = -45.0 + t * 0.5;
            double la = lat * 3.14159265358979 / 180, lo = lon * 3.14159265358979 / 180;
            double R = 3000;
            put3(penv + PENV_PLAYERTM + TM_POS, 100 + cos(la) * sin(lo) * R, -50 + sin(la) * R, 20 + cos(la) * cos(lo) * R);
            // comm balls: "Hola DreamXplorer" 500 m al frente (at=(0,0,1) sobre el suelo) y "Segunda bola" 500 m
            // a la derecha. El gestor aparece en mGameState+0x3000 desde aqui (antes: menu, sin gestor).
            {
                double px = 100 + cos(la) * sin(lo) * R, py = -50 + sin(la) * R, pz = 20 + cos(la) * cos(lo) * R;
                double ux = (px - 100) / R, uy = (py + 50) / R, uz = (pz - 20) / R;
                double dirs[2][3] = {{0, 0, 1}, {1, 0, 0}};
                for (int k = 0; k < 2; ++k) {
                    double* d = dirs[k];
                    double kk = d[0] * ux + d[1] * uy + d[2] * uz;
                    double fx = d[0] - kk * ux, fy = d[1] - kk * uy, fz = d[2] - kk * uz;
                    double fl = sqrt(fx * fx + fy * fy + fz * fz);
                    float p[3] = {(float)(px + 500 * fx / fl), (float)(py + 500 * fy / fl), (float)(pz + 500 * fz / fl)};
                    memcpy(g_beacon_obj[k], p, 12);
                }
                void* m = g_beacon_mgr;
                memcpy(g_data + DATA_GAMESTATE + 0x3000, &m, 8);
                // camara: mira a la DERECHA (hacia "Segunda bola") aunque el cuerpo mire al frente
                unsigned char* cam = g_data + 0x20000;
                g_cam_vtable[9] = (void*)&FakeCamGetter;
                void* vt = (void*)g_cam_vtable;
                memcpy(cam, &vt, 8);
                cam[0x330] = 0;
                double kk = ux;  // derecha (1,0,0) sobre el suelo
                double rx = 1 - kk * ux, ry = -kk * uy, rz = -kk * uz, rl = sqrt(rx * rx + ry * ry + rz * rz);
                // como en el juego: la fila "at" de la camara apunta hacia ATRAS de la vista
                float at[3] = {(float)(-rx / rl), (float)(-ry / rl), (float)(-rz / rl)}, cp[3] = {(float)px, (float)py, (float)pz};
                memcpy(cam + 0x130 + 0x20, at, 12);
                memcpy(cam + 0x130 + 0x30, cp, 12);
            }
        }
        FakeUpdate((void*)0x1234);  // como el juego real: rcx NO es la aplicacion
        FakeBbmUpdate(g_bbm_bad, 0.016f);
        FakeBbmUpdate(g_bbm, 0.016f);
        ++frames;
        Sleep(16);
    }
    printf("frames=%lu\n", frames);
    printf("bbm_body=%lu hud_calls=%lu hud_bad_this=%lu type=0x%x colour=%d\n", g_bbm_body, g_hud_calls,
           g_hud_bad_this, g_hud_type, g_hud_colour);
    printf("hud_local=%.3f,%.3f,%.3f hud_offset=%.3f,%.3f,%.3f hud_right=%.1f,%.1f,%.1f\n", g_hud_local[0],
           g_hud_local[1], g_hud_local[2], g_hud_offset[0], g_hud_offset[1], g_hud_offset[2], g_hud_right[0],
           g_hud_right[1], g_hud_right[2]);
    printf("hud_name=%s\n", g_hud_name);
    fflush(stdout);
    return 0;
}
