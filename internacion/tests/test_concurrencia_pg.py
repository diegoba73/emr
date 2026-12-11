"""Invariantes de cama/episodio bajo concurrencia real (solo PostgreSQL).

Una barrera hace que ambas solicitudes superen la validación previa al bloqueo
antes de que cualquiera escriba; así solo el ``select_for_update`` puede impedir
la doble ocupación o el doble episodio.

Los tests de deadlock fuerzan el entrelazado peor: cada solicitud retiene la
fila que la otra necesita. Solo un orden de bloqueo común (internaciones y
luego camas, cada grupo por pk) evita el ``DeadlockDetected`` de PostgreSQL.
"""
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, ProgrammingError, connection, transaction
from django.test import TransactionTestCase
from rest_framework.test import APIClient

from internacion import serializers as internacion_serializers
from internacion import views as internacion_views
from internacion.models import Cama, Internacion, Sector
from internacion.tests.helpers import unique_suffix
from pacientes.models import Paciente

User = get_user_model()


def _barrera_primera_llamada(barrier, original):
    """Envuelve ``original`` para que la primera llamada de cada hilo espere a los demás."""
    local = threading.local()

    def wrapper(*args, **kwargs):
        result = original(*args, **kwargs)
        if not getattr(local, 'esperado', False):
            local.esperado = True
            barrier.wait(timeout=10)
        return result

    return wrapper


@unittest.skipUnless(connection.vendor == 'postgresql', 'Requiere PostgreSQL (SELECT ... FOR UPDATE)')
class InternacionConcurrenciaPGTest(TransactionTestCase):
    def setUp(self):
        suffix = unique_suffix()
        self.user = User.objects.create_user(
            username=f'med-conc-{suffix}', password='x-test-123', rol='medico',
        )
        sector = Sector.objects.create(nombre=f'Conc-{suffix}')
        self.cama_a = Cama.objects.create(nombre=f'A-{suffix}', sector=sector)
        self.cama_b = Cama.objects.create(nombre=f'B-{suffix}', sector=sector)
        self.pacientes = [
            Paciente.objects.create(
                nombre=f'Sint{i}', apellido='Concurrencia', dni=f'8{i}{suffix}'[:12],
                fecha_nacimiento='1980-01-01', sexo='M',
            )
            for i in range(2)
        ]

    def _en_paralelo(self, requests):
        resultados = [None] * len(requests)

        def run(i, fn):
            try:
                client = APIClient()
                client.force_authenticate(user=self.user)
                resultados[i] = fn(client)
            finally:
                connection.close()

        hilos = [threading.Thread(target=run, args=(i, fn)) for i, fn in enumerate(requests)]
        for hilo in hilos:
            hilo.start()
        for hilo in hilos:
            hilo.join(timeout=30)
        return [r.status_code if r is not None else None for r in resultados]

    def _admitir(self, paciente, cama):
        def fn(client):
            return client.post('/api/internacion/internaciones/', {
                'paciente': paciente.pk, 'cama': cama.pk, 'diagnostico_ingreso': 'Dx sintético',
            }, format='json')
        return fn

    def _con_barrera(self, target, attr, partes=2):
        barrier = threading.Barrier(partes)
        original = getattr(target, attr)
        return mock.patch.object(target, attr, _barrera_primera_llamada(barrier, original))

    def test_dos_admisiones_simultaneas_misma_cama(self):
        with self._con_barrera(internacion_serializers, 'assert_puede_admitir_internacion'):
            codigos = self._en_paralelo([
                self._admitir(self.pacientes[0], self.cama_a),
                self._admitir(self.pacientes[1], self.cama_a),
            ])
        self.assertEqual(sorted(codigos), [201, 400], codigos)
        self.assertEqual(Internacion.objects.filter(cama=self.cama_a, activo=True).count(), 1)
        self.cama_a.refresh_from_db()
        self.assertEqual(self.cama_a.estado, 'OCUPADA')

    def test_dos_admisiones_simultaneas_distintas_no_colisionan_numero(self):
        with self._con_barrera(internacion_serializers, 'assert_puede_admitir_internacion'):
            codigos = self._en_paralelo([
                self._admitir(self.pacientes[0], self.cama_a),
                self._admitir(self.pacientes[1], self.cama_b),
            ])
        self.assertEqual(codigos, [201, 201])
        numeros = list(Internacion.objects.values_list('numero_internacion', flat=True))
        self.assertEqual(len(set(numeros)), 2, numeros)

    def test_reintento_simultaneo_mismo_paciente_no_duplica_episodio(self):
        with self._con_barrera(internacion_serializers, 'assert_puede_admitir_internacion'):
            codigos = self._en_paralelo([
                self._admitir(self.pacientes[0], self.cama_a),
                self._admitir(self.pacientes[0], self.cama_b),
            ])
        self.assertEqual(sorted(codigos), [201, 400], codigos)
        self.assertEqual(
            Internacion.objects.filter(paciente=self.pacientes[0], activo=True).count(), 1,
        )
        estados = set(Cama.objects.filter(pk__in=[self.cama_a.pk, self.cama_b.pk])
                      .values_list('estado', flat=True))
        self.assertEqual(estados, {'OCUPADA', 'DISPONIBLE'})

    def test_doble_alta_simultanea_se_aplica_una_vez(self):
        internacion = Internacion.objects.create(
            paciente=self.pacientes[0], cama=self.cama_a, diagnostico_ingreso='Dx sintético',
        )
        url = f'/api/internacion/internaciones/{internacion.pk}/alta/'

        def alta(client):
            return client.post(url, {'diagnostico_egreso': 'Egreso sintético'}, format='json')

        with self._con_barrera(internacion_views.InternacionViewSet, 'get_object'):
            codigos = self._en_paralelo([alta, alta])
        self.assertEqual(sorted(codigos), [200, 400], codigos)
        internacion.refresh_from_db()
        self.assertFalse(internacion.activo)
        self.cama_a.refresh_from_db()
        self.assertEqual(self.cama_a.estado, 'LIMPIEZA')

    def test_dos_traslados_simultaneos_a_la_misma_cama_libre(self):
        cama_c = Cama.objects.create(nombre=f'C-{unique_suffix()}', sector=self.cama_a.sector)
        int_1 = Internacion.objects.create(
            paciente=self.pacientes[0], cama=self.cama_a, diagnostico_ingreso='Dx',
        )
        int_2 = Internacion.objects.create(
            paciente=self.pacientes[1], cama=self.cama_b, diagnostico_ingreso='Dx',
        )

        def mover(internacion):
            def fn(client):
                return client.post(
                    f'/api/internacion/internaciones/{internacion.pk}/mover-cama/',
                    {'cama_id': cama_c.pk}, format='json',
                )
            return fn

        with self._con_barrera(internacion_views.InternacionViewSet, 'get_object'):
            self._en_paralelo([mover(int_1), mover(int_2)])
        # Cualquiera sea el orden, la cama C nunca queda con dos ocupaciones activas.
        self.assertEqual(Internacion.objects.filter(cama=cama_c, activo=True).count(), 1)
        self.assertEqual(
            Internacion.objects.filter(activo=True).values('cama').distinct().count(),
            Internacion.objects.filter(activo=True).count(),
        )

    # --- Deadlocks: entrelazado forzado ---------------------------------------------------

    def _hilo(self, nombre, fn, resultados):
        """Ejecuta ``fn(client)`` y guarda el status o el nombre de la excepción."""
        def run():
            try:
                client = APIClient()
                client.force_authenticate(user=self.user)
                resultados[nombre] = fn(client).status_code
            except Exception as exc:  # el deadlock llega como OperationalError
                resultados[nombre] = f'{type(exc).__name__}: {exc}'
            finally:
                connection.close()

        return threading.Thread(target=run, name=nombre)

    def _esperar_bloqueados(self, cantidad, timeout=10):
        """Espera a que ``cantidad`` sesiones de la base de tests estén esperando un lock de fila."""
        limite = time.monotonic() + timeout
        while time.monotonic() < limite:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND wait_event_type = 'Lock' "
                    "AND pid <> pg_backend_pid()"
                )
                if cursor.fetchone()[0] >= cantidad:
                    return
            time.sleep(0.05)
        self.fail(f'No se alcanzaron {cantidad} sesiones esperando un lock')

    def _internar(self, paciente, cama):
        return Internacion.objects.create(paciente=paciente, cama=cama, diagnostico_ingreso='Dx')

    def _mover(self, internacion, cama):
        def fn(client):
            return client.post(
                f'/api/internacion/internaciones/{internacion.pk}/mover-cama/',
                {'cama_id': cama.pk}, format='json',
            )
        return fn

    def test_intercambio_simultaneo_con_alta_del_ocupante_sin_deadlock(self):
        """
        El alta retiene la internación destino antes de liberar su cama; el intercambio
        llega mientras tanto. Sin orden común, el intercambio retiene las camas y espera
        la internación, y el alta espera la cama: deadlock.
        """
        int_1 = self._internar(self.pacientes[0], self.cama_a)
        int_2 = self._internar(self.pacientes[1], self.cama_b)

        alta_retiene = threading.Event()
        intercambio_esperando = threading.Event()
        save_original = Internacion.save

        def save_con_pausa(instancia, *args, **kwargs):
            # Solo en el hilo del alta: ya tiene la internación bloqueada y aún no tocó la cama.
            if threading.current_thread().name == 'alta' and not alta_retiene.is_set():
                alta_retiene.set()
                intercambio_esperando.wait(timeout=10)
            return save_original(instancia, *args, **kwargs)

        def alta(client):
            return client.post(
                f'/api/internacion/internaciones/{int_2.pk}/alta/',
                {'diagnostico_egreso': 'Egreso sintético'}, format='json',
            )

        resultados = {}
        with mock.patch.object(Internacion, 'save', save_con_pausa):
            hilo_alta = self._hilo('alta', alta, resultados)
            hilo_alta.start()
            self.assertTrue(alta_retiene.wait(timeout=10))
            hilo_mover = self._hilo('mover', self._mover(int_1, self.cama_b), resultados)
            hilo_mover.start()
            try:
                self._esperar_bloqueados(1)
            finally:
                intercambio_esperando.set()
            hilo_alta.join(timeout=30)
            hilo_mover.join(timeout=30)

        self.assertEqual(resultados.get('alta'), 200, resultados)
        # La cama destino quedó en limpieza tras el alta: el intercambio ya no corresponde.
        self.assertEqual(resultados.get('mover'), 400, resultados)
        int_1.refresh_from_db()
        int_2.refresh_from_db()
        self.assertTrue(int_1.activo)
        self.assertEqual(int_1.cama_id, self.cama_a.pk)
        self.assertFalse(int_2.activo)
        self.assertEqual(int_2.cama_id, self.cama_b.pk)
        self.cama_a.refresh_from_db()
        self.cama_b.refresh_from_db()
        self.assertEqual(self.cama_a.estado, 'OCUPADA')
        self.assertEqual(self.cama_b.estado, 'LIMPIEZA')

    def test_intercambios_opuestos_simultaneos_sin_deadlock(self):
        """
        Dos usuarios intercambian el mismo par de camas en sentidos opuestos. Una sesión
        externa retiene la cama A para que ambos intercambios arranquen antes de que
        cualquiera la obtenga.
        """
        int_1 = self._internar(self.pacientes[0], self.cama_a)
        int_2 = self._internar(self.pacientes[1], self.cama_b)

        compuerta_cerrada = threading.Event()
        abrir_compuerta = threading.Event()

        def compuerta():
            try:
                with transaction.atomic():
                    list(Cama.objects.select_for_update().filter(pk=self.cama_a.pk))
                    compuerta_cerrada.set()
                    abrir_compuerta.wait(timeout=15)
            finally:
                connection.close()

        hilo_compuerta = threading.Thread(target=compuerta)
        hilo_compuerta.start()
        self.assertTrue(compuerta_cerrada.wait(timeout=10))

        resultados = {}
        hilos = [
            self._hilo('a_hacia_b', self._mover(int_1, self.cama_b), resultados),
            self._hilo('b_hacia_a', self._mover(int_2, self.cama_a), resultados),
        ]
        for hilo in hilos:
            hilo.start()
        try:
            self._esperar_bloqueados(2)
        finally:
            abrir_compuerta.set()
        for hilo in [hilo_compuerta, *hilos]:
            hilo.join(timeout=30)

        for nombre, codigo in resultados.items():
            self.assertIsInstance(codigo, int, f'{nombre}: {codigo}')
            self.assertIn(codigo, (200, 400), resultados)
        self.assertIn(200, resultados.values(), resultados)
        # Ambos pacientes siguen internados, cada uno en una cama distinta y ocupada.
        activas = list(Internacion.objects.filter(activo=True).values_list('cama_id', flat=True))
        self.assertEqual(sorted(activas), sorted([self.cama_a.pk, self.cama_b.pk]))
        estados = set(Cama.objects.filter(pk__in=[self.cama_a.pk, self.cama_b.pk])
                      .values_list('estado', flat=True))
        self.assertEqual(estados, {'OCUPADA'})


@unittest.skipUnless(connection.vendor == 'postgresql', 'Requiere PostgreSQL (índices únicos parciales)')
class IndicesUnicidadInternacionPGTest(TransactionTestCase):
    """El intercambio de camas debe funcionar con los índices de apply_unicidad_internacion.sql."""

    SCRIPTS = Path(settings.BASE_DIR) / 'scripts' / 'internacion'
    INDICES = ('uniq_internacion_cama_activa', 'uniq_internacion_paciente_activa')

    def _ejecutar_script(self, nombre):
        sin_comentarios = '\n'.join(
            linea for linea in (self.SCRIPTS / nombre).read_text(encoding='utf-8').splitlines()
            if not linea.lstrip().startswith('--')
        )
        filas = []
        with connection.cursor() as cursor:
            try:
                for sentencia in (s.strip() for s in sin_comentarios.split(';')):
                    if sentencia:
                        cursor.execute(sentencia)
                        if cursor.description:
                            filas = cursor.fetchall()
            finally:
                # Los scripts fijan parámetros de sesión; no deben filtrarse al resto del test.
                cursor.execute('SET lock_timeout = 0')
                cursor.execute('SET default_transaction_read_only = off')
        return filas

    def _borrar_indices(self):
        with connection.cursor() as cursor:
            for nombre in self.INDICES:
                cursor.execute(f'DROP INDEX IF EXISTS {nombre}')

    def setUp(self):
        self._borrar_indices()
        self.addCleanup(self._borrar_indices)
        suffix = unique_suffix()
        self.user = User.objects.create_user(
            username=f'med-idx-{suffix}', password='x-test-123', rol='medico',
        )
        sector = Sector.objects.create(nombre=f'Idx-{suffix}')
        self.cama_a = Cama.objects.create(nombre=f'A-{suffix}', sector=sector)
        self.cama_b = Cama.objects.create(nombre=f'B-{suffix}', sector=sector)
        self.int_1, self.int_2 = [
            Internacion.objects.create(
                paciente=Paciente.objects.create(
                    nombre=f'Sint{i}', apellido='Indice', dni=f'7{i}{suffix}'[:12],
                    fecha_nacimiento='1980-01-01', sexo='F',
                ),
                cama=cama, diagnostico_ingreso='Dx',
            )
            for i, cama in enumerate([self.cama_a, self.cama_b])
        ]
        self._ejecutar_script('apply_unicidad_internacion.sql')
        verificacion = self._ejecutar_script('verify_unicidad_internacion.sql')
        self.assertEqual(
            [(fila[0], fila[1], fila[2]) for fila in verificacion],
            [(nombre, True, True) for nombre in sorted(self.INDICES)],
        )

    def test_reversion_quita_los_indices(self):
        self._ejecutar_script('rollback_unicidad_internacion.sql')
        self.assertEqual(self._ejecutar_script('verify_unicidad_internacion.sql'), [])

    def test_aplicar_dos_veces_falla_en_lugar_de_omitir(self):
        with self.assertRaises(ProgrammingError):
            self._ejecutar_script('apply_unicidad_internacion.sql')

    def test_intercambio_de_camas_respeta_indice_unico(self):
        client = APIClient()
        client.force_authenticate(user=self.user)
        response = client.post(
            f'/api/internacion/internaciones/{self.int_1.pk}/mover-cama/',
            {'cama_id': self.cama_b.pk}, format='json',
        )
        self.assertEqual(response.status_code, 200, getattr(response, 'data', response))
        self.int_1.refresh_from_db()
        self.int_2.refresh_from_db()
        self.assertEqual((self.int_1.cama_id, self.int_1.activo), (self.cama_b.pk, True))
        self.assertEqual((self.int_2.cama_id, self.int_2.activo), (self.cama_a.pk, True))

    def test_indice_rechaza_segunda_internacion_activa_en_la_cama(self):
        otro = Paciente.objects.create(
            nombre='Sint9', apellido='Indice', dni=f'79{unique_suffix()}'[:12],
            fecha_nacimiento='1980-01-01', sexo='M',
        )
        with self.assertRaises(IntegrityError):
            # Simula una escritura que eludiera los bloqueos de la aplicación.
            Internacion.objects.bulk_create([
                Internacion(paciente=otro, cama=self.cama_a, numero_internacion=f'TST-{unique_suffix()}'[:20]),
            ])
