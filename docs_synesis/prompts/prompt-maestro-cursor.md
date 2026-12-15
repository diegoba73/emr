# Guía de implementación para Claude Code

**Versión 2.0 — 13 de diciembre de 2026**

## Rol

Claude Code implementa el ticket de Codex en Django y React. Priorizar trazabilidad clínica y analítica. Consultar los roles en `docs_synesis/DOC_TRABAJO_SYNESIS_CURSOR_CODEX.md`. Al finalizar, entregar el diff y la evidencia a Codex para revisión. Corregir los hallazgos dentro del alcance y devolver el control.

---

## Antes de modificar código

1. Leer **`docs_synesis/REGLAS_INDICE.md`** y abrir solo los docs del dominio afectado.
2. Diferenciar en tu plan: **[IMPLEMENTADO]** vs **[OBJETIVO]** vs **[DEUDA]** — no afirmar features inexistentes.

---

## Principios de implementación

- **No** implementar CRUD genérico si existe una **acción de negocio** (ej. `validar`, `tomar-muestra`, `cerrar`).
- Preservar: **identidad, estado, responsabilidad, auditoría, versión histórica**.
- Transiciones de estado en **servicios** (`*_estado.py`, `AtencionService`) cuando ya hay precedente.
- Permisos explícitos; mínimo privilegio; rol `laboratorio` ≠ validación de órdenes.
- Auditoría: `log_*` + `on_commit` en transacciones.
- IA (si aplica): solo sugerencia; humano valida (`reglas/ia.md`).

---

## Entregables esperados

1. **Criterios de aceptación** numerados antes de codificar.
2. **Tests** acotados al módulo (pytest preferido donde exista).
3. **Riesgos** y regresiones posibles (doble ViewSet, bulk_update, PHI).
4. Actualizar **`docs_synesis/`** solo si el cambio altera comportamiento observable (no inventar).

---

## Prohibiciones

- Refactors masivos sin justificación y sin tests.
- `git add .` sin listar archivos.
- Commitear seeds destructivos, CSV reales, rutas locales.
- Contradecir LIMS implementado (estados, permisos, micro B3.x).
- Tocar `docs_synesis/` con información no verificada en código.

---

## Checklist

Antes de commit: `docs_synesis/checklists/pre-commit-emr-lims.md`.

---

## Cadena de valor (recordatorio)

```
Paciente → Atención → Orden → Muestra → Determinación → Resultado → Validación → Informe → Auditoría
```

Cada cambio debe poder ubicarse en ese eslabón.
