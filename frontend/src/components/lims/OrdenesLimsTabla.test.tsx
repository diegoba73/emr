import React from 'react';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import OrdenesLimsTabla from './OrdenesLimsTabla';
import type { PendientePedidoRow } from '../../utils/limsPendientesUnificados';

jest.mock('../../services/limsApi', () => ({
  patchEstadoObraSocialSolicitud: jest.fn(),
}));
jest.mock('../../services/limsMicroApi', () => ({
  patchEstadoObraSocialEstudio: jest.fn(),
}));

/** Datos ficticios (sin PHI real). */
function fila(overrides: Partial<PendientePedidoRow> = {}): PendientePedidoRow {
  return {
    key: 'lab-1',
    tipo: 'LAB_CLINICO',
    id: 1,
    numero: '2026-00001',
    paciente_nombre: 'Paciente Prueba',
    paciente_dni: '00000001',
    medico_display: 'Dra. Ficticia',
    origen_solicitud: 'AMBULATORIO',
    origen_solicitud_display: 'Ambulatorio',
    procedencia_display: 'Consultorio de prueba',
    estado: 'EN_PROCESO',
    estado_lab: 'EN_PROCESO',
    estado_obra_social: 'AUTORIZADO',
    monto_debe_abonar: null,
    fecha_toma_muestra: '2026-12-14T08:10:00',
    sin_etiquetas: false,
    esperando_recepcion: false,
    tipos_muestra_display: 'Suero',
    iqcStatus: 'falta',
    ...overrides,
  };
}

const getFila = () => screen.getAllByTestId('orden-lims-fila')[0];

afterEach(() => {
  jest.restoreAllMocks();
});

describe('OrdenesLimsTabla — datos de la fila', () => {
  it('micro con preliminar emitido se muestra como Informe parcial', () => {
    render(
      <OrdenesLimsTabla
        rows={[fila({ tipo: 'MICROBIOLOGIA', estado: 'SEMBRADO', estado_lab: 'INFORMADO_PARCIAL' })]}
        emptyMessage="vacío"
        onVer={jest.fn()}
      />
    );
    expect(within(getFila()).getByText('Informe parcial')).toBeInTheDocument();
  });

  it('muestra número, tipo, muestra, paciente+DNI, extracción, médico, origen, estado, cobertura e IQC', () => {
    render(
      <OrdenesLimsTabla
        rows={[fila()]}
        emptyMessage="vacío"
        onVer={jest.fn()}
        mostrarIndiceDia
        determinacionResaltada="Glucosa (GLU)"
        puedeObraSocial
      />
    );
    const row = getFila();
    const w = within(row);
    expect(w.getByText('1')).toBeInTheDocument();
    expect(w.getByText('2026-00001')).toBeInTheDocument();
    expect(w.getByText('Lab. Clínico')).toBeInTheDocument();
    expect(w.getByText('Suero')).toBeInTheDocument();
    expect(w.getByText('Contiene Glucosa (GLU)')).toBeInTheDocument();
    expect(w.getByText('Paciente Prueba')).toBeInTheDocument();
    expect(w.getByText('DNI 00000001')).toBeInTheDocument();
    expect(w.getByText(/^Extracción /)).toBeInTheDocument();
    expect(w.getByText('Dra. Ficticia')).toBeInTheDocument();
    expect(w.getByText('Falta IQC')).toBeInTheDocument();
    // Acciones juntas en la misma celda.
    const acciones = w.getByRole('button', { name: 'Ver' }).closest('td')!;
    expect(within(acciones).getByRole('button', { name: 'Obra social' })).toBeInTheDocument();
  });

  it('con mostrarCobertura muestra el nombre ya enviado junto al chip, sin inventarlo si falta', () => {
    const labOrden = { obra_social_efectiva: '  Cobertura Ficticia  ' } as PendientePedidoRow['labOrden'];
    const { rerender } = render(
      <OrdenesLimsTabla
        rows={[fila({ labOrden, monto_debe_abonar: 1500 })]}
        emptyMessage=""
        onVer={jest.fn()}
        puedeObraSocial
        mostrarCobertura
      />
    );
    const celdaEstado = within(getFila()).getByTestId('orden-lims-cobertura').closest('td')!;
    expect(celdaEstado).toHaveClass('celda-estado');
    expect(within(celdaEstado).getByTestId('orden-lims-cobertura')).toHaveTextContent(/^Cobertura Ficticia$/);
    // Se conservan chip de autorización/monto y la acción Obra social.
    expect(within(celdaEstado).getByText(/Autorizad/)).toBeInTheDocument();
    expect(within(getFila()).getByRole('button', { name: 'Obra social' })).toBeInTheDocument();

    // Sin la prop (otras pantallas) no se muestra.
    rerender(
      <OrdenesLimsTabla rows={[fila({ labOrden })]} emptyMessage="" onVer={jest.fn()} puedeObraSocial />
    );
    expect(screen.queryByTestId('orden-lims-cobertura')).not.toBeInTheDocument();

    // Modo entrega: nunca.
    rerender(
      <OrdenesLimsTabla rows={[fila({ labOrden })]} emptyMessage="" onVer={jest.fn()} modoEntrega mostrarCobertura />
    );
    expect(screen.queryByTestId('orden-lims-cobertura')).not.toBeInTheDocument();

    // Cobertura vacía o ausente: no se inventa nada.
    rerender(
      <OrdenesLimsTabla
        rows={[fila({ labOrden: { obra_social_efectiva: '  ' } as PendientePedidoRow['labOrden'] }), fila({ key: 'lab-2', id: 2 })]}
        emptyMessage=""
        onVer={jest.fn()}
        mostrarCobertura
      />
    );
    expect(screen.queryByTestId('orden-lims-cobertura')).not.toBeInTheDocument();
  });

  it('muestra el mensaje vacío', () => {
    render(<OrdenesLimsTabla rows={[]} emptyMessage="Sin pedidos hoy." onVer={jest.fn()} />);
    expect(screen.getByText('Sin pedidos hoy.')).toBeInTheDocument();
  });
});

describe('OrdenesLimsTabla — clic en fila', () => {
  it('un clic en la fila abre Ver cuando está habilitado', () => {
    const onVer = jest.fn();
    render(<OrdenesLimsTabla rows={[fila()]} emptyMessage="" onVer={onVer} abrirConClicFila />);
    userEvent.click(within(getFila()).getByText('Paciente Prueba'));
    expect(onVer).toHaveBeenCalledTimes(1);
    expect(onVer).toHaveBeenCalledWith(expect.objectContaining({ id: 1 }));
  });

  it('sin abrirConClicFila la fila no navega (comportamiento previo)', () => {
    const onVer = jest.fn();
    render(<OrdenesLimsTabla rows={[fila()]} emptyMessage="" onVer={onVer} />);
    userEvent.click(within(getFila()).getByText('Paciente Prueba'));
    expect(onVer).not.toHaveBeenCalled();
  });

  it('el botón Ver llama una sola vez a onVer', () => {
    const onVer = jest.fn();
    render(<OrdenesLimsTabla rows={[fila()]} emptyMessage="" onVer={onVer} abrirConClicFila />);
    userEvent.click(screen.getByRole('button', { name: 'Ver' }));
    expect(onVer).toHaveBeenCalledTimes(1);
  });

  it('Obra social abre su diálogo y no abre el detalle', () => {
    const onVer = jest.fn();
    render(
      <OrdenesLimsTabla rows={[fila()]} emptyMessage="" onVer={onVer} abrirConClicFila puedeObraSocial />
    );
    userEvent.click(screen.getByRole('button', { name: 'Obra social' }));
    expect(onVer).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it('con texto seleccionado no abre el detalle', () => {
    const onVer = jest.fn();
    jest.spyOn(window, 'getSelection').mockReturnValue({
      isCollapsed: false,
      toString: () => '00000001',
    } as unknown as Selection);
    render(<OrdenesLimsTabla rows={[fila()]} emptyMessage="" onVer={onVer} abrirConClicFila />);
    userEvent.click(within(getFila()).getByText('DNI 00000001'));
    expect(onVer).not.toHaveBeenCalled();
  });

  it('con onAccion, tocar la fila solo abre Ver y nunca dispara la acción sensible', () => {
    const onVer = jest.fn();
    const onAccion = jest.fn();
    render(
      <OrdenesLimsTabla
        rows={[fila({ sin_etiquetas: true })]}
        emptyMessage=""
        onVer={onVer}
        onAccion={onAccion}
        accionLabel="Imprimir etiquetas"
        abrirConClicFila
      />
    );
    userEvent.click(within(getFila()).getByText('Paciente Prueba'));
    expect(onAccion).not.toHaveBeenCalled();
    expect(onVer).toHaveBeenCalledTimes(1);
    // La acción solo se dispara desde su botón.
    userEvent.click(screen.getByRole('button', { name: 'Imprimir etiquetas' }));
    expect(onAccion).toHaveBeenCalledTimes(1);
    expect(onVer).toHaveBeenCalledTimes(1);
  });

  it('en modo entrega tocar la fila no hace nada aunque se pida', () => {
    const onVer = jest.fn();
    render(
      <OrdenesLimsTabla
        rows={[fila()]}
        emptyMessage=""
        onVer={onVer}
        accionLabel="Informe"
        modoEntrega
        abrirConClicFila
      />
    );
    userEvent.click(within(getFila()).getByText('Paciente Prueba'));
    expect(onVer).not.toHaveBeenCalled();
    // Modo entrega oculta avisos técnicos.
    expect(screen.queryByText('Falta IQC')).not.toBeInTheDocument();
  });
});

describe('OrdenesLimsTabla — accesibilidad', () => {
  it('compacta también las tarjetas del teléfono sin reemplazar la fila ni sus acciones', () => {
    const pedido = fila();
    const props = { rows: [pedido], emptyMessage: '', onVer: jest.fn(), puedeObraSocial: true };
    const { rerender } = render(<OrdenesLimsTabla {...props} />);
    const original = getFila();
    const ver = within(original).getByRole('button', { name: 'Ver' });
    const cobertura = within(original).getByRole('button', { name: 'Obra social' });

    // jsdom no calcula anchos. Buscar la regla de la tabla activa, no la de otra instancia.
    const estilosFila = () => {
      const tabla = screen.getByRole('table', { name: 'Órdenes de laboratorio' });
      const clase = Array.from(tabla.classList).find((c) => c.startsWith('css-'));
      return Array.from(document.styleSheets)
        .flatMap((sheet) => Array.from(sheet.cssRules, (r) => r.cssText))
        .filter((regla) => regla.includes('.' + clase + ' ') && regla.includes('.orden-lims-fila'))
        .join(' ')
        .replace(/\s+/g, '');
    };
    expect(estilosFila()).toContain('min-width:600px');
    expect(estilosFila()).not.toContain('min-width:360px');
    rerender(<OrdenesLimsTabla {...props} compacto />);
    expect(estilosFila()).toContain('min-width:360px');
    expect(getFila()).toBe(original);
    expect(within(original).getByRole('button', { name: 'Ver' })).toBe(ver);
    expect(within(original).getByRole('button', { name: 'Obra social' })).toBe(cobertura);
    userEvent.click(ver);
    expect(props.onVer).toHaveBeenCalledTimes(1);
    expect(props.onVer).toHaveBeenCalledWith(pedido);
  });

  it('Ver es alcanzable con teclado y se activa con Enter', () => {
    const onVer = jest.fn();
    render(<OrdenesLimsTabla rows={[fila()]} emptyMessage="" onVer={onVer} abrirConClicFila />);
    userEvent.tab();
    const ver = screen.getByRole('button', { name: 'Ver' });
    expect(ver).toHaveFocus();
    userEvent.keyboard('{enter}');
    expect(onVer).toHaveBeenCalledTimes(1);
  });

  it('semántica de tabla explícita (sobrevive al modo tarjeta) y DOM sin duplicar', () => {
    render(
      <OrdenesLimsTabla
        rows={[fila({ monto_debe_abonar: 1234.5 })]}
        emptyMessage=""
        onVer={jest.fn()}
        onAccion={jest.fn()}
        accionLabel="Imprimir etiquetas"
        puedeObraSocial
        abrirConClicFila
      />
    );
    const tabla = screen.getByRole('table', { name: 'Órdenes de laboratorio' });
    const headers = within(tabla).getAllByRole('columnheader').map((h) => h.textContent);
    expect(headers).toEqual(['Orden', 'Paciente', 'Médico / origen', 'Estado', 'Acciones']);
    const row = getFila();
    expect(row).toHaveAttribute('role', 'row');
    expect(within(row).getAllByRole('cell')).toHaveLength(5);
    // Cada dato y acción aparece una sola vez (no hay vista móvil duplicada).
    expect(within(row).getAllByText('Paciente Prueba')).toHaveLength(1);
    expect(within(row).getAllByText('DNI 00000001')).toHaveLength(1);
    expect(within(row).getAllByRole('button', { name: 'Imprimir etiquetas' })).toHaveLength(1);
    expect(within(row).getAllByRole('button', { name: 'Ver' })).toHaveLength(1);
    expect(within(row).getAllByRole('button', { name: 'Obra social' })).toHaveLength(1);
    // Paciente y DNI en la celda destacada; acciones agrupadas en su celda.
    const celdaPaciente = within(row).getByText('Paciente Prueba').closest('td')!;
    expect(celdaPaciente).toHaveClass('celda-paciente');
    expect(within(celdaPaciente).getByText('DNI 00000001')).toBeInTheDocument();
    expect(within(row).getByRole('button', { name: 'Ver' }).closest('td')).toHaveClass('acciones-cell');
  });

  it('la fila no agrega una parada de tabulación extra', () => {
    render(<OrdenesLimsTabla rows={[fila()]} emptyMessage="" onVer={jest.fn()} abrirConClicFila />);
    expect(getFila()).not.toHaveAttribute('tabindex');
    expect(screen.getByRole('table', { name: 'Órdenes de laboratorio' })).toBeInTheDocument();
  });
});
