import {
  estadoLabEquivalenteMicro,
  estadosMicroDesdeFiltroLab,
  mapMicroToPendiente,
  microCoincideFiltroLab,
  sortPedidosPorNumero,
} from './limsPendientesUnificados';
import { ESTADOS_ORDEN_LIMS } from './limsEstadosOrden';
import type { EstadoEstudioMicrobiologia, EstudioMicrobiologia } from '../types/lims';

describe('estadosMicroDesdeFiltroLab', () => {
  it('Todos no filtra microbiología', () => {
    expect(estadosMicroDesdeFiltroLab('')).toBeNull();
  });

  it('Finalizado de lab corresponde a validado/informado en micro', () => {
    expect(estadosMicroDesdeFiltroLab('FINALIZADO')).toEqual(['VALIDADO', 'INFORMADO']);
  });
});

describe('filtro de estado de lab aplicado a microbiología', () => {
  const ESTADOS: EstadoEstudioMicrobiologia[] = [
    'PENDIENTE',
    'RECIBIDO',
    'SEMBRADO',
    'LECTURA_PRELIMINAR',
    'IDENTIFICACION',
    'ANTIBIOGRAMA',
    'LISTO_PARA_VALIDAR',
    'VALIDADO',
    'INFORMADO',
    'CANCELADO',
  ];
  const EN_CURSO = ESTADOS.slice(1, 6);
  const coinciden = (filtro: string, preliminar: boolean) =>
    ESTADOS.filter((estado) =>
      microCoincideFiltroLab({ estado, tiene_informe_preliminar: preliminar }, filtro)
    );

  it.each([
    ['PENDIENTE', ['PENDIENTE'], ['PENDIENTE']],
    ['EN_PROCESO', [...EN_CURSO, 'LISTO_PARA_VALIDAR'], ['LISTO_PARA_VALIDAR']],
    ['INFORMADO_PARCIAL', [], EN_CURSO],
    ['LISTO_PARA_VALIDAR', ['LISTO_PARA_VALIDAR'], ['LISTO_PARA_VALIDAR']],
    ['FINALIZADO', ['VALIDADO', 'INFORMADO'], ['VALIDADO', 'INFORMADO']],
    ['CANCELADO', ['CANCELADO'], ['CANCELADO']],
  ])('%s: sin preliminar %j, con preliminar %j', (filtro, sin, con) => {
    expect(coinciden(filtro, false)).toEqual(sin);
    expect(coinciden(filtro, true)).toEqual(con);
  });

  it('sin filtro coincide todo', () => {
    expect(coinciden('', false)).toEqual(ESTADOS);
  });

  it('los estados pedidos a la API cubren todo lo que el filtro acepta', () => {
    for (const filtro of ESTADOS_ORDEN_LIMS) {
      const pedidos = estadosMicroDesdeFiltroLab(filtro) ?? [];
      for (const estado of [...coinciden(filtro, false), ...coinciden(filtro, true)]) {
        expect(pedidos).toContain(estado);
      }
    }
  });

  it('con informe final el preliminar deja de contar', () => {
    expect(
      estadoLabEquivalenteMicro({
        estado: 'ANTIBIOGRAMA',
        tiene_informe_preliminar: true,
        tiene_informe_final: true,
      })
    ).toBe('EN_PROCESO');
  });
});

describe('mapMicroToPendiente extracción', () => {
  const base = {
    id: 50,
    numero: 'LAB-2026-00050',
    paciente: 1,
    paciente_nombre: 'EVANS, LORENA',
    estado: 'PENDIENTE',
    created_at: '2026-10-10T20:34:41.564719-03:00',
    fecha_programada_toma: '2026-10-10',
    fecha_inicio: null,
  } as EstudioMicrobiologia;

  it('PENDIENTE sin recepción no muestra Extracción (ni created_at)', () => {
    const row = mapMicroToPendiente(base);
    expect(row.fecha_toma_muestra).toBeNull();
  });

  it('solo tras RECIBIDO con fecha_inicio', () => {
    const row = mapMicroToPendiente({
      ...base,
      estado: 'RECIBIDO',
      fecha_inicio: '2026-10-10T21:00:00-03:00',
    });
    expect(row.fecha_toma_muestra).toBe('2026-10-10T21:00:00-03:00');
  });
});

describe('sortPedidosPorNumero', () => {
  it('ordena solo por numero ascendente', () => {
    const rows = [
      { id: 1, numero: 'LAB-2026-00001' },
      { id: 2, numero: 'LAB-2026-00010' },
      { id: 3, numero: 'LAB-2026-00002' },
    ];
    expect(sortPedidosPorNumero(rows).map((r) => r.numero)).toEqual([
      'LAB-2026-00001',
      'LAB-2026-00002',
      'LAB-2026-00010',
    ]);
  });

  it('pone sin numero al final', () => {
    const rows = [
      { id: 1, numero: null },
      { id: 4, numero: 'LAB-2026-00005' },
      { id: 7, numero: 'LAB-2026-00003' },
    ];
    expect(sortPedidosPorNumero(rows).map((r) => r.id)).toEqual([7, 4, 1]);
  });
});
