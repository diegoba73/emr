# Reglas — Inventario (reactivos vs insumos)

**Versión:** dic 2026  
**SoT:** `laboratorio/models_inventario.py`, `laboratorio/inventario_service.py`, UI `/laboratorio/inventario`.

---

## Dos familias distintas

| | **Reactivos** | **Insumos** |
|---|----------------|-------------|
| Qué son | Kits / cartuchos / diluyentes de determinaciones | Tubos, medios de cultivo, otros |
| Tipo en BD | `InsumoLab.tipo = REACTIVO` | `TUBO`, `MEDIO`, `OTRO` |
| Cuándo baja el stock | Al **cargar el primer valor** del ensayo (si hay vínculo) | Toma de muestra / siembra (hooks previos) |
| Pantalla | Pestaña Reactivos + Consumo por ensayo | Pestaña Insumos |

En código el modelo sigue llamándose `InsumoLab` (histórico); en la UI se habla de **reactivo** vs **insumo** según el tipo.

---

## Presentación

- **Unidad** (`unidad`): en qué contás el stock — `cartucho`, `caja`, `pack`, `kit`, `test`, `ml`. `test` son unidades sueltas; una caja de 60 tests va como `caja` con Det. / envase 60.
- **Det. / envase** (`determinaciones_por_envase`): cuántas determinaciones rinde cada cartucho, caja, pack o kit. **Obligatorio** en reactivos contados en envases, al darlos de alta, al cambiar su unidad y al vincularlos a un ensayo; no aplica a `test` ni `ml`.
- **Volumen** (`volumen_por_unidad`): dato histórico en ml, fuera de la UI desde dic 2026. Se conserva en BD y API; no interviene en el descuento.
- **REF comercial** (`ref_comercial`): referencia del fabricante (Wiener, VIDAS, Finecare, etc.). Independiente del **código interno** (`codigo` SKU). Opcional; vacío en registros legacy. No confundir con controles/calibradores QC.
- Contenido (solo A / A+B) y línea (dedicada / abierta): visibles en el alta, no ocultos.

Al cargar un lote ingresás la cantidad **en esa unidad** (ej. 10 cartuchos, o 500 ml).

### Descuento por determinación

Con `determinaciones_por_envase = N`, cada resultado resta determinaciones y no envases:

- `LoteInsumo.cantidad` sigue en envases e **incluye el abierto**; `determinaciones_usadas` es lo ya consumido de ese envase. Disponibles = `cantidad × N − usadas`.
- El envase abierto cuenta para `stock_min` hasta agotarse.
- `MovimientoStock.en_determinaciones` indica la unidad de cada egreso. El ritmo de consumo solo suma egresos en la unidad vigente, así que se recalcula desde que se carga el rendimiento.
- Calibraciones, controles y repeticiones no descuentan solos: se corrigen editando **Det. usadas (envase abierto)** en el lote.
- Vínculos previos con rendimiento `NULL` siguen restando envases enteros, redondeando hacia arriba, hasta que se cargue el dato (la UI los marca **Falta**).
- Reactivo compartido por un panel (ej. hemograma): vincular **un solo** ensayo, porque resta una vez por cada resultado.

---

## Consumo por ensayo (antes “receta”)

No es una fórmula química. Es la pregunta: **“cuando cargo este ensayo, ¿de qué reactivo resto stock y cuánto?”**

- 0 vínculos → no descuenta.
- 1 vínculo típico (un cartucho).
- N vínculos si hay varios envases físicos distintos (ej. diluyente + lisante).

Tabla `ConsumoInsumoExamen`: ensayo → reactivo + cantidad por determinación (en determinaciones si el reactivo tiene Det. / envase; si no, en unidades de stock).

---

## Contenido y línea

`composicion` (solo A / A+B) y `canal_analizador` (dedicada / abierta) van en el formulario de alta, siempre visibles. No son exclusivos de un solo equipo.

---

## Cuándo descuenta (reactivos)

| Acción | ¿Descuenta reactivo? |
|--------|----------------------|
| Primera carga de valor (vacío → valor) | Sí, según vínculos |
| Edición posterior del mismo resultado | No |
| Validar / FINALIZADO | No |

Soft si falta stock (`LAB_INVENTARIO_STRICT` puede endurecer). FEFO por vencimiento de lote.

---

## Pedidos / alertas

`GET …/insumos/alertas/` → `bajo_minimo`, `por_vencer`, `pedidos` (la UI separa reactivos vs insumos).

---

## Editar / eliminar (catálogo)

Reactivos, insumos, lotes y vínculos de consumo se editan/eliminan en la UI. Si DELETE falla por movimientos u otras FK (`409 PROTECTED`), se ofrece **desactivar** (`activo=false`). Los **movimientos** son historial: solo lectura.
