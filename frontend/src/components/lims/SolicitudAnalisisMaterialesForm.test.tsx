import React, { useState } from 'react';
import fs from 'fs';
import path from 'path';
import { fireEvent, render, screen, within } from '@testing-library/react';
import SolicitudAnalisisMaterialesForm, {
  colorMaterial,
  RESUMEN_SELECCION_CHIPS_MAX_PX,
  RESUMEN_SELECCION_RESERVA_SCROLL_PX,
} from './SolicitudAnalisisMaterialesForm';
import type { LimsPanelExamen, LimsTipoExamen } from '../../types/lims';

const examenes: LimsTipoExamen[] = [
  {
    id: 1,
    codigo: 'GLU',
    nombre: 'Glucemia',
    tipo_muestra_requerida: 1,
    tipo_muestra_codigo: 'SUERO',
    activo: true,
  } as LimsTipoExamen,
];
const paneles: LimsPanelExamen[] = [];

function Harness() {
  const [examenesIds, setExamenesIds] = useState<Set<number>>(new Set());
  const toggle = (id: number) =>
    setExamenesIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  return (
    <SolicitudAnalisisMaterialesForm
      examenes={examenes}
      paneles={paneles}
      selectedPanelesIds={new Set()}
      selectedExamenesIds={examenesIds}
      onTogglePanel={() => undefined}
      onToggleExamen={toggle}
      observaciones=""
      onObservacionesChange={() => undefined}
      showMicroPorMaterial
      observacionesMicro=""
      onObservacionesMicroChange={() => undefined}
      onChangeMicroItems={() => undefined}
    />
  );
}

describe('SolicitudAnalisisMaterialesForm (UX selector de materiales)', () => {
  it('ordena Sangre y Orina primero, sin Materia fecal como botón, y el resto con un color común', () => {
    render(<Harness />);
    const chips = within(screen.getByTestId('selector-materiales'))
      .getAllByTestId(/^material-chip-/)
      .map((el) => el.getAttribute('data-testid'));
    expect(chips.slice(0, 2)).toEqual(['material-chip-SANGRE', 'material-chip-ORINA']);
    expect(chips).not.toContain('material-chip-MATERIA_FECAL');
    // Hisopado rectal al lado del nasal; ambiental después.
    const iNas = chips.indexOf('material-chip-HISOP_NAS');
    expect(chips[iNas + 1]).toBe('material-chip-HISOP_RECT');
    expect(chips[iNas + 2]).toBe('material-chip-HISOP_AMB');
    expect(colorMaterial('ESPUTO')).toBe(colorMaterial('HISOP_NAS'));
    // Modo oscuro: el resto en blanco y materia fecal en marrón claro.
    expect(colorMaterial('ESPUTO', 'dark')).toBe('#ffffff');
    expect(colorMaterial('MATERIA_FECAL', 'dark')).toBe('#e0b48a');
  });

  it('las solapas siguen el orden de prioridad aunque se agreguen al revés', () => {
    render(<Harness />);
    fireEvent.click(screen.getByTestId('material-chip-HISOP_NAS'));
    fireEvent.click(screen.getByTestId('material-chip-ORINA'));
    const solapas = within(screen.getByTestId('solapas-materiales'))
      .getAllByRole('tab')
      .map((el) => el.getAttribute('data-testid'));
    expect(solapas).toEqual(['solapa-SANGRE', 'solapa-ORINA', 'solapa-HISOP_NAS']);
  });

  it('muestra Sangre activa por defecto y los demás materiales como botones', () => {
    render(<Harness />);
    const selector = screen.getByTestId('selector-materiales');
    expect(within(selector).getByTestId('material-chip-SANGRE')).toBeInTheDocument();
    expect(within(selector).getByTestId('material-chip-ORINA')).toBeInTheDocument();
    expect(screen.getByTestId('solapa-SANGRE')).toBeInTheDocument();
    expect(screen.getByTestId('panel-material-SANGRE')).toBeInTheDocument();
  });

  it('al tocar Orina agrega su solapa, la abre y Sangre queda en otra solapa', () => {
    render(<Harness />);
    fireEvent.click(screen.getByTestId('material-chip-ORINA'));
    expect(screen.getByTestId('solapa-ORINA')).toBeInTheDocument();
    expect(screen.getByTestId('panel-material-ORINA')).toBeInTheDocument();
    expect(screen.queryByTestId('panel-material-SANGRE')).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId('solapa-SANGRE'));
    expect(screen.getByTestId('panel-material-SANGRE')).toBeInTheDocument();
    expect(screen.queryByTestId('panel-material-ORINA')).not.toBeInTheDocument();
  });

  it('la solapa muestra cuántos análisis hay tildados en ese material', () => {
    render(<Harness />);
    const solapa = screen.getByTestId('solapa-SANGRE');
    expect(within(solapa).getByText('0')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox', { name: /Glucemia/ }));
    expect(within(solapa).getByText('1')).toBeInTheDocument();
  });

  it('el resumen fijo lista lo agregado y permite quitarlo', () => {
    render(<Harness />);
    const resumen = screen.getByTestId('resumen-seleccion');
    expect(within(resumen).getByText(/Todavía no marcaste/)).toBeInTheDocument();
    // GLU está en la grilla tipo papel de Sangre: se tilda.
    fireEvent.click(screen.getByRole('checkbox', { name: /Glucemia/ }));
    expect(within(resumen).getByText(/Vas a pedir: 1 análisis clínico/)).toBeInTheDocument();
    expect(within(resumen).getByText('Glucemia')).toBeInTheDocument();
    fireEvent.click(within(resumen).getByTestId('CancelIcon'));
    expect(within(resumen).getByText(/Todavía no marcaste/)).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: /Glucemia/ })).not.toBeChecked();
  });

  it('resumen sticky acotado y reserva de scroll suficiente para que Tab no deje controles detrás', () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole('checkbox', { name: /Glucemia/ }));
    const resumen = screen.getByTestId('resumen-seleccion');
    expect(resumen).toHaveStyle({ position: 'sticky', bottom: '0px' });
    const chips = within(resumen).getByTestId('resumen-seleccion-chips');
    expect(chips).toHaveStyle({ maxHeight: `${RESUMEN_SELECCION_CHIPS_MAX_PX}px`, overflowY: 'auto' });
    // Chips (88) + título (~20) + padding 2×10 + borde 2 + separación 6 ≈ 136 px < reserva.
    expect(RESUMEN_SELECCION_RESERVA_SCROLL_PX).toBeGreaterThanOrEqual(
      RESUMEN_SELECCION_CHIPS_MAX_PX + 20 + 20 + 2 + 6
    );
    // El diálogo «Nueva orden» usa esa reserva como scroll-padding-bottom de su contenido.
    const dialogSrc = fs.readFileSync(path.join(__dirname, 'NuevaOrdenLimsDialog.tsx'), 'utf8');
    expect(dialogSrc).toContain('scrollPaddingBottom: `${RESUMEN_SELECCION_RESERVA_SCROLL_PX}px`');
    // Los chips siguen siendo removibles.
    expect(within(chips).getByTestId('CancelIcon')).toBeInTheDocument();
  });

  it('las observaciones de cada área aparecen solo si hay pedido de esa área', () => {
    render(<Harness />);
    expect(screen.queryByTestId('obs-lab-clinico')).not.toBeInTheDocument();
    expect(screen.queryByTestId('obs-microbiologia')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox', { name: /Glucemia/ }));
    expect(screen.getByTestId('obs-lab-clinico')).toBeInTheDocument();
    expect(screen.queryByTestId('obs-microbiologia')).not.toBeInTheDocument();
  });
});
