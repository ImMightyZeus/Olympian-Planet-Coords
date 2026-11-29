// Olympian Planet Coords — busqueda de texto en la memoria del juego (solo lectura, para investigar).
// Olympian Planet Coords — text search in the game's memory (read-only, for research).
//
// Olympian Planet Coords — Copyright © 2026 MightyZeus · GPL-3.0 License
//
// Uso: con el juego abierto, en el navegador:
//   http://localhost:5000/OlympianPlanetCoords/memsearch?q=mazacuata
// Busca el texto (sin distinguir mayusculas, en UTF-8/ASCII y en UTF-16) en toda la memoria del juego que
// se puede leer, y devuelve donde aparece: direccion, tipo de memoria y los bytes de alrededor. Ademas
// lista los valores cercanos que apuntan dentro de NMS.exe (posibles tablas de funciones del objeto que
// guarda el texto) como desplazamiento dentro del .exe, para identificar el objeto sin adivinar.
// No escribe nada en la memoria del juego. Solo lee con ReadProcessMemory (si una zona desaparece mientras
// se lee, simplemente se salta).
#pragma once

#include <cstdint>
#include <string>

namespace olympian {

// Devuelve el resultado en JSON. module_base/size: NMS.exe (para traducir punteros a desplazamientos).
std::string MemSearchJson(const std::string& query_utf8, uintptr_t module_base, uintptr_t module_size);

// Comm balls (cGcMsgBeacon): las encuentra por su tipo (bloque de std::make_shared, vtable sacada del RTTI
// de NMS.exe al momento, sin direcciones fijas) y sigue hacia atras quien las apunta, nivel por nivel,
// hasta llegar a NMS.exe (direccion fija = camino rapido para leerlas despues). Solo lectura.
// extra: JSON que se agrega tal cual al resultado (posicion del jugador en ese momento).
std::string BeaconChainJson(uintptr_t module_base, uintptr_t module_size, const std::string& extra_json);

// Para las pruebas: busca en una imagen el vtable de una clase por su nombre RTTI (".?AV...@@").
// Devuelve la direccion del vtable o 0.
uintptr_t FindVtableByRtti(uintptr_t image_base, uintptr_t image_size, const char* rtti_name);

}  // namespace olympian
