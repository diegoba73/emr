"""Serializers inventario LIMS."""
from rest_framework import serializers

from laboratorio.inventario_service import (
    determinaciones_disponibles,
    determinaciones_disponibles_lote,
    stock_insumo,
)
from laboratorio.models_inventario import (
    ConsumoInsumoExamen,
    InsumoLab,
    LoteInsumo,
    MovimientoStock,
)


UNIDADES_SIN_ENVASE = ("test", "ml")


def _cuenta_en_envases(unidad) -> bool:
    return (unidad or "").strip().lower() not in UNIDADES_SIN_ENVASE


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
    stock_actual = serializers.SerializerMethodField()
    determinaciones_disponibles = serializers.SerializerMethodField()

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
            "activo",
        ]

    def get_stock_actual(self, obj):
        return stock_insumo(obj)

    def get_determinaciones_disponibles(self, obj):
        return determinaciones_disponibles(obj)

    def validate(self, attrs):
        attrs = super().validate(attrs)

        def valor(campo):
            return attrs.get(campo, getattr(self.instance, campo, None))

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
            # Reactivos previos sin el dato: se pueden desactivar o corregir la REF.
            and (
                self.instance is None
                or {"tipo", "unidad", "determinaciones_por_envase"} & attrs.keys()
            )
        ):
            raise serializers.ValidationError(
                {
                    "determinaciones_por_envase": (
                        "Obligatorio: sin este dato cada resultado descontaría un "
                        "envase entero."
                    )
                }
            )
        return attrs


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
            "ubicacion",
            "activo",
            "canal_analizador",
        ]

    def get_determinaciones_disponibles(self, obj):
        por_envase = obj.insumo.determinaciones_por_envase
        return determinaciones_disponibles_lote(obj, por_envase) if por_envase else None

    def validate(self, attrs):
        attrs = super().validate(attrs)
        # Sin envases no hay envase abierto.
        if attrs.get("cantidad") == 0:
            attrs["determinaciones_usadas"] = 0
        usadas = attrs.get("determinaciones_usadas")
        if usadas:
            insumo = attrs.get("insumo") or getattr(self.instance, "insumo", None)
            por_envase = getattr(insumo, "determinaciones_por_envase", None)
            if not por_envase or usadas >= por_envase:
                raise serializers.ValidationError(
                    {
                        "determinaciones_usadas": (
                            f"Debe ser menor que {por_envase} (rendimiento del envase)."
                            if por_envase
                            else "El producto no tiene determinaciones por envase."
                        )
                    }
                )
        return attrs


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
        if _cuenta_en_envases(value.unidad) and not value.determinaciones_por_envase:
            raise serializers.ValidationError(
                "Cargá las determinaciones por envase del reactivo antes de vincularlo."
            )
        return value

    def validate_cantidad_por_determinacion(self, value):
        if value is None or value <= 0:
            raise serializers.ValidationError(
                "cantidad_por_determinacion debe ser mayor que 0."
            )
        return value
