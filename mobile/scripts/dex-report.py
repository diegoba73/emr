#!/usr/bin/env python3
"""Informe del DEX de un .aab/.apk: total y tamaño de bytecode por paquete.

Uso:
    python3 mobile/scripts/dex-report.py app.aab [--mapping mapping.txt] [--depth 3] [--top 40]

Con --mapping (el mapping.txt de R8 del mismo build) los nombres ofuscados
(d0, Y8, ...) se traducen a la clase original, para saber de qué librería son.

Google Play (desde 15/02/2027) pide DEX <= 10 MB en el app bundle. El total
que imprime es la suma de los classes*.dex sin comprimir (lo mismo que
`unzip -l app.aab 'base/dex/*'`).

El desglose por paquete suma el bytecode de los métodos (code_items) de cada
clase; no incluye strings/tipos compartidos, así que no suma el 100 % del
archivo, pero sirve para ver qué librerías pesan más. Con R8, las clases
ofuscadas conservan su paquete original (no hay -repackageclasses).
"""
import struct
import sys
import zipfile
from collections import defaultdict

LIMIT_BYTES = 10 * 1024 * 1024
NO_INDEX = 0xFFFFFFFF


def uleb(buf, off):
    result = shift = 0
    while True:
        b = buf[off]
        off += 1
        result |= (b & 0x7F) << shift
        if b < 0x80:
            return result, off
        shift += 7


def read_string(buf, string_ids_off, idx):
    (data_off,) = struct.unpack_from('<I', buf, string_ids_off + 4 * idx)
    _, p = uleb(buf, data_off)  # longitud en UTF-16, no la necesitamos
    end = buf.index(b'\x00', p)
    return buf[p:end].decode('utf-8', 'replace')


def load_mapping(path):
    """mapping.txt de R8: 'original.Clase -> ofuscada.Clase:' (las líneas indentadas son miembros)."""
    m = {}
    with open(path, encoding='utf-8', errors='replace') as fh:
        for line in fh:
            if line.startswith((' ', '#')) or ' -> ' not in line:
                continue
            orig, obf = line.rstrip().rstrip(':').split(' -> ', 1)
            m[obf.strip()] = orig.strip()
    return m


def analyze_dex(buf, by_pkg, counts, depth, mapping=None):
    if buf[:4] != b'dex\n':
        raise ValueError('no es un archivo DEX')
    (string_ids_size, string_ids_off, type_ids_size, type_ids_off) = struct.unpack_from('<IIII', buf, 0x38)
    (class_defs_size, class_defs_off) = struct.unpack_from('<II', buf, 0x60)

    for i in range(class_defs_size):
        base = class_defs_off + 32 * i
        class_idx = struct.unpack_from('<I', buf, base)[0]
        class_data_off = struct.unpack_from('<I', buf, base + 24)[0]
        (desc_idx,) = struct.unpack_from('<I', buf, type_ids_off + 4 * class_idx)
        desc = read_string(buf, string_ids_off, desc_idx)  # Lcom/foo/Bar;
        name = desc[1:-1].replace('/', '.')
        if mapping:
            name = mapping.get(name, name)
        parts = name.split('.')[:-1]
        pkg = '.'.join(parts[:depth]) if parts else '(sin paquete)'

        size = 32  # class_def
        methods = 0
        if class_data_off:
            p = class_data_off
            sf, p = uleb(buf, p)
            inf, p = uleb(buf, p)
            dm, p = uleb(buf, p)
            vm, p = uleb(buf, p)
            for _ in range(sf + inf):
                _, p = uleb(buf, p)
                _, p = uleb(buf, p)
                size += 4
            for _ in range(dm + vm):
                _, p = uleb(buf, p)
                _, p = uleb(buf, p)
                code_off, p = uleb(buf, p)
                methods += 1
                size += 8
                if code_off:
                    (tries_size,) = struct.unpack_from('<H', buf, code_off + 6)
                    (insns_size,) = struct.unpack_from('<I', buf, code_off + 12)
                    size += 16 + insns_size * 2 + tries_size * 8
        by_pkg[pkg] += size
        counts[pkg][0] += 1
        counts[pkg][1] += methods


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(1)
    path = args[0]
    depth = int(args[args.index('--depth') + 1]) if '--depth' in args else 3
    top = int(args[args.index('--top') + 1]) if '--top' in args else 40
    mapping = load_mapping(args[args.index('--mapping') + 1]) if '--mapping' in args else None

    z = zipfile.ZipFile(path)
    dex_entries = [i for i in z.infolist()
                   if i.filename.endswith('.dex') and (i.filename.startswith('base/dex/') or '/' not in i.filename)]
    if not dex_entries:
        sys.exit('No se encontraron classes*.dex en ' + path)

    total = sum(i.file_size for i in dex_entries)
    print(f'Archivo: {path}')
    for i in dex_entries:
        print(f'  {i.file_size / 1e6:7.2f} MB  {i.filename}')
    estado = 'OK' if total <= LIMIT_BYTES else 'SUPERA EL LIMITE'
    print(f'TOTAL DEX: {total / 1e6:.2f} MB ({total / 1048576:.2f} MiB) -> {estado} (límite 10 MiB)\n')

    by_pkg = defaultdict(int)
    counts = defaultdict(lambda: [0, 0])
    for i in dex_entries:
        analyze_dex(z.read(i.filename), by_pkg, counts, depth, mapping)

    measured = sum(by_pkg.values())
    if mapping:
        print(f'Mapping R8: {len(mapping)} clases traducidas a su nombre original.')
    print(f'Bytecode por paquete (profundidad {depth}; suma {measured / 1e6:.2f} MB, el resto son strings/tipos compartidos):')
    print(f'{"MB":>7} {"%":>6} {"clases":>7} {"métodos":>8}  paquete')
    for pkg, size in sorted(by_pkg.items(), key=lambda kv: -kv[1])[:top]:
        c, m = counts[pkg]
        print(f'{size / 1e6:7.2f} {100 * size / measured:5.1f}% {c:7d} {m:8d}  {pkg}')


if __name__ == '__main__':
    main()
