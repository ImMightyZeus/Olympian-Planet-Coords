"""Genera sigs.S: funciones falsas cGcApplication::Update, cTkFSM::StateChange,
cGcBaseBuildingManager::Update y AddHUDMarker (con el mismo prologo del juego) y los
demas patrones (tools/sigs_187408.json) como bytes en .text, para probar el DLL completo bajo Wine sin el juego."""
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
data = json.load(open(os.path.join(here, "..", "..", "tools", "sigs_187408.json"), encoding="utf-8"))
sys.path.insert(0, os.path.join(here, "..", "..", "tools"))
from gen_headers import FUNCTIONS
by = {f["name"]: f["signature"].split() for f in data["functions"]}
out = ["    .data", "    .p2align 3", "FakeScratch:", "    .quad 0", "", "    .text", "    .globl FakeHelper", "FakeHelper:", "    ret", ""]
# cGcApplication::Update: 40 53 48 83 EC 20 E8 ?? ?? ?? ?? 48 89 05 ?? ?? ?? ??
#   push rbx; sub rsp,20h; call; mov [rip+x],rax
out += ["    .globl FakeUpdate", "FakeUpdate:", "    .byte 0x40, 0x53", "    .byte 0x48, 0x83, 0xEC, 0x20",
        "    call FakeHelper", "    movq %rax, FakeScratch(%rip)", "    .byte 0x48, 0x83, 0xC4, 0x20", "    .byte 0x5B",
        "    ret", ""]
# cTkFSM::StateChange: 48 89 6C 24 10 48 89 74 24 18 57 48 83 EC 20 4C 8B 51 08 49 8B E8 4C 8B 1D ?? 48 8B F9 48 8B 35 ??
out += ["    .globl FakeStateChange", "FakeStateChange:",
        "    .byte 0x48, 0x89, 0x6C, 0x24, 0x10", "    .byte 0x48, 0x89, 0x74, 0x24, 0x18", "    .byte 0x57",
        "    .byte 0x48, 0x83, 0xEC, 0x20", "    .byte 0x4C, 0x8B, 0x51, 0x08", "    .byte 0x49, 0x8B, 0xE8",
        "    movq FakeScratch(%rip), %r11", "    .byte 0x48, 0x8B, 0xF9", "    movq FakeScratch(%rip), %rsi",
        "    .byte 0x48, 0x83, 0xC4, 0x20", "    .byte 0x5F", "    .byte 0x48, 0x8B, 0x6C, 0x24, 0x10",
        "    .byte 0x48, 0x8B, 0x74, 0x24, 0x18", "    ret", ""]
# cGcBaseBuildingManager::Update (mismo prologo que el juego; llama a FakeBbmBody(this, dt))
# 48 8B C4 F3 0F 11 48 10 55 53 56 57 41 54 41 55 41 56 41 57 48 8D A8 58 FE FF FF
out += ["    .globl FakeBbmUpdate", "FakeBbmUpdate:",
        "    .byte 0x48, 0x8B, 0xC4", "    .byte 0xF3, 0x0F, 0x11, 0x48, 0x10",
        "    .byte 0x55, 0x53, 0x56, 0x57, 0x41, 0x54, 0x41, 0x55, 0x41, 0x56, 0x41, 0x57",
        "    .byte 0x48, 0x8D, 0xA8, 0x58, 0xFE, 0xFF, 0xFF",  # lea rbp, [rax-0x1a8]
        "    .byte 0x48, 0x81, 0xEC, 0x28, 0x00, 0x00, 0x00",  # sub rsp, 0x28
        "    .byte 0x80, 0x79, 0x10, 0x00",  # cmp byte ptr [rcx+0x10], 0
        "    call FakeBbmBody",
        "    add $0x28, %rsp",
        "    pop %r15", "    pop %r14", "    pop %r13", "    pop %r12", "    pop %rdi", "    pop %rsi",
        "    pop %rbx", "    pop %rbp", "    ret", ""]
# cGcBaseBuildingManager::AddHUDMarker (mismo prologo; llama a FakeAddHudBody con los 5 argumentos)
# 48 89 5C 24 08 48 89 6C 24 10 48 89 74 24 18 57 48 81 EC E0 02 00 00
out += ["    .globl FakeAddHudMarker", "FakeAddHudMarker:",
        "    .byte 0x48, 0x89, 0x5C, 0x24, 0x08", "    .byte 0x48, 0x89, 0x6C, 0x24, 0x10",
        "    .byte 0x48, 0x89, 0x74, 0x24, 0x18", "    .byte 0x57",
        "    .byte 0x48, 0x81, 0xEC, 0xE0, 0x02, 0x00, 0x00",  # sub rsp, 0x2e0
        "    .byte 0x48, 0x8B, 0xE9", "    .byte 0x49, 0x63, 0xF1",  # mov rbp, rcx; movsxd rsi, r9d
        "    mov 0x310(%rsp), %rax",  # 5o argumento (nombre): entrada rsp+0x28 -> +0x2e0+8
        "    mov %rax, 0x20(%rsp)",
        "    call FakeAddHudBody",
        "    add $0x2e0, %rsp", "    pop %rdi",
        "    mov 0x8(%rsp), %rbx", "    mov 0x10(%rsp), %rbp", "    mov 0x18(%rsp), %rsi", "    ret", ""]
out += ["    .globl FakeSignatures", "FakeSignatures:"]
for name in FUNCTIONS[1:]:
    if name in ("cTkFSM::StateChange", "cGcBaseBuildingManager::Update", "cGcBaseBuildingManager::AddHUDMarker"):
        continue
    bs = ["0xCC" if b.startswith("?") else "0x" + b for b in by[name]]
    out.append(f"    # {name}")
    out.append("    .byte " + ", ".join(bs))
    out.append("    .byte 0xCC, 0xCC, 0xCC, 0xCC")
# comm balls: mov rcx,[rsi+0x3000] (gestor en mGameState+0x3000) en el patron que busca el DLL
out.append("    # comm balls (gestor en mGameState+0x3000)")
out.append("    .byte 0x48, 0x8D, 0x8E, 0x10, 0x20, 0x00, 0x00, 0x0F, 0x28, 0xCE, 0xE8, 0x00, 0x00, 0x00, 0x00, "
           "0x48, 0x8B, 0x8E, 0x00, 0x30, 0x00, 0x00, 0xE8, 0x00, 0x00, 0x00, 0x00, 0x48, 0x8B, 0x0D, 0x00, 0x00, 0x00, 0x00, "
           "0x48, 0x81, 0xC1")
out.append("    .byte 0xCC, 0xCC, 0xCC, 0xCC")
# camara: mov rcx,[rip+x]; add rcx,0x20000 (cGcCameraManager en mpData+0x20000); call [rax+0x48] ...
out.append("    # camara (cGcCameraManager en mpData+0x20000)")
out.append("    .byte 0x48, 0x8B, 0x0D, 0x00, 0x00, 0x00, 0x00, 0x48, 0x81, 0xC1, 0x00, 0x00, 0x02, 0x00, 0x48, 0x8B, 0x01, "
           "0xFF, 0x50, 0x48, 0x4C, 0x8D, 0x86, 0x00, 0x00, 0x00, 0x00, 0x0F, 0x29, 0x74, 0x24, 0x40, 0x48, 0x8D, 0x4C, "
           "0x24, 0x40, 0x48, 0x8D, 0x50, 0x20, 0xE8")
out.append("    .byte 0xCC, 0xCC, 0xCC, 0xCC")
out.append("    ret")
# GetCameraMatrix como en el juego: flag +0x330, matriz +0x230 / +0x130 (el DLL lee los bytes, no la llama)
out += ["    .globl FakeCamGetter", "FakeCamGetter:",
        "    .byte 0x80, 0xB9, 0x30, 0x03, 0x00, 0x00, 0x00, 0x48, 0x8D, 0x91, 0x30, 0x02, 0x00, 0x00, "
        "0x48, 0x8D, 0x81, 0x30, 0x01, 0x00, 0x00, 0x48, 0x0F, 0x45, 0xC2, 0xC3"]
out.append("    ret")
open(os.path.join(here, "sigs.S"), "w").write("\n".join(out) + "\n")
print("ok")
