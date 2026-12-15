# Autoinstall Ubuntu Server 26.04 — Ventoy (headless)

Instalación desatendida para el workstation nuevo de SYNESIS (sin monitor).

## Credenciales del primer arranque

| Campo | Valor |
|-------|--------|
| Hostname | `synesis-nuevo` |
| Usuario | `server` |
| Contraseña temporal | `SynesisNuevo2026!` |
| SSH | habilitado con password |
| Red | DHCP (todas las NIC `en*` / `eth*`) |
| Disco | layout **LVM** (borra el disco principal) |

Cambiar la contraseña en el primer login: `passwd`.

## Qué copiar al pendrive Ventoy (partición FAT/exFAT “Ventoy”)

Estructura objetivo (respetá rutas; el ISO ya está en `ISOs\Linux_Rescate\`):

```text
Ventoy (D:)
├── ISOs\
│   └── Linux_Rescate\
│       └── ubuntu-26.04-live-server-amd64.iso
└── ventoy\
    ├── ventoy.json
    └── autoinstall\
        └── ubuntu-26.04-synesis\
            ├── user-data
            └── meta-data
```

### Pasos en Windows

1. Abrí el pendrive Ventoy en el Explorador.
2. Creá la carpeta `ventoy` en la raíz (si no existe).
3. Dentro: `ventoy\autoinstall\ubuntu-26.04-synesis\`.
4. Copiá ahí `user-data` y `meta-data` de este directorio del repo.
5. Copiá `ventoy.json` a `ventoy\ventoy.json`.
   - Si ya tenías un `ventoy.json`, **fusioná** a mano la sección `"auto_install"` (no pises otros plugins).
6. Confirmá que el ISO se llama exactamente  
   `ubuntu-26.04-live-server-amd64.iso`  
   (en Windows a veces se oculta la extensión `.iso`).
7. Si la ruta del ISO es distinta, editá `image` en `ventoy.json`.

## Arranque headless

1. Conectá el USB al workstation, Ethernet al switch (DHCP de la clínica).
2. Entrá al BIOS/UEFI (o con IPMI/iDRAC/iLO si el equipo lo tiene) y booteá por USB.
3. En el menú Ventoy elegí el ISO de Ubuntu Server 26.04.
4. Si aparece “Auto install script”, debería auto-seleccionarse a los ~8 s (o elegí `user-data`).
5. La instalación sigue sola, reinicia, y el host pide IP por DHCP.
6. Desde otra PC de la LAN:

```bash
# ver IP en el router/DHCP o:
ping synesis-nuevo.local
ssh server@<IP>
```

## Notas

- Con el plugin `auto_install` de Ventoy, el archivo que inyecta es **`user-data`**. `meta-data` queda junto por si usás método `cidata` alternativo; no hace daño dejarlo.
- **Borra el disco**: no uses este USB en una máquina con datos que quieras conservar.
- Tras instalar: `sudo apt update && sudo apt upgrade`, instalar Docker, y seguir el plan de migración SYNESIS.
