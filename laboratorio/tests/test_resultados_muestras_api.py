"""
Tests API cargar-resultados / validar con muestra_id (LIMS Fase B2).
"""
import json
import uuid

import pytest
from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

from laboratorio.models import ResultadoExamen, SolicitudExamen, TipoExamen, TipoMuestra
from laboratorio.models_catalog import Muestra
from laboratorio.muestra_estado import (
    MuestraAccionError,
    aplicar_cancelar,
    aplicar_conservar,
    aplicar_descartar,
    aplicar_recibir,
    aplicar_rechazar,
    aplicar_tomar,
    crear_muestra,
)
from medicos.models import Especialidad, Medico
from pacientes.models import Paciente
from auditoria.models import AuditEvent

User = get_user_model()


@pytest.mark.django_db
class TestCargarResultadosMuestraAPI(APITestCase):
    """cargar-resultados con muestra_id."""

    def setUp(self):
        suf = "B2API"
        self.tipo_muestra = TipoMuestra.objects.create(
            codigo=f"SNG{suf}", nombre="Sangre", activo=True
        )
        self.tipo_examen = TipoExamen.objects.create(
            codigo=f"GLU{suf}",
            nombre="Glucosa",
            tipo_muestra_requerida=self.tipo_muestra,
            precio=1,
            activo=True,
        )
        self.paciente = Paciente.objects.create(
            dni="11112222", nombre="Ana", apellido="Test"
        )
        esp = Especialidad.objects.create(nombre=f"Cardio {suf}")
        self.medico = Medico.objects.create(
            nombre="Dr", apellido="X", matricula="M-B2", especialidad=esp
        )
        self.user_lab = User.objects.create_user(
            username="lab_b2",
            email="lab-b2@test.com",
            password="x",
            rol="laboratorio",
            is_staff=True,
        )
        self.user_admin = User.objects.create_user(
            username="adm_b2",
            email="adm-b2@test.com",
            password="x",
            rol="admin",
            is_staff=True,
        )
        self.client.force_authenticate(user=self.user_lab)

    def _solicitud_en_proceso_con_resultado(self):
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="EN_PROCESO",
        )
        sol.tipos_examen.add(self.tipo_examen)
        res = ResultadoExamen.objects.create(
            solicitud=sol,
            tipo_examen=self.tipo_examen,
            valor_obtenido="",
        )
        return sol, res

    def _muestra_recibida(self, sol):
        m = crear_muestra(
            solicitud=sol,
            tipo_muestra_id=self.tipo_muestra.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=None,
            view="test",
        )
        aplicar_tomar(m.pk, actor=None, view="t")
        aplicar_recibir(m.pk, actor=None, view="t")
        m.refresh_from_db()
        return m

    def test_carga_sin_muestra_id_sigue_funcionando(self):
        sol, res = self._solicitud_en_proceso_con_resultado()
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": res.pk, "valor": "100", "es_patologico": False},
                ]
            },
            format="json",
        )
        assert r.status_code == status.HTTP_200_OK
        res.refresh_from_db()
        assert res.valor_obtenido == "100"
        assert res.muestra_id is None

    def test_carga_con_muestra_recibida_ok(self):
        sol, res = self._solicitud_en_proceso_con_resultado()
        m = self._muestra_recibida(sol)
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {
                        "id": res.pk,
                        "valor": "99",
                        "muestra_id": m.pk,
                        "es_patologico": False,
                    },
                ]
            },
            format="json",
        )
        assert r.status_code == status.HTTP_200_OK
        res.refresh_from_db()
        assert res.muestra_id == m.pk
        assert res.valor_obtenido == "99"

    def test_carga_muestra_id_null_limpia_asociacion_y_audita_cambio(self):
        """muestra_id: null limpia FK; auditoría con muestra_anterior_id / muestra_nueva_id."""
        sol, res = self._solicitud_en_proceso_con_resultado()
        m = self._muestra_recibida(sol)
        r1 = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {
                        "id": res.pk,
                        "valor": "10",
                        "muestra_id": m.pk,
                    },
                ]
            },
            format="json",
        )
        assert r1.status_code == status.HTTP_200_OK
        res.refresh_from_db()
        assert res.muestra_id == m.pk

        with self.captureOnCommitCallbacks(execute=True):
            r2 = self.client.post(
                f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
                {
                    "resultados": [
                        {
                            "id": res.pk,
                            "valor": "88",
                            "muestra_id": None,
                        },
                    ]
                },
                format="json",
            )
        assert r2.status_code == status.HTTP_200_OK
        res.refresh_from_db()
        assert res.muestra_id is None
        assert res.valor_obtenido == "88"

        ev = (
            AuditEvent.objects.filter(
                entity_type=ResultadoExamen._meta.label,
                entity_id=str(res.pk),
                module="laboratorio",
                action="UPDATE",
            )
            .order_by("-id")
            .first()
        )
        assert ev is not None
        meta = ev.metadata or {}
        assert meta.get("muestra_anterior_id") == m.pk
        assert meta.get("muestra_nueva_id") is None

    def test_carga_sin_clave_muestra_id_preserva_fk_sin_auditoria_cambio_muestra(self):
        """Sin clave muestra_id: solo actualiza valor; no toca auditoría de cambio de muestra."""
        sol, res = self._solicitud_en_proceso_con_resultado()
        m = self._muestra_recibida(sol)
        self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": res.pk, "valor": "10", "muestra_id": m.pk},
                ]
            },
            format="json",
        )
        res.refresh_from_db()
        assert res.muestra_id == m.pk

        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(
                f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
                {
                    "resultados": [
                        {"id": res.pk, "valor": "77"},
                    ]
                },
                format="json",
            )
        assert r.status_code == status.HTTP_200_OK
        res.refresh_from_db()
        assert res.muestra_id == m.pk
        assert res.valor_obtenido == "77"

        ev = (
            AuditEvent.objects.filter(
                entity_type=ResultadoExamen._meta.label,
                entity_id=str(res.pk),
                module="laboratorio",
                action="UPDATE",
            )
            .order_by("-id")
            .first()
        )
        assert ev is not None
        meta = ev.metadata or {}
        assert "muestra_anterior_id" not in meta
        assert "muestra_nueva_id" not in meta

    def test_carga_muestra_otra_solicitud_400(self):
        sol, res = self._solicitud_en_proceso_con_resultado()
        sol2 = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="EN_PROCESO",
        )
        sol2.tipos_examen.add(self.tipo_examen)
        m_otra = self._muestra_recibida(sol2)
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": res.pk, "valor": "1", "muestra_id": m_otra.pk},
                ]
            },
            format="json",
        )
        assert r.status_code == status.HTTP_400_BAD_REQUEST

    def test_carga_muestra_rechazada_400(self):
        sol, res = self._solicitud_en_proceso_con_resultado()
        m = crear_muestra(
            solicitud=sol,
            tipo_muestra_id=self.tipo_muestra.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=None,
            view="test",
        )
        aplicar_rechazar(m.pk, actor=None, view="t", motivo_rechazo="x")
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": res.pk, "valor": "1", "muestra_id": m.pk},
                ]
            },
            format="json",
        )
        assert r.status_code == status.HTTP_400_BAD_REQUEST

    def test_carga_muestra_pendiente_toma_400(self):
        sol, res = self._solicitud_en_proceso_con_resultado()
        m = crear_muestra(
            solicitud=sol,
            tipo_muestra_id=self.tipo_muestra.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=None,
            view="test",
        )
        assert m.estado == "PENDIENTE_TOMA"
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": res.pk, "valor": "1", "muestra_id": m.pk},
                ]
            },
            format="json",
        )
        assert r.status_code == status.HTTP_400_BAD_REQUEST

    def test_carga_muestra_descartada_400(self):
        sol, res = self._solicitud_en_proceso_con_resultado()
        m = self._muestra_recibida(sol)
        aplicar_descartar(m.pk, actor=None, view="t")
        m.refresh_from_db()
        assert m.estado == "DESCARTADA"
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": res.pk, "valor": "1", "muestra_id": m.pk},
                ]
            },
            format="json",
        )
        assert r.status_code == status.HTTP_400_BAD_REQUEST
        res.refresh_from_db()
        assert res.muestra_id is None

    def test_carga_muestra_cancelada_400(self):
        sol, res = self._solicitud_en_proceso_con_resultado()
        m = crear_muestra(
            solicitud=sol,
            tipo_muestra_id=self.tipo_muestra.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=None,
            view="test",
        )
        aplicar_cancelar(m.pk, actor=None, view="t", motivo="por test")
        m.refresh_from_db()
        assert m.estado == "CANCELADA"
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": res.pk, "valor": "1", "muestra_id": m.pk},
                ]
            },
            format="json",
        )
        assert r.status_code == status.HTTP_400_BAD_REQUEST
        res.refresh_from_db()
        assert res.muestra_id is None

    def test_carga_primer_resultado_transiciona_muestra_a_en_proceso(self):
        """B2.1: muestra RECIBIDA pasa a EN_PROCESO al asociarse al primer resultado."""
        sol, res = self._solicitud_en_proceso_con_resultado()
        m = self._muestra_recibida(sol)
        assert m.estado == "RECIBIDA"
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(
                f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
                {
                    "resultados": [
                        {"id": res.pk, "valor": "12", "muestra_id": m.pk},
                    ]
                },
                format="json",
            )
        assert r.status_code == status.HTTP_200_OK
        m.refresh_from_db()
        assert m.estado == "EN_PROCESO"
        eventos = list(m.eventos.values_list("accion", "estado_anterior", "estado_nuevo"))
        assert ("PROCESAMIENTO", "RECIBIDA", "EN_PROCESO") in eventos
        assert AuditEvent.objects.filter(
            entity_type="laboratorio.Muestra",
            entity_id=str(m.pk),
            action="UPDATE",
            metadata__accion="muestra_procesamiento",
        ).exists()

    def test_carga_segundo_resultado_misma_muestra_idempotente(self):
        """B2.1: cargar de nuevo con la misma muestra (ya EN_PROCESO) no falla ni genera evento extra."""
        sol, res = self._solicitud_en_proceso_con_resultado()
        m = self._muestra_recibida(sol)
        r1 = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {"resultados": [{"id": res.pk, "valor": "10", "muestra_id": m.pk}]},
            format="json",
        )
        assert r1.status_code == status.HTTP_200_OK
        m.refresh_from_db()
        assert m.estado == "EN_PROCESO"
        eventos_iniciales = m.eventos.filter(accion="PROCESAMIENTO").count()
        r2 = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {"resultados": [{"id": res.pk, "valor": "11", "muestra_id": m.pk}]},
            format="json",
        )
        assert r2.status_code == status.HTTP_200_OK
        m.refresh_from_db()
        assert m.estado == "EN_PROCESO"
        # No se duplicó la transición.
        assert m.eventos.filter(accion="PROCESAMIENTO").count() == eventos_iniciales

    def test_carga_con_muestra_conservada_pasa_a_en_proceso(self):
        sol, res = self._solicitud_en_proceso_con_resultado()
        m = self._muestra_recibida(sol)
        aplicar_conservar(m.pk, actor=None, view="t", ubicacion_actual="H1")
        m.refresh_from_db()
        assert m.estado == "CONSERVADA"
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(
                f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
                {"resultados": [{"id": res.pk, "valor": "8", "muestra_id": m.pk}]},
                format="json",
            )
        assert r.status_code == status.HTTP_200_OK
        m.refresh_from_db()
        assert m.estado == "EN_PROCESO"
        assert m.eventos.filter(accion="PROCESAMIENTO").exists()

    def test_carga_auditoria_sin_codigo_barra(self):
        sol, res = self._solicitud_en_proceso_con_resultado()
        m = self._muestra_recibida(sol)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
                {"resultados": [{"id": res.pk, "valor": "7", "muestra_id": m.pk}]},
                format="json",
            )
        ev = AuditEvent.objects.filter(
            entity_type=ResultadoExamen._meta.label,
            entity_id=str(res.pk),
            module="laboratorio",
        ).order_by("-id").first()
        assert ev is not None
        assert "codigo_barra" not in (ev.metadata or {})

    def test_cargar_resultados_con_muestra_no_audita_codigo_barra_ni_valor_clinico(self):
        sol, res = self._solicitud_en_proceso_con_resultado()
        m = crear_muestra(
            solicitud=sol,
            tipo_muestra_id=self.tipo_muestra.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=None,
            view="test",
            codigo_barra="MUE-SENSIBLE-B2-001",
        )
        aplicar_tomar(m.pk, actor=None, view="t")
        aplicar_recibir(m.pk, actor=None, view="t")

        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
                {
                    "resultados": [
                        {
                            "id": res.pk,
                            "valor": "13.5-SENSIBLE",
                            "valor_numerico": "13.5",
                            "unidad": "mg/dL",
                            "muestra_id": m.pk,
                        }
                    ]
                },
                format="json",
            )

        acciones = {
            "cargar_resultados",
            "resultado_muestra_asociar",
            "muestra_procesamiento",
        }
        events = AuditEvent.objects.filter(module="laboratorio").order_by("-id")
        relevant = [
            ev
            for ev in events
            if (ev.metadata or {}).get("accion") in acciones
            or ev.entity_type == ResultadoExamen._meta.label
        ]
        assert relevant, "Se esperaban eventos de auditoría B2"

        blob = json.dumps(
            [
                {
                    "metadata": ev.metadata,
                    "before_state": ev.before_state,
                    "after_state": ev.after_state,
                }
                for ev in relevant
            ],
            ensure_ascii=False,
            default=str,
        )

        assert "MUE-SENSIBLE-B2-001" not in blob
        assert "13.5-SENSIBLE" not in blob
        assert '"valor": "13.5-SENSIBLE"' not in blob
        assert '"valor_numerico": "13.5"' not in blob
        assert '"unidad": "mg/dL"' not in blob

        resultado_ev = AuditEvent.objects.filter(
            entity_type=ResultadoExamen._meta.label,
            entity_id=str(res.pk),
            module="laboratorio",
        ).order_by("-id").first()
        assert resultado_ev is not None
        meta = resultado_ev.metadata or {}
        assert meta.get("valor_presente") is True
        assert meta.get("muestra_id") == m.pk
        assert meta.get("solicitud_id") == sol.pk
        assert meta.get("resultado_id") == res.pk
        assert meta.get("accion") in ("cargar_resultados", "resultado_muestra_asociar")
        assert "codigo_barra" not in meta
        assert "valor" not in meta
        assert "valor_numerico" not in meta

        if resultado_ev.after_state:
            assert resultado_ev.after_state.get("valor_obtenido") == "<valor clínico redactado>"

    def test_rechazar_muestra_con_resultado_asociado_falla(self):
        sol, res = self._solicitud_en_proceso_con_resultado()
        m = self._muestra_recibida(sol)
        res.muestra = m
        res.save()
        with pytest.raises(MuestraAccionError):
            aplicar_rechazar(m.pk, actor=None, view="t", motivo_rechazo="x")

    def test_carga_no_cambia_muestra_en_resultado_validado(self):
        sol, res = self._solicitud_en_proceso_con_resultado()
        m1 = self._muestra_recibida(sol)
        res.muestra = m1
        res.valor_obtenido = "50"
        res.validado_por = self.user_admin
        from django.utils import timezone

        res.fecha_validacion = timezone.now()
        res.save()
        m2 = crear_muestra(
            solicitud=sol,
            tipo_muestra_id=self.tipo_muestra.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=None,
            view="test",
        )
        aplicar_tomar(m2.pk, actor=None, view="t")
        aplicar_recibir(m2.pk, actor=None, view="t")
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {"resultados": [{"id": res.pk, "valor": "51", "muestra_id": m2.pk}]},
            format="json",
        )
        assert r.status_code == status.HTTP_400_BAD_REQUEST
        res.refresh_from_db()
        assert res.muestra_id == m1.pk

    def test_carga_muestra_tomada_se_recepciona_automaticamente(self):
        """Tubo TOMADA: al cargar se recepciona solo (asegurar_muestra_lista_para_carga)."""
        sol, res = self._solicitud_en_proceso_con_resultado()
        m = crear_muestra(
            solicitud=sol,
            tipo_muestra_id=self.tipo_muestra.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=None,
            view="test",
        )
        aplicar_tomar(m.pk, actor=None, view="t")
        m.refresh_from_db()
        assert m.estado == "TOMADA"
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": res.pk, "valor": "1", "muestra_id": m.pk},
                ]
            },
            format="json",
        )
        assert r.status_code == status.HTTP_200_OK, r.data
        m.refresh_from_db()
        assert m.estado in ("RECIBIDA", "EN_PROCESO")
        res.refresh_from_db()
        assert res.muestra_id == m.pk

    def test_respuesta_incluye_muestra_id(self):
        sol, res = self._solicitud_en_proceso_con_resultado()
        m = self._muestra_recibida(sol)
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": res.pk, "valor": "5", "muestra_id": m.pk},
                ]
            },
            format="json",
        )
        assert r.status_code == status.HTTP_200_OK
        out_res = next(x for x in r.data["resultados"] if x["id"] == res.pk)
        assert out_res.get("muestra_id") == m.pk

    def test_paciente_corrupto_en_bd_rechaza(self):
        sol, res = self._solicitud_en_proceso_con_resultado()
        m = self._muestra_recibida(sol)
        otro = Paciente.objects.create(
            dni=str(uuid.uuid4().int)[-8:], nombre="O", apellido="P"
        )
        Muestra.objects.filter(pk=m.pk).update(paciente_id=otro.pk)
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": res.pk, "valor": "1", "muestra_id": m.pk},
                ]
            },
            format="json",
        )
        assert r.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
class TestValidarConMuestraAPI(APITestCase):
    def setUp(self):
        suf = "B2VAL"
        self.tipo_muestra = TipoMuestra.objects.create(
            codigo=f"SNG{suf}", nombre="Sangre", activo=True
        )
        self.tipo_examen = TipoExamen.objects.create(
            codigo=f"GLU{suf}",
            nombre="Glucosa",
            tipo_muestra_requerida=self.tipo_muestra,
            precio=1,
            activo=True,
        )
        self.paciente = Paciente.objects.create(
            dni="33334444", nombre="Bo", apellido="Test"
        )
        esp = Especialidad.objects.create(nombre=f"Esp {suf}")
        self.medico = Medico.objects.create(
            nombre="Dr", apellido="Y", matricula="M-V", especialidad=esp
        )
        self.user_admin = User.objects.create_user(
            username="adm_val_b2",
            email="a@test.com",
            password="x",
            rol="admin",
            is_staff=True,
        )

    def test_validar_vacio_sigue_fallando(self):
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="EN_PROCESO",
        )
        sol.tipos_examen.add(self.tipo_examen)
        ResultadoExamen.objects.create(
            solicitud=sol,
            tipo_examen=self.tipo_examen,
            valor_obtenido="",
        )
        self.client.force_authenticate(user=self.user_admin)
        r = self.client.post(f"/api/lab/solicitudes/{sol.pk}/validar/")
        assert r.status_code == status.HTTP_400_BAD_REQUEST

    def test_validar_sin_muestra_ok(self):
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="LISTO_PARA_VALIDAR",
            estado_obra_social="AUTORIZADO",
        )
        sol.tipos_examen.add(self.tipo_examen)
        ResultadoExamen.objects.create(
            solicitud=sol,
            tipo_examen=self.tipo_examen,
            valor_obtenido="100",
        )
        self.client.force_authenticate(user=self.user_admin)
        r = self.client.post(f"/api/lab/solicitudes/{sol.pk}/validar/")
        assert r.status_code == status.HTTP_200_OK, r.data

    def test_validar_muestra_recibida_ok(self):
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="LISTO_PARA_VALIDAR",
            estado_obra_social="AUTORIZADO",
        )
        sol.tipos_examen.add(self.tipo_examen)
        m = crear_muestra(
            solicitud=sol,
            tipo_muestra_id=self.tipo_muestra.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=None,
            view="t",
        )
        aplicar_tomar(m.pk, actor=None, view="t")
        aplicar_recibir(m.pk, actor=None, view="t")
        ResultadoExamen.objects.create(
            solicitud=sol,
            tipo_examen=self.tipo_examen,
            valor_obtenido="100",
            muestra=m,
        )
        # crear_muestra reabre la orden (tubo pendiente); con todo cargado vuelve a LISTO.
        SolicitudExamen.objects.filter(pk=sol.pk).update(estado="LISTO_PARA_VALIDAR")
        self.client.force_authenticate(user=self.user_admin)
        r = self.client.post(f"/api/lab/solicitudes/{sol.pk}/validar/")
        assert r.status_code == status.HTTP_200_OK, r.data

    def _solicitud_resultado_con_muestra(self, estado_muestra_final=None):
        """Crea solicitud LISTO_PARA_VALIDAR con un resultado vinculado a muestra RECIBIDA.

        Si `estado_muestra_final` es provisto, transiciona la muestra a ese estado
        después de asociarla al resultado (simulando TOCTOU entre carga y validar).
        """
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="LISTO_PARA_VALIDAR",
            estado_obra_social="AUTORIZADO",
        )
        sol.tipos_examen.add(self.tipo_examen)
        m = crear_muestra(
            solicitud=sol,
            tipo_muestra_id=self.tipo_muestra.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=None,
            view="t",
        )
        aplicar_tomar(m.pk, actor=None, view="t")
        aplicar_recibir(m.pk, actor=None, view="t")
        ResultadoExamen.objects.create(
            solicitud=sol,
            tipo_examen=self.tipo_examen,
            valor_obtenido="100",
            muestra=m,
        )
        # crear_muestra reabre la orden (tubo pendiente); con todo cargado vuelve a LISTO.
        SolicitudExamen.objects.filter(pk=sol.pk).update(estado="LISTO_PARA_VALIDAR")
        if estado_muestra_final == "DESCARTADA":
            from laboratorio.muestra_estado import aplicar_descartar
            aplicar_descartar(m.pk, actor=None, view="t")
        elif estado_muestra_final == "CANCELADA":
            from laboratorio.muestra_estado import aplicar_cancelar
            aplicar_cancelar(m.pk, actor=None, view="t", motivo="test")
        return sol, m

    def test_validar_muestra_descartada_falla(self):
        """B2.1 TOCTOU defensivo: validar rechaza si muestra asociada pasó a DESCARTADA."""
        sol, m = self._solicitud_resultado_con_muestra(estado_muestra_final="DESCARTADA")
        self.client.force_authenticate(user=self.user_admin)
        r = self.client.post(f"/api/lab/solicitudes/{sol.pk}/validar/")
        assert r.status_code == status.HTTP_400_BAD_REQUEST
        sol.refresh_from_db()
        assert sol.estado == "LISTO_PARA_VALIDAR"

    def test_validar_muestra_cancelada_falla(self):
        """B2.1 TOCTOU defensivo: validar rechaza si muestra asociada pasó a CANCELADA."""
        sol, m = self._solicitud_resultado_con_muestra(estado_muestra_final="CANCELADA")
        self.client.force_authenticate(user=self.user_admin)
        r = self.client.post(f"/api/lab/solicitudes/{sol.pk}/validar/")
        assert r.status_code == status.HTTP_400_BAD_REQUEST
        sol.refresh_from_db()
        assert sol.estado == "LISTO_PARA_VALIDAR"

    def test_validar_releyendo_muestras_con_select_for_update(self):
        """B2.1: confirma que `validar` releyó el estado de las muestras dentro de la
        transacción (no usa el snapshot del momento de carga). Mutamos la muestra a
        un estado inválido justo antes de invocar `validar` (simula carrera/TOCTOU).
        """
        sol, m = self._solicitud_resultado_con_muestra()
        Muestra.objects.filter(pk=m.pk).update(
            estado="RECHAZADA",
            motivo_rechazo="hemolisis",
        )
        self.client.force_authenticate(user=self.user_admin)
        r = self.client.post(f"/api/lab/solicitudes/{sol.pk}/validar/")
        assert r.status_code == status.HTTP_400_BAD_REQUEST
        sol.refresh_from_db()
        assert sol.estado == "LISTO_PARA_VALIDAR"

    def test_validar_muestra_rechazada_falla(self):
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="LISTO_PARA_VALIDAR",
            estado_obra_social="AUTORIZADO",
        )
        sol.tipos_examen.add(self.tipo_examen)
        m = crear_muestra(
            solicitud=sol,
            tipo_muestra_id=self.tipo_muestra.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=None,
            view="t",
        )
        aplicar_tomar(m.pk, actor=None, view="t")
        aplicar_recibir(m.pk, actor=None, view="t")
        ResultadoExamen.objects.create(
            solicitud=sol,
            tipo_examen=self.tipo_examen,
            valor_obtenido="100",
            muestra=m,
        )
        # crear_muestra reabre la orden (tubo pendiente); con todo cargado vuelve a LISTO.
        SolicitudExamen.objects.filter(pk=sol.pk).update(estado="LISTO_PARA_VALIDAR")
        Muestra.objects.filter(pk=m.pk).update(
            estado="RECHAZADA",
            motivo_rechazo="Calidad",
        )
        self.client.force_authenticate(user=self.user_admin)
        r = self.client.post(f"/api/lab/solicitudes/{sol.pk}/validar/")
        assert r.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
class TestCargarMuestraPermisosAPI(APITestCase):
    def setUp(self):
        suf = "B2PRM"
        self.tm = TipoMuestra.objects.create(codigo=f"S{suf}", nombre="S", activo=True)
        self.te = TipoExamen.objects.create(
            codigo=f"G{suf}", nombre="G", tipo_muestra_requerida=self.tm, precio=1, activo=True
        )
        self.pac = Paciente.objects.create(dni="99990000", nombre="P", apellido="R")
        esp = Especialidad.objects.create(nombre=f"E{suf}")
        self.med = Medico.objects.create(
            nombre="M", apellido="D", matricula="MD", especialidad=esp
        )
        self.u_lab = User.objects.create_user(
            username="lb2", email="l@test.com", password="x", rol="laboratorio", is_staff=True
        )
        self.u_med = User.objects.create_user(
            username="mb2", email="m@test.com", password="x", rol="medico"
        )
        self.med.user = self.u_med
        self.med.save()
        self.sol = SolicitudExamen.objects.create(
            paciente=self.pac,
            medico_interno=self.med,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="EN_PROCESO",
        )
        self.sol.tipos_examen.add(self.te)
        self.res = ResultadoExamen.objects.create(
            solicitud=self.sol, tipo_examen=self.te, valor_obtenido=""
        )
        m = crear_muestra(
            solicitud=self.sol,
            tipo_muestra_id=self.tm.pk,
            tipo_contenedor_id=None,
            observaciones="",
            actor=None,
            view="t",
        )
        aplicar_tomar(m.pk, actor=None, view="t")
        aplicar_recibir(m.pk, actor=None, view="t")
        self.m_recibida = m

    def test_laboratorio_puede_cargar_con_muestra(self):
        self.client.force_authenticate(user=self.u_lab)
        r = self.client.post(
            f"/api/lab/solicitudes/{self.sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": self.res.pk, "valor": "10", "muestra_id": self.m_recibida.pk},
                ]
            },
            format="json",
        )
        assert r.status_code == status.HTTP_200_OK

    def test_medico_no_puede_cargar_con_muestra(self):
        self.client.force_authenticate(user=self.u_med)
        r = self.client.post(
            f"/api/lab/solicitudes/{self.sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": self.res.pk, "valor": "10", "muestra_id": self.m_recibida.pk},
                ]
            },
            format="json",
        )
        assert r.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
class TestCargaParcialYValidarConTubosPendientes(APITestCase):
    """
    2 tubos (contenedores distintos): se puede cargar el recibido; no listo/validar
    mientras quede PENDIENTE_TOMA; tras cancelar el pendiente + resultados del
    recibido → listo/validar OK sin quitar el examen vacío del tubo cancelado.
    """

    def setUp(self):
        from laboratorio.models_catalog import TipoContenedor

        suf = uuid.uuid4().hex[:6]
        self.tm = TipoMuestra.objects.create(
            codigo=f"TM{suf}", nombre="Sangre", activo=True
        )
        self.tm_u = TipoMuestra.objects.create(
            codigo=f"TU{suf}", nombre="Orina", activo=True
        )
        self.tc_a = TipoContenedor.objects.create(
            codigo=f"SA{suf}", nombre="Suero test", activo=True
        )
        self.tc_b = TipoContenedor.objects.create(
            codigo=f"OR{suf}", nombre="Frasco orina test", activo=True
        )
        self.te_a = TipoExamen.objects.create(
            codigo=f"A{suf}",
            nombre="Examen A",
            tipo_muestra_requerida=self.tm,
            tipo_contenedor=self.tc_a,
            precio=1,
            activo=True,
            requiere_muestra=True,
        )
        self.te_b = TipoExamen.objects.create(
            codigo=f"B{suf}",
            nombre="Examen B",
            tipo_muestra_requerida=self.tm_u,
            tipo_contenedor=self.tc_b,
            precio=1,
            activo=True,
            # Sin obligar muestra: permite completar valor sin tubo (escenario gate).
            requiere_muestra=False,
        )
        self.te_c = TipoExamen.objects.create(
            codigo=f"C{suf}",
            nombre="Examen C",
            tipo_muestra_requerida=self.tm,
            tipo_contenedor=self.tc_a,
            precio=1,
            activo=True,
            requiere_muestra=False,
        )
        self.paciente = Paciente.objects.create(
            dni=f"9{suf[:7]}", nombre="Par", apellido="Tubo"
        )
        esp = Especialidad.objects.create(nombre=f"Esp {suf}")
        self.medico = Medico.objects.create(
            nombre="Dr", apellido="T", matricula=f"M-{suf}", especialidad=esp
        )
        self.user_lab = User.objects.create_user(
            username=f"lab_{suf}",
            email=f"lab-{suf}@t.com",
            password="x",
            rol="laboratorio",
            is_staff=True,
        )
        self.user_admin = User.objects.create_user(
            username=f"adm_{suf}",
            email=f"adm-{suf}@t.com",
            password="x",
            rol="admin",
            is_staff=True,
        )

    def _orden_dos_tubos_uno_recibido(self):
        sol = SolicitudExamen.objects.create(
            paciente=self.paciente,
            medico_interno=self.medico,
            origen_solicitud="AMBULATORIO_CEHTA",
            estado="EN_PROCESO",
            estado_obra_social="AUTORIZADO",
        )
        sol.tipos_examen.add(self.te_a, self.te_b)
        res_a = ResultadoExamen.objects.create(
            solicitud=sol, tipo_examen=self.te_a, valor_obtenido=""
        )
        res_b = ResultadoExamen.objects.create(
            solicitud=sol, tipo_examen=self.te_b, valor_obtenido=""
        )
        m_ok = crear_muestra(
            solicitud=sol,
            tipo_muestra_id=self.tm.pk,
            tipo_contenedor_id=self.tc_a.pk,
            observaciones="",
            actor=None,
            view="t",
        )
        m_pend = crear_muestra(
            solicitud=sol,
            tipo_muestra_id=self.tm_u.pk,
            tipo_contenedor_id=self.tc_b.pk,
            observaciones="",
            actor=None,
            view="t",
        )
        aplicar_tomar(m_ok.pk, actor=None, view="t")
        aplicar_recibir(m_ok.pk, actor=None, view="t")
        m_ok.refresh_from_db()
        m_pend.refresh_from_db()
        self.assertEqual(m_ok.estado, "RECIBIDA")
        self.assertEqual(m_pend.estado, "PENDIENTE_TOMA")
        return sol, res_a, res_b, m_ok, m_pend

    def test_carga_tubo_recibido_con_otro_pendiente_ok(self):
        sol, res_a, _res_b, m_ok, m_pend = self._orden_dos_tubos_uno_recibido()
        self.client.force_authenticate(user=self.user_lab)
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": res_a.pk, "valor": "11", "muestra_id": m_ok.pk},
                ]
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.content)
        res_a.refresh_from_db()
        sol.refresh_from_db()
        m_pend.refresh_from_db()
        self.assertEqual(res_a.valor_obtenido, "11")
        self.assertEqual(res_a.muestra_id, m_ok.pk)
        self.assertEqual(m_pend.estado, "PENDIENTE_TOMA")
        self.assertEqual(sol.estado, "EN_PROCESO")

    def test_no_listo_ni_validar_con_tubo_pendiente(self):
        sol, res_a, res_b, m_ok, m_pend = self._orden_dos_tubos_uno_recibido()
        self.client.force_authenticate(user=self.user_lab)
        # Completar ambos valores (el B sin tubo recibido — legacy sin muestra)
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": res_a.pk, "valor": "11", "muestra_id": m_ok.pk},
                    {"id": res_b.pk, "valor": "22"},
                ]
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.content)
        sol.refresh_from_db()
        # Completos pero tubo pendiente → no LISTO
        self.assertEqual(sol.estado, "EN_PROCESO")
        r_det = self.client.get(f"/api/lab/solicitudes/{sol.pk}/")
        self.assertEqual(r_det.status_code, status.HTTP_200_OK, r_det.content)
        pendientes = r_det.data.get("tubos_pendientes_recepcion") or []
        self.assertTrue(any(p.get("id") == m_pend.pk for p in pendientes))
        self.client.force_authenticate(user=self.user_admin)
        # Forzar LISTO para probar el gate de validar
        sol.estado = "LISTO_PARA_VALIDAR"
        sol.save(update_fields=["estado"])
        r_val = self.client.post(f"/api/lab/solicitudes/{sol.pk}/validar/", {}, format="json")
        self.assertEqual(r_val.status_code, status.HTTP_400_BAD_REQUEST)
        sol.refresh_from_db()
        self.assertEqual(sol.estado, "LISTO_PARA_VALIDAR")
        m_pend.refresh_from_db()
        self.assertEqual(m_pend.estado, "PENDIENTE_TOMA")

    def test_recibir_ultimo_tubo_promueve_a_listo_sin_guardar_de_nuevo(self):
        """Resultados completos + recibir tubo pendiente → LISTO sin otro cargar-resultados."""
        sol, res_a, res_b, m_ok, m_pend = self._orden_dos_tubos_uno_recibido()
        self.client.force_authenticate(user=self.user_lab)
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": res_a.pk, "valor": "11", "muestra_id": m_ok.pk},
                    {"id": res_b.pk, "valor": "22"},
                ]
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.content)
        sol.refresh_from_db()
        self.assertEqual(sol.estado, "EN_PROCESO")

        aplicar_tomar(m_pend.pk, actor=self.user_lab, view="t")
        aplicar_recibir(m_pend.pk, actor=self.user_lab, view="t")
        sol.refresh_from_db()
        m_pend.refresh_from_db()
        self.assertEqual(m_pend.estado, "RECIBIDA")
        self.assertEqual(sol.estado, "LISTO_PARA_VALIDAR")

        self.client.force_authenticate(user=self.user_admin)
        r_val = self.client.post(f"/api/lab/solicitudes/{sol.pk}/validar/", {}, format="json")
        self.assertEqual(r_val.status_code, status.HTTP_200_OK, r_val.content)
        sol.refresh_from_db()
        self.assertEqual(sol.estado, "FINALIZADO")

    def test_validar_ok_tras_cancelar_tubo_pendiente_sin_quitar_examen(self):
        sol, res_a, res_b, m_ok, m_pend = self._orden_dos_tubos_uno_recibido()
        self.client.force_authenticate(user=self.user_lab)
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "resultados": [
                    {"id": res_a.pk, "valor": "11", "muestra_id": m_ok.pk},
                ]
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.content)
        # Cancelar sincroniza la orden: B vacío deja de ser exigible → LISTO.
        aplicar_cancelar(m_pend.pk, actor=self.user_lab, view="t", motivo="No llegó")
        sol.refresh_from_db()
        res_b.refresh_from_db()
        self.assertEqual(res_b.valor_obtenido, "")
        self.assertEqual(sol.estado, "LISTO_PARA_VALIDAR")
        self.client.force_authenticate(user=self.user_admin)
        r_val = self.client.post(f"/api/lab/solicitudes/{sol.pk}/validar/", {}, format="json")
        self.assertEqual(r_val.status_code, status.HTTP_200_OK, r_val.content)
        sol.refresh_from_db()
        self.assertEqual(sol.estado, "FINALIZADO")

    def test_informar_parcial_ok_con_tubo_cancelado_e_incompleto(self):
        sol, res_a, res_b, m_ok, m_pend = self._orden_dos_tubos_uno_recibido()
        sol.tipos_examen.add(self.te_c)
        res_c = ResultadoExamen.objects.create(
            solicitud=sol, tipo_examen=self.te_c, valor_obtenido=""
        )
        aplicar_cancelar(m_pend.pk, actor=self.user_lab, view="t", motivo="Sin orina")
        self.client.force_authenticate(user=self.user_lab)
        r = self.client.post(
            f"/api/lab/solicitudes/{sol.pk}/cargar-resultados/",
            {
                "informar_parcial": True,
                "resultados": [
                    {"id": res_a.pk, "valor": "11", "muestra_id": m_ok.pk},
                ],
            },
            format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_200_OK, r.content)
        sol.refresh_from_db()
        res_b.refresh_from_db()
        res_c.refresh_from_db()
        self.assertEqual(res_b.valor_obtenido, "")
        self.assertEqual(res_c.valor_obtenido, "")
        # B (tubo cancelado) no bloquea; C vacío en tubo activo → parcial.
        self.assertEqual(sol.estado, "INFORMADO_PARCIAL")
