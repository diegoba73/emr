#!/usr/bin/env python3
"""
Detecta `def`/`class` redefinidos en el mismo ámbito (módulo o cuerpo de clase): la segunda
definición anula a la primera en silencio (p. ej. dos `update` en un ViewSet).

Solo biblioteca estándar. Uso: python scripts/check_redefiniciones.py [rutas...]
Sale con 1 si encuentra redefiniciones.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

EXCLUIR_DIRS = {
    '.git', '.venv', 'venv', 'emr_env', 'site-packages', 'node_modules', 'migrations',
    '__pycache__', 'frontend', 'mobile', 'tmp', 'staticfiles', 'media',
}
# Redefinición intencional: propiedades, overloads de typing, singledispatch.
DECORADORES_PERMITIDOS = {'setter', 'getter', 'deleter', 'register', 'overload'}


def _nombre_decorador(dec: ast.expr) -> str:
    if isinstance(dec, ast.Call):
        dec = dec.func
    if isinstance(dec, ast.Attribute):
        return dec.attr
    if isinstance(dec, ast.Name):
        return dec.id
    return ''


def _redefiniciones(body: list[ast.stmt], ambito: str, ruta: Path) -> list[str]:
    vistos: dict[str, int] = {}
    hallazgos: list[str] = []
    for nodo in body:
        if isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if any(_nombre_decorador(d) in DECORADORES_PERMITIDOS for d in nodo.decorator_list):
                continue
            previo = vistos.get(nodo.name)
            if previo is not None:
                hallazgos.append(
                    f'{ruta}:{nodo.lineno}: {ambito}{nodo.name} redefine la definición de la línea {previo}'
                )
            vistos[nodo.name] = nodo.lineno
            if isinstance(nodo, ast.ClassDef):
                hallazgos.extend(_redefiniciones(nodo.body, f'{ambito}{nodo.name}.', ruta))
    return hallazgos


def _archivos(rutas: list[Path]):
    for base in rutas:
        if base.is_file() and base.suffix == '.py':
            yield base
            continue
        for p in sorted(base.rglob('*.py')):
            if not EXCLUIR_DIRS.intersection(p.relative_to(base).parts[:-1]):
                yield p


def main(argv: list[str]) -> int:
    rutas = [Path(a) for a in argv] or [Path('.')]
    hallazgos: list[str] = []
    for archivo in _archivos(rutas):
        try:
            arbol = ast.parse(archivo.read_text(encoding='utf-8-sig'), filename=str(archivo))
        except SyntaxError as exc:
            hallazgos.append(f'{archivo}:{exc.lineno}: error de sintaxis: {exc.msg}')
            continue
        hallazgos.extend(_redefiniciones(arbol.body, '', archivo))
    for h in hallazgos:
        print(h)
    if hallazgos:
        print(f'{len(hallazgos)} redefinición(es) encontradas.', file=sys.stderr)
        return 1
    print('Sin redefiniciones de def/class en el mismo ámbito.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
