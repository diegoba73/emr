# Reglas — Inventario (reactivos vs insumos)

**Versión:** dic 2026\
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
- **Det. / envase** (`determinaciones_por_envase`): cuántas determinaciones rinde cada cartucho, caja, pack o kit. **Obligatorio** en reactivos contados en envases: en el alta, en un cambio real de unidad o de tipo (no cuenta reenviar la misma unidad, ni mayúsculas o espacios), si se intenta borrar, al reactivar un reactivo con vínculos activos y en todo vínculo nuevo (ver «Consumo por ensayo»); no aplica a `test` ni `ml`. Un reactivo previo sin el dato admite cambios de REF y metadatos, desactivarlo y reenviar los mismos valores (la UI manda solo lo cambiado).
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
- La cantidad por determinación admite decimales, pero el stock es entero: cada resultado descuenta la cantidad **redondeada hacia arriba** (0,5 → 1 det.). La receta no se modifica; la tabla de vínculos lo muestra como «0.5 det. (descuenta 1)».
- Reactivo compartido por un panel (ej. hemograma): vincular **un solo** ensayo, porque resta una vez por cada resultado.
- **Envase abierto coherente:** `determinaciones_usadas` > 0 exige lote con envases (`cantidad` > 0) y producto con rendimiento, y debe ser menor que el rendimiento. Con `cantidad` 0 se pone en 0 (reset al agotar), así un envase nuevo rinde completo.
- **Cambio de rendimiento, unidad o tipo:** si algún lote (activo o no) tiene un envase abierto que no encaja (usadas ≥ nuevo rendimiento, o usadas > 0 y el producto queda sin rendimiento), se rechaza (400) hasta conciliar ese envase en el lote. No se reinterpreta lo usado en silencio. La API bloquea los lotes del insumo antes de validar, en el mismo orden FEFO que los egresos.
- **Reasignar un lote a otro producto** solo si no tiene movimientos (si los tiene, 400: cargar un lote nuevo en el producto correcto y ajustar este). Sin movimientos, valida lo usado del envase abierto contra el rendimiento del nuevo producto.
- Alta y edición de lote bloquean primero el producto (origen y destino, por id) y después el lote, dentro de la transacción; si el lote cambió de producto entretanto, 409.
- **Lotes inactivos con envase abierto** pueden impedir bajar el rendimiento: la UI los avisa y permite mostrarlos («Mostrar lotes inactivos», marcados «Inactivo · no cuenta en stock») para conciliarlos sin reactivarlos. Por defecto se listan solo activos.
- **Cambiar la unidad** de un producto con existencia pide confirmación: la cantidad no se convierte.

### Edición de lotes

- Cantidad y det. usadas: enteros ≥ 0 (vacío, negativo o decimal se rechaza, no se convierte a 0). Se puede editar un lote a 0 envases o cambiar datos de un lote agotado; el alta exige cantidad > 0.
- Se guarda **solo lo enviado** (`update_fields`): un PATCH de fecha, código o ubicación no reescribe `cantidad` ni `determinaciones_usadas`, aunque haya egresos en curso. La UI compara contra la copia tomada al abrir la edición y manda solo lo cambiado.
- Si se corrige a mano `cantidad` o `determinaciones_usadas`, la UI manda lo que vio al abrir (`cantidad_leida`, `determinaciones_usadas_leidas`); si el lote cambió entretanto, la API responde **409** y no pisa el consumo. Sin esos campos (otros clientes) se acepta como antes.
- Todo cambio de stock por edición deja un movimiento **AJUSTE** (cantidad = envases resultantes; el motivo detalla envases y det. usadas antes→después). Los movimientos previos no se tocan.
- Edición de lote, ingresos, ajustes y descartes bloquean la fila dentro de la transacción (`select_for_update` en `atomic`).

### Migraciones 0081 y 0082

- `0081` agrega las columnas (tal como se aplicó en bases locales; no se edita). `determinaciones_por_envase` es nullable; los consumos previos quedan sin rendimiento y descuentan como antes.
- `0082` agrega el `DEFAULT` en la BD (`db_default` 0 / `false`) a `determinaciones_usadas` y `en_determinaciones` (NOT NULL), también en bases que ya tenían `0081`. Solo esquema (`AlterField`), sin cambios de datos. Con él, el backend anterior, que no conoce esas columnas, puede seguir insertando lotes y movimientos.
- Aplicar **0081 y 0082 juntas**, sin backends viejos escribiendo entre una y otra (entre ambas no hay DEFAULT). Revertir `0082` quita los DEFAULT.

---

## Consumo por ensayo (antes “receta”)

No es una fórmula química. Es la pregunta: **“cuando cargo este ensayo, ¿de qué reactivo resto stock y cuánto?”**

- 0 vínculos → no descuenta.
- 1 vínculo típico (un cartucho).
- N vínculos si hay varios envases físicos distintos (ej. diluyente + lisante).

Tabla `ConsumoInsumoExamen`: ensayo → reactivo + cantidad por determinación (en determinaciones si el reactivo tiene Det. / envase; si no, en unidades de stock).

Un **vínculo nuevo** (alta, otro reactivo, otro ensayo aunque se omita el reactivo, o reactivar uno inactivo) exige Det. / envase si el reactivo se cuenta en envases. Los vínculos previos sin el dato siguen descontando y admiten cambios inocuos: cantidad, etiqueta, desactivar o reenviar el mismo ensayo y reactivo.

---

## Catálogo Wiener CM260

Datos en `laboratorio/reactivos_wiener_cm260.py` (planilla del laboratorio, dic 2026: 25 REF dedicadas y 4 abiertas). El stock se cuenta por **cartucho** (un juego R1 + R2); Det. / envase es el rendimiento de un juego, sin la fracción sobrante, y `unidades_por_caja` son los juegos del kit.

`python manage.py actualizar_reactivos_wiener_cm260` simula; con `--apply` escribe. Reconoce el producto por código `R-<REF>` (salvo las tres excepciones de abajo) o por REF, y conserva nombre, código, mínimo y proveedor. No toca lotes, movimientos, vínculos ni QC. No escribe (conflicto) si la REF está repetida, la unidad no es cartucho y el producto tiene lotes o pedidos (sin ellos la pasa a cartucho), el producto es de otro equipo, el envase abierto no encaja o hay pedidos pendientes con otro rendimiento. Los Wiener del CM260 que no están en la planilla se informan y no se modifican.

**Tres excepciones de código.** El código `R-<REF>` de estas REF dedicadas ya identifica a otra presentación, así que usan siempre `W-CM260-<REF>`, aunque `R-<REF>` esté libre:

| REF nueva | Código y nombre al crear | Ficha preservada (código → REF) |
|-----------|--------------------------|---------------------------------|
| 1009804 | `W-CM260-1009804` · Wiener HDL Fast dedicado CM260 (2 juegos, 90 det./cartucho) | `R-1009804` → 1008102 |
| 1008145 | `W-CM260-1008145` · Wiener Magnesio dedicado CM260 (1 juego, 123 det./cartucho) | `R-1008145` → 1580001 |
| 1008123 | `W-CM260-1008123` · Wiener UIBC dedicado CM260 (1 juego, 140 det./cartucho) | `R-1008123` → 1492361 |

- El código y el nombre de la tabla se usan solo al crear: si la REF nueva ya está cargada con otro código, se reutiliza esa ficha y conserva los suyos. Si el código `W-CM260-<REF>` ya existe con otra REF o sin REF, es conflicto.
- Las fichas preservadas se reconocen solo si coinciden **código y REF**. No se escribe ningún campo, tampoco con `--apply`: cuentan como «sin cambios» y se informa en qué difieren de la planilla.

Un reactivo **ya vinculado** que pasa de no tener rendimiento a tenerlo empieza a descontar determinaciones en lugar de cartuchos enteros. HDL, magnesio y UIBC tienen dos REF: vincular solo la que esté en uso, porque dos vínculos activos descuentan de ambas.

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

Soft si falta stock (`LAB_INVENTARIO_STRICT` puede endurecer). FEFO por vencimiento de lote, solo sobre lotes **útiles**.

---

## Lotes vencidos

- Un lote está **vencido** si `fecha_vencimiento` < hoy (fecha local, `America/Argentina/Buenos_Aires`). El que vence hoy todavía se usa.
- Los vencidos no cuentan en el stock útil (`stock_actual` de la API, determinaciones disponibles, mínimo, autonomía, sugerido) ni se descuentan en el egreso automático (FEFO). Si solo quedan vencidos, el egreso avisa «stock insuficiente» (soft) y no toca esos lotes.
- Se conservan con su historial: la API de productos informa `stock_vencido`, la de lotes `vencido`, y Pedidos / alertas los lista aparte (`vencidos`). La UI de Lotes los marca «Vencido · no cuenta en stock». Se dan de baja con DESCARTE o AJUSTE.

---

## Pedidos / alertas

`GET …/insumos/alertas/` devuelve **todos** los productos activos (`productos`, también los OK), agrupables por proveedor (`proveedores`), más `pedidos` (solo los que hay que pedir), `bajo_minimo`, `por_vencer` (de hoy a 30 días), `vencidos` y `parametros`. Las claves y campos previos de `pedidos`, `bajo_minimo` y `por_vencer` se mantienen; cambia el cálculo de `cantidad_sugerida` (abajo) y `por_vencer` ya no incluye lotes vencidos.

### Plazos

- **Demora por proveedor** (`ProveedorInventario.demora_dias`, default 7): se configura en la pantalla. El proveedor se identifica por su nombre **normalizado** (espacios colapsados, sin distinguir mayúsculas): «Wiener Lab» y « wiener  LAB » son el mismo. Al guardar un producto, el nombre del proveedor se guarda sin espacios sobrantes.
- **Seguridad por producto** (`InsumoLab.seguridad_dias`, default 7).
- Ambos: enteros de 0 a 365. Plazo de reposición = demora + seguridad (default 14).

### Consumo y autonomía

- Consumo = egresos de los últimos 30 días calendario (hoy incluido) en la **unidad vigente** (determinaciones si el producto tiene Det. / envase; si no, unidades de stock). No se mezclan unidades.
- Promedio diario = consumo ÷ días desde el primer egreso registrado en esa unidad, hoy incluido, acotado a 1..30. Los días sin consumo cuentan. Así un producto con historia corta no queda subestimado.
- Sin ningún egreso en esa unidad: **sin estimación** (no hay autonomía) y solo rige el mínimo.
- Autonomía (días) = disponible útil ÷ promedio diario. Se muestra con un decimal redondeado hacia el lado de la decisión: si dispara reposición nunca se ve mayor que el plazo, y si no dispara nunca igual o menor (14,05 con plazo 14 se ve 14,1). `dias_restantes_stock` conserva los días enteros hacia abajo. Con historial pero sin consumo en 30 días: «sin consumo».

### Cuándo reponer y cuánto

- Se repone si: stock útil < mínimo, autonomía ≤ demora + seguridad, o agotado con consumo registrado.
- Objetivo: cubrir al menos 30 días desde hoy (o demora + seguridad, si es mayor) y nunca quedar debajo del mínimo. Al objetivo se le restan los disponibles reales (incluye lo que queda del envase abierto) y los **pendientes**, y se redondea hacia arriba en envases / unidades de compra. Cálculo en enteros/fracciones, sin errores de coma flotante.
- Si disparó justo en el límite pero lo disponible ya cubre el objetivo, no hay faltante: sugerido 0 y aviso «Al límite» (nivel Reponer), sin pedido artificial.
- Pendiente = cantidades en pedidos `PENDIENTE` cuya línea coincide con la presentación vigente del producto: mismo proveedor (normalizado), tipo, unidad y det. / envase. Si alguno cambió, ese pedido no cuenta ni se puede recibir (400: anularlo y armarlo de nuevo). Así, después de registrar un pedido no se vuelve a sugerir lo mismo.
- Semáforo (`nivel` + `estado_texto`): **Crítico** (agotado, autonomía ≤ demora o lo que vence dentro de la demora lo deja bajo el mínimo), **Reponer**, **En curso** (lo cubren pendientes reales), **Vigilar** (`AVISO`: algo vence sin usarse en los próximos 30 días pero no exige compra ahora), **OK**. `motivos` explica la causa (bajo mínimo, autonomía con la fecha hasta la que alcanza, sin historial, pendiente, vencido, vencimiento con lote y merma).

### Vencimientos en la sugerencia

- **Stock útil de hoy** no cambia: el lote que vence hoy cuenta y se egresa (FEFO); el de ayer no. La proyección es solo para decidir la compra.
- **Proyección FEFO** en unidad de consumo (incluye el envase abierto): lotes por vencimiento (sin fecha al final). De cada lote se aprovecha como máximo el consumo acumulado hasta su vencimiento inclusive (promedio diario × días hasta esa fecha + 1), sin reusar capacidad de lotes anteriores; el resto es **merma**. Sin historial no se aprovecha nada de lo que vence dentro del horizonte. Exacto con fracciones, sin redondear por lote.
- **Envases en riesgo** (para el mínimo, que cuenta envases físicos incluido el abierto): de cada lote con merma, merma ÷ rendimiento redondeado hacia arriba; sin consumo, todos los envases del lote. Dos lotes abiertos que vencen son 2 envases menos. Igual con unidades sueltas. Se usa para plazo, objetivo y crítico; la demanda sigue en fracciones.
- **Dispara** reposición además si, dentro de demora + seguridad, la merma deja el stock por debajo del mínimo (`vence_bajo_minimo`), aun sin historial. La autonomía usa solo lo aprovechable. No dispara si los lotes se usan a tiempo o si el stock posterior alcanza; un vencimiento fuera del plazo solo avisa (hasta 30 d, `AVISO`).
- `agota_fecha` es null si la fecha excede el calendario (autonomías enormes); `autonomia_dias` se mantiene.
- **Cuánto**: con el disparo, max(faltante para el mínimo sumando los envases en riesgo del objetivo; faltante para el consumo del objetivo con lo aprovechable), en envases hacia arriba, menos pendientes una sola vez. Mínimo y demanda no se suman.
- Casos: CRE mínimo 1, un cartucho de 200 det. que vence hoy, sin historial → sugiere 1, Crítico «Vence hoy · pedir ya». GLU mínimo 10, 50 test que vencen hoy, 7 egresos en 30 d → sugiere 10, Crítico, autonomía «1 d · hasta hoy».
- Textos: fechas «hoy» / «mañana» / «el dd/mm»; nunca «0 d» (menos de un día: «menos de 1 d»; sin stock: «Agotado»).
- Campos agregados (aditivos): `hoy`, `agota_fecha`, `vence_bajo_minimo`, `stock_proyectado_plazo`, `merma_vencimiento_plazo`, `merma_vencimiento` (objetivo), `merma_vencimiento_aviso` (30 d), `proximo_vencimiento_lote`, `proximo_vencimiento_cantidad`; `nivel` suma `AVISO`.

### Pantalla

- Productos en columnas solo si entran todas (consulta de contenedor); si no, tarjetas con etiquetas, sin scroll horizontal ni controles duplicados. Lo mismo para pedidos registrados y sus acciones.
- Al armar un pedido, la casilla y la cantidad quedan junto al nombre. Si no hay nada sugerido a la vista se indica «No hay reposiciones sugeridas. Marcá un producto para pedirlo manualmente e indicá la cantidad»; marcar propone 1, editable.
- Si un recálculo saca de la vista al proveedor del borrador, el borrador sigue visible con Cancelar.

### Pedidos de compra

`/api/lab/inventario/pedidos/` (y `…/proveedores/`): mismo permiso que el resto del inventario (`LimsInventarioPermission`). Sin PHI.

- **Registrar** (`POST`): un proveedor, productos de ese proveedor (nombre normalizado), activos, sin repetir, cantidades enteras de 1 a 2147483647 (tope de PostgreSQL; en unidades de compra). La UI muestra siempre lo que se envía y bloquea búsqueda y filtros mientras se arma el pedido. Guarda usuario, fecha, número `PC-000001` y copia de proveedor y de cada línea (código, REF, nombre, unidad, Det. / envase, sugerido al pedir). `clave_idempotencia` (la UI genera una por pedido armado): reenviar lo mismo devuelve el pedido ya registrado; la misma clave con otro proveedor, líneas u observaciones, 409. No mueve stock.
- **Excel** (`GET …/{id}/excel/`): `.xlsx` (openpyxl) con proveedor, número, fecha y líneas (código, REF, nombre, unidad, cantidad). Solo datos: un texto que empieza con «=» queda como texto, nunca fórmula. El sistema **no envía** el pedido.
- **Recibir** (`POST …/{id}/recibir/`): recepción **completa**, todas las líneas con lote; vencimiento obligatorio en reactivos y medios (opcional en tubos y otros), nunca anterior a hoy. Cada línea suma la cantidad pedida con **un** movimiento INGRESO («Recepción pedido PC-…») en un lote nuevo, o en el lote existente del mismo código si está activo y tiene el mismo vencimiento. Rechaza (400) si el producto quedó inactivo o cambió su presentación (proveedor, tipo, unidad o det. / envase), o si el lote superaría 2147483647 unidades. Todo o nada en una transacción; bloquea pedido → productos → lotes, así una segunda recepción (o simultánea) responde 409 y no suma dos veces. Guarda quién y cuándo recibió, y el lote y movimiento de cada línea.
- **Anular** (`POST …/{id}/anular/`): solo pendientes; deja de contar como pendiente.
- Sin edición ni borrado de pedidos (trazabilidad).

### Migración 0083

Aditiva y reversible: `InsumoLab.seguridad_dias` (con DEFAULT 7 en la BD, para que el backend anterior siga insertando productos) y las tablas `ProveedorInventario`, `PedidoCompra`, `PedidoCompraLinea`. No modifica datos existentes; revertirla quita la columna y las tablas.

---

## Editar / eliminar (catálogo)

Reactivos, insumos, lotes y vínculos de consumo se editan/eliminan en la UI. Si DELETE falla por movimientos u otras FK (`409 PROTECTED`), se ofrece **desactivar** (`activo=false`). Los **movimientos** son historial: solo lectura.
