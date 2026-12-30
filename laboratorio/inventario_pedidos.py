"""Pedidos de compra del inventario LIMS: alta, recepción por lote, anulación y Excel.

El pedido se registra y se descarga como .xlsx; el sistema no lo envía a nadie.
Orden de bloqueo: pedido → productos (id ascendente) → lotes. Es compatible con el resto
del inventario (producto antes que lote) y evita que una recepción doble sume stock dos
veces: el segundo intento espera el bloqueo del pedido y encuentra el estado RECIBIDO.
"""
from __future__ import annotations

from datetime import date
from io import BytesIO
from typing import Any

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from laboratorio.inventario_service import (
    incompatibilidad_linea_pedido,
    normalizar_unidad,
    registrar_ingreso,
    reposicion_productos,
)
from laboratorio.models_inventario import (
    InsumoLab,
    LoteInsumo,
    PedidoCompra,
    PedidoCompraLinea,
    ProveedorInventario,
    normalizar_proveedor,
    proveedor_display,
)

MAX_LINEAS_PEDIDO = 300
MAX_DIAS_CONFIG = 365
# Tope de PositiveIntegerField en PostgreSQL (cantidad de línea y de lote).
MAX_CANTIDAD = 2147483647
# Tipos que exigen vencimiento al recibir (tubos y otros pueden no tenerlo).
TIPOS_CON_VENCIMIENTO = (InsumoLab.Tipo.REACTIVO, InsumoLab.Tipo.MEDIO)


class PedidoConflicto(Exception):
    """El pedido no está en un estado que admita la acción (HTTP 409)."""


def _entero_positivo(valor) -> int | None:
    """Entero 1..MAX_CANTIDAD estricto: rechaza bool, decimales y texto no numérico."""
    if isinstance(valor, bool):
        return None
    if isinstance(valor, int):
        n = valor
    elif isinstance(valor, str) and valor.strip().isascii() and valor.strip().isdigit():
        n = int(valor.strip())
    else:
        return None
    return n if 1 <= n <= MAX_CANTIDAD else None


def _id(valor) -> int | None:
    if isinstance(valor, bool):
        return None
    try:
        n = int(valor)
    except (TypeError, ValueError):
        return None
    if isinstance(valor, float) and valor != n:
        return None
    return n if n >= 1 else None


def dias_config(valor, campo: str) -> int:
    """Días de demora o seguridad: entero entre 0 y 365."""
    if isinstance(valor, bool):
        n = None
    elif isinstance(valor, int):
        n = valor
    elif isinstance(valor, str) and valor.strip().isdigit():
        n = int(valor.strip())
    else:
        n = None
    if n is None or n < 0 or n > MAX_DIAS_CONFIG:
        raise ValidationError({campo: f"Ingresá un número entero de días entre 0 y {MAX_DIAS_CONFIG}."})
    return n


def _obtener_proveedor(nombre: str, *, user=None, bloquear: bool = False) -> ProveedorInventario:
    """Proveedor por nombre normalizado; si no existe se crea con la demora por defecto."""
    clave = normalizar_proveedor(nombre)
    qs = ProveedorInventario.objects.filter(nombre_normalizado=clave)
    if bloquear:
        qs = qs.select_for_update()
    obj = qs.first()
    if obj is not None:
        return obj
    try:
        with transaction.atomic():
            return ProveedorInventario.objects.create(
                nombre=nombre, actualizado_por=user if _autenticado(user) else None
            )
    except IntegrityError:
        # Otro pedido o configuración lo creó a la vez.
        qs = ProveedorInventario.objects.filter(nombre_normalizado=clave)
        return (qs.select_for_update() if bloquear else qs).get()


def _autenticado(user) -> bool:
    return bool(user is not None and getattr(user, "is_authenticated", False))


@transaction.atomic
def guardar_demora_proveedor(*, nombre, demora_dias, user=None) -> tuple[ProveedorInventario, bool]:
    """Crea o actualiza la demora del proveedor (nombre normalizado). Devuelve (obj, creado)."""
    display = proveedor_display(nombre)
    if not display:
        raise ValidationError({"nombre": "Indicá el proveedor."})
    if len(display) > 120:
        raise ValidationError({"nombre": "Máximo 120 caracteres."})
    demora = dias_config(demora_dias, "demora_dias")
    existia = ProveedorInventario.objects.filter(
        nombre_normalizado=normalizar_proveedor(display)
    ).exists()
    obj = _obtener_proveedor(display, user=user, bloquear=True)
    obj.demora_dias = demora
    obj.actualizado_por = user if _autenticado(user) else None
    obj.save(update_fields=["demora_dias", "actualizado_por", "updated_at"])
    return obj, not existia


def _lineas_solicitadas(lineas) -> list[tuple[int, int]]:
    if not isinstance(lineas, list) or not lineas:
        raise ValidationError({"lineas": "Elegí al menos un producto."})
    if len(lineas) > MAX_LINEAS_PEDIDO:
        raise ValidationError({"lineas": f"Máximo {MAX_LINEAS_PEDIDO} productos por pedido."})
    vistos: set[int] = set()
    out: list[tuple[int, int]] = []
    for item in lineas:
        if not isinstance(item, dict):
            raise ValidationError({"lineas": "Formato de línea inválido."})
        insumo_id = _id(item.get("insumo"))
        if insumo_id is None:
            raise ValidationError({"lineas": "Producto inválido."})
        cantidad = _entero_positivo(item.get("cantidad"))
        if cantidad is None:
            raise ValidationError(
                {
                    "lineas": (
                        f"La cantidad debe ser un número entero entre 1 y {MAX_CANTIDAD}."
                    )
                }
            )
        if insumo_id in vistos:
            raise ValidationError({"lineas": "Un producto aparece dos veces en el pedido."})
        vistos.add(insumo_id)
        out.append((insumo_id, cantidad))
    return out


def _mismo_contenido(
    pedido: PedidoCompra, clave_prov: str, lineas: list[tuple[int, int]], observaciones: str
) -> bool:
    actuales = sorted(pedido.lineas.values_list("insumo_id", "cantidad"))
    return (
        pedido.proveedor.nombre_normalizado == clave_prov
        and actuales == sorted(lineas)
        and (pedido.observaciones or "") == observaciones
    )


@transaction.atomic
def crear_pedido(
    *,
    proveedor,
    lineas,
    user=None,
    observaciones="",
    clave_idempotencia=None,
) -> tuple[PedidoCompra, bool]:
    """Registra un pedido PENDIENTE. Devuelve (pedido, creado).

    Con `clave_idempotencia`, reenviar el mismo pedido devuelve el ya registrado; si la
    clave se reusa con otro contenido, 409.
    """
    nombre = proveedor_display(proveedor)
    clave_prov = normalizar_proveedor(nombre)
    if not clave_prov:
        raise ValidationError({"proveedor": "Indicá el proveedor."})
    solicitadas = _lineas_solicitadas(lineas)
    clave = str(clave_idempotencia or "").strip() or None
    if clave and len(clave) > 64:
        raise ValidationError({"clave_idempotencia": "Máximo 64 caracteres."})
    observaciones = str(observaciones or "").strip()
    if len(observaciones) > 255:
        raise ValidationError({"observaciones": "Máximo 255 caracteres."})

    def repetido() -> tuple[PedidoCompra, bool] | None:
        if not clave:
            return None
        previo = (
            PedidoCompra.objects.select_related("proveedor")
            .filter(clave_idempotencia=clave)
            .first()
        )
        if previo is None:
            return None
        if not _mismo_contenido(previo, clave_prov, solicitadas, observaciones):
            raise PedidoConflicto("Esa clave ya se usó para otro pedido. Volvé a armarlo.")
        return previo, False

    ya = repetido()
    if ya:
        return ya

    ids = sorted(i for i, _ in solicitadas)
    insumos = {
        i.pk: i for i in InsumoLab.objects.select_for_update().filter(pk__in=ids).order_by("pk")
    }
    errores = []
    for insumo_id, _ in solicitadas:
        insumo = insumos.get(insumo_id)
        if insumo is None:
            errores.append(f"Producto {insumo_id} inexistente.")
        elif not insumo.activo:
            errores.append(f"{insumo.nombre} está inactivo.")
        elif normalizar_proveedor(insumo.proveedor) != clave_prov:
            errores.append(f"{insumo.nombre} no es del proveedor {nombre}.")
        elif not normalizar_unidad(insumo.unidad):
            errores.append(f"{insumo.nombre} no tiene unidad.")
    if errores:
        raise ValidationError({"lineas": errores})

    prov = _obtener_proveedor(nombre, user=user)
    sugeridos = {
        p["insumo_id"]: p["cantidad_sugerida"]
        for p in reposicion_productos(
            InsumoLab.objects.filter(pk__in=ids).select_related("equipo")
        )
    }
    try:
        with transaction.atomic():
            pedido = PedidoCompra.objects.create(
                proveedor=prov,
                proveedor_nombre=prov.nombre,
                observaciones=observaciones,
                clave_idempotencia=clave,
                creado_por=user if _autenticado(user) else None,
            )
    except IntegrityError:
        # Doble envío simultáneo con la misma clave: devolver el que quedó registrado.
        ya = repetido()
        if ya:
            return ya
        raise
    pedido.numero = f"PC-{pedido.pk:06d}"
    pedido.save(update_fields=["numero", "updated_at"])
    PedidoCompraLinea.objects.bulk_create(
        [
            PedidoCompraLinea(
                pedido=pedido,
                insumo=insumos[insumo_id],
                tipo=insumos[insumo_id].tipo,
                codigo=insumos[insumo_id].codigo,
                ref_comercial=insumos[insumo_id].ref_comercial or "",
                nombre=insumos[insumo_id].nombre,
                unidad=insumos[insumo_id].unidad,
                determinaciones_por_envase=insumos[insumo_id].determinaciones_por_envase,
                cantidad=cantidad,
                cantidad_sugerida=(
                    min(sugeridos[insumo_id], MAX_CANTIDAD) if insumo_id in sugeridos else None
                ),
            )
            for insumo_id, cantidad in solicitadas
        ]
    )
    return pedido, True


def _fecha(valor) -> date | None | str:
    """Fecha ISO (YYYY-MM-DD) o None si viene vacía; 'invalida' si no se puede leer."""
    if valor in (None, ""):
        return None
    if isinstance(valor, str):
        try:
            return date.fromisoformat(valor.strip())
        except ValueError:
            return "invalida"
    return "invalida"


def _bloquear_pedido(pedido_id: int) -> PedidoCompra:
    pedido = (
        PedidoCompra.objects.select_for_update(of=("self",))
        .select_related("proveedor")
        .filter(pk=pedido_id)
        .first()
    )
    if pedido is None:
        raise PedidoCompra.DoesNotExist
    return pedido


@transaction.atomic
def recibir_pedido(*, pedido_id: int, lineas, user=None) -> PedidoCompra:
    """Recepción completa: cada línea entra con su lote y vencimiento (un INGRESO).

    Todo o nada: cualquier error deja el pedido PENDIENTE y el stock sin tocar.
    """
    pedido = _bloquear_pedido(pedido_id)
    if pedido.estado == PedidoCompra.Estado.RECIBIDO:
        raise PedidoConflicto("El pedido ya fue recibido.")
    if pedido.estado != PedidoCompra.Estado.PENDIENTE:
        raise PedidoConflicto("El pedido está anulado: no se puede recibir.")

    lineas_db = {l.pk: l for l in pedido.lineas.all().order_by("id")}
    if not isinstance(lineas, list) or not lineas:
        raise ValidationError({"lineas": "Indicá lote y vencimiento de cada producto."})
    hoy = timezone.localdate()
    datos: dict[int, tuple[str, date | None]] = {}
    errores: list[str] = []
    for item in lineas:
        if not isinstance(item, dict):
            raise ValidationError({"lineas": "Formato de línea inválido."})
        linea_id = _id(item.get("linea") if "linea" in item else item.get("linea_id"))
        linea = lineas_db.get(linea_id) if linea_id is not None else None
        if linea is None:
            raise ValidationError({"lineas": "Una línea no pertenece a este pedido."})
        if linea_id in datos:
            raise ValidationError({"lineas": f"{linea.nombre} aparece dos veces."})
        codigo_lote = str(item.get("codigo_lote") or "").strip()
        fecha = _fecha(item.get("fecha_vencimiento"))
        if not codigo_lote:
            errores.append(f"{linea.nombre}: falta el lote.")
        elif len(codigo_lote) > 80:
            errores.append(f"{linea.nombre}: lote de más de 80 caracteres.")
        if fecha == "invalida":
            errores.append(f"{linea.nombre}: vencimiento inválido.")
        elif fecha is None and linea.tipo in TIPOS_CON_VENCIMIENTO:
            errores.append(f"{linea.nombre}: falta el vencimiento.")
        elif fecha is not None and fecha < hoy:
            errores.append(f"{linea.nombre}: el lote ya está vencido.")
        datos[linea_id] = (codigo_lote, None if fecha == "invalida" else fecha)
    faltan = [l.nombre for pk, l in lineas_db.items() if pk not in datos]
    if faltan:
        errores.append("La recepción debe ser completa. Falta: " + ", ".join(faltan) + ".")
    if errores:
        raise ValidationError({"lineas": errores})

    insumo_ids = sorted({l.insumo_id for l in lineas_db.values()})
    insumos = {
        i.pk: i
        for i in InsumoLab.objects.select_for_update().filter(pk__in=insumo_ids).order_by("pk")
    }
    lotes: dict[int, LoteInsumo | None] = {}
    for pk, linea in lineas_db.items():
        insumo = insumos[linea.insumo_id]
        codigo_lote, fecha = datos[pk]
        if not insumo.activo:
            errores.append(f"{linea.nombre}: el producto está inactivo.")
            continue
        # Misma regla que los pendientes: otra presentación no entra como la vigente.
        motivo_incompatible = incompatibilidad_linea_pedido(
            linea, insumo, pedido.proveedor.nombre_normalizado
        )
        if motivo_incompatible:
            errores.append(
                f"{linea.nombre}: {motivo_incompatible}. Anulá el pedido y armalo de nuevo."
            )
            continue
        lote = (
            LoteInsumo.objects.select_for_update()
            .filter(insumo_id=insumo.pk, codigo_lote=codigo_lote)
            .first()
        )
        if lote is not None:
            if not lote.activo:
                errores.append(f"{linea.nombre}: el lote {codigo_lote} existe y está inactivo.")
            elif lote.fecha_vencimiento != fecha:
                vence = lote.fecha_vencimiento.isoformat() if lote.fecha_vencimiento else "sin fecha"
                errores.append(
                    f"{linea.nombre}: el lote {codigo_lote} ya existe con vencimiento {vence}."
                )
            elif lote.cantidad + linea.cantidad > MAX_CANTIDAD:
                errores.append(
                    f"{linea.nombre}: el lote {codigo_lote} superaría {MAX_CANTIDAD} unidades."
                )
        lotes[pk] = lote
    if errores:
        raise ValidationError({"lineas": errores})

    motivo = f"Recepción pedido {pedido.numero} ({pedido.proveedor_nombre})"[:255]
    for pk, linea in lineas_db.items():
        codigo_lote, fecha = datos[pk]
        lote = lotes[pk]
        if lote is None:
            lote = LoteInsumo.objects.create(
                insumo_id=linea.insumo_id,
                codigo_lote=codigo_lote,
                cantidad=0,
                fecha_vencimiento=fecha,
            )
        mov = registrar_ingreso(lote=lote, cantidad=linea.cantidad, user=user, motivo=motivo)
        linea.lote = lote
        linea.movimiento = mov
        linea.codigo_lote = codigo_lote
        linea.fecha_vencimiento = fecha
        linea.save(update_fields=["lote", "movimiento", "codigo_lote", "fecha_vencimiento"])

    pedido.estado = PedidoCompra.Estado.RECIBIDO
    pedido.recibido_por = user if _autenticado(user) else None
    pedido.recibido_at = timezone.now()
    pedido.save(update_fields=["estado", "recibido_por", "recibido_at", "updated_at"])
    return pedido


@transaction.atomic
def anular_pedido(*, pedido_id: int, user=None) -> PedidoCompra:
    pedido = _bloquear_pedido(pedido_id)
    if pedido.estado != PedidoCompra.Estado.PENDIENTE:
        raise PedidoConflicto("Solo se anula un pedido pendiente.")
    pedido.estado = PedidoCompra.Estado.ANULADO
    pedido.anulado_por = user if _autenticado(user) else None
    pedido.anulado_at = timezone.now()
    pedido.save(update_fields=["estado", "anulado_por", "anulado_at", "updated_at"])
    return pedido


def _texto(cell, valor) -> None:
    """Escribe el valor como dato: un texto que empieza con '=' no se vuelve fórmula."""
    cell.value = None if valor == "" else valor
    if isinstance(valor, str) and valor.startswith("="):
        cell.data_type = "s"


def nombre_archivo_excel(pedido: PedidoCompra) -> str:
    return f"pedido_{pedido.numero or pedido.pk}.xlsx"


def excel_pedido(pedido: PedidoCompra) -> bytes:
    """Planilla del pedido: proveedor, número, fecha y líneas. Solo datos, sin fórmulas."""
    import openpyxl
    from openpyxl.styles import Font

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Pedido"
    ws["A1"] = "Pedido de compra"
    ws["A1"].font = Font(bold=True, size=13)
    fecha = timezone.localtime(pedido.created_at).strftime("%d/%m/%Y")
    cabecera: list[tuple[str, Any]] = [
        ("Proveedor", pedido.proveedor_nombre),
        ("Número", pedido.numero or str(pedido.pk)),
        ("Fecha", fecha),
    ]
    if pedido.observaciones:
        cabecera.append(("Observaciones", pedido.observaciones))
    fila = 2
    for etiqueta, valor in cabecera:
        ws.cell(row=fila, column=1, value=etiqueta).font = Font(bold=True)
        _texto(ws.cell(row=fila, column=2), valor)
        fila += 1
    fila += 1
    columnas = ["Código", "REF", "Nombre", "Unidad", "Cantidad"]
    for col, titulo in enumerate(columnas, start=1):
        ws.cell(row=fila, column=col, value=titulo).font = Font(bold=True)
    for linea in pedido.lineas.all().order_by("nombre", "id"):
        fila += 1
        for col, valor in enumerate(
            [linea.codigo, linea.ref_comercial, linea.nombre, linea.unidad], start=1
        ):
            _texto(ws.cell(row=fila, column=col), valor)
        ws.cell(row=fila, column=5, value=int(linea.cantidad))
    for letra, ancho in zip("ABCDE", (16, 16, 48, 12, 10)):
        ws.column_dimensions[letra].width = ancho
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
