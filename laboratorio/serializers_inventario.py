"""Serializers inventario LIMS."""
from rest_framework import serializers, status
from rest_framework.exceptions import APIException

from laboratorio.inventario_service import (
    determinaciones_disponibles,
    determinaciones_disponibles_lote,
    lote_vencido,
    lotes_incompatibles_con_rendimiento,
    rendimiento_vigente,
    stock_insumo,
    stock_vencido_insumo,
)
from laboratorio.models_inventario import (
    ConsumoInsumoExamen,
    InsumoLab,
    LoteInsumo,
    MovimientoStock,
    PedidoCompra,
    PedidoCompraLinea,
    ProveedorInventario,
    normalizar_proveedor,
)

MAX_DIAS_CONFIG = 365


UNIDADES_SIN_ENVASE = ("test", "ml")
MSG_FALTA_RENDIMIENTO_VINCULO = (
    "Cargá las determinaciones por envase del reactivo antes de vincularlo."
)


def _cuenta_en_envases(unidad) -> bool:
    return (unidad or "").strip().lower() not in UNIDADES_SIN_ENVASE


def _norm_unidad(unidad) -> str:
    return (unidad or "").strip().lower()


def _falta_rendimiento(insumo) -> bool:
    """Reactivo en envases sin rendimiento: cada resultado restaría un envase entero."""
    return (
        insumo is not None
        and _cuenta_en_envases(insumo.unidad)
        and not insumo.determinaciones_por_envase
    )


class StockLoteObsoleto(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = (
        "El stock del lote cambió mientras lo editabas (se cargaron resultados o "
        "movimientos). Volvé a abrir el lote y revisá los valores actuales."
    )
    default_code = "stock_lote_obsoleto"


class InsumoLabSerializer(serializers.ModelSerializer):
    tipo_contenedor_nombre = serializers.CharField(
        source="tipo_contenedor.nombre", read_only=True, allow_null=True
    )
    medio_cultivo_nombre = serializers.CharField(
        source="medio_cultivo.nombre", read_only=True, allow_null=True
    )
    equipo_codigo = serializers.CharField(
        source="equipo.codigo", read_only=True, allow_null=True
    )
    equipo_nombre = serializers.CharField(
        source="equipo.nombre", read_only=True, allow_null=True
    )
    # Stock útil: no suma lotes vencidos ni inactivos (los vencidos van en stock_vencido).
    stock_actual = serializers.SerializerMethodField()
    stock_vencido = serializers.SerializerMethodField()
    determinaciones_disponibles = serializers.SerializerMethodField()
    seguridad_dias = serializers.IntegerField(
        required=False, min_value=0, max_value=MAX_DIAS_CONFIG
    )

    class Meta:
        model = InsumoLab
        fields = [
            "id",
            "tipo",
            "nombre",
            "codigo",
            "tipo_contenedor",
            "tipo_contenedor_nombre",
            "medio_cultivo",
            "medio_cultivo_nombre",
            "equipo",
            "equipo_codigo",
            "equipo_nombre",
            "unidad",
            "stock_min",
            "stock_actual",
            "proveedor",
            "ref_comercial",
            "unidades_por_caja",
            "volumen_por_unidad",
            "determinaciones_por_envase",
            "determinaciones_disponibles",
            "composicion",
            "canal_analizador",
            "seguridad_dias",
            "stock_vencido",
            "activo",
        ]

    def get_stock_actual(self, obj):
        return stock_insumo(obj)

    def get_stock_vencido(self, obj):
        return stock_vencido_insumo(obj)

    def validate_proveedor(self, value):
        # Sin espacios sobrantes; la agrupación por proveedor además ignora mayúsculas.
        return " ".join((value or "").split())

    def get_determinaciones_disponibles(self, obj):
        return determinaciones_disponibles(obj)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        actual = self.instance

        def valor(campo):
            return attrs[campo] if campo in attrs else getattr(actual, campo, None)

        def cambia(campo, norm=lambda v: v):
            return campo in attrs and (
                actual is None or norm(attrs[campo]) != norm(getattr(actual, campo))
            )

        # Solo un cambio real exige el dato: reenviar los valores guardados (ej. el
        # formulario completo de un reactivo previo sin rendimiento) no es cambiar nada.
        cambio_exige_rendimiento = (
            actual is None
            or cambia("tipo")
            or cambia("unidad", _norm_unidad)
            or cambia("determinaciones_por_envase")
            # Reactivar un reactivo con vínculos vuelve a activar su descuento.
            or (
                attrs.get("activo") is True
                and not actual.activo
                and actual.consumos_examen.filter(activo=True).exists()
            )
        )

        if valor("determinaciones_por_envase"):
            if valor("tipo") != InsumoLab.Tipo.REACTIVO:
                raise serializers.ValidationError(
                    {"determinaciones_por_envase": "Solo aplica a reactivos."}
                )
            if not _cuenta_en_envases(valor("unidad")):
                raise serializers.ValidationError(
                    {
                        "determinaciones_por_envase": (
                            "Solo aplica si el stock se cuenta en envases "
                            "(cartucho, caja, pack, kit), no en test ni ml."
                        )
                    }
                )
        elif (
            valor("tipo") == InsumoLab.Tipo.REACTIVO
            and _cuenta_en_envases(valor("unidad"))
            # Reactivos previos sin el dato: se pueden desactivar o corregir REF y metadatos.
            and cambio_exige_rendimiento
        ):
            raise serializers.ValidationError(
                {
                    "determinaciones_por_envase": (
                        "Obligatorio: sin este dato cada resultado descontaría un "
                        "envase entero."
                    )
                }
            )

        if actual is not None:
            self._validar_envases_abiertos(actual, valor("determinaciones_por_envase") or None)
        return attrs

    @staticmethod
    def _validar_envases_abiertos(actual, nuevo):
        """No reinterpretar en silencio lo usado de un envase abierto.

        La vista bloquea los lotes del insumo antes de validar, así que ningún egreso
        puede cambiar `determinaciones_usadas` entre esta verificación y el guardado.
        """
        if nuevo == (rendimiento_vigente(actual.pk) or None):
            return
        conflictivos = lotes_incompatibles_con_rendimiento(actual.pk, nuevo)
        if not conflictivos:
            return
        detalle = ", ".join(
            f"{l.codigo_lote} ({l.determinaciones_usadas} det. usadas)" for l in conflictivos[:5]
        )
        if nuevo:
            motivo = f"no encaja con {nuevo} det. / envase"
        else:
            motivo = "quedaría sin rendimiento para descontar"
        raise serializers.ValidationError(
            {
                "determinaciones_por_envase": (
                    f"El envase abierto de {detalle} {motivo}. Conciliá antes ese envase "
                    "en Lotes (Det. usadas o cantidad) y después cambiá el producto."
                )
            }
        )


class LoteInsumoSerializer(serializers.ModelSerializer):
    insumo_codigo = serializers.CharField(source="insumo.codigo", read_only=True)
    insumo_nombre = serializers.CharField(source="insumo.nombre", read_only=True)
    canal_analizador = serializers.CharField(
        source="insumo.canal_analizador", read_only=True
    )

    determinaciones_por_envase = serializers.IntegerField(
        source="insumo.determinaciones_por_envase", read_only=True, allow_null=True
    )
    determinaciones_disponibles = serializers.SerializerMethodField()
    # Vencido = fecha anterior a hoy (local): se ve en el historial pero no es stock útil.
    vencido = serializers.SerializerMethodField()
    # Stock que vio quien edita: si cambió (egresos concurrentes), la edición manual
    # de cantidad o det. usadas responde 409 en lugar de pisar el consumo.
    cantidad_leida = serializers.IntegerField(write_only=True, required=False, min_value=0)
    determinaciones_usadas_leidas = serializers.IntegerField(
        write_only=True, required=False, min_value=0
    )

    class Meta:
        model = LoteInsumo
        fields = [
            "id",
            "insumo",
            "insumo_codigo",
            "insumo_nombre",
            "codigo_lote",
            "cantidad",
            "determinaciones_usadas",
            "determinaciones_por_envase",
            "determinaciones_disponibles",
            "fecha_vencimiento",
            "vencido",
            "ubicacion",
            "activo",
            "canal_analizador",
            "cantidad_leida",
            "determinaciones_usadas_leidas",
        ]

    def get_determinaciones_disponibles(self, obj):
        por_envase = obj.insumo.determinaciones_por_envase
        return determinaciones_disponibles_lote(obj, por_envase) if por_envase else None

    def get_vencido(self, obj):
        return lote_vencido(obj)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        actual = self.instance
        cantidad_leida = attrs.pop("cantidad_leida", None)
        usadas_leidas = attrs.pop("determinaciones_usadas_leidas", None)
        # En edición, `actual` viene bloqueado (select_for_update en la vista).
        if actual is not None and (
            (cantidad_leida is not None and cantidad_leida != actual.cantidad)
            or (usadas_leidas is not None and usadas_leidas != actual.determinaciones_usadas)
        ):
            raise StockLoteObsoleto()

        # Con movimientos, el historial y la idempotencia por resultado quedan atados al
        # producto: moverlos a otro reactivo los reasignaría en silencio.
        if (
            actual is not None
            and "insumo" in attrs
            and attrs["insumo"].pk != actual.insumo_id
            and actual.movimientos.exists()
        ):
            raise serializers.ValidationError(
                {
                    "insumo": (
                        "El lote ya tiene movimientos: no se puede pasar a otro producto. "
                        "Cargá un lote nuevo en el producto correcto y ajustá este."
                    )
                }
            )

        # Sin envases no hay envase abierto (reset al agotar).
        if attrs.get("cantidad") == 0:
            attrs["determinaciones_usadas"] = 0

        # Estado efectivo: lo que manda el PATCH sobre lo que ya tiene el lote.
        def valor(campo, defecto=None):
            return attrs[campo] if campo in attrs else getattr(actual, campo, defecto)

        usadas = valor("determinaciones_usadas", 0) or 0
        if not usadas:
            return attrs
        insumo = valor("insumo")
        por_envase = rendimiento_vigente(insumo.pk) if insumo is not None else None
        if not valor("cantidad", 0):
            msg = "Un lote sin envases no tiene envase abierto: Det. usadas debe ser 0."
        elif not por_envase:
            msg = "El producto no tiene determinaciones por envase."
        elif usadas >= por_envase:
            msg = f"Debe ser menor que {por_envase} (rendimiento del envase)."
        else:
            return attrs
        raise serializers.ValidationError({"determinaciones_usadas": msg})

    def update(self, instance, validated_data):
        """Guarda solo lo enviado y deja un AJUSTE si cambió el stock a mano.

        `save()` sin `update_fields` reescribiría cantidad y det. usadas leídas antes y
        pisaría egresos concurrentes aunque el PATCH solo cambie la fecha.
        """
        antes = (instance.cantidad, instance.determinaciones_usadas)
        for campo, valor in validated_data.items():
            setattr(instance, campo, valor)
        instance.save(update_fields=[*validated_data.keys(), "updated_at"])
        despues = (instance.cantidad, instance.determinaciones_usadas)
        if despues != antes:
            request = self.context.get("request")
            user = getattr(request, "user", None)
            MovimientoStock.objects.create(
                tipo=MovimientoStock.Tipo.AJUSTE,
                lote=instance,
                cantidad=instance.cantidad,
                motivo=(
                    f"Edición del lote: envases {antes[0]}→{despues[0]}, "
                    f"det. usadas {antes[1]}→{despues[1]}"
                ),
                usuario=user if getattr(user, "is_authenticated", False) else None,
            )
        return instance


class MovimientoStockSerializer(serializers.ModelSerializer):
    lote_codigo = serializers.CharField(source="lote.codigo_lote", read_only=True)
    insumo_codigo = serializers.CharField(source="lote.insumo.codigo", read_only=True)
    canal_analizador = serializers.CharField(
        source="lote.insumo.canal_analizador", read_only=True
    )
    lote_id = serializers.IntegerField(write_only=True, required=False)

    class Meta:
        model = MovimientoStock
        fields = [
            "id",
            "tipo",
            "lote",
            "lote_id",
            "lote_codigo",
            "insumo_codigo",
            "canal_analizador",
            "cantidad",
            "en_determinaciones",
            "motivo",
            "created_at",
            "muestra_id",
            "siembra_id",
            "resultado_id",
        ]
        read_only_fields = [
            "lote",
            "en_determinaciones",
            "created_at",
            "muestra_id",
            "siembra_id",
            "resultado_id",
        ]


class ConsumoInsumoExamenSerializer(serializers.ModelSerializer):
    tipo_examen_codigo = serializers.CharField(
        source="tipo_examen.codigo", read_only=True
    )
    tipo_examen_nombre = serializers.CharField(
        source="tipo_examen.nombre", read_only=True
    )
    insumo_codigo = serializers.CharField(source="insumo.codigo", read_only=True)
    insumo_nombre = serializers.CharField(source="insumo.nombre", read_only=True)
    insumo_unidad = serializers.CharField(source="insumo.unidad", read_only=True)
    insumo_determinaciones_por_envase = serializers.IntegerField(
        source="insumo.determinaciones_por_envase", read_only=True, allow_null=True
    )
    canal_analizador = serializers.CharField(
        source="insumo.canal_analizador", read_only=True
    )
    equipo_codigo = serializers.SerializerMethodField()

    class Meta:
        model = ConsumoInsumoExamen
        fields = [
            "id",
            "tipo_examen",
            "tipo_examen_codigo",
            "tipo_examen_nombre",
            "insumo",
            "insumo_codigo",
            "insumo_nombre",
            "insumo_unidad",
            "insumo_determinaciones_por_envase",
            "canal_analizador",
            "equipo_codigo",
            "cantidad_por_determinacion",
            "rol",
            "activo",
        ]

    def get_equipo_codigo(self, obj):
        te = obj.tipo_examen
        eq = getattr(te, "equipo_analizador", None)
        if eq is not None:
            return eq.codigo
        ins_eq = getattr(obj.insumo, "equipo", None)
        return ins_eq.codigo if ins_eq else None

    def validate_insumo(self, value):
        if value.tipo != InsumoLab.Tipo.REACTIVO:
            raise serializers.ValidationError(
                "Solo se pueden vincular insumos de tipo REACTIVO al consumo por examen."
            )
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        actual = self.instance
        insumo = attrs["insumo"] if "insumo" in attrs else getattr(actual, "insumo", None)
        # Vínculo nuevo: alta, otro reactivo, otro ensayo (aunque se omita el insumo) o
        # reactivación. Los previos sin rendimiento siguen descontando y admiten cambios
        # inocuos (cantidad, rol, desactivar).
        nuevo_vinculo = (
            actual is None
            or ("insumo" in attrs and attrs["insumo"].pk != actual.insumo_id)
            or ("tipo_examen" in attrs and attrs["tipo_examen"].pk != actual.tipo_examen_id)
            or (attrs.get("activo") is True and not actual.activo)
        )
        if nuevo_vinculo and _falta_rendimiento(insumo):
            raise serializers.ValidationError({"insumo": MSG_FALTA_RENDIMIENTO_VINCULO})
        return attrs

    def validate_cantidad_por_determinacion(self, value):
        if value is None or value <= 0:
            raise serializers.ValidationError(
                "cantidad_por_determinacion debe ser mayor que 0."
            )
        return value


def _nombre_usuario(user):
    if user is None:
        return None
    return user.get_full_name() or user.get_username()


class ProveedorInventarioSerializer(serializers.ModelSerializer):
    demora_dias = serializers.IntegerField(min_value=0, max_value=MAX_DIAS_CONFIG)

    class Meta:
        model = ProveedorInventario
        fields = ["id", "nombre", "nombre_normalizado", "demora_dias", "updated_at"]
        read_only_fields = ["nombre_normalizado", "updated_at"]

    def validate_nombre(self, value):
        nombre = " ".join((value or "").split())
        if not nombre:
            raise serializers.ValidationError("Indicá el proveedor.")
        actual = self.instance
        # En edición solo se corrige la escritura (mayúsculas/espacios), no se cambia de proveedor.
        if actual is not None and normalizar_proveedor(nombre) != actual.nombre_normalizado:
            raise serializers.ValidationError(
                "No se puede renombrar a otro proveedor: cambiá el proveedor en cada producto."
            )
        return nombre


class PedidoCompraLineaSerializer(serializers.ModelSerializer):
    lote_codigo = serializers.CharField(source="lote.codigo_lote", read_only=True, default=None)

    class Meta:
        model = PedidoCompraLinea
        fields = [
            "id",
            "insumo",
            "tipo",
            "codigo",
            "ref_comercial",
            "nombre",
            "unidad",
            "determinaciones_por_envase",
            "cantidad",
            "cantidad_sugerida",
            "codigo_lote",
            "fecha_vencimiento",
            "lote",
            "lote_codigo",
            "movimiento",
        ]
        read_only_fields = fields


class PedidoCompraSerializer(serializers.ModelSerializer):
    lineas = PedidoCompraLineaSerializer(many=True, read_only=True)
    creado_por_nombre = serializers.SerializerMethodField()
    recibido_por_nombre = serializers.SerializerMethodField()
    anulado_por_nombre = serializers.SerializerMethodField()
    total_unidades = serializers.SerializerMethodField()

    class Meta:
        model = PedidoCompra
        fields = [
            "id",
            "numero",
            "proveedor",
            "proveedor_nombre",
            "estado",
            "observaciones",
            "created_at",
            "creado_por_nombre",
            "recibido_at",
            "recibido_por_nombre",
            "anulado_at",
            "anulado_por_nombre",
            "total_unidades",
            "lineas",
        ]
        read_only_fields = fields

    def get_creado_por_nombre(self, obj):
        return _nombre_usuario(obj.creado_por)

    def get_recibido_por_nombre(self, obj):
        return _nombre_usuario(obj.recibido_por)

    def get_anulado_por_nombre(self, obj):
        return _nombre_usuario(obj.anulado_por)

    def get_total_unidades(self, obj):
        return sum(l.cantidad for l in obj.lineas.all())
